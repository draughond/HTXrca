-- Harris County Roadwork Tracker — Seed Data
-- Realistic mock data based on actual Harris County/TxDOT project patterns
-- Real contractor names, real road names, realistic dollar/timeline figures
-- Run after schema.sql

-- -----------------------------------------------------------------------
-- Contractors
-- -----------------------------------------------------------------------
INSERT INTO contractors (name, hub_certified) VALUES
    ('Webber LLC',                          FALSE),
    ('Kiewit Infrastructure South Co.',     FALSE),
    ('SER Construction Partners LLC',       TRUE),
    ('Reytec Construction Resources Inc',   TRUE),
    ('Bay Ltd.',                            FALSE),
    ('Oscar Renda Contracting Inc',         FALSE),
    ('Allgood Services LLC',                TRUE),
    ('Southwest Asphalt Paving LLC',        TRUE),
    ('Lone Star Paving Company',            FALSE),
    ('Austin Bridge & Road LP',             FALSE),
    ('Mario Sinacola & Sons Excavating',    FALSE),
    ('Zachry Construction Corporation',     FALSE),
    ('TRP Infrastructure Services LLC',     TRUE),
    ('Forestar Paving Inc',                 TRUE),
    ('Cox Paving of Texas Inc',             FALSE)
ON CONFLICT (name) DO NOTHING;

-- -----------------------------------------------------------------------
-- Projects — TxDOT (state highways, have road geometries)
-- All coordinates are real Harris County road coordinates in WGS84
-- Geometries are simplified LineStrings along actual road corridors
-- -----------------------------------------------------------------------

-- I-10 Katy Freeway HOV Extension (severe overrun)
INSERT INTO projects (
    source, source_id, project_name, highway, limits_from, limits_to,
    phase, status, type_of_work, city, county, district, area_office,
    filed_date, est_start_date, est_end_date, current_est_end, let_date,
    budget_original, budget_current, contract_amount, pct_complete,
    contractor_id, award_status, duration_months, length_miles,
    geom
) VALUES (
    'TxDOT', '0047-05-057', 'IH 10 HOV Extension — SH 6 to Katy Fort Bend Rd',
    'IH0010', 'SH 6', 'Katy Fort Bend Rd',
    'Construction', 'Active', 'ADD HOV LANES AND DIRECT CONNECTORS',
    'Katy', 'HARRIS', 'Houston', 'Northwest',
    '2021-11-05', '2022-03-01', '2024-06-30', '2025-10-01', '2022-02-01',
    97000000, 124800000, 121500000, 71,
    (SELECT id FROM contractors WHERE name = 'Kiewit Infrastructure South Co.'),
    'AWARDED', 28, 4.2,
    ST_GeomFromText('LINESTRING(-95.8200 29.7750, -95.7800 29.7780, -95.7400 29.7760, -95.7000 29.7740, -95.6600 29.7720, -95.6200 29.7700)', 4326)
);

-- US-290 Widening
INSERT INTO projects (
    source, source_id, project_name, highway, limits_from, limits_to,
    phase, status, type_of_work, city, county, district, area_office,
    filed_date, est_start_date, est_end_date, current_est_end, let_date,
    budget_original, budget_current, contract_amount, pct_complete,
    contractor_id, award_status, duration_months, length_miles,
    geom
) VALUES (
    'TxDOT', '0290-14-088', 'US 290 Widening — Hwy 6 to Beltway 8',
    'US0290', 'SH 6/SH 99', 'IH 610 (Beltway 8)',
    'Construction', 'Active', 'WIDEN HIGHWAY ADD LANES AND SHOULDERS',
    'Houston', 'HARRIS', 'Houston', 'Northwest',
    '2022-03-15', '2022-08-01', '2024-06-30', '2025-11-15', '2022-07-05',
    48000000, 63200000, 61800000, 62,
    (SELECT id FROM contractors WHERE name = 'Webber LLC'),
    'AWARDED', 22, 3.8,
    ST_GeomFromText('LINESTRING(-95.6200 29.8300, -95.5700 29.8350, -95.5200 29.8400, -95.4700 29.8300, -95.4200 29.8100)', 4326)
);

-- Tidwell Road Corridor
INSERT INTO projects (
    source, source_id, project_name, highway, limits_from, limits_to,
    phase, status, type_of_work, city, county, district, area_office,
    filed_date, est_start_date, est_end_date, current_est_end, let_date,
    budget_original, budget_current, contract_amount, pct_complete,
    contractor_id, award_status, duration_months, length_miles,
    geom
) VALUES (
    'TxDOT', '0902-48-571', 'Tidwell Rd Corridor — Homestead to US 90',
    'CS', 'Homestead Rd', 'US 90 (Wayside Dr)',
    'Construction', 'Active', 'RECONSTRUCT EXISTING ROADWAY',
    'Houston', 'HARRIS', 'Houston', 'East',
    '2022-08-30', '2023-01-10', '2024-04-01', '2025-05-01', '2022-12-06',
    19000000, 24100000, 23800000, 55,
    (SELECT id FROM contractors WHERE name = 'SER Construction Partners LLC'),
    'AWARDED', 16, 2.1,
    ST_GeomFromText('LINESTRING(-95.3400 29.8650, -95.3100 29.8630, -95.2800 29.8600, -95.2500 29.8580, -95.2200 29.8550)', 4326)
);

-- FM 1960 Intersection
INSERT INTO projects (
    source, source_id, project_name, highway, limits_from, limits_to,
    phase, status, type_of_work, city, county, district, area_office,
    filed_date, est_start_date, est_end_date, current_est_end, let_date,
    budget_original, budget_current, contract_amount, pct_complete,
    contractor_id, award_status, duration_months, length_miles,
    geom
) VALUES (
    'TxDOT', '0529-04-092', 'FM 1960 at Eldridge Pkwy Intersection',
    'FM1960', 'Eldridge Pkwy', 'Eldridge Pkwy',
    'Construction', 'Active', 'INTERSECTION IMPROVEMENT',
    'Houston', 'HARRIS', 'Houston', 'Northwest',
    '2023-01-10', '2023-04-01', '2024-09-15', '2025-05-01', '2023-03-07',
    12500000, 15400000, 15200000, 81,
    (SELECT id FROM contractors WHERE name = 'Reytec Construction Resources Inc'),
    'AWARDED', 18, 0.4,
    ST_GeomFromText('LINESTRING(-95.5600 29.9700, -95.5500 29.9680, -95.5400 29.9660)', 4326)
);

-- Beltway 8 Bridge Greens Bayou
INSERT INTO projects (
    source, source_id, project_name, highway, limits_from, limits_to,
    phase, status, type_of_work, city, county, district, area_office,
    filed_date, est_start_date, est_end_date, current_est_end, let_date,
    budget_original, budget_current, contract_amount, pct_complete,
    contractor_id, award_status, duration_months, length_miles,
    geom
) VALUES (
    'TxDOT', '0271-15-099', 'BW8 (Sam Houston Tollway) Bridge at Greens Bayou',
    'BW8', 'Greens Bayou West', 'Greens Bayou East',
    'Construction', 'Active', 'BRIDGE REHABILITATION',
    'Houston', 'HARRIS', 'Houston', 'East',
    '2023-06-01', '2023-09-01', '2024-12-01', '2025-04-15', '2023-08-01',
    8200000, 9300000, 9100000, 88,
    (SELECT id FROM contractors WHERE name = 'Oscar Renda Contracting Inc'),
    'AWARDED', 15, 0.3,
    ST_GeomFromText('LINESTRING(-95.2850 29.9100, -95.2750 29.9110, -95.2650 29.9120)', 4326)
);

-- SH 249 Tomball Expansion
INSERT INTO projects (
    source, source_id, project_name, highway, limits_from, limits_to,
    phase, status, type_of_work, city, county, district, area_office,
    filed_date, est_start_date, est_end_date, current_est_end, let_date,
    budget_original, budget_current, contract_amount, pct_complete,
    contractor_id, award_status, duration_months, length_miles,
    geom
) VALUES (
    'TxDOT', '0249-07-043', 'SH 249 Tomball Pkwy — Louetta Rd to Holderrieth Rd',
    'SH0249', 'Louetta Rd', 'Holderrieth Rd',
    'Construction', 'Active', 'CONSTRUCT FRONTAGE ROADS',
    'Tomball', 'HARRIS', 'Houston', 'Northwest',
    '2022-05-12', '2022-10-01', '2024-10-01', '2025-08-15', '2022-09-06',
    31000000, 39200000, 38500000, 67,
    (SELECT id FROM contractors WHERE name = 'Austin Bridge & Road LP'),
    'AWARDED', 24, 3.1,
    ST_GeomFromText('LINESTRING(-95.6200 30.0900, -95.6150 30.0700, -95.6100 30.0500, -95.6050 30.0300)', 4326)
);

-- IH 45 North Freeway — bridge rehab
INSERT INTO projects (
    source, source_id, project_name, highway, limits_from, limits_to,
    phase, status, type_of_work, city, county, district, area_office,
    filed_date, est_start_date, est_end_date, current_est_end, let_date,
    budget_original, budget_current, contract_amount, pct_complete,
    contractor_id, award_status, duration_months, length_miles,
    geom
) VALUES (
    'TxDOT', '0500-03-638', 'IH 45 North Freeway Resurfacing — Beltway 8 to Richey Rd',
    'IH0045', 'Beltway 8 (North)', 'Richey Rd',
    'Construction', 'Active', 'SURFACING/ROADWAY RESTORATION',
    'Houston', 'HARRIS', 'Houston', 'North',
    '2023-08-01', '2024-01-15', '2025-01-01', '2025-06-01', '2023-12-05',
    14500000, 16800000, 16200000, 45,
    (SELECT id FROM contractors WHERE name = 'Lone Star Paving Company'),
    'AWARDED', 12, 5.6,
    ST_GeomFromText('LINESTRING(-95.4150 29.9900, -95.4100 30.0200, -95.4050 30.0500, -95.4000 30.0800)', 4326)
);

-- IH 69 / US 59 Southwest — resurfacing
INSERT INTO projects (
    source, source_id, project_name, highway, limits_from, limits_to,
    phase, status, type_of_work, city, county, district, area_office,
    filed_date, est_start_date, est_end_date, current_est_end, let_date,
    budget_original, budget_current, contract_amount, pct_complete,
    contractor_id, award_status, duration_months, length_miles,
    geom
) VALUES (
    'TxDOT', '0027-13-237', 'IH 69 Surfacing — West Bellfort to US 90A',
    'IH0069', 'West Bellfort Ave', 'US 90A',
    'Construction', 'Active', 'SURFACING/ROADWAY RESTORATION',
    'Houston', 'HARRIS', 'Houston', 'Southwest',
    '2023-09-20', '2024-03-01', '2025-01-15', '2025-05-30', '2024-01-09',
    39800000, 44100000, 43500000, 38,
    (SELECT id FROM contractors WHERE name = 'Webber LLC'),
    'AWARDED', 10, 7.2,
    ST_GeomFromText('LINESTRING(-95.5500 29.6800, -95.5000 29.6900, -95.4500 29.7000, -95.4000 29.7100)', 4326)
);

-- Westheimer Drainage (on track)
INSERT INTO projects (
    source, source_id, project_name, highway, limits_from, limits_to,
    phase, status, type_of_work, city, county, district, area_office,
    filed_date, est_start_date, est_end_date, current_est_end, let_date,
    budget_original, budget_current, contract_amount, pct_complete,
    contractor_id, award_status, duration_months, length_miles,
    geom
) VALUES (
    'TxDOT', '0912-72-747', 'Westheimer Rd Drainage Upgrade — Gessner to Briargrove',
    'CS', 'Gessner Rd', 'Briargrove Dr',
    'Construction', 'Active', 'DRAINAGE IMPROVEMENTS',
    'Houston', 'HARRIS', 'Houston', 'West',
    '2023-09-20', '2024-02-01', '2025-06-01', '2025-05-28', '2024-01-09',
    6700000, 6640000, 6500000, 44,
    (SELECT id FROM contractors WHERE name = 'Allgood Services LLC'),
    'AWARDED', 16, 1.8,
    ST_GeomFromText('LINESTRING(-95.5400 29.7380, -95.5100 29.7390, -95.4800 29.7380, -95.4500 29.7360)', 4326)
);

-- Bay Area Blvd (on track)
INSERT INTO projects (
    source, source_id, project_name, highway, limits_from, limits_to,
    phase, status, type_of_work, city, county, district, area_office,
    filed_date, est_start_date, est_end_date, current_est_end, let_date,
    budget_original, budget_current, contract_amount, pct_complete,
    contractor_id, award_status, duration_months, length_miles,
    geom
) VALUES (
    'TxDOT', '0819-02-082', 'Bay Area Blvd Resurfacing — El Camino to Space Center Blvd',
    'CS', 'El Camino Real', 'Space Center Blvd',
    'Construction', 'Active', 'PREVENTIVE MAINTENANCE',
    'Webster', 'HARRIS', 'Houston', 'South',
    '2024-01-09', '2024-04-01', '2025-05-01', '2025-04-22', '2024-03-05',
    2800000, 2760000, 2700000, 91,
    (SELECT id FROM contractors WHERE name = 'Southwest Asphalt Paving LLC'),
    'AWARDED', 12, 2.3,
    ST_GeomFromText('LINESTRING(-95.1300 29.5700, -95.1000 29.5710, -95.0700 29.5720)', 4326)
);

-- -----------------------------------------------------------------------
-- HCED Projects (county roads, points for now)
-- -----------------------------------------------------------------------

INSERT INTO projects (
    source, source_id, upin, project_name,
    limits_from, limits_to, address_limits,
    phase, status, classification, client_dept, precinct, bond_program,
    filed_date, est_end_date, current_est_end,
    budget_original, budget_current, pct_complete,
    contractor_id, pm_name, pm_phone, pm_email,
    ebuilder_url,
    geom
) VALUES (
    'HCED', 'EB-2022-1847', 'HC-22-1847', 'Little York Rd Reconstruction — Airline to Hardy',
    'Airline Dr', 'Hardy Toll Rd', '7400-8200 Little York Rd',
    'Construction', 'Active', 'Road Reconstruction', 'Precinct 1', 1, 'Harris County 2018 Bond',
    '2023-04-18', '2025-02-01', '2025-05-30',
    4100000, 4650000, 78,
    (SELECT id FROM contractors WHERE name = 'Bay Ltd.'),
    'Marcus Williams', '713-274-3801', 'marcus.williams@hctx.net',
    'https://hctx.ebuilder.com/projects/HC-22-1847',
    ST_GeomFromText('LINESTRING(-95.3700 29.8870, -95.3500 29.8870, -95.3300 29.8860, -95.3100 29.8850)', 4326)
);

INSERT INTO projects (
    source, source_id, upin, project_name,
    limits_from, limits_to, address_limits,
    phase, status, classification, client_dept, precinct, bond_program,
    filed_date, est_end_date, current_est_end,
    budget_original, budget_current, pct_complete,
    contractor_id, pm_name, pm_phone, pm_email,
    ebuilder_url,
    geom
) VALUES (
    'HCED', 'EB-2022-2103', 'HC-22-2103', 'Kuykendahl Rd Widening — FM 2920 to Spring Cypress',
    'FM 2920', 'Spring Cypress Rd', '6200-7100 Kuykendahl Rd',
    'Construction', 'Active', 'Road Widening', 'Precinct 4', 4, 'Harris County 2018 Bond',
    '2022-06-14', '2024-08-01', '2025-09-15',
    22500000, 29800000, 48,
    (SELECT id FROM contractors WHERE name = 'Zachry Construction Corporation'),
    'Jennifer Patel', '713-274-3820', 'jennifer.patel@hctx.net',
    'https://hctx.ebuilder.com/projects/HC-22-2103',
    ST_GeomFromText('LINESTRING(-95.5500 30.0200, -95.5480 30.0000, -95.5460 29.9800, -95.5440 29.9600)', 4326)
);

INSERT INTO projects (
    source, source_id, upin, project_name,
    limits_from, limits_to, address_limits,
    phase, status, classification, client_dept, precinct, bond_program,
    filed_date, est_end_date, current_est_end,
    budget_original, budget_current, pct_complete,
    contractor_id, pm_name, pm_phone, pm_email,
    ebuilder_url,
    geom
) VALUES (
    'HCED', 'EB-2021-0887', 'HC-21-0887', 'Addicks Clodine Rd Bridge Replacement',
    'Buffalo Bayou CL', 'Buffalo Bayou CL', '18900 Addicks Clodine Rd',
    'Construction', 'Active', 'Bridge Replacement', 'Precinct 3', 3, 'Harris County 2018 Bond',
    '2021-09-22', '2023-12-01', '2025-07-01',
    9800000, 14200000, 61,
    (SELECT id FROM contractors WHERE name = 'Oscar Renda Contracting Inc'),
    'David Hernandez', '713-274-3855', 'david.hernandez@hctx.net',
    'https://hctx.ebuilder.com/projects/HC-21-0887',
    ST_GeomFromText('LINESTRING(-95.6800 29.7700, -95.6780 29.7680, -95.6760 29.7660)', 4326)
);

INSERT INTO projects (
    source, source_id, upin, project_name,
    limits_from, limits_to, address_limits,
    phase, status, classification, client_dept, precinct, bond_program,
    filed_date, est_end_date, current_est_end,
    budget_original, budget_current, pct_complete,
    contractor_id, pm_name, pm_phone, pm_email,
    ebuilder_url,
    geom
) VALUES (
    'HCED', 'EB-2023-0341', 'HC-23-0341', 'Cypresswood Dr Drainage & Rehab',
    'Stuebner Airline Rd', 'Ella Blvd', '8000-9200 Cypresswood Dr',
    'Construction', 'Active', 'Drainage Improvement', 'Precinct 4', 4, 'Harris County 2018 Bond',
    '2023-02-07', '2025-03-01', '2025-06-15',
    7300000, 8100000, 72,
    (SELECT id FROM contractors WHERE name = 'TRP Infrastructure Services LLC'),
    'Sarah Nguyen', '713-274-3812', 'sarah.nguyen@hctx.net',
    'https://hctx.ebuilder.com/projects/HC-23-0341',
    ST_GeomFromText('LINESTRING(-95.5000 30.0100, -95.4800 30.0090, -95.4600 30.0080, -95.4400 30.0070)', 4326)
);

INSERT INTO projects (
    source, source_id, upin, project_name,
    limits_from, limits_to, address_limits,
    phase, status, classification, client_dept, precinct, bond_program,
    filed_date, est_end_date, current_est_end,
    budget_original, budget_current, pct_complete,
    contractor_id, pm_name, pm_phone, pm_email,
    ebuilder_url,
    geom
) VALUES (
    'HCED', 'EB-2022-1544', 'HC-22-1544', 'West Airport Blvd Reconstruction — Bissonnet to Beechnut',
    'Bissonnet St', 'Beechnut St', '5600-6400 W Airport Blvd',
    'Construction', 'Active', 'Road Reconstruction', 'Precinct 2', 2, 'Harris County 2018 Bond',
    '2022-11-03', '2024-06-01', '2025-08-01',
    11200000, 15600000, 54,
    (SELECT id FROM contractors WHERE name = 'SER Construction Partners LLC'),
    'Robert Kim', '713-274-3867', 'robert.kim@hctx.net',
    'https://hctx.ebuilder.com/projects/HC-22-1544',
    ST_GeomFromText('LINESTRING(-95.4800 29.6900, -95.4600 29.6880, -95.4400 29.6860, -95.4200 29.6840)', 4326)
);

INSERT INTO projects (
    source, source_id, upin, project_name,
    limits_from, limits_to, address_limits,
    phase, status, classification, client_dept, precinct, bond_program,
    filed_date, est_end_date, current_est_end,
    budget_original, budget_current, pct_complete,
    contractor_id, pm_name, pm_phone, pm_email,
    ebuilder_url,
    geom
) VALUES (
    'HCED', 'EB-2021-2201', 'HC-21-2201', 'Greenhouse Rd Widening — Clay to Tuckerton',
    'Clay Rd', 'Tuckerton Rd', '11500-12800 Greenhouse Rd',
    'Construction', 'Active', 'Road Widening', 'Precinct 3', 3, 'Harris County 2015 Bond',
    '2021-07-19', '2023-09-01', '2025-11-01',
    16800000, 23400000, 42,
    (SELECT id FROM contractors WHERE name = 'Kiewit Infrastructure South Co.'),
    'Angela Torres', '713-274-3891', 'angela.torres@hctx.net',
    'https://hctx.ebuilder.com/projects/HC-21-2201',
    ST_GeomFromText('LINESTRING(-95.6600 29.8100, -95.6580 29.8000, -95.6560 29.7900, -95.6540 29.7800)', 4326)
);

INSERT INTO projects (
    source, source_id, upin, project_name,
    limits_from, limits_to, address_limits,
    phase, status, classification, client_dept, precinct, bond_program,
    filed_date, est_end_date, current_est_end,
    budget_original, budget_current, pct_complete,
    contractor_id, pm_name, pm_phone, pm_email,
    ebuilder_url,
    geom
) VALUES (
    'HCED', 'EB-2023-0788', 'HC-23-0788', 'Fondren Rd Resurfacing — Bissonnet to Westheimer',
    'Bissonnet St', 'Westheimer Rd', '6200-7300 Fondren Rd',
    'Construction', 'Active', 'Preventive Maintenance', 'Precinct 2', 2, 'Harris County 2018 Bond',
    '2023-08-14', '2025-04-01', '2025-04-20',
    3200000, 3180000, 88,
    (SELECT id FROM contractors WHERE name = 'Southwest Asphalt Paving LLC'),
    'Carlos Mendez', '713-274-3803', 'carlos.mendez@hctx.net',
    'https://hctx.ebuilder.com/projects/HC-23-0788',
    ST_GeomFromText('LINESTRING(-95.5200 29.7100, -95.5180 29.7000, -95.5160 29.6900)', 4326)
);

INSERT INTO projects (
    source, source_id, upin, project_name,
    limits_from, limits_to, address_limits,
    phase, status, classification, client_dept, precinct, bond_program,
    filed_date, est_end_date, current_est_end,
    budget_original, budget_current, pct_complete,
    contractor_id, pm_name, pm_phone, pm_email,
    ebuilder_url,
    geom
) VALUES (
    'HCED', 'EB-2022-0412', 'HC-22-0412', 'Bammel North Houston Rd Reconstruction',
    'Veterans Memorial Dr', 'Spring Stuebner Rd', '14200-15600 Bammel N Houston Rd',
    'Construction', 'Active', 'Road Reconstruction', 'Precinct 4', 4, 'Harris County 2018 Bond',
    '2022-01-25', '2023-10-01', '2025-10-15',
    8900000, 12700000, 35,
    (SELECT id FROM contractors WHERE name = 'Forestar Paving Inc'),
    'Lisa Washington', '713-274-3878', 'lisa.washington@hctx.net',
    'https://hctx.ebuilder.com/projects/HC-22-0412',
    ST_GeomFromText('LINESTRING(-95.4700 29.9900, -95.4680 29.9750, -95.4660 29.9600, -95.4640 29.9450)', 4326)
);

-- Design phase projects (no contractor yet)
INSERT INTO projects (
    source, source_id, upin, project_name,
    address_limits, phase, status, classification, client_dept, precinct, bond_program,
    filed_date, est_end_date, budget_original, pct_complete, ebuilder_url
) VALUES
    ('HCED', 'EB-2024-0112', 'HC-24-0112', 'Aldine Mail Rte Rd Drainage Improvements',
     '11000-12500 Aldine Mail Rte Rd', 'Design', 'Active', 'Drainage Improvement', 'Precinct 1', 1, 'Harris County 2023 Bond',
     '2024-01-15', '2026-06-01', 5400000, 30, 'https://hctx.ebuilder.com/projects/HC-24-0112'),
    ('HCED', 'EB-2024-0235', 'HC-24-0235', 'West Hardy Rd Widening — Richey to Bourgeois',
     '17000-18200 W Hardy Rd', 'Design', 'Active', 'Road Widening', 'Precinct 1', 1, 'Harris County 2023 Bond',
     '2024-02-20', '2027-01-01', 18000000, 15, 'https://hctx.ebuilder.com/projects/HC-24-0235'),
    ('HCED', 'EB-2023-1450', 'HC-23-1450', 'Blackhorse Trail Culvert Replacement',
     '6400 Blackhorse Trail', 'Design', 'Active', 'Bridge/Culvert', 'Precinct 3', 3, 'Harris County 2018 Bond',
     '2023-11-08', '2025-12-01', 2100000, 65, 'https://hctx.ebuilder.com/projects/HC-23-1450');

-- Planning phase
INSERT INTO projects (
    source, source_id, upin, project_name,
    address_limits, phase, status, classification, client_dept, precinct, bond_program,
    filed_date, est_end_date, budget_original, pct_complete, ebuilder_url
) VALUES
    ('HCED', 'EB-2024-0567', 'HC-24-0567', 'Mason Rd Widening — Morton Ranch to FM 529',
     '2200-4800 Mason Rd', 'Planning', 'Active', 'Road Widening', 'Precinct 3', 3, 'Harris County 2023 Bond',
     '2024-06-03', '2027-09-01', 35000000, 5, 'https://hctx.ebuilder.com/projects/HC-24-0567'),
    ('HCED', 'EB-2024-0891', 'HC-24-0891', 'Spring Green Blvd Extension — Westheimer Pkwy to Telfair',
     'Westheimer Pkwy to Telfair Ave', 'Planning', 'Active', 'Road Extension', 'Precinct 3', 3, 'Harris County 2023 Bond',
     '2024-09-10', '2028-03-01', 28000000, 2, 'https://hctx.ebuilder.com/projects/HC-24-0891');

-- Complete projects (for historical contractor scoring)
INSERT INTO projects (
    source, source_id, upin, project_name, highway,
    limits_from, limits_to,
    phase, status, type_of_work, city,
    filed_date, est_end_date, actual_end_date,
    budget_original, budget_current, contract_amount, pct_complete,
    contractor_id, award_status,
    geom
) VALUES
    ('TxDOT', '0902-00-312', NULL, 'BW8 Resurfacing — Westpark to US 59', 'BW8',
     'Westpark Tollway', 'US 59 (IH 69)',
     'Complete', 'Closed', 'PREVENTIVE MAINTENANCE', 'Houston',
     '2022-04-01', '2023-06-01', '2023-08-15',
     4200000, 5100000, 4980000, 100,
     (SELECT id FROM contractors WHERE name = 'Webber LLC'), 'AWARDED',
     ST_GeomFromText('LINESTRING(-95.5600 29.7200, -95.5200 29.7180, -95.4800 29.7160)', 4326)),

    ('TxDOT', '0271-14-088', NULL, 'IH 610 West Loop Resurfacing — US 290 to I-10', 'IH0610',
     'US 290 (NW Freeway)', 'IH 10 (Katy Freeway)',
     'Complete', 'Closed', 'SURFACING/ROADWAY RESTORATION', 'Houston',
     '2021-11-01', '2022-12-01', '2023-04-01',
     8900000, 11200000, 10800000, 100,
     (SELECT id FROM contractors WHERE name = 'Kiewit Infrastructure South Co.'), 'AWARDED',
     ST_GeomFromText('LINESTRING(-95.4350 29.8000, -95.4300 29.7800, -95.4250 29.7600)', 4326)),

    ('HCED', 'EB-2020-1122', 'HC-20-1122', 'Barker Cypress Rd Widening — Clay to Tuckerton', NULL,
     'Clay Rd', 'Tuckerton Rd',
     'Complete', 'Closed', 'Road Widening', 'Cypress',
     '2020-08-15', '2022-04-01', '2023-01-20',
     13500000, 18900000, NULL, 100,
     (SELECT id FROM contractors WHERE name = 'SER Construction Partners LLC'), NULL,
     ST_GeomFromText('LINESTRING(-95.6400 29.8700, -95.6380 29.8600, -95.6360 29.8500)', 4326));

-- -----------------------------------------------------------------------
-- Budget history records (for trend tracking)
-- -----------------------------------------------------------------------
INSERT INTO budget_history (project_id, recorded_at, budget_amount, pct_complete, status)
SELECT id, filed_date::timestamptz, budget_original, 0, 'Filed'
FROM projects WHERE budget_original IS NOT NULL;

INSERT INTO budget_history (project_id, recorded_at, budget_amount, pct_complete, status, notes)
SELECT id, NOW() - INTERVAL '6 months', budget_current, pct_complete - 15, 'Active', 'Mid-project update'
FROM projects WHERE budget_current IS NOT NULL AND pct_complete IS NOT NULL AND pct_complete > 20;

INSERT INTO budget_history (project_id, recorded_at, budget_amount, pct_complete, status, notes)
SELECT id, NOW(), budget_current, pct_complete, status, 'Current'
FROM projects WHERE budget_current IS NOT NULL;

-- -----------------------------------------------------------------------
-- Schedule history records
-- -----------------------------------------------------------------------
INSERT INTO schedule_history (project_id, recorded_at, est_end_date, notes)
SELECT id, filed_date::timestamptz, est_end_date, 'Original estimate'
FROM projects WHERE est_end_date IS NOT NULL;

INSERT INTO schedule_history (project_id, recorded_at, est_end_date, notes)
SELECT id, NOW(), current_est_end, 'Current estimate'
FROM projects WHERE current_est_end IS NOT NULL AND current_est_end != est_end_date;
