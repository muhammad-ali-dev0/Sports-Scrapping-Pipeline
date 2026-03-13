"""
scrapers/flashscore_scraper.py — Example scraper for a sports results site.

NOTE: This scraper targets a MOCK / local HTML fixture for demonstration.
In production it would target the live site. The structure shows exactly
how the pipeline handles a real scraper: parse → raw dict → normalize downstream.

Raw field names intentionally differ from the DB schema to demonstrate
the normalization layer.
"""

from scrapers.base_scraper import BaseScraper
from utils.logger import get_logger

logger = get_logger(__name__)

# --- Simulated raw HTML pages (replaces live network calls in this demo) ------
MOCK_HTML_PAGES = [
    """
    <html><body>
      <div class="event__match">
        <div class="event__participant event__participant--home">Man City</div>
        <div class="event__participant event__participant--away">Arsenal</div>
        <div class="event__score event__score--home">3</div>
        <div class="event__score event__score--away">1</div>
        <div class="event__time">45'</div>
        <div class="event__stage">Premier League</div>
        <div class="event__id">fs_epl_20240312_001</div>
      </div>
      <div class="event__match">
        <div class="event__participant event__participant--home">Liverpool</div>
        <div class="event__participant event__participant--away">Chelsea</div>
        <div class="event__score event__score--home">2</div>
        <div class="event__score event__score--away">2</div>
        <div class="event__time">FT</div>
        <div class="event__stage">Premier League</div>
        <div class="event__id">fs_epl_20240312_002</div>
      </div>
    </body></html>
    """,
    """
    <html><body>
      <div class="event__match">
        <div class="event__participant event__participant--home">Real Madrid</div>
        <div class="event__participant event__participant--away">Barcelona</div>
        <div class="event__score event__score--home">2</div>
        <div class="event__score event__score--away">0</div>
        <div class="event__time">FT</div>
        <div class="event__stage">La Liga</div>
        <div class="event__id">fs_lla_20240312_001</div>
      </div>
    </body></html>
    """,
]


class FlashscoreScraper(BaseScraper):
    """
    Scrapes live/recent match scores.

    Returns raw dicts using Flashscore's own field naming convention.
    The normalization layer maps these to our unified DB schema.
    """

    SOURCE_NAME = "flashscore"

    def scrape(self) -> list[dict]:
        """
        In production: iterates over target URLs.
        In demo mode:  parses MOCK_HTML_PAGES directly.
        """
        results = []
        for page_html in MOCK_HTML_PAGES:
            records = self._parse_page(page_html)
            results.extend(records)
            logger.info(f"[{self.SOURCE_NAME}] Parsed {len(records)} matches from page")

        logger.info(f"[{self.SOURCE_NAME}] Total raw records: {len(results)}")
        return results

    # ── Private parsing helpers ────────────────────────────────────────────────

    def _parse_page(self, html: str) -> list[dict]:
        """Parse a single results page and return raw match dicts."""
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "lxml")
        records = []

        for match_div in soup.select("div.event__match"):
            try:
                record = self._parse_match(match_div)
                records.append(record)
            except Exception as e:
                logger.warning(f"[{self.SOURCE_NAME}] Skipping malformed match block: {e}")

        return records

    def _parse_match(self, match_div) -> dict:
        """
        Extract raw fields from a single match block.
        Field names mirror the source HTML — NOT our DB schema.
        """
        home_team  = match_div.select_one(".event__participant--home").get_text(strip=True)
        away_team  = match_div.select_one(".event__participant--away").get_text(strip=True)
        home_score = match_div.select_one(".event__score--home").get_text(strip=True)
        away_score = match_div.select_one(".event__score--away").get_text(strip=True)
        time_str   = match_div.select_one(".event__time").get_text(strip=True)
        competition = match_div.select_one(".event__stage").get_text(strip=True)
        source_id  = match_div.select_one(".event__id").get_text(strip=True)

        return {
            # ← these are FlashScore-native names, NOT our schema names
            "source":           self.SOURCE_NAME,
            "source_match_id":  source_id,
            "home_participant": home_team,
            "away_participant": away_team,
            "score_home":       home_score,
            "score_away":       away_score,
            "match_time":       time_str,
            "competition_name": competition,
            "status":           "FT" if time_str == "FT" else "LIVE",
        }
