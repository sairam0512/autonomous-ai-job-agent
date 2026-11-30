"""Remotive public JSON API scraper for remote software & AI jobs."""

from __future__ import annotations

import re
from typing import Any, Dict, List

import requests
from bs4 import BeautifulSoup

from scrapers.base_scraper import BaseScraper, DEFAULT_HEADERS


class RemotiveScraper(BaseScraper):
    """Consumes the Remotive public API at https://remotive.com/api/remote-jobs."""

    portal_name = "remotive"
    API_URL = "https://remotive.com/api/remote-jobs"

    def _clean_html(self, raw_html: str) -> str:
        if not raw_html:
            return ""
        soup = BeautifulSoup(raw_html, "html.parser")
        return re.sub(r"\s+", " ", soup.get_text(" ")).strip()

    def _scrape_portal(self, max_jobs: int = 40) -> List[Dict[str, Any]]:
        params = {"category": "software-dev", "limit": max(max_jobs * 2, 50)}
        response = requests.get(self.API_URL, params=params, headers=DEFAULT_HEADERS, timeout=20)
        response.raise_for_status()
        payload = response.json()
        jobs_raw = payload.get("jobs", []) if isinstance(payload, dict) else []

        results: List[Dict[str, Any]] = []
        for item in jobs_raw:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title", "")).strip()
            company = str(item.get("company_name", "Unknown")).strip()
            tags = [str(t).lower() for t in (item.get("tags") or []) if t]
            description = self._clean_html(str(item.get("description", "")))
            searchable = f"{title} {' '.join(tags)} {description}".lower()

            if self.keywords and not any(kw in searchable for kw in self.keywords):
                continue

            results.append(
                self.build_job(
                    job_url=str(item.get("url", "")),
                    job_title=title,
                    company=company,
                    location=str(item.get("candidate_required_location") or "Remote"),
                    job_description=description,
                    tags=tags,
                    salary=str(item.get("salary") or ""),
                    supports_auto_apply=False,
                )
            )
            if len(results) >= max_jobs:
                break

        return results


if __name__ == "__main__":
    scraper = RemotiveScraper(keywords=["python", "ai", "data", "backend"])
    for j in scraper.scrape(max_jobs=5):
        print(f"[{j['portal']}] {j['job_title']} @ {j['company']}")
