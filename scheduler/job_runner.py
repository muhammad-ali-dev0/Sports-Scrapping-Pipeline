"""
scheduler/job_runner.py — Cron-style scheduler for all pipeline jobs.

Replaces ad-hoc cron entries with a single managed process:
  • Jobs are defined in code (version-controlled)
  • Each job logs its run status to MongoDB (full audit trail)
  • Failed jobs are isolated — one failure doesn't stop others
  • Graceful shutdown on SIGTERM / SIGINT (important for DigitalOcean droplets)
"""

import signal
import sys
import time

import schedule

from api_clients.sportsdb_client import SportsDBClient
from pipeline.entity_matcher import EntityMatcher, resolve_entities_batch
from pipeline.ingester import MongoIngester
from pipeline.normalizer import normalize_batch
from scrapers.flashscore_scraper import FlashscoreScraper
from utils.logger import get_logger

logger = get_logger(__name__)

# Shared singletons (re-used across job runs, no reconnect overhead)
_ingester: MongoIngester | None = None
_matcher: EntityMatcher | None = None


def _get_singletons():
    global _ingester, _matcher
    if _ingester is None:
        _ingester = MongoIngester()
    if _matcher is None:
        _matcher = EntityMatcher()
    return _ingester, _matcher


# ── Job definitions ────────────────────────────────────────────────────────────

def job_scrape_flashscore():
    """
    Pull live/recent scores from Flashscore scraper → normalize → match → store.
    Scheduled: every 5 minutes.
    """
    source = "flashscore"
    logger.info(f"[JOB] Starting {source} scrape")
    ingester, matcher = _get_singletons()
    error_msg = None
    summary = {}

    try:
        scraper = FlashscoreScraper()
        raw = scraper.scrape()
        scraper.close()

        normalized  = normalize_batch(raw)
        resolved    = resolve_entities_batch(normalized, matcher)
        summary     = ingester.upsert_matches(resolved)

    except Exception as e:
        error_msg = str(e)
        logger.error(f"[JOB] {source} failed: {e}", exc_info=True)
    finally:
        ingester.log_pipeline_run(source, summary, error=error_msg)

    logger.info(f"[JOB] {source} complete — {summary}")


def job_api_sportsdb():
    """
    Pull fixtures from TheSportsDB API → normalize → match → store.
    Demonstrates seamless integration of API-based sources alongside scrapers.
    Scheduled: every 60 minutes.
    """
    source = "thesportsdb"
    logger.info(f"[JOB] Starting {source} API ingest")
    ingester, matcher = _get_singletons()
    error_msg = None
    summary = {}

    try:
        client = SportsDBClient()

        # Example: fetch Premier League (id=4328) current season fixtures
        raw = client.get_fixtures_by_league(league_id="4328", season="2023-2024")
        client.close()

        normalized  = normalize_batch(raw)
        resolved    = resolve_entities_batch(normalized, matcher)
        summary     = ingester.upsert_matches(resolved)

    except Exception as e:
        error_msg = str(e)
        logger.error(f"[JOB] {source} failed: {e}", exc_info=True)
    finally:
        ingester.log_pipeline_run(source, summary, error=error_msg)

    logger.info(f"[JOB] {source} complete — {summary}")


# ── Scheduler setup ────────────────────────────────────────────────────────────

def setup_schedule():
    """Register all jobs with the scheduler."""
    schedule.every(5).minutes.do(job_scrape_flashscore)
    schedule.every(60).minutes.do(job_api_sportsdb)

    logger.info("Scheduler configured:")
    logger.info("  • Flashscore scraper  → every 5 minutes")
    logger.info("  • TheSportsDB API     → every 60 minutes")


def run_all_jobs_now():
    """
    Run every job once immediately — useful on first deploy or after downtime
    to avoid waiting for the first scheduled tick.
    """
    logger.info("Running all jobs immediately (catch-up mode)")
    job_scrape_flashscore()
    job_api_sportsdb()


def start():
    """
    Main entry point for the scheduler process.
    Registers SIGTERM handler for clean shutdown (critical on DigitalOcean droplets).
    """
    def _shutdown(signum, frame):
        logger.info("Shutdown signal received — stopping scheduler")
        if _ingester:
            _ingester.close()
        sys.exit(0)

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT,  _shutdown)

    setup_schedule()
    run_all_jobs_now()   # immediate first run

    logger.info("Scheduler running — press Ctrl+C to stop")
    while True:
        schedule.run_pending()
        time.sleep(30)   # check every 30 seconds
