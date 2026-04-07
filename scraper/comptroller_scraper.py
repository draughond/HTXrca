#!/usr/bin/env python3
"""
Texas Comptroller Open Checkbook Scraper
Fetches state expenditure data for TxDOT and Harris County infrastructure
projects, then updates total_paid_to_date (and budget_current where useful)
in the harristracker database.

Data source: Texas Transparency / Open Checkbook
  Web portal:  https://www.texastransparency.org/openbooks/
  Socrata API: https://data.texas.gov/resource/{dataset_id}.json

Relevant Socrata dataset IDs on data.texas.gov:
  - ftdw-2sqz  "Texas Transparency – Expenditures by Object"
  - cgar-mhkj  "Expenditures – Summary by Vendor and Agency"
  - n7s3-jeqi  "Detailed Expenditure Transactions" (large)

We target:
  1. TxDOT (agency code 601) payments to known contractors — maps to
     TxDOT projects in our DB via contractor name fuzzy match.
  2. Harris County payments for infrastructure vendors (county funder
     transactions sometimes appear as state pass-throughs).

Run:
  DATABASE_URL=postgresql://... python comptroller_scraper.py [--fiscal-year 2024]
"""

import argparse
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

# ---------------------------------------------------------------------------
# Socrata / data.texas.gov endpoints
# ---------------------------------------------------------------------------

# Dataset: Expenditure Summary by Vendor + Agency (manageable size)
SOCRATA_VENDOR_SUMMARY = "https://data.texas.gov/resource/cgar-mhkj.json"

# Dataset: Detailed expenditure transactions (large — we filter heavily)
SOCRATA_DETAIL = "https://data.texas.gov/resource/n7s3-jeqi.json"

# Fallback: Texas Transparency OpenCheckbook direct API
TX_TRANSPARENCY_API = "https://www.texastransparency.org/openbooks/api/v1"

# TxDOT agency code in the TX Comptroller system
TXDOT_AGENCY_CODE   = "601"
TXDOT_AGENCY_NAME   = "Department of Transportation"

# Harris County passes some construction costs through state appropriations.
# These appear under agency 304 (Intergovernmental Transfers) or 529 (Transportation Commission).
RELATED_AGENCIES    = [TXDOT_AGENCY_CODE, "304", "529"]

# SIC / object codes for construction contracts
CONSTRUCTION_OBJECTS = [
    "7100",  # Professional services
    "7200",  # Construction
    "7210",  # Highway construction
    "7220",  # Building construction
    "7230",  # Special trade contractors
]


def build_session():
    s = requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=Retry(
        total=4, backoff_factor=1.5, status_forcelist=[429, 500, 502, 503, 504]
    )))
    s.headers.update({"User-Agent": "HarrisCountyRoadworkTracker/1.0 (comptroller-scraper)"})
    return s


# ---------------------------------------------------------------------------
# Socrata query helpers
# ---------------------------------------------------------------------------

def socrata_get(session, url, params, page_size=5000):
    """Fetch all records from a Socrata dataset endpoint with paging."""
    records = []
    offset  = 0

    while True:
        q = dict(params)
        q.update({"$limit": page_size, "$offset": offset})
        try:
            resp = session.get(url, params=q, timeout=TIMEOUT)
            resp.raise_for_status()
            batch = resp.json()
        except Exception as e:
            log.error(f"Socrata fetch failed (offset={offset}): {e}")
            break

        if isinstance(batch, dict) and "error" in batch:
            log.error(f"Socrata error: {batch}")
            break

        if not batch:
            break

        records.extend(batch)
        log.debug(f"  Socrata: {len(records)} records …")

        if len(batch) < page_size:
            break
        offset += page_size
        time.sleep(0.2)

    return records


# ---------------------------------------------------------------------------
# Vendor name normalisation for fuzzy matching
# ---------------------------------------------------------------------------

def norm(name):
    """Normalise a vendor/contractor name for comparison."""
    if not name:
        return ""
    n = name.upper().strip()
    # Remove common suffixes/punctuation
    n = re.sub(r'\b(LLC|LP|L\.P\.|LLP|INC\.?|CO\.?|CORP\.?|CORPORATION|COMPANY|LTD\.?|LIMITED)\b', '', n)
    n = re.sub(r'[^A-Z0-9 ]', ' ', n)
    n = re.sub(r'\s+', ' ', n).strip()
    return n


def best_match(vendor_name, contractor_norms):
    """Return (contractor_id, score) for the closest DB contractor name match."""
    vn = norm(vendor_name)
    if not vn:
        return None, 0

    best_id    = None
    best_score = 0

    for cid, cn in contractor_norms.items():
        if not cn:
            continue
        # Jaccard similarity on word sets
        vwords = set(vn.split())
        cwords = set(cn.split())
        if not vwords or not cwords:
            continue
        intersection = vwords & cwords
        union        = vwords | cwords
        score = len(intersection) / len(union)
        if score > best_score:
            best_score = score
            best_id    = cid

    return best_id, best_score


# ---------------------------------------------------------------------------
# Main scraping logic
# ---------------------------------------------------------------------------

async def fetch_and_match(session, pool, fiscal_year):
    log.info(f"Fetching TX Comptroller expenditures for FY {fiscal_year} …")

    # Load contractors from DB for matching
    async with pool.acquire() as conn:
        contractors = await conn.fetch("SELECT id, name FROM contractors")

    contractor_norms = {r["id"]: norm(r["name"]) for r in contractors}
    log.info(f"Loaded {len(contractor_norms)} contractors for matching")

    # ---- Strategy 1: Vendor Summary dataset --------------------------------
    # Agency 601 (TxDOT), construction object codes, Harris County if filterable
    records = []
    try:
        log.info("Trying Socrata vendor summary dataset …")
        records = socrata_get(session, SOCRATA_VENDOR_SUMMARY, {
            "$where": (
                f"agency_number='{TXDOT_AGENCY_CODE}' "
                f"AND fiscal_year_reported='{fiscal_year}'"
            ),
            "$select": "agency_number,agency_name,vendor_name,vendor_id,total_expenditure_amount,fiscal_year_reported",
        })
        log.info(f"Vendor summary: {len(records)} records for TxDOT FY {fiscal_year}")
    except Exception as e:
        log.warning(f"Vendor summary dataset failed: {e}")

    # ---- Strategy 2: Detailed transactions (filtered) ----------------------
    if not records:
        log.info("Trying detailed expenditure dataset …")
        try:
            records = socrata_get(session, SOCRATA_DETAIL, {
                "$where": (
                    f"agency_number='{TXDOT_AGENCY_CODE}' "
                    f"AND fiscal_year='{fiscal_year}' "
                    f"AND county_name='HARRIS'"
                ),
                "$select": "agency_number,agency_name,vendor_name,vendor_number,amount,fiscal_year,county_name,description",
                "$limit": 10000,
            })
            log.info(f"Detail dataset: {len(records)} records")
        except Exception as e:
            log.warning(f"Detail dataset failed: {e}")

    # ---- Strategy 3: TX Transparency direct API ----------------------------
    if not records:
        log.info("Trying TX Transparency direct API …")
        try:
            resp = session.get(
                f"{TX_TRANSPARENCY_API}/payments",
                params={
                    "agency":      TXDOT_AGENCY_CODE,
                    "fiscal_year": fiscal_year,
                    "county":      "Harris",
                    "format":      "json",
                    "limit":       5000,
                },
                timeout=TIMEOUT,
            )
            resp.raise_for_status()
            records = resp.json() if isinstance(resp.json(), list) else resp.json().get("results", [])
            log.info(f"TX Transparency API: {len(records)} records")
        except Exception as e:
            log.warning(f"TX Transparency API failed: {e}")

    if not records:
        log.warning("No expenditure records retrieved from any source.")
        log.warning("Check: data.texas.gov dataset IDs may have changed.")
        log.warning("Manual verification: https://www.texastransparency.org/openbooks/")
        return {}

    # ---- Match vendor names to contractors ---------------------------------
    log.info(f"Matching {len(records)} expenditure records to contractors …")

    # vendor_name -> {contractor_id, total_paid}
    vendor_totals = {}
    for rec in records:
        vendor = (
            rec.get("vendor_name") or rec.get("VENDOR_NAME") or
            rec.get("payee_name")  or ""
        ).strip()
        if not vendor:
            continue
        try:
            amt = float(
                rec.get("total_expenditure_amount") or
                rec.get("amount") or
                rec.get("expenditure_amount") or 0
            )
        except (TypeError, ValueError):
            amt = 0.0
        if vendor not in vendor_totals:
            vendor_totals[vendor] = 0.0
        vendor_totals[vendor] += amt

    log.info(f"Unique vendors: {len(vendor_totals)}")

    # Match to contractors
    MATCH_THRESHOLD = 0.45  # Jaccard similarity threshold
    matched_contractors = {}  # contractor_id -> total_paid

    for vendor, total in vendor_totals.items():
        cid, score = best_match(vendor, contractor_norms)
        if cid and score >= MATCH_THRESHOLD:
            matched_contractors[cid] = matched_contractors.get(cid, 0.0) + total
            log.info(f"  Matched: '{vendor}' ({score:.2f}) -> contractor_id={cid}  ${total:,.0f}")

    log.info(f"Matched {len(matched_contractors)} contractors to expenditure data")
    return matched_contractors


async def update_paid_to_date(pool, contractor_payments, fiscal_year):
    """
    Update total_paid_to_date for TxDOT projects based on contractor-level
    Comptroller payments. We prorate the total payment across active projects
    for that contractor (budget-weighted).

    Also inserts a budget_history record to track the Comptroller data point.
    """
    updated = 0

    async with pool.acquire() as conn:
        for cid, total_paid in contractor_payments.items():
            # Get all active TxDOT projects for this contractor
            projects = await conn.fetch("""
                SELECT id, project_name, contract_amount, budget_current, budget_original
                FROM projects
                WHERE source = 'TxDOT'
                  AND contractor_id = $1
                  AND phase NOT IN ('Complete', 'Closed')
            """, cid)

            if not projects:
                continue

            # Total contract value across active projects
            total_value = sum(
                float(p["contract_amount"] or p["budget_current"] or p["budget_original"] or 0)
                for p in projects
            )
            if total_value <= 0:
                continue

            for proj in projects:
                proj_value = float(
                    proj["contract_amount"] or proj["budget_current"] or proj["budget_original"] or 0
                )
                if proj_value <= 0:
                    continue

                # Prorate: this project's share of total contractor payments
                proj_paid = total_paid * (proj_value / total_value)

                result = await conn.execute("""
                    UPDATE projects
                    SET total_paid_to_date = $1,
                        updated_at = NOW()
                    WHERE id = $2
                      AND (total_paid_to_date IS NULL OR total_paid_to_date < $1)
                """, proj_paid, proj["id"])

                rows = int(result.split()[-1])
                if rows:
                    updated += 1
                    log.info(
                        f"  Updated paid_to_date: project {proj['id']} "
                        f"'{proj['project_name']}' = ${proj_paid:,.0f} "
                        f"(prorated from ${total_paid:,.0f} total)"
                    )

                # Record in budget_history
                await conn.execute("""
                    INSERT INTO budget_history (project_id, recorded_at, budget_amount, notes)
                    VALUES ($1, NOW(), $2, $3)
                    ON CONFLICT DO NOTHING
                """,
                    proj["id"],
                    proj_paid,
                    f"TX Comptroller Open Checkbook — FY {fiscal_year} payment data (prorated)"
                )

    return updated


async def main(fiscal_year):
    log.info("=== Texas Comptroller Open Checkbook Scraper ===")
    log.info(f"Target fiscal year: {fiscal_year}")

    session = build_session()

    try:
        pool = await asyncpg.create_pool(DB_DSN, min_size=1, max_size=3)
    except Exception as e:
        log.error(f"DB connect failed: {e}")
        return

    # Fetch and match contractor payments from Comptroller data
    contractor_payments = await fetch_and_match(session, pool, fiscal_year)

    if contractor_payments:
        log.info("Updating project paid-to-date figures …")
        updated = await update_paid_to_date(pool, contractor_payments, fiscal_year)
        log.info(f"Updated total_paid_to_date for {updated} projects")
    else:
        log.warning("No matches — no DB updates made")

    # ---- Print summary
    async with pool.acquire() as conn:
        paid_count = await conn.fetchval(
            "SELECT COUNT(*) FROM projects WHERE total_paid_to_date IS NOT NULL"
        )
        top = await conn.fetch("""
            SELECT p.project_name, c.name AS contractor, p.contract_amount, p.total_paid_to_date
            FROM projects p
            JOIN contractors c ON c.id = p.contractor_id
            WHERE p.total_paid_to_date IS NOT NULL
            ORDER BY p.total_paid_to_date DESC
            LIMIT 10
        """)

    log.info(f"\nProjects with paid-to-date data: {paid_count}")
    if top:
        log.info("Top projects by paid-to-date:")
        for r in top:
            pct = 0
            if r["contract_amount"] and float(r["contract_amount"]) > 0:
                pct = float(r["total_paid_to_date"]) / float(r["contract_amount"]) * 100
            log.info(f"  {r['project_name'][:50]}: ${float(r['total_paid_to_date']):,.0f} / ${float(r['contract_amount'] or 0):,.0f} ({pct:.0f}%)")

    await pool.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="TX Comptroller Open Checkbook scraper")
    current_fy = datetime.now().year if datetime.now().month >= 9 else datetime.now().year - 1
    parser.add_argument(
        "--fiscal-year", type=int, default=current_fy,
        help=f"Texas fiscal year to scrape (default: {current_fy}; TX FY runs Sep–Aug)"
    )
    parser.add_argument(
        "--all-years", action="store_true",
        help="Scrape last 4 fiscal years (covers typical construction project lifecycle)"
    )
    args = parser.parse_args()

    if args.all_years:
        years = list(range(args.fiscal_year - 3, args.fiscal_year + 1))
        log.info(f"Scraping fiscal years: {years}")
        for fy in years:
            asyncio.run(main(fy))
    else:
        asyncio.run(main(args.fiscal_year))
