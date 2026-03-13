# Sports Data Pipeline

A production-ready Python pipeline that collects sports data from **multiple sources** (web scrapers + APIs), normalizes it into a unified schema, performs entity matching across sources, computes derived fields, and stores everything in **MongoDB** — with **cron-style scheduling** built in.

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────┐
│                     DATA SOURCES                        │
│  ┌─────────────────┐       ┌─────────────────────────┐  │
│  │  Flashscore     │       │   TheSportsDB API       │  │
│  │  (Web Scraper)  │       │   (REST JSON API)       │  │
│  └────────┬────────┘       └────────────┬────────────┘  │
└───────────┼────────────────────────────┼────────────────┘
            │  raw dicts (source-native  │
            │  field names)              │
            ▼                            ▼
┌─────────────────────────────────────────────────────────┐
│               NORMALIZATION LAYER                       │
│  Maps source-specific field names → canonical schema    │
│  Computes derived fields (result, total_goals, etc.)    │
└──────────────────────────┬──────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────┐
│               ENTITY MATCHING LAYER                     │
│  "Man City" + "Manchester City" → same team             │
│  RapidFuzz fuzzy matching with configurable threshold   │
└──────────────────────────┬──────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────┐
│                  MONGODB INGESTER                       │
│  Bulk upsert (idempotent — no duplicates)               │
│  Indexes for all query patterns                         │
│  Pipeline run logging for ops visibility                │
└─────────────────────────────────────────────────────────┘
                           ▲
                           │
┌─────────────────────────────────────────────────────────┐
│                    SCHEDULER                            │
│  Flashscore scraper  → every 5 minutes                  │
│  TheSportsDB API     → every 60 minutes                 │
│  Graceful SIGTERM shutdown (DigitalOcean-safe)          │
└─────────────────────────────────────────────────────────┘
```

---

## Project Structure

```
sports_pipeline/
├── main.py                        # Entry point (--demo | --once | scheduler)
├── config.py                      # All settings, loaded from .env
├── requirements.txt
│
├── scrapers/
│   ├── base_scraper.py            # Abstract base: retry, delay, session mgmt
│   └── flashscore_scraper.py      # Flashscore HTML parser
│
├── api_clients/
│   └── sportsdb_client.py         # TheSportsDB REST API client
│
├── pipeline/
│   ├── normalizer.py              # Field mapping + derived field calculations
│   ├── entity_matcher.py          # Fuzzy team/player name resolution
│   └── ingester.py                # MongoDB bulk upsert + stats queries
│
├── scheduler/
│   └── job_runner.py              # Cron-style scheduler + SIGTERM handler
│
└── utils/
    └── logger.py                  # Rotating file + stdout logging
```

---

## Key Design Decisions

### 1. Field Mapping via FieldMap Registry
Each data source registers a `FieldMap` in `normalizer.py`. To add a new source, you add **one entry** — nothing else in the pipeline changes. This means integrating a new API never risks breaking changes to the application.

```python
# Adding a new source takes ~10 lines:
NEW_SOURCE_MAP = FieldMap(
    source="new_provider",
    mappings={
        "HomeTeamName": "home_team",
        "AwayTeamName": "away_team",
        ...
    }
)
```

### 2. Derived Field Calculations
Fields like `result`, `total_goals`, and team stats (`win_rate`, `avg_goals_for`) are **computed by the pipeline**, not stored by any source. This mirrors the "automations within the code which derive important fields" described in production systems.

### 3. Idempotent Ingestion
Every upsert uses `(source, source_match_id)` as the unique key. **Re-running the pipeline never creates duplicates.** This is critical for cron reliability — if a job runs twice, the result is identical.

### 4. Entity Matching Strategy
Sources use different team name conventions. The `EntityMatcher` resolves these in priority order:
1. Exact alias lookup (O(1), fastest path)
2. RapidFuzz fuzzy match (handles typos, abbreviations)
3. Fall-through: store original name + log warning (never drop data)

### 5. Scheduler vs Raw Cron
Rather than scattered cron entries, all jobs are **defined in code**, version-controlled, and logged to MongoDB. A single `systemd` service manages the process lifecycle, making it easy to monitor and restart.

---

## Getting Started

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Configure environment
```bash
cp .env.example .env
# Edit .env with your MongoDB URI
```

`.env.example`:
```
MONGO_URI=mongodb://localhost:27017
MONGO_DB=sports_pipeline
LOG_LEVEL=INFO
```

### 3. Run demo (no MongoDB needed)
```bash
python main.py --demo
```

### 4. Run all jobs once
```bash
python main.py --once
```

### 5. Start the scheduler
```bash
python main.py
```

### 6. Deploy on DigitalOcean Droplet (systemd)
```ini
# /etc/systemd/system/sports-pipeline.service
[Unit]
Description=Sports Data Pipeline
After=network.target

[Service]
User=pipeline
WorkingDirectory=/opt/sports_pipeline
ExecStart=/opt/sports_pipeline/venv/bin/python main.py
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable sports-pipeline
sudo systemctl start sports-pipeline
sudo journalctl -u sports-pipeline -f
```

---

## MongoDB Schema

### `matches` collection
```json
{
  "source":               "flashscore",
  "source_match_id":      "fs_epl_20240312_001",
  "home_team":            "Manchester City",
  "away_team":            "Arsenal",
  "home_score":           3,
  "away_score":           1,
  "match_status":         "FT",
  "competition":          "Premier League",
  "match_datetime":       "2024-03-12T15:00:00Z",
  "total_goals":          4,
  "result":               "HOME_WIN",
  "home_team_match_score": 100.0,
  "away_team_match_score": 100.0,
  "ingested_at":          "2024-03-12T17:32:11Z"
}
```

### `pipeline_logs` collection
```json
{
  "source":    "flashscore",
  "run_at":    "2024-03-12T17:32:00Z",
  "inserted":  2,
  "modified":  1,
  "errors":    0,
  "success":   true
}
```

---

## Tech Stack
- **Python 3.11+**
- **BeautifulSoup4 + lxml** — HTML parsing
- **Requests + Tenacity** — HTTP with retry/backoff
- **PyMongo** — MongoDB driver (bulk writes, index management)
- **RapidFuzz** — Fast fuzzy string matching for entity resolution
- **Schedule** — Lightweight cron-style job scheduler
- **python-dotenv** — Environment variable management

---

## Extending the Pipeline

| Task | Where to change |
|------|----------------|
| Add new scraper | Create `scrapers/new_scraper.py`, extend `BaseScraper` |
| Integrate new API | Create `api_clients/new_client.py` |
| Map new field names | Add `FieldMap` entry in `normalizer.py` |
| Add team alias | Add to `TEAM_ALIAS_MAP` in `entity_matcher.py` |
| Change schedule | Edit `setup_schedule()` in `job_runner.py` |
| Add derived field | Add calculation in `_compute_derived_fields()` |
