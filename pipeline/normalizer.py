"""
pipeline/normalizer.py — Maps raw records from any source to the unified DB schema.

This is the core of the "field mapping" requirement.  Each data source uses
different field names; this layer translates everything into a single canonical
structure so the application never sees source-specific quirks.

Adding a new source = add one FieldMap entry. Nothing else changes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from utils.logger import get_logger

logger = get_logger(__name__)


# ── Canonical DB schema ────────────────────────────────────────────────────────
# These are the ONLY field names stored in MongoDB.

CANONICAL_FIELDS = {
    "source",            # origin of the record
    "source_match_id",   # original ID from the source
    "home_team",         # normalized team name
    "away_team",
    "home_score",        # int or None if not yet played
    "away_score",
    "match_status",      # "LIVE" | "FT" | "NS" (not started)
    "competition",       # league / tournament name
    "match_datetime",    # ISO datetime string (UTC)
    # ── Derived fields (computed here, not from source) ──
    "total_goals",       # home_score + away_score
    "result",            # "HOME_WIN" | "AWAY_WIN" | "DRAW" | None
    "ingested_at",       # pipeline timestamp
}


# ── Source-specific field maps ─────────────────────────────────────────────────

@dataclass
class FieldMap:
    """Maps one source's raw field names → canonical names."""
    source:       str
    mappings:     dict[str, str]                        # raw_key → canonical_key
    transformers: dict[str, Callable[[Any], Any]] = field(default_factory=dict)
    # optional per-field transform functions


# Flashscore scraper field map
FLASHSCORE_MAP = FieldMap(
    source="flashscore",
    mappings={
        "source_match_id":  "source_match_id",
        "home_participant": "home_team",
        "away_participant": "away_team",
        "score_home":       "home_score",
        "score_away":       "away_score",
        "competition_name": "competition",
        "status":           "match_status",
    },
    transformers={
        "home_score": lambda v: _safe_int(v),
        "away_score": lambda v: _safe_int(v),
    },
)

# TheSportsDB API field map
SPORTSDB_MAP = FieldMap(
    source="thesportsdb",
    mappings={
        "idEvent":          "source_match_id",
        "strHomeTeam":      "home_team",
        "strAwayTeam":      "away_team",
        "intHomeScore":     "home_score",
        "intAwayScore":     "away_score",
        "strLeague":        "competition",
        "strStatus":        "match_status",
        "strTimestamp":     "match_datetime",
    },
    transformers={
        "home_score":       lambda v: _safe_int(v),
        "away_score":       lambda v: _safe_int(v),
        "match_status":     lambda v: _normalize_status(v),
        "match_datetime":   lambda v: _normalize_datetime(v),
    },
)

_SOURCE_MAP: dict[str, FieldMap] = {
    m.source: m for m in [FLASHSCORE_MAP, SPORTSDB_MAP]
}


# ── Public API ─────────────────────────────────────────────────────────────────

def normalize(raw: dict) -> dict | None:
    """
    Normalize a single raw record from any source into the canonical schema.
    Returns None if the record cannot be normalized (logged as a warning).
    """
    source = raw.get("source")
    field_map = _SOURCE_MAP.get(source)

    if not field_map:
        logger.warning(f"Unknown source '{source}' — no field map registered")
        return None

    doc: dict[str, Any] = {"source": source}

    for raw_key, canonical_key in field_map.mappings.items():
        value = raw.get(raw_key)
        transformer = field_map.transformers.get(canonical_key)
        if transformer and value is not None:
            try:
                value = transformer(value)
            except Exception as e:
                logger.warning(f"Transform failed for {raw_key}→{canonical_key}: {e}")
                value = None
        doc[canonical_key] = value

    # ── Derived field calculations ─────────────────────────────────────────────
    doc = _compute_derived_fields(doc)

    # Stamp ingestion time
    doc["ingested_at"] = datetime.utcnow().isoformat() + "Z"

    _log_unmapped_keys(raw, field_map, source)
    return doc


def normalize_batch(raw_records: list[dict]) -> list[dict]:
    """Normalize a list of raw records; silently drops records that fail."""
    normalized = []
    for raw in raw_records:
        doc = normalize(raw)
        if doc:
            normalized.append(doc)
    logger.info(f"Normalized {len(normalized)}/{len(raw_records)} records")
    return normalized


# ── Derived field calculations ─────────────────────────────────────────────────

def _compute_derived_fields(doc: dict) -> dict:
    """
    Compute fields that don't exist in any source — they're calculated
    from normalized values. These power the application's analytics features.
    """
    hs = doc.get("home_score")
    aws = doc.get("away_score")

    # total_goals
    if hs is not None and aws is not None:
        doc["total_goals"] = hs + aws
    else:
        doc["total_goals"] = None

    # result
    if hs is not None and aws is not None:
        if hs > aws:
            doc["result"] = "HOME_WIN"
        elif aws > hs:
            doc["result"] = "AWAY_WIN"
        else:
            doc["result"] = "DRAW"
    else:
        doc["result"] = None

    return doc


# ── Private helpers ────────────────────────────────────────────────────────────

def _safe_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _normalize_status(value: str | None) -> str:
    if not value:
        return "NS"
    v = str(value).upper().strip()
    if v in {"FT", "FINISHED", "FULL TIME"}:
        return "FT"
    if v in {"LIVE", "IN PROGRESS", "HT"}:
        return "LIVE"
    return "NS"


def _normalize_datetime(value: str | None) -> str | None:
    if not value:
        return None
    # TheSportsDB returns ISO-ish strings; ensure Z suffix
    v = value.strip()
    if not v.endswith("Z") and "+" not in v:
        v += "Z"
    return v


def _log_unmapped_keys(raw: dict, field_map: FieldMap, source: str):
    """Warn about any raw keys we don't have a mapping for (useful during new integrations)."""
    internal_keys = {"source"}
    unmapped = set(raw.keys()) - set(field_map.mappings.keys()) - internal_keys
    if unmapped:
        logger.debug(f"[{source}] Unmapped raw keys (review for future inclusion): {unmapped}")
