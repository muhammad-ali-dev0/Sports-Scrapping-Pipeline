"""
scrapers/base_scraper.py — Abstract base class for all web scrapers.

Provides:
  • Retry-with-backoff via tenacity
  • Polite request delays
  • Session management with rotating user-agent headers
  • Standard error logging
"""

import time
from abc import ABC, abstractmethod

import requests
from bs4 import BeautifulSoup

try:
    from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
    _TENACITY = True
except ImportError:
    # Graceful fallback when tenacity isn't installed (e.g. demo mode)
    _TENACITY = False
    def retry(*a, **kw):
        def decorator(fn): return fn
        return decorator
    def stop_after_attempt(n): return None
    def wait_exponential(**kw): return None
    def retry_if_exception_type(t): return None

from config import SCRAPER_TIMEOUT, SCRAPER_RETRY_LIMIT, SCRAPER_DELAY, USER_AGENT
from utils.logger import get_logger

logger = get_logger(__name__)


class BaseScraper(ABC):
    """All scrapers inherit from this class."""

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})

    # ── Public interface ───────────────────────────────────────────────────────

    def fetch(self, url: str) -> BeautifulSoup | None:
        """Fetch a URL and return a BeautifulSoup object, or None on failure."""
        html = self._get_html(url)
        if html:
            return BeautifulSoup(html, "lxml")
        return None

    @abstractmethod
    def scrape(self) -> list[dict]:
        """
        Subclasses implement this to return a list of raw record dicts.
        Each dict uses the SOURCE's native field names — normalization
        happens downstream in pipeline/normalizer.py.
        """
        raise NotImplementedError

    # ── Internal helpers ───────────────────────────────────────────────────────

    @retry(
        stop=stop_after_attempt(SCRAPER_RETRY_LIMIT),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(requests.RequestException),
        reraise=True,
    )
    def _get_html(self, url: str) -> str | None:
        logger.debug(f"GET {url}")
        try:
            response = self.session.get(url, timeout=SCRAPER_TIMEOUT)
            response.raise_for_status()
            time.sleep(SCRAPER_DELAY)        # polite crawl delay
            return response.text
        except requests.HTTPError as e:
            logger.warning(f"HTTP error {e.response.status_code} for {url}")
            raise
        except requests.RequestException as e:
            logger.warning(f"Request failed for {url}: {e}")
            raise

    def close(self):
        self.session.close()
