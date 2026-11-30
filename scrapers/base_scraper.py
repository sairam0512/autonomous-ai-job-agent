"""Base scraper contract and standardized job dictionary builder."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List

from database.db_manager import compute_job_hash
from logger import get_logger

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
    "Accept-Language": "en-US,en;q=0.9",
}


class BaseScraper(ABC):
    """Abstract base class for all portal scrapers.

    Every concrete scraper must implement `_scrape_portal()`. The public `scrape()`
    method wraps execution in a strict exception boundary so a single portal failure
    can never crash the pipeline.
    """

    portal_name: str = "base"

    def __init__(self, keywords: List[str] | None = None, locations: List[str] | None = None) -> None:
        self.keywords = [k.lower().strip() for k in (keywords or []) if k.strip()]
        self.locations = [loc.lower().strip() for loc in (locations or []) if loc.strip()]
        self.logger = get_logger(f"scrapers.{self.portal_name}")

    def build_job(
        self,
        job_url: str,
        job_title: str,
        company: str,
        location: str = "Remote",
        job_description: str = "",
        tags: List[str] | None = None,
        salary: str = "",
        apply_url: str = "",
        supports_auto_apply: bool = False,
    ) -> Dict[str, Any]:
        """Return a normalized job listing dictionary."""
        clean_url = (job_url or "").strip()
        return {
            "job_hash": compute_job_hash(clean_url),
            "job_url": clean_url,
            "apply_url": (apply_url or clean_url).strip(),
            "job_title": (job_title or "Untitled Role").strip(),
            "company": (company or "Unknown Company").strip(),
            "location": (location or "Remote").strip(),
            "portal": self.portal_name,
            "job_description": (job_description or "").strip()[:4000],
            "tags": tags or [],
            "salary": salary,
            "supports_auto_apply": supports_auto_apply,
        }

    def scrape(self, max_jobs: int = 40) -> List[Dict[str, Any]]:
        """Run the scraper with fault isolation."""
        try:
            self.logger.info("Starting scrape on portal '%s' (limit=%d)", self.portal_name, max_jobs)
            jobs = self._scrape_portal(max_jobs=max_jobs)
            valid_jobs = [j for j in jobs if j.get("job_url") and j.get("job_title")]
            self.logger.info("Portal '%s' returned %d valid listings", self.portal_name, len(valid_jobs))
            return valid_jobs[:max_jobs]
        except Exception as exc:
            self.logger.error("Portal '%s' failed gracefully: %s", self.portal_name, exc)
            return []

    @abstractmethod
    def _scrape_portal(self, max_jobs: int = 40) -> List[Dict[str, Any]]:
        """Portal-specific scraping implementation."""
