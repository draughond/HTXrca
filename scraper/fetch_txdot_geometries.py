#!/usr/bin/env python3
"""
TxDOT Geometry Backfill — one-shot script
Queries the TxDOT ArcGIS REST endpoint for all Harris County projects,
then updates the `geom` column for matching rows in the DB (matched by CCSJ
source_id). Also updates road-level attributes (milepost, length, district).

Run from the scraper container or locally:
  DATABASE_URL=postgresql://... python fetch_txdot_geometries.py

The TxDOT Projects MapServer layer:
  https://maps.txdot.gov/arcgis/rest/services/TxDOT_Projects/MapServer/0
  Key geometry field: SHAPE (LineString in WGS-84 when outSR=4326)
  Key identifier:     controlsectjob  (matches projects.source_id for source='TxDOT')
"""

import asyncio
import json
import logging
import os
import time

import asyncpg
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

DB_DSN = os.getenv(
    "DATABASE_URL",
    "postgresql://tracker:tracker@localhost:5432/harristracker?sslmode=disable",
)

TXDOT_LAYER = "https://maps.txdot.gov/arcgis/rest/services/TxDOT_Projects/MapServer/0/query"
PAGE_SIZE   = 1000
TIMEOUT     = 30

# Also try the alternative TxDOT Projects service (some regions use this)
TXDOT_LAYER_ALT = "https://services.arcgis.com/KTcxiTD9dsQw4r7Z/arcgis/rest/services/TxDOT_Projects/FeatureServer/0/query"


def build_session():
    s = requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=Retry(
        total=4, backoff_factor=1.5, status_forcelist=[429, 500, 502, 503, 504]
    )))
    s.headers.update({"User-Agent": "HarrisCountyRoadworkTracker/1.0 (geometry-backfill)"})
    return s


def arcgis_fetch_all(session, url, where, out_fields, out_sr=4326):
    """Page through an ArcGIS REST endpoint, returning all GeoJSON features."""
    features = []
    offset   = 0

    while True:
        params = {
            "where":             where,
            "outFields":         out_fields,
            "outSR":             out_sr,
            "f":                 "geojson",
            "returnGeometry":    "true",
            "resultRecordCount": PAGE_SIZE,
            "resultOffset":      offset,
        }
        try:
            resp = session.get(url, params=params, timeout=TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            log.error(f"ArcGIS fetch failed at offset {offset}: {e}")
            break

        # Check for server-side errors
        if "error" in data:
            log.error(f"ArcGIS error response: {data['error']}")
            break

        batch = data.get("features", [])
        if not batch:
            break

        features.extend(batch)
        log.info(f"  Fetched {len(features)} features so far …")

        if len(batch) < PAGE_SIZE:
            break  # last page

        offset += PAGE_SIZE
        time.sleep(0.3)

    return features


def geom_to_wkt(geom):
    """Convert a GeoJSON geometry dict to WKT string (2D only)."""
    if not geom:
        return None
    gtype = geom.get("type", "")
    coords = geom.get("coordinates", [])
    try:
        if gtype == "LineString" and coords:
            pts = ", ".join(f"{p[0]} {p[1]}" for p in coords if len(p) >= 2)
            return f"LINESTRING({pts})" if pts else None

        if gtype == "MultiLineString" and coords:
            parts = []
            for line in coords:
                pts = ", ".join(f"{p[0]} {p[1]}" for p in line if len(p) >= 2)
                if pts:
                    parts.append(f"({pts})")
            return f"MULTILINESTRING({', '.join(parts)})" if parts else None

        if gtype == "Point" and len(coords) >= 2:
            return f"POINT({coords[0]} {coords[1]})"

    except Exception as e:
        log.warning(f"geom_to_wkt failed ({gtype}): {e}")

    return None


async def update_geometries(pool, features):
    """For each fetched feature, update geom + road attributes in the DB."""
    updated = 0
    skipped = 0

    async with pool.acquire() as conn:
        for feat in features:
            p    = feat.get("properties") or {}
            geom = feat.get("geometry")

            ccsj = p.get("controlsectjob") or p.get("CONTROLSECTJOB")
            if not ccsj:
                skipped += 1
                continue

            wkt = geom_to_wkt(geom)
            if not wkt:
                skipped += 1
                continue

            # Only update rows that currently have no geometry OR hand-drawn seed geometry
            # (we trust TxDOT GIS over the seed data — always overwrite)
            result = await conn.execute("""
                UPDATE projects
                SET
                    geom             = ST_GeomFromText($1, 4326),
                    begin_milepost   = COALESCE($2::numeric,  begin_milepost),
                    end_milepost     = COALESCE($3::numeric,  end_milepost),
                    length_miles     = COALESCE($4::numeric,  length_miles),
                    district         = COALESCE($5::text,     district),
                    area_office      = COALESCE($6::text,     area_office),
                    city             = COALESCE($7::text,     city),
                    last_scraped_at  = NOW()
                WHERE source = 'TxDOT'
                  AND source_id = $8
            """,
                wkt,
                _sf(p.get("begmilepoint")  or p.get("BEGMILEPOINT")),
                _sf(p.get("endmilepoint")  or p.get("ENDMILEPOINT")),
                _sf(p.get("sysgen_lengthmiles") or p.get("projlength") or
                    p.get("SYSGEN_LENGTHMILES")  or p.get("PROJLENGTH")),
                p.get("districtname")   or p.get("DISTRICTNAME"),
                p.get("sysgen_areaoffice") or p.get("SYSGEN_AREAOFFICE"),
                p.get("sysgen_cityname") or p.get("SYSGEN_CITYNAME"),
                str(ccsj),
            )
            rows_affected = int(result.split()[-1])
            updated += rows_affected
            if rows_affected:
                log.info(f"  Updated geometry for TxDOT/{ccsj}")

    return updated, skipped


def _sf(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


async def main():
    log.info("=== TxDOT Geometry Backfill ===")
    session = build_session()

    # ------------------------------------------------------------------ DB
    try:
        pool = await asyncpg.create_pool(DB_DSN, min_size=1, max_size=3)
    except Exception as e:
        log.error(f"DB connect failed: {e}")
        return

    async with pool.acquire() as conn:
        total_txdot  = await conn.fetchval("SELECT COUNT(*) FROM projects WHERE source='TxDOT'")
        no_geom      = await conn.fetchval("SELECT COUNT(*) FROM projects WHERE source='TxDOT' AND geom IS NULL")
        existing_ids = await conn.fetch("SELECT source_id FROM projects WHERE source='TxDOT'")

    log.info(f"TxDOT projects in DB: {total_txdot} total, {no_geom} with no geometry")
    ccsj_set = {r["source_id"] for r in existing_ids}
    log.info(f"CCSJ IDs to match: {len(ccsj_set)}")

    # ------------------------------------------------------------------ Fetch
    # Build a WHERE clause that matches our known CCSJs to avoid huge downloads.
    # ArcGIS limits IN() to ~1000 values; if we have more, fall back to county filter.
    out_fields = (
        "OBJECTID,controlsectjob,highwaynumber,typeofwork,limitsfrom,limitsto,"
        "laymandescription1,laymandescription2,begmilepoint,endmilepoint,"
        "ptphase,nbrtotalmonths,districtname,countyname,sysgen_cityname,"
        "sysgen_areaoffice,sysgen_lengthmiles,projlength"
    )

    all_features = []

    # Primary: Harris County filter (gets everything, including future projects)
    log.info("Fetching TxDOT Harris County features (geometry ON) …")
    feats = arcgis_fetch_all(
        session, TXDOT_LAYER,
        where="sysgen_countyname='HARRIS' OR countyname='HARRIS'",
        out_fields=out_fields,
    )
    log.info(f"Primary endpoint: {len(feats)} features")
    all_features.extend(feats)

    # If primary returned nothing (endpoint changed / auth required), try alternate
    if not all_features:
        log.warning("Primary endpoint returned 0 features — trying alternate service …")
        feats = arcgis_fetch_all(
            session, TXDOT_LAYER_ALT,
            where="countyname='HARRIS'",
            out_fields=out_fields,
        )
        log.info(f"Alternate endpoint: {len(feats)} features")
        all_features.extend(feats)

    if not all_features:
        log.error("No features returned from either TxDOT endpoint. Check network/auth.")
        await pool.close()
        return

    log.info(f"Total features fetched: {len(all_features)}")

    # ------------------------------------------------------------------ Update
    log.info("Updating database …")
    updated, skipped = await update_geometries(pool, all_features)

    log.info(f"Done — {updated} rows updated, {skipped} features skipped (no CCSJ / no geom)")

    # Summary of what still lacks geometry
    async with pool.acquire() as conn:
        still_none = await conn.fetchval(
            "SELECT COUNT(*) FROM projects WHERE source='TxDOT' AND geom IS NULL"
        )
        rows = await conn.fetch(
            "SELECT source_id, project_name FROM projects WHERE source='TxDOT' AND geom IS NULL LIMIT 20"
        )

    log.info(f"TxDOT projects still without geometry: {still_none}")
    for r in rows:
        log.info(f"  No geom: {r['source_id']} — {r['project_name']}")

    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
