"""
api_clients/sportsdb_client.py — Client for TheSportsDB free public API.

Demonstrates the pattern of transitioning from scrapers to structured APIs:
• Clean field access via JSON (no HTML parsing)
• Automatic retry via tenacity
• Returns raw API dicts — normalization is handled downstream

API docs: https://www.thesportsdb.com/api.php
"""

import requests
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from config import SPORTSDB_BASE_URL, SCRAPER_RETRY_LIMIT, SCRAPER_TIMEOUT
from utils.logger import get_logger

logger = get_logger(__name__)

SOURCE_NAME = "thesportsdb"


class SportsDBClient:
    """
    Wrapper around TheSportsDB API.
    All methods return raw API dicts; field mapping happens in normalizer.py.
    """

    def __init__(self):
        self.base = SPORTSDB_BASE_URL
        self.session = requests.Session()

    # ── Public methods ─────────────────────────────────────────────────────────

    def get_live_scores(self) -> list[dict]:
        """Fetch all currently live events (free tier returns demo data)."""
        data = self._get("/livescore.php")
        events = data.get("events") or []
        logger.info(f"[{SOURCE_NAME}] Live scores fetched: {len(events)} events")
        return self._tag_source(events)

    def get_fixtures_by_league(self, league_id: str, season: str) -> list[dict]:
        """Fetch all fixtures for a league/season."""
        data = self._get(f"/eventsseason.php", params={"id": league_id, "s": season})
        events = data.get("events") or []
        logger.info(f"[{SOURCE_NAME}] Fixtures for league {league_id}: {len(events)}")
        return self._tag_source(events)

    def get_team_details(self, team_name: str) -> dict | None:
        """Look up a team by name — used during entity matching."""
        data = self._get("/searchteams.php", params={"t": team_name})
        teams = data.get("teams") or []
        return teams[0] if teams else None

    def get_recent_results(self, team_id: str) -> list[dict]:
        """Last 5 events for a team — used to compute derived stats."""
        data = self._get(f"/eventslast.php", params={"id": team_id})
        events = data.get("results") or []
        return self._tag_source(events)

    # ── Internal helpers ───────────────────────────────────────────────────────

    @retry(
        stop=stop_after_attempt(SCRAPER_RETRY_LIMIT),
        wait=wait_exponential(multiplier=1, min=2, max=8),
        retry=retry_if_exception_type(requests.RequestException),
    )
    def _get(self, endpoint: str, params: dict = None) -> dict:
        url = f"{self.base}{endpoint}"
        try:
            resp = self.session.get(url, params=params, timeout=SCRAPER_TIMEOUT)
            resp.raise_for_status()
            return resp.json()
        except requests.HTTPError as e:
            logger.error(f"[{SOURCE_NAME}] HTTP {e.response.status_code} — {url}")
            raise
        except requests.RequestException as e:
            logger.error(f"[{SOURCE_NAME}] Request error — {url}: {e}")
            raise
        except ValueError:
            logger.error(f"[{SOURCE_NAME}] Invalid JSON response from {url}")
            return {}

    @staticmethod
    def _tag_source(records: list[dict]) -> list[dict]:
        """Tag every record with its source so the normalizer knows the mapping."""
        for r in records:
            r["source"] = SOURCE_NAME
        return records

    def close(self):
        self.session.close()
