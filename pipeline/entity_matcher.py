"""
pipeline/entity_matcher.py — Fuzzy entity matching across multiple data sources.

Problem: "Man City" (Flashscore) and "Manchester City" (TheSportsDB) are the
same team, but different strings. This module resolves them to a single
canonical entity stored in MongoDB.

Uses RapidFuzz for fast Levenshtein-based similarity scoring.
"""

from __future__ import annotations

from rapidfuzz import fuzz, process

from config import ENTITY_MATCH_THRESHOLD
from utils.logger import get_logger

logger = get_logger(__name__)


# ── Known aliases (seed this from your DB over time) ──────────────────────────
# Maps every known alias → canonical team name in the DB.
# In production this dict is loaded from a MongoDB 'team_aliases' collection.
TEAM_ALIAS_MAP: dict[str, str] = {
    # English football
    "man city":            "Manchester City",
    "manchester city":     "Manchester City",
    "man utd":             "Manchester United",
    "manchester united":   "Manchester United",
    "arsenal fc":          "Arsenal",
    "arsenal":             "Arsenal",
    "chelsea fc":          "Chelsea",
    "chelsea":             "Chelsea",
    "liverpool fc":        "Liverpool",
    "liverpool":           "Liverpool",
    "spurs":               "Tottenham Hotspur",
    "tottenham":           "Tottenham Hotspur",
    "tottenham hotspur":   "Tottenham Hotspur",
    # Spanish football
    "real madrid cf":      "Real Madrid",
    "real madrid":         "Real Madrid",
    "fc barcelona":        "Barcelona",
    "barcelona":           "Barcelona",
    "atletico madrid":     "Atletico Madrid",
    "atl. madrid":         "Atletico Madrid",
}


class EntityMatcher:
    """
    Resolves team/player names from any source to canonical DB entities.

    Matching strategy (in priority order):
      1. Exact match in alias map (fastest)
      2. Fuzzy match against alias map keys with RapidFuzz (handles typos)
      3. Return the original name with a warning (never silently drops data)
    """

    def __init__(self, alias_map: dict[str, str] = None):
        self._aliases = {k.lower(): v for k, v in (alias_map or TEAM_ALIAS_MAP).items()}
        self._alias_keys = list(self._aliases.keys())

    def resolve_team(self, raw_name: str) -> tuple[str, float]:
        """
        Returns (canonical_name, confidence_score).
        confidence_score is 100.0 for exact matches, 0–100 for fuzzy matches.
        """
        if not raw_name:
            return raw_name, 0.0

        lookup = raw_name.strip().lower()

        # 1. Exact alias hit
        if lookup in self._aliases:
            canonical = self._aliases[lookup]
            logger.debug(f"Exact match: '{raw_name}' → '{canonical}'")
            return canonical, 100.0

        # 2. Fuzzy match
        best_match = process.extractOne(
            lookup,
            self._aliases.keys(),
            scorer=fuzz.token_sort_ratio,
        )

        if best_match:
            matched_key, score, _ = best_match
            if score >= ENTITY_MATCH_THRESHOLD:
                canonical = self._aliases[matched_key]
                logger.debug(f"Fuzzy match ({score:.0f}%): '{raw_name}' → '{canonical}'")
                return canonical, float(score)

        # 3. No match — return as-is so we never lose data
        logger.warning(
            f"No entity match for '{raw_name}' (best score: "
            f"{best_match[1]:.0f}% < threshold {ENTITY_MATCH_THRESHOLD})"
        )
        return raw_name, best_match[1] if best_match else 0.0

    def resolve_match_teams(self, doc: dict) -> dict:
        """
        Resolve both home_team and away_team in a normalized match document.
        Adds _match_confidence fields for QA monitoring.
        """
        if "home_team" in doc and doc["home_team"]:
            canonical, score = self.resolve_team(doc["home_team"])
            doc["home_team"] = canonical
            doc["home_team_match_score"] = score

        if "away_team" in doc and doc["away_team"]:
            canonical, score = self.resolve_team(doc["away_team"])
            doc["away_team"] = canonical
            doc["away_team_match_score"] = score

        return doc

    def add_alias(self, raw_name: str, canonical_name: str):
        """Dynamically add a new alias (e.g. from operator feedback)."""
        key = raw_name.strip().lower()
        self._aliases[key] = canonical_name
        self._alias_keys.append(key)
        logger.info(f"Added alias: '{raw_name}' → '{canonical_name}'")


# ── Batch helper ───────────────────────────────────────────────────────────────

def resolve_entities_batch(docs: list[dict], matcher: EntityMatcher = None) -> list[dict]:
    """Apply entity resolution to a list of normalized match documents."""
    if matcher is None:
        matcher = EntityMatcher()
    return [matcher.resolve_match_teams(doc) for doc in docs]
