"""
Harris County Roadwork Tracker — FastAPI Backend
Serves project data, contractor accountability stats, and GeoJSON feeds.
"""

from contextlib import asynccontextmanager
from datetime import date
from typing import Optional

import asyncpg
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import os

DB_DSN = os.getenv(
    "DATABASE_URL",
    "postgresql://tracker:tracker@db:5432/harristracker"
)

pool: asyncpg.Pool = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global pool
    pool = await asyncpg.create_pool(DB_DSN, min_size=2, max_size=10)
    yield
    await pool.close()


app = FastAPI(
    title="Harris County Roadwork Tracker API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    try:
        async with pool.acquire() as conn:
            await conn.fetchval("SELECT 1")
        return {"status": "ok"}
    except Exception as e:
        raise HTTPException(status_code=503, detail=str(e))


# ---------------------------------------------------------------------------
# Projects — GeoJSON feed
# ---------------------------------------------------------------------------

@app.get("/api/projects/geojson")
async def projects_geojson(
    phase: Optional[str] = None,
    source: Optional[str] = None,
    contractor_id: Optional[int] = None,
    overrun_only: bool = False,
):
    """
    Returns all projects as a GeoJSON FeatureCollection.
    Each feature includes full overrun stats.
    Projects without geometry are included with null geometry.
    """
    where_clauses = ["1=1"]
    params = []

    if phase:
        params.append(phase)
        where_clauses.append(f"phase = ${len(params)}")
    if source:
        params.append(source)
        where_clauses.append(f"source = ${len(params)}")
    if contractor_id:
        params.append(contractor_id)
        where_clauses.append(f"contractor_id = ${len(params)}")
    if overrun_only:
        where_clauses.append("(budget_overrun_amt > 0 OR days_past_due > 0)")

    where = " AND ".join(where_clauses)

    async with pool.acquire() as conn:
        rows = await conn.fetch(f"""
            SELECT
                id, source, source_id, project_name, highway,
                limits_from, limits_to, address_limits,
                phase, status, pct_complete,
                contractor_name, hub_certified,
                days_over_schedule, days_past_due,
                budget_original, budget_current, contract_amount,
                budget_overrun_amt, budget_overrun_pct, effective_budget,
                est_end_date, current_est_end, actual_end_date, let_date,
                filed_date, precinct, city, pm_name,
                ebuilder_url, bid_tab_url,
                CASE
                    WHEN geom IS NOT NULL
                    THEN ST_AsGeoJSON(geom, 6)
                    ELSE NULL
                END AS geom_json
            FROM v_project_overruns
            WHERE {where}
            ORDER BY
                CASE phase
                    WHEN 'Construction' THEN 0
                    WHEN 'Design' THEN 1
                    WHEN 'Planning' THEN 2
                    ELSE 3
                END,
                COALESCE(budget_overrun_pct, 0) DESC
        """, *params)

    features = []
    for r in rows:
        geom = None
        if r["geom_json"]:
            import json
            geom = json.loads(r["geom_json"])

        # Severity classification for frontend coloring
        overrun_pct = r["budget_overrun_pct"] or 0
        days_past = r["days_past_due"] or 0
        if overrun_pct > 20 or days_past > 300:
            severity = "severe"
        elif overrun_pct > 10 or days_past > 100:
            severity = "moderate"
        elif overrun_pct > 0 or days_past > 30:
            severity = "minor"
        else:
            severity = "ontrack"

        features.append({
            "type": "Feature",
            "id": r["id"],
            "geometry": geom,
            "properties": {
                "id":               r["id"],
                "source":           r["source"],
                "project_name":     r["project_name"],
                "highway":          r["highway"],
                "limits_from":      r["limits_from"],
                "limits_to":        r["limits_to"],
                "address_limits":   r["address_limits"],
                "phase":            r["phase"],
                "status":           r["status"],
                "pct_complete":     r["pct_complete"],
                "contractor":       r["contractor_name"],
                "hub_certified":    r["hub_certified"],
                "days_over":        r["days_over_schedule"],
                "days_past_due":    r["days_past_due"],
                "budget_original":  float(r["budget_original"]) if r["budget_original"] else None,
                "budget_current":   float(r["budget_current"]) if r["budget_current"] else None,
                "contract_amount":  float(r["contract_amount"]) if r["contract_amount"] else None,
                "budget_overrun":   float(r["budget_overrun_amt"]) if r["budget_overrun_amt"] else None,
                "overrun_pct":      float(r["budget_overrun_pct"]) if r["budget_overrun_pct"] else None,
                "effective_budget": float(r["effective_budget"]) if r["effective_budget"] else None,
                "est_end_date":     r["est_end_date"].isoformat() if r["est_end_date"] else None,
                "current_est_end":  r["current_est_end"].isoformat() if r["current_est_end"] else None,
                "actual_end_date":  r["actual_end_date"].isoformat() if r["actual_end_date"] else None,
                "filed_date":       r["filed_date"].isoformat() if r["filed_date"] else None,
                "let_date":         r["let_date"].isoformat() if r["let_date"] else None,
                "precinct":         r["precinct"],
                "city":             r["city"],
                "pm_name":          r["pm_name"],
                "ebuilder_url":     r["ebuilder_url"],
                "bid_tab_url":      r["bid_tab_url"],
                "severity":         severity,
            }
        })

    return {
        "type": "FeatureCollection",
        "features": features,
        "meta": {
            "total": len(features),
            "generated": date.today().isoformat(),
        }
    }


# ---------------------------------------------------------------------------
# Project detail
# ---------------------------------------------------------------------------

@app.get("/api/projects/{project_id}")
async def project_detail(project_id: int):
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT
                p.id, p.source, p.source_id, p.upin, p.project_number,
                p.project_name, p.description, p.highway,
                p.limits_from, p.limits_to, p.address_lim AS address_limits,
                p.precinct, p.phase, p.status, p.type_of_work,
                p.classification, p.client_dept, p.bond_program,
                p.district, p.county, p.city, p.area_office,
                p.filed_date, p.est_start_date, p.est_end_date,
                p.actual_end_date, p.current_est_end, p.let_date,
                p.actual_let_date, p.duration_months,
                p.budget_original, p.budget_current, p.contract_amount,
                p.total_paid_to_date, p.pct_complete,
                p.award_status, p.bid_tab_url, p.ebuilder_url,
                p.pm_name, p.pm_phone, p.pm_email,
                p.begin_milepost, p.end_milepost, p.length_miles,
                c.name AS contractor_name,
                c.hub_certified,
                ST_AsGeoJSON(p.geom, 6) AS geom_json,
                (
                    SELECT json_agg(json_build_object(
                        'recorded_at', bh.recorded_at,
                        'budget_amount', bh.budget_amount,
                        'pct_complete', bh.pct_complete,
                        'status', bh.status,
                        'notes', bh.notes
                    ) ORDER BY bh.recorded_at)
                    FROM budget_history bh WHERE bh.project_id = p.id
                ) AS budget_history,
                (
                    SELECT json_agg(json_build_object(
                        'recorded_at', sh.recorded_at,
                        'est_end_date', sh.est_end_date,
                        'notes', sh.notes
                    ) ORDER BY sh.recorded_at)
                    FROM schedule_history sh WHERE sh.project_id = p.id
                ) AS schedule_history
            FROM projects p
            LEFT JOIN contractors c ON c.id = p.contractor_id
            WHERE p.id = $1
        """, project_id)

    if not row:
        raise HTTPException(status_code=404, detail="Project not found")

    r = dict(row)

    budget_orig = float(r["budget_original"]) if r["budget_original"] else None
    budget_curr = float(r["budget_current"] or r["contract_amount"] or 0) or None
    budget_overrun = None
    overrun_pct = None
    if budget_orig and budget_curr:
        budget_overrun = budget_curr - budget_orig
        overrun_pct = round((budget_overrun / budget_orig) * 100, 1)

    est_end = r["est_end_date"]
    curr_end = r["current_est_end"] or r["actual_end_date"]
    days_over = None
    if est_end and curr_end:
        days_over = (curr_end - est_end).days

    geom_json = None
    if r.get("geom_json"):
        try:
            import json as _json
            geom_json = _json.loads(r["geom_json"])
        except Exception:
            pass

    return {
        "id":               r["id"],
        "source":           r["source"],
        "source_id":        r["source_id"],
        "upin":             r.get("upin"),
        "project_name":     r["project_name"],
        "highway":          r.get("highway"),
        "limits_from":      r.get("limits_from"),
        "limits_to":        r.get("limits_to"),
        "address_limits":   r.get("address_limits"),
        "description":      r.get("description"),
        "phase":            r.get("phase"),
        "status":           r.get("status"),
        "type_of_work":     r.get("type_of_work"),
        "classification":   r.get("classification"),
        "precinct":         r.get("precinct"),
        "city":             r.get("city"),
        "bond_program":     r.get("bond_program"),
        "district":         r.get("district"),
        "pct_complete":     float(r["pct_complete"]) if r.get("pct_complete") else None,
        "filed_date":       r["filed_date"].isoformat() if r.get("filed_date") else None,
        "est_start_date":   r["est_start_date"].isoformat() if r.get("est_start_date") else None,
        "est_end_date":     r["est_end_date"].isoformat() if r.get("est_end_date") else None,
        "current_est_end":  r["current_est_end"].isoformat() if r.get("current_est_end") else None,
        "actual_end_date":  r["actual_end_date"].isoformat() if r.get("actual_end_date") else None,
        "let_date":         r["let_date"].isoformat() if r.get("let_date") else None,
        "budget_original":  budget_orig,
        "budget_current":   float(r["budget_current"]) if r.get("budget_current") else None,
        "contract_amount":  float(r["contract_amount"]) if r.get("contract_amount") else None,
        "budget_overrun":   budget_overrun,
        "overrun_pct":      overrun_pct,
        "days_over":        days_over,
        "contractor":       r.get("contractor_name"),
        "hub_certified":    r.get("hub_certified"),
        "award_status":     r.get("award_status"),
        "bid_tab_url":      r.get("bid_tab_url"),
        "ebuilder_url":     r.get("ebuilder_url"),
        "pm_name":          r.get("pm_name"),
        "pm_phone":         r.get("pm_phone"),
        "pm_email":         r.get("pm_email"),
        "geometry":         geom_json,
        "budget_history":   r.get("budget_history"),
        "schedule_history": r.get("schedule_history"),
    }


# ---------------------------------------------------------------------------
# Contractor Accountability — THE scoreboard
# ---------------------------------------------------------------------------

@app.get("/api/contractors/accountability")
async def contractor_accountability(limit: int = Query(default=10, le=50)):
    """
    Returns contractors ranked by accountability score.
    Default: top 10. Use limit=5 for the dashboard panel.
    Includes avg days over, total budget overrun, project count.
    """
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT
                contractor_id,
                contractor_name,
                hub_certified,
                total_projects,
                active_projects,
                projects_over_schedule,
                projects_over_budget,
                avg_days_over_schedule,
                total_budget_overrun,
                total_contract_value,
                worst_overrun_pct,
                accountability_score
            FROM v_contractor_accountability
            WHERE total_projects >= 1
            ORDER BY accountability_score DESC
            LIMIT $1
        """, limit)

    results = []
    for r in rows:
        overrun_pct_of_total = None
        if r["total_contract_value"] and r["total_contract_value"] > 0:
            overrun_pct_of_total = round(
                float(r["total_budget_overrun"] or 0) / float(r["total_contract_value"]) * 100, 1
            )

        results.append({
            "contractor_id":          r["contractor_id"],
            "contractor_name":        r["contractor_name"],
            "hub_certified":          r["hub_certified"],
            "total_projects":         r["total_projects"],
            "active_projects":        r["active_projects"],
            "projects_over_schedule": r["projects_over_schedule"],
            "projects_over_budget":   r["projects_over_budget"],
            "avg_days_over":          int(r["avg_days_over_schedule"]) if r["avg_days_over_schedule"] else 0,
            "total_budget_overrun":   float(r["total_budget_overrun"] or 0),
            "total_contract_value":   float(r["total_contract_value"] or 0),
            "overrun_pct_of_total":   overrun_pct_of_total,
            "worst_overrun_pct":      float(r["worst_overrun_pct"]) if r["worst_overrun_pct"] else None,
            "accountability_score":   float(r["accountability_score"] or 0),
        })

    return {"contractors": results, "total": len(results)}


# ---------------------------------------------------------------------------
# Contractor projects
# ---------------------------------------------------------------------------

@app.get("/api/contractors/{contractor_id}/projects")
async def contractor_projects(contractor_id: int):
    async with pool.acquire() as conn:
        contractor = await conn.fetchrow(
            "SELECT id, name, hub_certified FROM contractors WHERE id = $1", contractor_id
        )
        if not contractor:
            raise HTTPException(status_code=404, detail="Contractor not found")

        projects = await conn.fetch("""
            SELECT
                id, source, project_name, highway, limits_from, limits_to,
                phase, status, pct_complete,
                est_end_date, current_est_end, actual_end_date,
                budget_original, budget_current, contract_amount,
                budget_overrun_amt, budget_overrun_pct,
                days_over_schedule, days_past_due, severity_label
            FROM (
                SELECT
                    p.*,
                    v.days_over_schedule, v.days_past_due,
                    v.budget_overrun_amt, v.budget_overrun_pct,
                    CASE
                        WHEN COALESCE(v.budget_overrun_pct, 0) > 20
                          OR COALESCE(v.days_past_due, 0) > 300 THEN 'severe'
                        WHEN COALESCE(v.budget_overrun_pct, 0) > 10
                          OR COALESCE(v.days_past_due, 0) > 100 THEN 'moderate'
                        WHEN COALESCE(v.budget_overrun_pct, 0) > 0
                          OR COALESCE(v.days_past_due, 0) > 30  THEN 'minor'
                        ELSE 'ontrack'
                    END AS severity_label
                FROM projects p
                JOIN v_project_overruns v ON v.id = p.id
                WHERE p.contractor_id = $1
            ) sub
            ORDER BY COALESCE(budget_overrun_pct, 0) DESC
        """, contractor_id)

    return {
        "contractor": dict(contractor),
        "projects": [dict(p) for p in projects],
    }


# ---------------------------------------------------------------------------
# Dashboard summary stats
# ---------------------------------------------------------------------------

@app.get("/api/stats/summary")
async def summary_stats():
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT
                COUNT(*) FILTER (WHERE phase = 'Construction')     AS active_projects,
                COUNT(*) FILTER (WHERE phase != 'Complete')        AS total_active,
                COUNT(*) FILTER (WHERE phase = 'Complete')         AS completed,
                SUM(COALESCE(budget_current, contract_amount, budget_original))
                    FILTER (WHERE phase != 'Complete')             AS total_budget,
                SUM(
                    GREATEST(0,
                        COALESCE(budget_current, contract_amount, budget_original)
                        - COALESCE(budget_original, 0)
                    )
                )                                                   AS total_overrun,
                AVG(
                    CASE
                        WHEN phase NOT IN ('Complete','Closed','Planning','Design')
                             AND est_end_date IS NOT NULL
                             AND CURRENT_DATE > est_end_date
                        THEN CURRENT_DATE - est_end_date
                        ELSE NULL
                    END
                )                                                   AS avg_days_late,
                COUNT(*) FILTER (
                    WHERE phase NOT IN ('Complete','Closed','Planning','Design')
                    AND est_end_date IS NOT NULL
                    AND CURRENT_DATE > est_end_date
                )                                                   AS projects_late,
                COUNT(DISTINCT contractor_id)
                    FILTER (WHERE contractor_id IS NOT NULL)        AS contractor_count
            FROM projects
        """)

    return {
        "active_projects":   row["active_projects"],
        "total_active":      row["total_active"],
        "completed":         row["completed"],
        "total_budget":      float(row["total_budget"] or 0),
        "total_overrun":     float(row["total_overrun"] or 0),
        "avg_days_late":     round(float(row["avg_days_late"] or 0)),
        "projects_late":     row["projects_late"],
        "contractor_count":  row["contractor_count"],
    }