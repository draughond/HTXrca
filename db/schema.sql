-- Harris County Roadwork Tracker — Database Schema
-- PostgreSQL 15 + PostGIS 3.x
-- Run once on first init

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;  -- fuzzy text search

-- -----------------------------------------------------------------------
-- contractors
-- -----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS contractors (
    id              SERIAL PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    normalized_name TEXT GENERATED ALWAYS AS (upper(trim(name))) STORED,
    hub_certified   BOOLEAN DEFAULT FALSE,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- -----------------------------------------------------------------------
-- projects
-- -----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS projects (
    id                  SERIAL PRIMARY KEY,
    source              TEXT NOT NULL,          -- HCED | TxDOT | HoustonPWE
    source_id           TEXT NOT NULL,          -- native ID from source
    upin                TEXT,                   -- HCED unique project ID
    project_number      TEXT,
    project_name        TEXT NOT NULL,
    description         TEXT,
    highway             TEXT,                   -- TxDOT highway number
    limits_from         TEXT,
    limits_to           TEXT,
    address_limits      TEXT,                   -- HCED address/limits
    precinct            INTEGER,                -- Harris County precinct 1-4
    phase               TEXT,                  -- Planning/Design/Construction/Complete
    status              TEXT,
    type_of_work        TEXT,
    classification      TEXT,
    client_dept         TEXT,
    bond_program        TEXT,
    district            TEXT,
    county              TEXT DEFAULT 'HARRIS',
    city                TEXT,
    area_office         TEXT,

    -- schedule
    filed_date          DATE,
    est_start_date      DATE,
    est_end_date        DATE,
    actual_end_date     DATE,
    current_est_end     DATE,
    let_date            DATE,
    actual_let_date     DATE,
    duration_months     INTEGER,

    -- budget
    budget_original     NUMERIC(14,2),
    budget_current      NUMERIC(14,2),
    contract_amount     NUMERIC(14,2),
    total_paid_to_date  NUMERIC(14,2),
    pct_complete        NUMERIC(5,1),

    -- contract
    contractor_id       INTEGER REFERENCES contractors(id),
    award_status        TEXT,
    bid_tab_url         TEXT,
    ebuilder_url        TEXT,
    pm_name             TEXT,
    pm_phone            TEXT,
    pm_email            TEXT,

    -- geometry — road segment LineString in WGS84
    geom                GEOMETRY(GEOMETRY, 4326),

    -- mileposts
    begin_milepost      NUMERIC(8,3),
    end_milepost        NUMERIC(8,3),
    length_miles        NUMERIC(8,3),

    -- meta
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW(),
    last_scraped_at     TIMESTAMPTZ DEFAULT NOW(),

    UNIQUE(source, source_id)
);

CREATE INDEX IF NOT EXISTS idx_projects_geom       ON projects USING GIST(geom);
CREATE INDEX IF NOT EXISTS idx_projects_source     ON projects(source);
CREATE INDEX IF NOT EXISTS idx_projects_phase      ON projects(phase);
CREATE INDEX IF NOT EXISTS idx_projects_contractor ON projects(contractor_id);
CREATE INDEX IF NOT EXISTS idx_projects_status     ON projects(status);
CREATE INDEX IF NOT EXISTS idx_projects_name_trgm  ON projects USING GIN(project_name gin_trgm_ops);

-- -----------------------------------------------------------------------
-- budget_history — track changes over time
-- -----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS budget_history (
    id              SERIAL PRIMARY KEY,
    project_id      INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    recorded_at     TIMESTAMPTZ DEFAULT NOW(),
    budget_amount   NUMERIC(14,2),
    pct_complete    NUMERIC(5,1),
    status          TEXT,
    notes           TEXT
);

CREATE INDEX IF NOT EXISTS idx_budget_hist_project ON budget_history(project_id, recorded_at DESC);

-- -----------------------------------------------------------------------
-- schedule_history
-- -----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS schedule_history (
    id              SERIAL PRIMARY KEY,
    project_id      INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    recorded_at     TIMESTAMPTZ DEFAULT NOW(),
    est_end_date    DATE,
    notes           TEXT
);

-- -----------------------------------------------------------------------
-- Computed view: project overrun stats
-- -----------------------------------------------------------------------
CREATE OR REPLACE VIEW v_project_overruns AS
SELECT
    p.id,
    p.source,
    p.source_id,
    p.project_name,
    p.highway,
    p.limits_from,
    p.limits_to,
    p.phase,
    p.status,
    p.precinct,
    p.city,
    p.pct_complete,
    p.filed_date,
    p.est_end_date,
    p.current_est_end,
    p.actual_end_date,
    p.budget_original,
    p.budget_current,
    p.contract_amount,
    p.let_date,
    p.bid_tab_url,
    p.ebuilder_url,
    p.pm_name,
    p.geom,

    -- contractor
    c.name                              AS contractor_name,
    c.hub_certified,

    -- schedule overrun (days)
    CASE
        WHEN p.actual_end_date IS NOT NULL AND p.est_end_date IS NOT NULL
            THEN (p.actual_end_date - p.est_end_date)
        WHEN p.current_est_end IS NOT NULL AND p.est_end_date IS NOT NULL
            THEN (p.current_est_end - p.est_end_date)
        ELSE NULL
    END                                 AS days_over_schedule,

    -- days since original est end (if still active)
    CASE
        WHEN p.phase NOT IN ('Complete','Closed') AND p.est_end_date IS NOT NULL
            THEN GREATEST(0, (CURRENT_DATE - p.est_end_date))
        ELSE 0
    END                                 AS days_past_due,

    -- budget overrun
    CASE
        WHEN p.budget_original > 0 AND p.budget_current IS NOT NULL
            THEN (p.budget_current - p.budget_original)
        WHEN p.budget_original > 0 AND p.contract_amount IS NOT NULL
            THEN (p.contract_amount - p.budget_original)
        ELSE NULL
    END                                 AS budget_overrun_amt,

    -- budget overrun percent
    CASE
        WHEN p.budget_original > 0 AND p.budget_current IS NOT NULL
            THEN ROUND(((p.budget_current - p.budget_original) / p.budget_original) * 100, 1)
        WHEN p.budget_original > 0 AND p.contract_amount IS NOT NULL
            THEN ROUND(((p.contract_amount - p.budget_original) / p.budget_original) * 100, 1)
        ELSE NULL
    END                                 AS budget_overrun_pct,

    -- effective budget (best available)
    COALESCE(p.budget_current, p.contract_amount, p.budget_original) AS effective_budget

FROM projects p
LEFT JOIN contractors c ON c.id = p.contractor_id;

-- -----------------------------------------------------------------------
-- Computed view: contractor accountability (the main scoreboard)
-- -----------------------------------------------------------------------
CREATE OR REPLACE VIEW v_contractor_accountability AS
SELECT
    c.id                                AS contractor_id,
    c.name                              AS contractor_name,
    c.hub_certified,

    COUNT(p.id)                         AS total_projects,

    -- active (construction) projects
    COUNT(p.id) FILTER (
        WHERE p.phase = 'Construction'
    )                                   AS active_projects,

    -- projects over schedule
    COUNT(p.id) FILTER (
        WHERE (
            CASE
                WHEN p.current_est_end IS NOT NULL AND p.est_end_date IS NOT NULL
                    THEN (p.current_est_end - p.est_end_date) > 0
                ELSE FALSE
            END
        ) OR (
            p.phase NOT IN ('Complete','Closed')
            AND p.est_end_date IS NOT NULL
            AND CURRENT_DATE > p.est_end_date
        )
    )                                   AS projects_over_schedule,

    -- projects over budget
    COUNT(p.id) FILTER (
        WHERE p.budget_original > 0
        AND COALESCE(p.budget_current, p.contract_amount) > p.budget_original
    )                                   AS projects_over_budget,

    -- avg days over schedule (only overdue projects)
    ROUND(AVG(
        CASE
            WHEN p.current_est_end IS NOT NULL AND p.est_end_date IS NOT NULL
                AND p.current_est_end > p.est_end_date
                THEN (p.current_est_end - p.est_end_date)
            WHEN p.phase NOT IN ('Complete','Closed')
                AND p.est_end_date IS NOT NULL
                AND CURRENT_DATE > p.est_end_date
                THEN (CURRENT_DATE - p.est_end_date)
            ELSE NULL
        END
    ) FILTER (
        WHERE (
            (p.current_est_end IS NOT NULL AND p.est_end_date IS NOT NULL
             AND p.current_est_end > p.est_end_date)
            OR (p.phase NOT IN ('Complete','Closed')
                AND p.est_end_date IS NOT NULL
                AND CURRENT_DATE > p.est_end_date)
        )
    ))                                  AS avg_days_over_schedule,

    -- total budget overrun across all projects
    SUM(
        CASE
            WHEN p.budget_original > 0
                THEN GREATEST(0, COALESCE(p.budget_current, p.contract_amount, p.budget_original) - p.budget_original)
            ELSE 0
        END
    )                                   AS total_budget_overrun,

    -- total contract value
    SUM(COALESCE(p.contract_amount, p.budget_current, p.budget_original, 0))
                                        AS total_contract_value,

    -- worst single project overrun pct
    MAX(
        CASE
            WHEN p.budget_original > 0 AND COALESCE(p.budget_current, p.contract_amount) IS NOT NULL
            THEN ROUND(((COALESCE(p.budget_current, p.contract_amount) - p.budget_original)
                        / p.budget_original) * 100, 1)
            ELSE NULL
        END
    )                                   AS worst_overrun_pct,

    -- composite accountability score (higher = worse)
    -- weighted: 40% budget overrun ratio + 40% schedule overrun ratio + 20% active project count
    ROUND(
        (
            COALESCE(
                SUM(GREATEST(0, COALESCE(p.budget_current, p.contract_amount, p.budget_original) - p.budget_original))
                / NULLIF(SUM(COALESCE(p.budget_original, 0)), 0) * 100,
                0
            ) * 0.4
        ) + (
            COALESCE(
                AVG(CASE
                    WHEN p.phase NOT IN ('Complete','Closed')
                        AND p.est_end_date IS NOT NULL
                        AND CURRENT_DATE > p.est_end_date
                    THEN CURRENT_DATE - p.est_end_date
                    ELSE 0
                END),
                0
            ) * 0.4
        ) + (
            COUNT(p.id) FILTER (WHERE p.phase = 'Construction') * 2.0
        )
    , 1)                                AS accountability_score

FROM contractors c
JOIN projects p ON p.contractor_id = c.id
GROUP BY c.id, c.name, c.hub_certified
HAVING COUNT(p.id) >= 1
ORDER BY accountability_score DESC;

-- -----------------------------------------------------------------------
-- GeoJSON helper function
-- -----------------------------------------------------------------------
CREATE OR REPLACE FUNCTION project_geojson_feature(p_id INTEGER)
RETURNS JSON AS $$
DECLARE
    result JSON;
BEGIN
    SELECT json_build_object(
        'type', 'Feature',
        'id', p.id,
        'geometry', CASE
            WHEN p.geom IS NOT NULL
            THEN ST_AsGeoJSON(p.geom, 6)::json
            ELSE NULL
        END,
        'properties', json_build_object(
            'id',               p.id,
            'source',           p.source,
            'project_name',     p.project_name,
            'highway',          p.highway,
            'limits_from',      p.limits_from,
            'limits_to',        p.limits_to,
            'phase',            p.phase,
            'status',           p.status,
            'pct_complete',     p.pct_complete,
            'contractor',       p.contractor_name,
            'days_over',        p.days_over_schedule,
            'days_past_due',    p.days_past_due,
            'budget_original',  p.budget_original,
            'budget_current',   p.budget_current,
            'budget_overrun',   p.budget_overrun_amt,
            'overrun_pct',      p.budget_overrun_pct,
            'est_end_date',     p.est_end_date,
            'current_est_end',  p.current_est_end,
            'let_date',         p.let_date,
            'ebuilder_url',     p.ebuilder_url,
            'bid_tab_url',      p.bid_tab_url,
            'pm_name',          p.pm_name,
            'city',             p.city,
            'precinct',         p.precinct
        )
    ) INTO result
    FROM v_project_overruns p
    WHERE p.id = p_id;
    RETURN result;
END;
$$ LANGUAGE plpgsql;
