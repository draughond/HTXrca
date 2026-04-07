#!/usr/bin/env python3
"""
TxDOT Historical Awards Scraper — improved
Builds a CCSJ → contractor mapping by scraping TxDOT letting results going back
36 months, then updates the harristracker database.

Strategy (in order of reliability):
  1. Current awards page (most reliable, covers ~6 months)
  2. Monthly letting results index pages (txdot.gov letting archive)
  3. Targeted bid-tab URL probing for months where index scrape found CCSJs
     that match our DB but lacked contractor info

Letting results index:
  https://www.txdot.gov/government/contracts-procurement/bidding-on-a-contract/letting-results.html
  Each row links to a monthly letting page listing all awarded projects.

Bid tabulation pages (individual project):
  https://www.txdot.gov/business/bid-tabs/MMDDYYYY/{CCSJ}.html  (newer format)
  https://www.dot.state.tx.us/insdtdot/orgchart/cmd/cserve/bidtab/MMYYSSSS.htm (older format)

Run:
  pip install requests asyncpg beautifulsoup4
  DATABASE_URL=postgresql://... python txdot_historical_awards.py

  Or inside docker:
  docker compose exec scraper python /app/txdot_historical_awards.py
"""

import asyncio
import logging
import os
import re
import time
from datetime import datetime, timedelta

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

# ---------------------------------------------------------------------------
# URL constants
# ---------------------------------------------------------------------------

CURRENT_AWARDS_URL  = "https://www.dot.state.tx.us/insdtdot/orgchart/cmd/cserve/results/awardeds.htm"
LETTING_INDEX_URL   = "https://www.txdot.gov/government/contracts-procurement/bidding-on-a-contract/letting-results.html"

# Newer TxDOT bid-tab URL pattern (date-based): MMDDYYYY subdirectory, CCSJ filename
BIDTAB_NEW_BASE     = "https://www.txdot.gov/business/bid-tabs"
# Older pattern
BIDTAB_OLD_BASE     = "https://www.dot.state.tx.us/insdtdot/orgchart/cmd/cserve/bidtab"

TIMEOUT             = 20
POLITE_DELAY        = 0.1   # seconds between requests


def build_session():
    s = requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=Retry(
        total=4, backoff_factor=1.5, status_forcelist=[429, 500, 502, 503, 504]
    )))
    s.headers.update({"User-Agent": "HarrisCountyRoadworkTracker/1.0 (awards-backfill)"})
    return s


def strip_tags(s):
    return re.sub(r'<[^>]+>', '', s).strip().replace('&amp;', '&').replace('&nbsp;', ' ')


# ---------------------------------------------------------------------------
# Parser 1 — Current awards page (awardeds.htm)
# ---------------------------------------------------------------------------

def parse_awards_table(html):
    """
    Parse TxDOT awardeds.htm or any letting results page with the same table format.
    Returns list of dicts: {ccsj, let_date, contractor, bid_amount, award_status, tab_url}
    """
    awards = []
    rows = re.findall(r'<tr[^>]*>(.*?)</tr>', html, re.DOTALL | re.IGNORECASE)
    for row in rows:
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.DOTALL | re.IGNORECASE)
        if len(cells) < 6:
            continue

        let_date_str = strip_tags(cells[0])
        if not re.match(r'\d{2}/\d{2}/\d{4}', let_date_str):
            continue

        ccsj_m = re.search(r'(\d{4}-\d{2}-\d{3})', cells[2])
        if not ccsj_m:
            continue
        ccsj = ccsj_m.group(1)

        bid_raw = re.sub(r'[$,\s]', '', strip_tags(cells[3]))
        try:
            bid_amount = float(bid_raw)
        except (ValueError, TypeError):
            bid_amount = None

        status = strip_tags(cells[4])

        contractor = strip_tags(cells[5]).strip()
        if not contractor or contractor.lower() in ('company', '', 'contractor'):
            continue

        # Look for bid-tab link in any cell
        tab_url = None
        for cell in cells:
            m = re.search(r'href="([^"]*(?:bidtab|bid.tab|bid_tab)[^"]*)"', cell, re.IGNORECASE)
            if m:
                url = m.group(1)
                tab_url = url if url.startswith('http') else 'https://www.txdot.gov' + url
                break

        try:
            let_date = datetime.strptime(let_date_str, "%m/%d/%Y").strftime("%Y-%m-%d")
        except ValueError:
            let_date = None

        awards.append({
            'ccsj':         ccsj,
            'let_date':     let_date,
            'contractor':   contractor,
            'bid_amount':   bid_amount,
            'award_status': status or 'AWARDED',
            'tab_url':      tab_url,
        })

    return awards


# ---------------------------------------------------------------------------
# Parser 2 — Monthly letting results index page
# ---------------------------------------------------------------------------

def extract_letting_links(html, base_url="https://www.txdot.gov"):
    """
    Extract links to individual monthly letting result pages from the index.
    Returns list of absolute URLs.
    """
    links = []
    # Match links that look like monthly letting result pages
    patterns = [
        r'href="([^"]*letting[^"]*(?:result|award)[^"]*)"',
        r'href="([^"]*(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[^"]*20\d\d[^"]*)"',
        r'href="([^"]*20\d\d[^"]*letting[^"]*)"',
    ]
    for pat in patterns:
        for m in re.finditer(pat, html, re.IGNORECASE):
            url = m.group(1)
            if not url.startswith('http'):
                url = base_url + url
            if url not in links:
                links.append(url)
    return links


def parse_letting_results_page(html, source_url=""):
    """
    Parse a monthly letting results page.
    These pages list all projects let in that month with CCSJ and contractor.
    """
    return parse_awards_table(html)


# ---------------------------------------------------------------------------
# Parser 3 — Individual bid-tab pages
# ---------------------------------------------------------------------------

def parse_bidtab_page(html, fallback_ccsj=None):
    """
    Parse a bid tabulation detail page.
    Returns {ccsj, contractor, bid_amount} or None.
    """
    # CCSJ
    ccsj_m = re.search(r'\b(\d{4}-\d{2}-\d{3})\b', html)
    ccsj = ccsj_m.group(1) if ccsj_m else fallback_ccsj
    if not ccsj:
        return None

    # "Awarded to" pattern
    for pat in [
        r'(?:AWARDED\s+TO|LOW\s+BIDDER|CONTRACT\s+AWARDED)[:\s]+([A-Z][A-Za-z\s,\.&\-\']{3,60}?)(?:\s*<|\s{2,}|\n)',
        r'<td[^>]*>\s*([A-Z][A-Za-z\s,\.&\-\']{5,60}?)\s*</td>\s*<td[^>]*>.*?(?:LOW|AWARD)',
    ]:
        m = re.search(pat, html, re.IGNORECASE | re.DOTALL)
        if m:
            name = m.group(1).strip()
            if len(name) > 3 and not any(
                x in name.upper() for x in ('CONTRACTOR', 'COMPANY', 'BIDDER', 'PROJECT', 'CONTROL')
            ):
                return {'ccsj': ccsj, 'contractor': name, 'bid_amount': None}

    # Fallback: first table row that looks like a contractor name
    rows = re.findall(r'<tr[^>]*>(.*?)</tr>', html, re.DOTALL | re.IGNORECASE)
    for row in rows:
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.DOTALL | re.IGNORECASE)
        if not cells:
            continue
        name = strip_tags(cells[0]).strip()
        if (
            len(name) > 5 and
            re.match(r'[A-Z]', name) and
            not any(x in name.upper() for x in (
                'CONTRACTOR', 'COMPANY', 'BIDDER', 'LET DATE', 'PROJECT',
                'CONTROL', 'HIGHWAY', 'DESCRIPTION', 'AMOUNT', 'COUNTY', 'DISTRICT'
            ))
        ):
            # Try to get bid amount from next cell
            bid = None
            if len(cells) > 1:
                bid_raw = re.sub(r'[$,\s]', '', strip_tags(cells[-1]))
                try:
                    bid = float(bid_raw)
                except (ValueError, TypeError):
                    pass
            return {'ccsj': ccsj, 'contractor': name, 'bid_amount': bid}

    return None


# ---------------------------------------------------------------------------
# Bid-tab URL generators
# ---------------------------------------------------------------------------

def bidtab_urls_for_month(year, month, known_ccsj_prefix=None):
    """
    Generate candidate bid-tab URLs for a given month.
    TxDOT uses two URL patterns:

    Newer (post-2021):
      /business/bid-tabs/MMDDYYYY/{CCSJ}.htm
      The day is always 01 for monthly lettings (first Tuesday, but index uses 01)

    Older:
      /insdtdot/orgchart/cmd/cserve/bidtab/MM{YY}SSSS.htm
      where SSSS is a sequence number (3001–3999 for state lettings)
    """
    mm  = f"{month:02d}"
    yy2 = str(year)[-2:]
    yy4 = str(year)

    urls = []

    # Newer pattern — try day 01, 02, 03 (letting day varies)
    for dd in ["01", "02", "03", "04", "05", "06", "07"]:
        date_dir = f"{mm}{dd}{yy4}"
        # If we have a CCSJ prefix (highway number like 0047), target that first
        if known_ccsj_prefix:
            urls.append(f"{BIDTAB_NEW_BASE}/{date_dir}/{known_ccsj_prefix}.htm")
        else:
            # We'll probe this directory with known CCSJs later
            pass

    # Older pattern — limited sequence probe
    for seq in range(3001, 3060):
        urls.append(f"{BIDTAB_OLD_BASE}/{mm}{yy2}{seq:04d}.htm")

    return urls


def bidtab_url_for_ccsj(ccsj, year, month):
    """Generate direct bid-tab URLs for a known CCSJ."""
    mm  = f"{month:02d}"
    yy4 = str(year)
    urls = []
    for dd in ["01", "02", "03", "04", "05", "06", "07"]:
        urls.append(f"{BIDTAB_NEW_BASE}/{mm}{dd}{yy4}/{ccsj}.htm")
    return urls


# ---------------------------------------------------------------------------
# DB operations
# ---------------------------------------------------------------------------

async def get_unmatched_ccsjs(pool):
    """Return list of TxDOT source_ids that have no contractor assigned."""
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT source_id, let_date
            FROM projects
            WHERE source = 'TxDOT'
              AND contractor_id IS NULL
            ORDER BY let_date DESC NULLS LAST
        """)
    return [(r["source_id"], r["let_date"]) for r in rows]


async def update_db(pool, awards):
    """
    For each award dict, upsert the contractor and update the matching project.
    Returns count of projects updated.
    """
    updated  = 0
    inserted = 0

    async with pool.acquire() as conn:
        for a in awards:
            if not a.get('contractor') or not a.get('ccsj'):
                continue

            # Upsert contractor
            c_row = await conn.fetchrow("""
                INSERT INTO contractors(name)
                VALUES($1)
                ON CONFLICT(name) DO UPDATE SET name=EXCLUDED.name
                RETURNING id
            """, a['contractor'])
            cid = c_row['id']

            # Track new vs existing contractor
            existing = await conn.fetchval(
                "SELECT 1 FROM contractors WHERE id=$1 AND created_at < NOW() - INTERVAL '1 second'", cid
            )
            if not existing:
                inserted += 1

            let_date = None
            if a.get('let_date'):
                try:
                    let_date = datetime.strptime(a['let_date'], '%Y-%m-%d').date()
                except ValueError:
                    pass

            result = await conn.execute("""
                UPDATE projects SET
                    contractor_id   = $1,
                    award_status    = COALESCE(award_status, $2),
                    contract_amount = COALESCE(contract_amount, $3),
                    let_date        = COALESCE(let_date, $4),
                    bid_tab_url     = COALESCE(bid_tab_url, $5),
                    updated_at      = NOW()
                WHERE source    = 'TxDOT'
                  AND source_id = $6
                  AND contractor_id IS NULL
            """,
                cid,
                a.get('award_status', 'AWARDED'),
                a.get('bid_amount'),
                let_date,
                a.get('tab_url'),
                a['ccsj'],
            )
            rows = int(result.split()[-1])
            if rows:
                updated += rows
                log.info(
                    f"  Matched: {a['ccsj']} -> {a['contractor']}"
                    + (f"  ${a['bid_amount']:,.0f}" if a.get('bid_amount') else "")
                )

    return updated


# ---------------------------------------------------------------------------
# Main scraper logic
# ---------------------------------------------------------------------------

async def main():
    log.info("=== TxDOT Historical Awards Backfill ===")
    session = build_session()

    try:
        pool = await asyncpg.create_pool(DB_DSN, min_size=1, max_size=3)
    except Exception as e:
        log.error(f"DB connect: {e}")
        return

    # Pre-flight
    async with pool.acquire() as conn:
        total   = await conn.fetchval("SELECT COUNT(*) FROM projects WHERE source='TxDOT'")
        matched = await conn.fetchval("SELECT COUNT(*) FROM projects WHERE source='TxDOT' AND contractor_id IS NOT NULL")
    log.info(f"TxDOT projects: {total} total, {matched} already matched")

    if total == matched:
        log.info("All TxDOT projects already have contractors — nothing to do.")
        await pool.close()
        return

    unmatched = await get_unmatched_ccsjs(pool)
    log.info(f"Unmatched CCSJs: {len(unmatched)}")

    all_awards = []

    # ------------------------------------------------------------------
    # Step 1: Current awards page
    # ------------------------------------------------------------------
    log.info("\n[Step 1] Current awards page …")
    try:
        resp = session.get(CURRENT_AWARDS_URL, timeout=TIMEOUT)
        resp.raise_for_status()
        awards = parse_awards_table(resp.text)
        log.info(f"  Found {len(awards)} awards on current page")
        all_awards.extend(awards)
    except Exception as e:
        log.warning(f"  Current awards page failed: {e}")

    # ------------------------------------------------------------------
    # Step 2: Monthly letting results index
    # ------------------------------------------------------------------
    log.info("\n[Step 2] TxDOT letting results index …")
    try:
        resp = session.get(LETTING_INDEX_URL, timeout=TIMEOUT)
        resp.raise_for_status()
        monthly_links = extract_letting_links(resp.text)
        log.info(f"  Found {len(monthly_links)} monthly letting links in index")

        for link in monthly_links:
            try:
                r = session.get(link, timeout=TIMEOUT)
                r.raise_for_status()
                monthly_awards = parse_letting_results_page(r.text, source_url=link)
                if monthly_awards:
                    log.info(f"  {link.split('/')[-1]}: {len(monthly_awards)} awards")
                    all_awards.extend(monthly_awards)
                time.sleep(POLITE_DELAY)
            except Exception as e:
                log.debug(f"  Skip {link}: {e}")

    except Exception as e:
        log.warning(f"  Letting index failed: {e}")

    # ------------------------------------------------------------------
    # Step 3: Direct bid-tab lookup for unmatched CCSJs
    # Targets projects that appear in our DB but weren't found in steps 1-2
    # ------------------------------------------------------------------
    log.info("\n[Step 3] Direct bid-tab lookup for unmatched CCSJs …")

    # Build set of CCSJs already found
    found_ccsjs = {a['ccsj'] for a in all_awards if a.get('ccsj')}
    still_unmatched = [
        (ccsj, let_date) for ccsj, let_date in unmatched
        if ccsj not in found_ccsjs
    ]
    log.info(f"  Probing bid-tabs for {len(still_unmatched)} CCSJs not found in steps 1-2")

    hits = 0
    for ccsj, let_date in still_unmatched:
        # Derive the approximate letting month from DB let_date or try last 36 months
        if let_date:
            months_to_try = [(let_date.year, let_date.month)]
            # Also try ±1 month in case of recording lag
            for delta in [-1, 1]:
                d = let_date.replace(day=1) + timedelta(days=delta * 32)
                months_to_try.append((d.year, d.month))
        else:
            # No let_date — try last 36 months
            now = datetime.now()
            months_to_try = []
            for i in range(36):
                d = now - timedelta(days=i * 30)
                months_to_try.append((d.year, d.month))

        found = False
        for year, month in months_to_try:
            for url in bidtab_url_for_ccsj(ccsj, year, month):
                try:
                    resp = session.get(url, timeout=12)
                    if resp.status_code == 404:
                        continue
                    if resp.status_code != 200:
                        continue
                    result = parse_bidtab_page(resp.text, fallback_ccsj=ccsj)
                    if result and result.get('contractor'):
                        mm = f"{month:02d}"
                        all_awards.append({
                            'ccsj':         ccsj,
                            'contractor':   result['contractor'],
                            'bid_amount':   result.get('bid_amount'),
                            'award_status': 'AWARDED',
                            'let_date':     f"{year}-{mm}-01",
                            'tab_url':      url,
                        })
                        log.info(f"  Bid-tab hit: {ccsj} -> {result['contractor']}  [{url}]")
                        hits += 1
                        found = True
                        break
                    time.sleep(POLITE_DELAY)
                except Exception:
                    continue
            if found:
                break

    log.info(f"  Bid-tab probe: {hits} new CCSJs resolved")

    # ------------------------------------------------------------------
    # Step 4: Historical monthly probe (older URL pattern, low-seq range)
    # Only runs if we still have many unmatched projects
    # ------------------------------------------------------------------
    found_so_far = {a['ccsj'] for a in all_awards}
    still_unmatched_count = sum(1 for c, _ in unmatched if c not in found_so_far)

    if still_unmatched_count > 5:
        log.info(f"\n[Step 4] Older bid-tab probing for remaining {still_unmatched_count} CCSJs …")
        now = datetime.now()
        found_tabs = 0

        for months_back in range(1, 37):
            target = now - timedelta(days=months_back * 30)
            year, month = target.year, target.month
            mm  = f"{month:02d}"
            yy2 = str(year)[-2:]

            month_hits = 0
            consecutive_404 = 0

            for seq in range(3001, 3080):
                url = f"{BIDTAB_OLD_BASE}/{mm}{yy2}{seq:04d}.htm"
                try:
                    resp = session.get(url, timeout=10)
                    if resp.status_code == 404:
                        consecutive_404 += 1
                        if consecutive_404 > 10 and month_hits == 0:
                            break  # This month has no bids at this URL pattern
                        continue
                    consecutive_404 = 0
                    if resp.status_code != 200:
                        continue

                    result = parse_bidtab_page(resp.text)
                    if result and result.get('ccsj') and result.get('contractor'):
                        all_awards.append({
                            'ccsj':         result['ccsj'],
                            'contractor':   result['contractor'],
                            'bid_amount':   result.get('bid_amount'),
                            'award_status': 'AWARDED',
                            'let_date':     f"{year}-{mm}-01",
                            'tab_url':      url,
                        })
                        month_hits += 1
                        found_tabs += 1

                    time.sleep(POLITE_DELAY)
                except Exception:
                    continue

            if month_hits:
                log.info(f"  {year}-{mm}: {month_hits} bid tabs found (older format)")

        log.info(f"  Step 4 total: {found_tabs} bid tabs parsed")

    # ------------------------------------------------------------------
    # Update DB
    # ------------------------------------------------------------------
    log.info(f"\nTotal awards collected: {len(all_awards)}")
    log.info("Updating database …")
    updated = await update_db(pool, all_awards)
    log.info(f"Projects updated with contractor: {updated}")

    # Final report
    async with pool.acquire() as conn:
        final_matched = await conn.fetchval(
            "SELECT COUNT(*) FROM projects WHERE source='TxDOT' AND contractor_id IS NOT NULL"
        )
        still_no_contractor = await conn.fetch("""
            SELECT source_id, project_name, let_date
            FROM projects
            WHERE source='TxDOT' AND contractor_id IS NULL
            ORDER BY let_date DESC NULLS LAST
        """)
        top_contractors = await conn.fetch("""
            SELECT c.name, COUNT(*) AS projects
            FROM contractors c
            JOIN projects p ON p.contractor_id = c.id
            WHERE p.source = 'TxDOT'
            GROUP BY c.name
            ORDER BY projects DESC
            LIMIT 10
        """)

    log.info(f"\nFinal: {final_matched}/{total} TxDOT projects have contractors")
    if still_no_contractor:
        log.info(f"Still unmatched ({len(still_no_contractor)}):")
        for r in still_no_contractor:
            log.info(f"  {r['source_id']}  {r['let_date'] or 'no let_date'}  — {r['project_name']}")

    log.info("\nTop TxDOT contractors:")
    for r in top_contractors:
        log.info(f"  {r['name']}: {r['projects']} projects")

    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
