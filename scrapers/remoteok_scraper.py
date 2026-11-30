"""RemoteOK public JSON API scraper (no login or browser required)."""

from __future__ import annotations

import re
from typing import Any, Dict, List

import requests
from bs4 import BeautifulSoup

from scrapers.base_scraper import BaseScraper, DEFAULT_HEADERS


class RemoteOKScraper(BaseScraper):
    """Consumes the RemoteOK public JSON feed at https://remoteok.com/api."""

    portal_name = "remoteok"
    API_URL = "https://remoteok.com/api"

    def _clean_html(self, raw_html: str) -> str:
        if not raw_html:
            return ""
        soup = BeautifulSoup(raw_html, "html.parser")
        return re.sub(r"\s+", " ", soup.get_text(" ")).strip()

    def _scrape_portal(self, max_jobs: int = 40) -> List[Dict[str, Any]]:
        response = requests.get(self.API_URL, headers=DEFAULT_HEADERS, timeout=20)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, list):
            return []

        results: List[Dict[str, Any]] = []
        # First item in RemoteOK API is typically legal/metadata notice
        for item in payload:
            if not isinstance(item, dict) or not item.get("position"):
                continue

            title = str(item.get("position", "")).strip()
            company = str(item.get("company", "Unknown")).strip()
            tags = [str(t).lower() for t in (item.get("tags") or []) if t]
            description = self._clean_html(str(item.get("description", "")))
            searchable = f"{title} {' '.join(tags)} {description}".lower()

            if self.keywords and not any(kw in searchable for kw in self.keywords):
                continue

            job_url = str(item.get("url") or item.get("apply_url") or "")
            if job_url and not job_url.startswith("http"):
                job_url = f"https://remoteok.com{job_url}"

            location = str(item.get("location") or "Remote").strip() or "Remote"
            salary_min = item.get("salary_min")
            salary_max = item.get("salary_max")
            salary = f"${salary_min}-${salary_max}" if salary_min and salary_max else ""

            results.append(
                self.build_job(
                    job_url=job_url,
                    apply_url=str(item.get("apply_url") or job_url),
                    job_title=title,
                    company=company,
                    location=location,
                    job_description=description or f"Tags: {', '.join(tags)}",
                    tags=tags,
                    salary=salary,
                    supports_auto_apply=False,
                )
            )
            if len(results) >= max_jobs:
                break

        return results


if __name__ == "__main__":
    scraper = RemoteOKScraper(keywords=["python", "ai", "ml", "backend"])
    listings = scraper.scrape(max_jobs=5)
    for job in listings:
        print(f"[{job['portal']}] {job['job_title']} @ {job['company']} -> {job['job_url']}")
