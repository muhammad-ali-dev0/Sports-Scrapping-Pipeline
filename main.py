"""
main.py — Entry point for the Sports Data Pipeline.

Usage:
  python main.py             # start the scheduler (normal production mode)
  python main.py --once      # run all jobs once and exit (useful for testing)
  python main.py --demo      # run in demo mode (no MongoDB required)
"""

import argparse
import sys

from utils.logger import get_logger

logger = get_logger("main")


def run_demo():
    """
    Full end-to-end demo with no external dependencies (no MongoDB, no live APIs).
    Shows the complete data flow: scrape → normalize → entity match → derived fields.
    """
    from scrapers.flashscore_scraper import FlashscoreScraper
    from pipeline.normalizer import normalize_batch
    from pipeline.entity_matcher import EntityMatcher, resolve_entities_batch
    import json

    logger.info("=" * 60)
    logger.info("SPORTS DATA PIPELINE — DEMO MODE")
    logger.info("=" * 60)

    # Step 1: Scrape
    logger.info("\n[STEP 1] Scraping Flashscore (mock HTML)...")
    scraper = FlashscoreScraper()
    raw_records = scraper.scrape()
    logger.info(f"  Raw records collected: {len(raw_records)}")
    logger.info(f"  Sample raw record:\n{json.dumps(raw_records[0], indent=4)}")

    # Step 2: Normalize (field mapping)
    logger.info("\n[STEP 2] Normalizing to canonical DB schema...")
    normalized = normalize_batch(raw_records)
    logger.info(f"  Normalized records: {len(normalized)}")
    logger.info(f"  Sample normalized record:\n{json.dumps(normalized[0], indent=4)}")

    # Step 3: Entity matching
    logger.info("\n[STEP 3] Resolving team entities across sources...")
    matcher = EntityMatcher()
    resolved = resolve_entities_batch(normalized, matcher)

    for doc in resolved:
        ht_score = doc.get("home_team_match_score", 0)
        at_score = doc.get("away_team_match_score", 0)
        logger.info(
            f"  {doc['home_team']} ({ht_score:.0f}%) vs "
            f"{doc['away_team']} ({at_score:.0f}%) — {doc['match_status']}"
        )

    # Step 4: Show derived fields
    logger.info("\n[STEP 4] Derived field calculations...")
    for doc in resolved:
        logger.info(
            f"  {doc['home_team']} {doc.get('home_score', '?')} - "
            f"{doc.get('away_score', '?')} {doc['away_team']} | "
            f"Result: {doc.get('result')} | "
            f"Total Goals: {doc.get('total_goals')}"
        )

    logger.info("\n" + "=" * 60)
    logger.info("Demo complete. Connect MongoDB and run --once or default mode.")
    logger.info("=" * 60)


def main():
    parser = argparse.ArgumentParser(description="Sports Data Pipeline")
    parser.add_argument("--once",  action="store_true", help="Run all jobs once and exit")
    parser.add_argument("--demo",  action="store_true", help="Demo mode — no external deps")
    args = parser.parse_args()

    if args.demo:
        run_demo()
        return

    if args.once:
        logger.info("Running all jobs once...")
        from scheduler.job_runner import run_all_jobs_now
        run_all_jobs_now()
        return

    # Default: start scheduler
    from scheduler.job_runner import start
    start()


if __name__ == "__main__":
    main()
