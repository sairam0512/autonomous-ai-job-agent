"""Bonus: Tavily AI search discovery scraper with local SQLite caching."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from config import settings
from database.db_manager import DatabaseManager
from scrapers.base_scraper import BaseScraper

try:
    from tavily import TavilyClient  # type: ignore

    HAS_TAVILY = True
except ImportError:
    HAS_TAVILY = False


class TavilyJobScraper(BaseScraper):
    """Discovers fresher AI/Python job listings via Tavily AI web search."""

    portal_name = "tavily"

    def __init__(
        self,
        keywords: List[str] | None = None,
        locations: List[str] | None = None,
        db: Optional[DatabaseManager] = None,
    ) -> None:
        super().__init__(keywords=keywords, locations=locations)
        self.db = db

    def _extract_company_from_url(self, url: str) -> str:
        host = urlparse(url).netloc.replace("www.", "")
        parts = host.split(".")
        return parts[0].capitalize() if parts else "Unknown Company"

    def _scrape_portal(self, max_jobs: int = 15) -> List[Dict[str, Any]]:
        if not settings.tavily_api_key:
            self.logger.debug("TAVILY_API_KEY not configured; skipping Tavily scraper")
            return []
        if not HAS_TAVILY:
            self.logger.warning("tavily-python package not installed; skipping Tavily scraper")
            return []

        kw_slice = " OR ".join(self.keywords[:3]) if self.keywords else "Python AI ML"
        loc_slice = self.locations[0] if self.locations else "remote"
        query = f"({kw_slice}) junior OR fresher job hiring {loc_slice}"
        cache_key = f"tavily_jobs:{query.lower()}"

        cached = self.db.get_api_cache(cache_key) if self.db else None
        if cached is not None:
            self.logger.info("Loaded %d Tavily results from local 24h cache", len(cached))
            return cached[:max_jobs]

        client = TavilyClient(api_key=settings.tavily_api_key)
        response = client.search(query=query, max_results=min(max_jobs, 10), search_depth="basic")
        results: List[Dict[str, Any]] = []

        for item in response.get("results", []):
            url = str(item.get("url", "")).strip()
            title = str(item.get("title", "")).strip()
            content = re.sub(r"\s+", " ", str(item.get("content", ""))).strip()
            if not url or not title:
                continue

            company = self._extract_company_from_url(url)
            results.append(
                self.build_job(
                    job_url=url,
                    job_title=title[:140],
                    company=company,
                    location=loc_slice.capitalize(),
                    job_description=content,
                    supports_auto_apply=False,
                )
            )

        if self.db and results:
            self.db.set_api_cache(cache_key, results, ttl_hours=24)
        return results[:max_jobs]
