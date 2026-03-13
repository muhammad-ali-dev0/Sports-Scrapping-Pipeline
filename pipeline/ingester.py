"""
pipeline/ingester.py — Writes normalized, entity-resolved records into MongoDB.

Key features:
  • Upsert logic: never creates duplicates (idempotent pipeline runs)
  • Bulk write for performance (one round-trip per batch)
  • Index creation on first run
  • Pipeline run logging for ops visibility
"""

from __future__ import annotations

from datetime import datetime

import pymongo
from pymongo import MongoClient, UpdateOne
from pymongo.errors import BulkWriteError, ConnectionFailure

from config import (
    MONGO_URI, MONGO_DB,
    COLLECTION_MATCHES, COLLECTION_TEAMS, COLLECTION_PIPELINE_LOGS,
)
from utils.logger import get_logger

logger = get_logger(__name__)


class MongoIngester:
    """
    Handles all MongoDB write operations for the sports pipeline.
    Uses a single client instance (connection pooled by pymongo).
    """

    def __init__(self):
        try:
            self.client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
            self.db = self.client[MONGO_DB]
            self._ensure_indexes()
            logger.info(f"MongoDB connected → {MONGO_DB}")
        except ConnectionFailure as e:
            logger.error(f"MongoDB connection failed: {e}")
            raise

    # ── Index management ───────────────────────────────────────────────────────

    def _ensure_indexes(self):
        """
        Create indexes once on startup. safe to call repeatedly (idempotent).
        These match the query patterns used by the application layer.
        """
        matches = self.db[COLLECTION_MATCHES]

        # Unique compound index — prevents duplicate ingestion
        matches.create_index(
            [("source", pymongo.ASCENDING), ("source_match_id", pymongo.ASCENDING)],
            unique=True,
            name="idx_source_match_unique",
        )
        # Query patterns: by team, by competition, by status
        matches.create_index([("home_team", pymongo.ASCENDING)], name="idx_home_team")
        matches.create_index([("away_team", pymongo.ASCENDING)], name="idx_away_team")
        matches.create_index([("competition", pymongo.ASCENDING)], name="idx_competition")
        matches.create_index([("match_status", pymongo.ASCENDING)], name="idx_status")
        matches.create_index([("ingested_at", pymongo.DESCENDING)], name="idx_ingested_at")

        logger.debug("MongoDB indexes verified")

    # ── Write operations ───────────────────────────────────────────────────────

    def upsert_matches(self, docs: list[dict]) -> dict:
        """
        Bulk-upsert a list of normalized match documents.
        Uses source + source_match_id as the unique key.
        Returns a summary dict for logging.
        """
        if not docs:
            return {"inserted": 0, "modified": 0, "errors": 0}

        operations = [
            UpdateOne(
                filter={
                    "source":          doc["source"],
                    "source_match_id": doc.get("source_match_id"),
                },
                update={"$set": doc},
                upsert=True,
            )
            for doc in docs
            if doc.get("source_match_id")  # skip records without an ID
        ]

        try:
            result = self.db[COLLECTION_MATCHES].bulk_write(
                operations, ordered=False
            )
            summary = {
                "inserted": result.upserted_count,
                "modified": result.modified_count,
                "errors":   0,
            }
            logger.info(
                f"Upserted {len(docs)} matches → "
                f"{summary['inserted']} new, {summary['modified']} updated"
            )
            return summary

        except BulkWriteError as bwe:
            errors = len(bwe.details.get("writeErrors", []))
            logger.error(f"Bulk write partial failure: {errors} errors")
            return {"inserted": 0, "modified": 0, "errors": errors}

    # ── Pipeline run logging ───────────────────────────────────────────────────

    def log_pipeline_run(self, source: str, summary: dict, error: str = None):
        """
        Write a run record to the pipeline_logs collection.
        Gives ops visibility into every scheduled execution.
        """
        log_doc = {
            "source":     source,
            "run_at":     datetime.utcnow().isoformat() + "Z",
            "inserted":   summary.get("inserted", 0),
            "modified":   summary.get("modified", 0),
            "errors":     summary.get("errors", 0),
            "error_msg":  error,
            "success":    error is None,
        }
        self.db[COLLECTION_PIPELINE_LOGS].insert_one(log_doc)
        logger.debug(f"Pipeline run logged for source '{source}'")

    # ── Query helpers (used for derived stats) ─────────────────────────────────

    def get_team_recent_results(self, team_name: str, limit: int = 10) -> list[dict]:
        """Fetch last N finished matches for a team."""
        return list(
            self.db[COLLECTION_MATCHES].find(
                {
                    "$or": [{"home_team": team_name}, {"away_team": team_name}],
                    "match_status": "FT",
                },
                {"_id": 0},
            )
            .sort("ingested_at", pymongo.DESCENDING)
            .limit(limit)
        )

    def compute_team_stats(self, team_name: str) -> dict:
        """
        Compute derived statistics for a team from stored match data.
        Returns win rate, avg goals for/against, etc.
        These are the 'important derived fields' mentioned in the JD.
        """
        matches = self.get_team_recent_results(team_name, limit=20)
        if not matches:
            return {}

        wins = draws = losses = goals_for = goals_against = 0

        for m in matches:
            is_home = m.get("home_team") == team_name
            hs = m.get("home_score") or 0
            aws = m.get("away_score") or 0

            if is_home:
                goals_for += hs
                goals_against += aws
                result = m.get("result")
                if result == "HOME_WIN":   wins += 1
                elif result == "DRAW":     draws += 1
                else:                      losses += 1
            else:
                goals_for += aws
                goals_against += hs
                result = m.get("result")
                if result == "AWAY_WIN":   wins += 1
                elif result == "DRAW":     draws += 1
                else:                      losses += 1

        total = wins + draws + losses or 1
        return {
            "team":           team_name,
            "matches_played": total,
            "wins":           wins,
            "draws":          draws,
            "losses":         losses,
            "win_rate":       round(wins / total, 3),
            "goals_for":      goals_for,
            "goals_against":  goals_against,
            "goal_diff":      goals_for - goals_against,
            "avg_goals_for":  round(goals_for / total, 2),
        }

    def close(self):
        self.client.close()
        logger.info("MongoDB connection closed")
