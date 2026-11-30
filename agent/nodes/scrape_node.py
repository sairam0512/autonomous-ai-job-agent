"""Node 02: Multi-portal job scraper orchestration node."""

from __future__ import annotations

from typing import Any, Dict, List

from agent.state import AgentState
from config import settings
from database.db_manager import DatabaseManager
from logger import get_logger
from scrapers import (
    InternshalaScraper,
    RemoteOKScraper,
    RemotiveScraper,
    TavilyJobScraper,
    WeWorkRemotelyScraper,
    get_demo_jobs,
)

logger = get_logger("agent.nodes.scrape")


def make_scrape_node(db: DatabaseManager):
    """Create Node 02 (`scrape`) that runs all configured portal scrapers safely."""

    def scrape_node(state: AgentState) -> Dict[str, Any]:
        logger.info("[Node 02: scrape] Running multi-portal job scrapers")

        if state.get("demo_mode", False):
            demo_jobs = get_demo_jobs()
            logger.info("[Node 02: scrape] Demo mode active — loaded %d realistic sample listings", len(demo_jobs))
            return {"raw_jobs": demo_jobs, "total_scraped": len(demo_jobs)}

        scrapers = [
            RemoteOKScraper(keywords=settings.search_keywords, locations=settings.search_locations),
            RemotiveScraper(keywords=settings.search_keywords, locations=settings.search_locations),
            WeWorkRemotelyScraper(keywords=settings.search_keywords, locations=settings.search_locations),
            InternshalaScraper(keywords=settings.search_keywords, locations=settings.search_locations),
            TavilyJobScraper(keywords=settings.search_keywords, locations=settings.search_locations, db=db),
        ]

        all_jobs: List[Dict[str, Any]] = []
        errors = list(state.get("errors") or [])

        for scraper in scrapers:
            try:
                listings = scraper.scrape(max_jobs=25)
                all_jobs.extend(listings)
            except Exception as exc:
                msg = f"Scraper '{scraper.portal_name}' raised unexpected error: {exc}"
                logger.error(msg)
                errors.append(msg)

        logger.info("[Node 02: scrape] Total scraped across all portals: %d", len(all_jobs))
        return {
            "raw_jobs": all_jobs,
            "total_scraped": len(all_jobs),
            "errors": errors,
        }

    return scrape_node
