"""
config.py — Central configuration for the Sports Data Pipeline.
All secrets are loaded from a .env file; never hardcoded.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ── MongoDB ────────────────────────────────────────────────────────────────────
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB  = os.getenv("MONGO_DB",  "sports_pipeline")

# Collections
COLLECTION_MATCHES  = "matches"
COLLECTION_TEAMS    = "teams"
COLLECTION_PLAYERS  = "players"
COLLECTION_PIPELINE_LOGS = "pipeline_logs"

# ── TheSportsDB (free tier, no key needed for public endpoints) ────────────────
SPORTSDB_BASE_URL = "https://www.thesportsdb.com/api/v1/json/3"

# ── Scraper settings ──────────────────────────────────────────────────────────
SCRAPER_TIMEOUT      = 15          # seconds per request
SCRAPER_RETRY_LIMIT  = 3
SCRAPER_DELAY        = 2           # polite delay between requests (seconds)
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

# ── Entity matching ───────────────────────────────────────────────────────────
ENTITY_MATCH_THRESHOLD = 85        # RapidFuzz score (0-100)

# ── Scheduler (cron-style intervals in minutes) ───────────────────────────────
SCHEDULE_LIVE_MATCHES_MIN   = 5    # poll live scores every 5 min
SCHEDULE_DAILY_FIXTURES_MIN = 60   # refresh fixtures every hour

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_FILE  = "pipeline.log"
