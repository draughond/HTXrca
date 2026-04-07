#!/usr/bin/env python3
"""
Harris County Roadwork Tracker — Scraper Service
Fixed: explicit type casting, per-row error handling, safe_float/safe_int helpers.
"""

import asyncio
import logging
import os
import re
import time
from datetime import datetime

import asyncpg
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

DB_DSN = os.getenv("DATABASE_URL", "postgresql://tracker:tracker@db:5432/harristracker?sslmode=disable")
SCRAPE_INTERVAL = int(os.getenv("SCRAPE_INTERVAL_HOURS", "24")) * 3600

HCED_POINTS  = "https://www.gis.hctx.net/arcgishcpid/rest/services/HCED/eBuilder_Projects_iCAT/MapServer/0/query"
HCED_LINES   = "https://www.gis.hctx.net/arcgishcpid/rest/services/HCED/eBuilder_Projects_iCAT/MapServer/1/query"
TXDOT_LAYER  = "https://maps.txdot.gov/arcgis/rest/services/TxDOT_Projects/MapServer/0/query"
TXDOT_AWARDS = "https://www.dot.state.tx.us/insdtdot/orgchart/cmd/cserve/results/awardeds.htm"
PAGE_SIZE    = 2000
TIMEOUT      = 30


def build_session():
    s = requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=Retry(total=3, backoff_factor=1.5, status_forcelist=[429,500,502,503,504])))
    s.headers.update({"User-Agent": "HarrisCountyRoadworkTracker/1.0"})
    return s


def arcgis_query_all(session, url, where="1=1", out_fields="*", out_sr=4326):
    features, offset = [], 0
    while True:
        try:
            params = {"where": where, "outFields": out_fields,
                "f": "geojson", "resultRecordCount": PAGE_SIZE, "resultOffset": offset}
            if out_sr is not None:
                params["outSR"] = out_sr
                params["returnGeometry"] = "true"
            else:
                params["returnGeometry"] = "false"
            resp = session.get(url, params=params, timeout=TIMEOUT)
            resp.raise_for_status()
            batch = resp.json().get("features", [])
            if not batch: break
            features.extend(batch)
            if len(batch) < PAGE_SIZE: break
            offset += PAGE_SIZE
            time.sleep(0.5)
        except Exception as e:
            log.error(f"Query failed offset {offset}: {e}"); break
    return features


def scrape_txdot_awards(session):
    awards = {}
    try:
        resp = session.get(TXDOT_AWARDS, timeout=TIMEOUT); resp.raise_for_status()
        for row in re.findall(r'<tr[^>]*>(.*?)</tr>', resp.text, re.DOTALL|re.IGNORECASE):
            cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.DOTALL|re.IGNORECASE)
            if len(cells) < 6: continue
            strip = lambda s: re.sub(r'<[^>]+>', '', s).strip()
            ld = strip(cells[0])
            if not re.match(r'\d{2}/\d{2}/\d{4}', ld): continue
            m = re.search(r'(\d{4}-\d{2}-\d{3})', cells[2])
            if not m: continue
            ccsj = m.group(1)
            try: bid = float(re.sub(r'[$,]', '', strip(cells[3])))
            except: bid = None
            try: let_iso = datetime.strptime(ld, "%m/%d/%Y").strftime("%Y-%m-%d")
            except: let_iso = None
            awards[ccsj] = {"contractor": strip(cells[5]).replace('&amp;','&').strip(),
                            "bid_amount": bid, "award_status": strip(cells[4]), "let_date": let_iso}
        log.info(f"TxDOT awards: {len(awards)}")
    except Exception as e:
        log.warning(f"TxDOT awards failed: {e}")
    return awards


def sf(v):
    try: return float(v) if v is not None else None
    except: return None

def si(v):
    try: return int(v) if v is not None else None
    except: return None

def geom_wkt(geom):
    if not geom: return None
    try:
        c, t = geom.get("coordinates",[]), geom.get("type","")
        if t == "LineString" and c:
            pts = ", ".join(f"{p[0]} {p[1]}" for p in c if len(p)>=2)
            return f"LINESTRING({pts})" if pts else None
        if t == "MultiLineString" and c:
            lines = [f"({', '.join(f'{p[0]} {p[1]}' for p in l if len(p)>=2)})" for l in c]
            lines = [l for l in lines if l != "()"]
            return f"MULTILINESTRING({', '.join(lines)})" if lines else None
        if t == "Point" and len(c)>=2: return f"POINT({c[0]} {c[1]})"
        if t == "MultiPoint" and c:
            pts = ", ".join(f"({p[0]} {p[1]})" for p in c if len(p)>=2)
            return f"MULTIPOINT({pts})" if pts else None
    except Exception as e:
        log.warning(f"Geom parse: {e}")
    return None


async def upsert_txdot(conn, feat, awards):
    p = feat.get("properties", {})
    sid = p.get("controlsectjob") or str(p.get("OBJECTID",""))
    aw = awards.get(sid, {})
    cid = None
    if aw.get("contractor"):
        row = await conn.fetchrow(
            "INSERT INTO contractors(name) VALUES($1) ON CONFLICT(name) DO UPDATE SET name=EXCLUDED.name RETURNING id",
            aw["contractor"])
        cid = row["id"]
    desc = " ".join(x for x in [p.get("laymandescription1",""), p.get("laymandescription2","")] if x).strip()
    name = desc or p.get("typeofwork") or "Unnamed Project"
    wkt  = geom_wkt(feat.get("geometry"))
    await conn.execute("""
        INSERT INTO projects (
            source, source_id, project_name, highway, limits_from, limits_to, type_of_work,
            phase, status, county, district, city, area_office,
            begin_milepost, end_milepost, length_miles, duration_months,
            contractor_id, award_status, contract_amount, let_date, geom, last_scraped_at
        ) VALUES (
            $1::text,$2::text,$3::text,$4::text,$5::text,$6::text,$7::text,
            $8::text,$9::text,$10::text,$11::text,$12::text,$13::text,
            $14::numeric,$15::numeric,$16::numeric,$17::integer,
            $18::integer,$19::text,$20::numeric,$21::date,
            CASE WHEN $22::text IS NOT NULL THEN ST_GeomFromText($22::text,4326) ELSE NULL END,
            NOW()
        )
        ON CONFLICT (source,source_id) DO UPDATE SET
            project_name=EXCLUDED.project_name, phase=EXCLUDED.phase,
            type_of_work=EXCLUDED.type_of_work,
            contractor_id=COALESCE(EXCLUDED.contractor_id,projects.contractor_id),
            award_status=COALESCE(EXCLUDED.award_status,projects.award_status),
            contract_amount=COALESCE(EXCLUDED.contract_amount,projects.contract_amount),
            let_date=COALESCE(EXCLUDED.let_date,projects.let_date),
            geom=COALESCE(projects.geom,EXCLUDED.geom),
            last_scraped_at=NOW()
    """,
        "TxDOT", sid, name, p.get("highwaynumber"), p.get("limitsfrom"), p.get("limitsto"), p.get("typeofwork"),
        p.get("ptphase") or "Unknown", "Active",
        p.get("countyname") or "HARRIS", p.get("districtname"), p.get("sysgen_cityname"), p.get("sysgen_areaoffice"),
        sf(p.get("begmilepoint")), sf(p.get("endmilepoint")),
        sf(p.get("sysgen_lengthmiles") or p.get("projlength")),
        si(p.get("nbrtotalmonths")),
        cid, aw.get("award_status"), sf(aw.get("bid_amount")), aw.get("let_date"), wkt
    )


async def upsert_hced(conn, feat):
    p   = feat.get("properties", {})
    sid = str(p.get("eB_OID") or p.get("OBJECTID",""))
    wkt = geom_wkt(feat.get("geometry"))
    await conn.execute("""
        INSERT INTO projects (
            source, source_id, upin, project_name, address_lim,
            phase, status, classification, client_dept, precinct,
            bond_program, pm_name, pm_phone, pm_email, ebuilder_url,
            geom, last_scraped_at
        ) VALUES (
            $1::text,$2::text,$3::text,$4::text,$5::text,
            $6::text,$7::text,$8::text,$9::text,$10::integer,
            $11::text,$12::text,$13::text,$14::text,$15::text,
            CASE WHEN $16::text IS NOT NULL THEN ST_GeomFromText($16::text,4326) ELSE NULL END,
            NOW()
        )
        ON CONFLICT (source,source_id) DO UPDATE SET
            project_name=EXCLUDED.project_name,
            phase=COALESCE(EXCLUDED.phase,projects.phase),
            status=COALESCE(EXCLUDED.status,projects.status),
            ebuilder_url=COALESCE(EXCLUDED.ebuilder_url,projects.ebuilder_url),
            geom=COALESCE(EXCLUDED.geom,projects.geom),
            last_scraped_at=NOW()
    """,
        "HCED", sid, p.get("eB_UPIN"), p.get("eB_ProjectNam") or "Unnamed Project",
        p.get("eB_AddressLim"),
        p.get("eB_iCAT") or p.get("eB_Stage") or "Unknown",
        p.get("eB_Status") or "Active",
        p.get("eB_Classifica"), p.get("eB_Client"), si(p.get("eB_Precinct")),
        p.get("eB_Bond_Progr"), p.get("eB_PMConstru"), p.get("eB_PMConstruP"),
        p.get("eB_PMConstruE"), p.get("eB_eBuildLink"), wkt
    )


async def run_scrape():
    log.info("=== Starting scrape run ===")
    session = build_session()
    try:
        pool = await asyncpg.create_pool(DB_DSN, min_size=1, max_size=3)
    except Exception as e:
        log.error(f"DB connect failed: {e}"); return

    try:
        awards = scrape_txdot_awards(session)

        log.info("Fetching TxDOT Harris County (attributes only, no geometry)...")
        feats = arcgis_query_all(session, TXDOT_LAYER, where="sysgen_countyname='HARRIS'",
            out_fields="OBJECTID,controlsectjob,highwaynumber,typeofwork,limitsfrom,limitsto,"
                       "laymandescription1,laymandescription2,begmilepoint,endmilepoint,"
                       "ptphase,nbrtotalmonths,districtname,countyname,sysgen_cityname,"
                       "sysgen_areaoffice,sysgen_lengthmiles,projlength",
            out_sr=None)
        log.info(f"TxDOT: {len(feats)} fetched")
        if feats:
            async with pool.acquire() as conn:
                ok = 0
                for f in feats:
                    try: await upsert_txdot(conn, f, awards); ok += 1
                    except Exception as e: log.warning(f"TxDOT skip {f.get('properties',{}).get('controlsectjob','?')}: {e}")
                log.info(f"TxDOT: {ok}/{len(feats)} upserted")

        log.info("Fetching HCED points...")
        feats = arcgis_query_all(session, HCED_POINTS,
            out_fields="OBJECTID,eB_OID,eB_ProjectNam,eB_UPIN,eB_AddressLim,eB_Precinct,"
                       "eB_Status,eB_Stage,eB_iCAT,eB_Classifica,eB_Client,eB_PMConstru,"
                       "eB_PMConstruP,eB_PMConstruE,eB_Bond_Progr,eB_eBuildLink")
        log.info(f"HCED points: {len(feats)} fetched")
        if feats:
            async with pool.acquire() as conn:
                ok = 0
                for f in feats:
                    try: await upsert_hced(conn, f); ok += 1
                    except Exception as e: log.warning(f"HCED pt skip: {e}")
                log.info(f"HCED points: {ok}/{len(feats)} upserted")

        log.info("Fetching HCED lines...")
        feats = arcgis_query_all(session, HCED_LINES,
            out_fields="OBJECTID,eB_OID,eB_ProjectNam,eB_UPIN,eB_AddressLim,eB_Precinct,"
                       "eB_Status,eB_Stage,eB_iCAT,eB_Classifica,eB_Client,eB_Bond_Progr,eB_eBuildLink")
        log.info(f"HCED lines: {len(feats)} fetched")
        if feats:
            async with pool.acquire() as conn:
                ok = 0
                for f in feats:
                    try: await upsert_hced(conn, f); ok += 1
                    except Exception as e: log.warning(f"HCED ln skip: {e}")
                log.info(f"HCED lines: {ok}/{len(feats)} upserted")

        async with pool.acquire() as conn:
            total = await conn.fetchval("SELECT COUNT(*) FROM projects")
            log.info(f"=== Total projects in DB: {total} ===")

    except Exception as e:
        log.error(f"Scrape error: {e}", exc_info=True)
    finally:
        await pool.close()


async def main():
    while True:
        await run_scrape()
        log.info(f"Next scrape in {SCRAPE_INTERVAL//3600}h...")
        await asyncio.sleep(SCRAPE_INTERVAL)

if __name__ == "__main__":
    asyncio.run(main())