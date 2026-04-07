#!/usr/bin/env python3
"""
HCED Budget & Schedule Scraper
Pulls financial and schedule data from the Harris County CIPBondMapping GIS service.

This layer exposes eBuilder data not available in the main iCAT layer:
  - CURRENT_BUDGET     → budget_current (current authorized budget)
  - ACTUALS            → total_paid_to_date (actual spending)
  - CURRENT_COMMITMENTS → committed costs
  - CONSTRUCTION_BASELINE_FINISH_DA → est_end_date (original planned finish)
  - CONSTRUCTION_FINISH_DATE        → current_est_end (current estimated finish)
  - AWARD_DATE         → let_date
  - PROJECT_START_DATE → est_start_date

Joined to our DB on UPIN. After update, the v_project_overruns view automatically
computes schedule overrun (days_past_due) and budget overrun (if budget_original set).

For projects that already have contract_amount from Bonfire, we treat that as
budget_original so the overrun view can compute budget_overrun_pct.

Run:
  DATABASE_URL=postgresql://... python hced_budget_scraper.py
  docker compose --profile oneshot run --rm hced-budget
"""

import asyncio
import logging
import os
import time
from datetime import datetime, timezone

import asyncpg
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

DB_DSN = os.getenv(
    "DATABASE_URL",
    "postgresql://tracker:tracker@db:5432/harristracker?sslmode=disable",
)

TIMEOUT  = 30
PAGE_SIZE = 1000

# CIPBondMapping layer — the richest public HCED financial data source
CIP_URL = "https://www.gis.hctx.net/arcgishcpid/rest/services/HCED/CIPBondMapping/MapServer/1/query"

CIP_FIELDS = ",".join([
    "UPIN", "PORTAL_NAME", "PROJECT_NUMBER", "PROJECT_STATUS", "PHASE",
    "CURRENT_BUDGET", "ACTUALS", "CURRENT_COMMITMENTS",
    "AWARD_DATE",
    "PROJECT_START_DATE", "PROJECT_FINISH_DATE",
    "CONSTRUCTION_START_DATE", "CONSTRUCTION_FINISH_DATE",
    "CONSTRUCTION_BASELINE_START_DAT", "CONSTRUCTION_BASELINE_FINISH_DA",
    "DESIGN_START_DATE", "DESIGN_FINISH_DATE",
    "PM_CONSTRUCTION", "PM_DESIGN", "BOND_PROGRAM", "BOND_PROPOSITION",
    "PRECINCT", "CLIENT", "PHASE",
])


def build_session():
    s = requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=Retry(
        total=4, backoff_factor=1.5, status_forcelist=[429, 500, 502, 503, 504]
    )))
    s.headers.update({"User-Agent": "HarrisCountyRoadworkTracker/1.0"})
    return s


def epoch_to_date(v):
    """Convert ArcGIS epoch ms → date object, or None."""
    if v is None:
        return None
    try:
        return datetime.fromtimestamp(v / 1000, tz=timezone.utc).date()
    except Exception:
        return None


def fetch_all_cip(session):
    """Paginate through the entire CIPBondMapping layer."""
    all_features = []
    offset = 0
    while True:
        try:
            resp = session.get(CIP_URL, params={
                "where": "1=1",
                "outFields": CIP_FIELDS,
                "returnGeometry": "false",
                "f": "json",
                "resultRecordCount": PAGE_SIZE,
                "resultOffset": offset,
            }, timeout=TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
            batch = data.get("features", [])
            if not batch:
                break
            all_features.extend(batch)
            log.info(f"  CIP: fetched {len(all_features)} so far (offset {offset})")
            if len(batch) < PAGE_SIZE:
                break
            offset += PAGE_SIZE
            time.sleep(0.4)
        except Exception as e:
            log.error(f"CIP fetch failed at offset {offset}: {e}")
            break
    return all_features


async def update_hced_budgets(pool, features):
    """
    For each CIP feature, match to our DB on UPIN and update
    budget/schedule fields.
    """
    updated_budget   = 0
    updated_schedule = 0
    updated_actuals  = 0

    async with pool.acquire() as conn:
        # Build UPIN -> project id map for all HCED projects
        rows = await conn.fetch(
            "SELECT id, upin, contract_amount, est_end_date FROM projects WHERE source = 'HCED' AND upin IS NOT NULL"
        )
        upin_map = {r["upin"]: r for r in rows}

    log.info(f"HCED projects with UPIN in DB: {len(upin_map)}")

    matched = 0
    async with pool.acquire() as conn:
        for feat in features:
            p = feat["attributes"]
            upin = p.get("UPIN")
            if not upin or upin not in upin_map:
                continue

            db_row = upin_map[upin]
            pid    = db_row["id"]
            matched += 1

            current_budget  = p.get("CURRENT_BUDGET")
            actuals         = p.get("ACTUALS")
            commitments     = p.get("CURRENT_COMMITMENTS")
            award_date      = epoch_to_date(p.get("AWARD_DATE"))
            proj_start      = epoch_to_date(p.get("PROJECT_START_DATE"))

            # Schedule fields
            con_baseline_end = epoch_to_date(p.get("CONSTRUCTION_BASELINE_FINISH_DA"))
            con_current_end  = epoch_to_date(p.get("CONSTRUCTION_FINISH_DATE"))
            con_start        = epoch_to_date(p.get("CONSTRUCTION_START_DATE"))

            # For budget overrun: use existing contract_amount as budget_original
            # if we have it and no budget_original is set yet.
            # budget_current = CURRENT_BUDGET from eBuilder (live authorized total)
            contract_amt = db_row["contract_amount"]

            try:
                await conn.execute("""
                    UPDATE projects SET
                        -- Budget fields
                        budget_current   = COALESCE($1::numeric, budget_current),
                        total_paid_to_date = COALESCE($2::numeric, total_paid_to_date),
                        -- Set budget_original from Bonfire contract_amount if not already set
                        -- This enables budget_overrun_pct computation in the view
                        budget_original  = CASE
                            WHEN budget_original IS NULL AND $3::numeric IS NOT NULL THEN $3::numeric
                            ELSE budget_original
                        END,
                        -- Schedule fields: baseline = original planned finish date
                        est_end_date     = COALESCE($4::date, est_end_date),
                        -- Current estimate (may differ from baseline = overrun)
                        current_est_end  = COALESCE($5::date, current_est_end),
                        est_start_date   = COALESCE($6::date, est_start_date),
                        let_date         = COALESCE($7::date, let_date),
                        last_scraped_at  = NOW()
                    WHERE id = $8
                """,
                    current_budget,
                    actuals,
                    contract_amt,         # use as budget_original if none set
                    con_baseline_end,     # est_end_date  = baseline planned finish
                    con_current_end,      # current_est_end = current estimated finish
                    con_start or proj_start,
                    award_date,
                    pid,
                )

                if current_budget:
                    updated_budget += 1
                if con_baseline_end:
                    updated_schedule += 1
                if actuals:
                    updated_actuals += 1

            except Exception as e:
                log.warning(f"Update failed for UPIN {upin} (id={pid}): {e}")

    log.info(f"Matched {matched} HCED projects by UPIN")
    log.info(f"  Updated budget_current:      {updated_budget}")
    log.info(f"  Updated est_end_date:        {updated_schedule}")
    log.info(f"  Updated total_paid_to_date:  {updated_actuals}")

    return matched


async def report_overruns(pool):
    """Show newly-visible overruns after update."""
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT project_name, phase,
                   days_past_due, days_over_schedule,
                   budget_overrun_pct, budget_overrun_amt,
                   CASE
                       WHEN budget_overrun_pct > 20 OR days_past_due > 300 THEN 'SEVERE'
                       WHEN budget_overrun_pct > 10 OR days_past_due > 100 THEN 'MODERATE'
                       WHEN budget_overrun_pct > 0  OR days_past_due > 30  THEN 'MINOR'
                       ELSE 'ontrack'
                   END AS severity
            FROM v_project_overruns
            WHERE source = 'HCED'
              AND phase NOT IN ('Complete','Closed','Planning','Pre-Design')
              AND (days_past_due > 30 OR budget_overrun_pct > 0)
            ORDER BY COALESCE(days_past_due, 0) + COALESCE(budget_overrun_pct, 0) DESC
            LIMIT 20
        """)

    log.info(f"\nTop HCED overruns now visible ({len(rows)} total overrun projects):")
    for r in rows:
        budget_str = f" | budget +{r['budget_overrun_pct']:.1f}%" if r['budget_overrun_pct'] else ""
        sched_str  = f" | {r['days_past_due']}d past due" if r['days_past_due'] else ""
        log.info(f"  [{r['severity']:8s}] {r['project_name'][:55]}{sched_str}{budget_str}")

    return len(rows)


async def main():
    log.info("=== HCED Budget & Schedule Scraper ===")
    session = build_session()

    try:
        pool = await asyncpg.create_pool(DB_DSN, min_size=1, max_size=3)
    except Exception as e:
        log.error(f"DB connect failed: {e}")
        return

    log.info("Fetching CIPBondMapping data...")
    features = fetch_all_cip(session)
    log.info(f"Total CIP features fetched: {len(features)}")

    if not features:
        log.error("No data fetched — check CIPBondMapping service")
        await pool.close()
        return

    await update_hced_budgets(pool, features)
    overrun_count = await report_overruns(pool)

    async with pool.acquire() as conn:
        stats = await conn.fetchrow("""
            SELECT
                COUNT(*) FILTER (WHERE est_end_date IS NOT NULL) AS with_schedule,
                COUNT(*) FILTER (WHERE budget_current IS NOT NULL) AS with_budget,
                COUNT(*) FILTER (WHERE days_past_due > 30) AS schedule_overruns,
                COUNT(*) FILTER (WHERE budget_overrun_pct > 0) AS budget_overruns
            FROM v_project_overruns
            WHERE source = 'HCED'
        """)
    log.info(f"\nHCED summary:")
    log.info(f"  With schedule data:  {stats['with_schedule']}")
    log.info(f"  With budget data:    {stats['with_budget']}")
    log.info(f"  Schedule overruns:   {stats['schedule_overruns']}")
    log.info(f"  Budget overruns:     {stats['budget_overruns']}")

    await pool.close()
    log.info("Done.")


if __name__ == "__main__":
    asyncio.run(main())
