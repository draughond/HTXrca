#!/usr/bin/env python3
"""
Harris County Construction Contracts Scraper
Sources:
  1. Harris County Bonfire e-Procurement portal (working JSON API)
     POST /PublicPortal/getPublicContractsSectionData  — no auth required
     Returns all 4,693 public contracts with vendor details.
  2. HCTRA contracts page (HTML fallback)
  3. Legistar Commissioners Court approvals (HTML fallback)

Run:
  DATABASE_URL=postgresql://... python harris_county_contracts.py
  docker compose --profile oneshot run --rm hc-contracts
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

DB_DSN = os.getenv(
    "DATABASE_URL",
    "postgresql://tracker:tracker@localhost:5432/harristracker?sslmode=disable",
)

TIMEOUT = 30

BONFIRE_BASE          = "https://harriscountytx.bonfirehub.com"
BONFIRE_PORTAL_PAGE   = f"{BONFIRE_BASE}/login/defaultLocation"
BONFIRE_CONTRACTS_API = f"{BONFIRE_BASE}/PublicPortal/getPublicContractsSectionData"
HCTRA_CONTRACTS       = "https://www.hctra.org/Contracts"

# Minimum contract amount to consider (filters out blanket PO's / supply contracts)
MIN_CONTRACT_AMOUNT = 50_000

CONSTRUCTION_KEYWORDS = [
    "construction", "roadway", "highway", "bridge", "drainage",
    "pavement", "connector", "interchange", "reconstruction",
    "widening", "resurfacing", "rehabilitation", "tollway",
    "road", "paving", "culvert", "excavat", "grading",
    "infrastructure", "signal", "flood control",
]


def build_session():
    s = requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=Retry(
        total=4, backoff_factor=1.5, status_forcelist=[429, 500, 502, 503, 504]
    )))
    s.headers.update({
        "User-Agent": "HarrisCountyRoadworkTracker/1.0 (civic-accountability)",
        "Accept": "application/json, text/html, */*",
    })
    return s


def strip_tags(s):
    return re.sub(r'<[^>]+>', '', s or '').strip()


def norm_name(name):
    """Normalise contractor name for fuzzy matching."""
    n = (name or '').upper().strip()
    n = re.sub(r'\b(LLC|LP|L\.P\.|LLP|INC\.?|CO\.?|CORP\.?|CORPORATION|COMPANY|LTD\.?|SERVICES?|GROUP)\b', '', n)
    n = re.sub(r'[^A-Z0-9 ]', ' ', n)
    return re.sub(r'\s+', ' ', n).strip()


def is_construction(text):
    t = (text or '').lower()
    return any(kw in t for kw in CONSTRUCTION_KEYWORDS)


# ---------------------------------------------------------------------------
# Source 1: Bonfire — /PublicPortal/getPublicContractsSectionData
# ---------------------------------------------------------------------------

def scrape_bonfire(session):
    """
    Calls the real Bonfire JSON endpoint used by the public portal JS.
    Returns a list of construction award dicts.
    Payload structure:
      { success: 1, payload: {
          publicContracts: { "0": {ContractID, VendorID, Name, StartDate, EndDate, ContractStatusID}, ... },
          vendors: [ {VendorID, VendorContactOrganizationName, ...}, ... ]
      }}
    ContractStatusID: 1=Draft, 2=Active, 3=Expired, 4=Terminated, 5=Cancelled
    """
    awards = []

    # First hit the portal page to get a session cookie (Cloudflare __cf_bm)
    try:
        session.get(BONFIRE_PORTAL_PAGE, timeout=TIMEOUT)
    except Exception as e:
        log.warning(f"Bonfire portal page pre-fetch failed (non-fatal): {e}")

    try:
        resp = session.get(
            BONFIRE_CONTRACTS_API,
            timeout=TIMEOUT,
            headers={
                "Accept": "application/json, text/javascript, */*",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": BONFIRE_PORTAL_PAGE,
            }
        )
        resp.raise_for_status()
        data = resp.json()

        if not data.get("success"):
            log.warning(f"Bonfire API returned success=0: {data.get('message')}")
            return awards

        payload   = data["payload"]
        contracts = payload.get("publicContracts", {})   # dict with numeric string keys
        vendors   = payload.get("vendors", [])            # list

        # Build vendor lookup: VendorID -> VendorContactOrganizationName
        vendor_map = {v["VendorID"]: v for v in vendors if isinstance(v, dict)}

        log.info(f"Bonfire: {len(contracts)} total contracts, {len(vendor_map)} vendors")

        for c in contracts.values():
            name = c.get("Name", "")
            if not is_construction(name):
                continue

            vid    = c.get("VendorID")
            vendor = vendor_map.get(vid, {})
            cname  = vendor.get("VendorContactOrganizationName", "").strip()
            if not cname:
                continue

            # Parse dates
            start = (c.get("StartDate") or "")[:10] or None
            end   = (c.get("EndDate")   or "")[:10] or None

            awards.append({
                "source":      "bonfire",
                "ref":         c.get("ContractID", ""),
                "title":       name,
                "contractor":  cname,
                "amount":      None,   # Bonfire doesn't expose amount in this endpoint
                "award_date":  start,
                "end_date":    end,
                "status_id":   c.get("ContractStatusID", ""),
            })

        log.info(f"Bonfire: {len(awards)} construction contracts (of {len(contracts)} total)")

    except Exception as e:
        log.error(f"Bonfire scrape failed: {e}")

    return awards


# ---------------------------------------------------------------------------
# Source 2: HCTRA contracts page
# ---------------------------------------------------------------------------

def scrape_hctra_contracts(session):
    awards = []
    try:
        resp = session.get(HCTRA_CONTRACTS, timeout=TIMEOUT)
        resp.raise_for_status()
        html = resp.text

        rows = re.findall(r'<tr[^>]*>(.*?)</tr>', html, re.DOTALL | re.IGNORECASE)
        for row in rows:
            cells = [strip_tags(c) for c in re.findall(r'<td[^>]*>(.*?)</td>', row, re.DOTALL)]
            if len(cells) < 2:
                continue
            contract_num = ""
            for cell in cells:
                m = re.search(r'(?:Contract|Job)\s*(?:No\.?\s*)?(\d{3,4})', cell, re.IGNORECASE)
                if m:
                    contract_num = m.group(1)
                    break

            title = cells[0] if cells else ""
            if not is_construction(title) and not contract_num:
                continue

            vendor = ""
            amount = None
            for cell in cells[1:]:
                if re.search(r'[A-Z][a-z]+\s+(?:Construction|Contracting|Paving|Bridge|LLC|LP|Inc)', cell):
                    vendor = cell
                m = re.search(r'\$[\d,]+(?:\.\d+)?', cell)
                if m:
                    try:
                        amount = float(re.sub(r'[$,]', '', m.group(0)))
                    except (ValueError, TypeError):
                        pass

            if vendor or contract_num:
                awards.append({
                    "source":     "hctra",
                    "ref":        f"HCTRA-{contract_num}",
                    "title":      title or f"HCTRA Contract {contract_num}",
                    "contractor": vendor,
                    "amount":     amount,
                    "award_date": None,
                    "end_date":   None,
                    "status_id":  "",
                })

        log.info(f"HCTRA: {len(awards)} entries")
    except Exception as e:
        log.warning(f"HCTRA scrape failed: {e}")
    return awards


# ---------------------------------------------------------------------------
# Source 3: Legistar — Commissioners Court
# ---------------------------------------------------------------------------

def scrape_legistar(session):
    awards = []
    try:
        url = (
            "https://harriscountytx.legistar.com/Legislation.aspx"
            "?MatterType=Contract+-+Award&MatterTitle=construction"
        )
        resp = session.get(url, timeout=TIMEOUT)
        resp.raise_for_status()
        html = resp.text

        rows = re.findall(r'<tr[^>]*class="[^"]*(?:row|Row)[^"]*"[^>]*>(.*?)</tr>', html, re.DOTALL)
        for row in rows:
            cells = [strip_tags(c) for c in re.findall(r'<td[^>]*>(.*?)</td>', row, re.DOTALL)]
            if not cells:
                continue
            title = cells[0] if cells else ""
            if not is_construction(title):
                continue
            awards.append({
                "source":     "legistar",
                "ref":        cells[1] if len(cells) > 1 else "",
                "title":      title,
                "contractor": cells[2] if len(cells) > 2 else "",
                "amount":     None,
                "award_date": cells[3][:10] if len(cells) > 3 else None,
                "end_date":   None,
                "status_id":  "",
            })
        log.info(f"Legistar: {len(awards)} rows")
    except Exception as e:
        log.debug(f"Legistar scrape failed: {e}")
    return awards


# ---------------------------------------------------------------------------
# DB matching and update
# ---------------------------------------------------------------------------

async def match_and_update(pool, all_awards):
    """
    Match scraped awards to HCED projects by title fuzzy match,
    then update contractor_id, contract_amount, award_status.
    """
    async with pool.acquire() as conn:
        projects = await conn.fetch("""
            SELECT id, source_id, project_name, contractor_id, contract_amount
            FROM projects
            WHERE source = 'HCED'
              AND phase NOT IN ('Complete', 'Closed')
        """)

    proj_list = [(r["id"], r["source_id"], (r["project_name"] or "").lower()) for r in projects]
    updated = 0

    async with pool.acquire() as conn:
        for award in all_awards:
            if not award.get("contractor"):
                continue

            title_lower = (award["title"] or "").lower()
            ref         = (award["ref"] or "").strip()

            best_pid   = None
            best_score = 0.0

            for pid, sid, pname in proj_list:
                score = 0.0
                if ref and (ref in sid or sid in ref):
                    score = 1.0
                else:
                    award_words   = set(title_lower.split())
                    project_words = set(pname.split())
                    stop = {'the','at','and','or','to','of','in','on','for','a','an',
                            'county','harris','contract','construction','project','road',
                            'phase','no','number','precinct','section'}
                    common = (award_words & project_words) - stop
                    if common and project_words:
                        score = len(common) / max(len(project_words), len(award_words))

                if score > best_score and score >= 0.35:
                    best_score = score
                    best_pid   = pid

            if not best_pid:
                continue

            cname = award["contractor"].strip()
            c_row = await conn.fetchrow(
                "INSERT INTO contractors(name) VALUES($1) "
                "ON CONFLICT(name) DO UPDATE SET name=EXCLUDED.name RETURNING id",
                cname
            )
            cid = c_row["id"]

            award_date = None
            if award.get("award_date"):
                try:
                    award_date = datetime.strptime(award["award_date"][:10], "%Y-%m-%d").date()
                except ValueError:
                    pass

            result = await conn.execute("""
                UPDATE projects SET
                    contractor_id   = $1,
                    award_status    = 'AWARDED',
                    contract_amount = COALESCE($2, contract_amount),
                    let_date        = COALESCE($3::date, let_date),
                    updated_at      = NOW()
                WHERE id = $4
                  AND contractor_id IS NULL
            """, cid, award.get("amount"), award_date, best_pid)

            rows_affected = int(result.split()[-1])
            if rows_affected:
                updated += rows_affected
                log.info(
                    f"  Matched [{award['source']}] score={best_score:.2f}: "
                    f"'{award['title'][:55]}' -> project {best_pid} | {cname}"
                )

    return updated


async def main():
    log.info("=== Harris County Construction Contracts Scraper ===")
    session = build_session()

    try:
        pool = await asyncpg.create_pool(DB_DSN, min_size=1, max_size=3)
    except Exception as e:
        log.error(f"DB connect failed: {e}")
        return

    async with pool.acquire() as conn:
        unmatched = await conn.fetchval(
            "SELECT COUNT(*) FROM projects WHERE source='HCED' AND contractor_id IS NULL "
            "AND phase NOT IN ('Complete','Closed')"
        )
    log.info(f"HCED projects without contractor: {unmatched}")

    all_awards = []

    log.info("\n[1] Bonfire e-procurement portal...")
    bonfire = scrape_bonfire(session)
    log.info(f"    {len(bonfire)} construction contracts")
    all_awards.extend(bonfire)
    time.sleep(1)

    log.info("\n[2] HCTRA contracts page...")
    hctra = scrape_hctra_contracts(session)
    log.info(f"    {len(hctra)} entries")
    all_awards.extend(hctra)
    time.sleep(1)

    log.info("\n[3] Legistar Commissioners Court...")
    legistar = scrape_legistar(session)
    log.info(f"    {len(legistar)} construction matters")
    all_awards.extend(legistar)

    log.info(f"\nTotal awards collected: {len(all_awards)}")

    if all_awards:
        updated = await match_and_update(pool, all_awards)
        log.info(f"Projects updated with contractor: {updated}")
    else:
        log.warning("No awards collected from any source.")

    async with pool.acquire() as conn:
        matched = await conn.fetchval(
            "SELECT COUNT(*) FROM projects WHERE source='HCED' AND contractor_id IS NOT NULL"
        )
        top = await conn.fetch("""
            SELECT c.name, COUNT(*) as projects
            FROM contractors c JOIN projects p ON p.contractor_id=c.id
            WHERE p.source='HCED'
            GROUP BY c.name ORDER BY projects DESC LIMIT 10
        """)

    log.info(f"\nHCED projects now with contractor: {matched}")
    if top:
        log.info("Top HCED contractors:")
        for r in top:
            log.info(f"  {r['name']}: {r['projects']} projects")

    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
