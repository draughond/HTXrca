# Harris County Roadwork Tracker
### A civic accountability platform for Harris County road construction

Built for transparency. Every project. Every contractor. Every dollar over budget.

---

## What's in the box

```
harristracker/
├── docker-compose.yml          Full stack orchestration
├── db/
│   ├── schema.sql              PostgreSQL + PostGIS schema, views, functions
│   └── seed.sql                Realistic seed data (23 projects, 15 contractors)
├── backend/
│   ├── main.py                 FastAPI — projects, contractors, GeoJSON, stats
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   └── index.html              Full dashboard — map + accountability board + detail panel
├── nginx/
│   └── default.conf            Nginx — serves frontend, proxies /api to FastAPI
├── scraper/
│   ├── scraper_service.py      Live data scraper (runs every 6h by default)
│   ├── requirements.txt
│   └── Dockerfile
└── Caddyfile.snippet           Add to your Caddyfile for HTTPS on txstack.net
```

---

## Deploy on your DL360

### 1. Copy to server
```bash
scp -r harristracker/ your-dl360:/opt/harristracker
ssh your-dl360
cd /opt/harristracker
```

### 2. Start the stack
```bash
docker compose up -d
```

First boot takes ~60 seconds:
- Postgres initializes and runs schema.sql + seed.sql
- API waits for DB health check
- Nginx waits for API health check
- Scraper starts and attempts first live data pull

### 3. Access
```
http://your-dl360-ip:8080        # direct
https://tracker.txstack.net      # after Caddy config
```

### 4. Add to Caddy
```bash
# append Caddyfile.snippet to your existing /etc/caddy/Caddyfile
cat Caddyfile.snippet >> /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

---

## API endpoints

| Endpoint | Description |
|---|---|
| `GET /api/projects/geojson` | All projects as GeoJSON FeatureCollection |
| `GET /api/projects/{id}` | Single project with full detail + budget/schedule history |
| `GET /api/contractors/accountability?limit=5` | Top contractors ranked by accountability score |
| `GET /api/contractors/{id}/projects` | All projects for a contractor |
| `GET /api/stats/summary` | Dashboard summary stats |
| `GET /health` | Health check |

### Filter parameters for /api/projects/geojson
- `?phase=Construction` — filter by phase
- `?source=TxDOT` — filter by source
- `?overrun_only=true` — only over budget or over schedule
- `?contractor_id=3` — single contractor

---

## Accountability score formula

The contractor accountability score weights three factors:

```
score = (budget_overrun_ratio × 0.4) + (avg_days_late × 0.4) + (active_project_count × 2.0)
```

- **Budget overrun ratio**: total overrun ÷ total contract value × 100
- **Avg days late**: average days past original completion across overdue projects
- **Active project count**: number of currently active construction projects (× 2 penalty)

Contractors with more active projects are penalized more because ongoing overruns compound.

---

## Data sources

| Source | Agency | Update frequency |
|---|---|---|
| HCED eBuilder GIS | Harris County Engineering | Near real-time |
| TxDOT Projects MapServer | Texas DOT — Houston District | Weekly |
| TxDOT Awarded Contracts | TxDOT Construction Division | After each letting |
| Houston GeoHub | City of Houston PWE | Quarterly |

The scraper runs every 6 hours by default. Change via:
```yaml
environment:
  SCRAPE_INTERVAL_HOURS: "12"
```

---

## Seed data vs. live data

The seed data (db/seed.sql) includes 23 realistic projects with real contractor names,
real road names, and realistic budget/schedule figures. It loads automatically on first boot.

When the scraper successfully pulls live data, it upserts over the seed data using
`ON CONFLICT (source, source_id) DO UPDATE` — so live data always wins without wiping history.

To reset to seed data only:
```bash
docker compose down -v
docker compose up -d
```

---

## Phase 2 roadmap

- [ ] Budget enrichment — follow eBuilder URLs for contract amounts + change orders
- [ ] Schedule history graphs — chart budget creep over time per project
- [ ] Alert system — email/Slack when a project crosses overrun thresholds
- [ ] Public submission — let citizens report project issues
- [ ] Export — CSV/PDF export of accountability report
- [ ] Mobile app — React Native wrapper

---

## Tech stack

- **PostgreSQL 15 + PostGIS 3.4** — geospatial queries, road segment storage
- **FastAPI** — async Python API, GeoJSON generation
- **Leaflet** — interactive map, road line overlays
- **Nginx** — static file serving + API proxy
- **Docker Compose** — one-command deployment
- **Caddy** — HTTPS termination (existing on your DL360)
