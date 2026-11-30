"""WeWorkRemotely static HTML + RSS scraper using requests & BeautifulSoup4."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List

import requests
from bs4 import BeautifulSoup

from scrapers.base_scraper import BaseScraper, DEFAULT_HEADERS


class WeWorkRemotelyScraper(BaseScraper):
    """Scrapes WeWorkRemotely programming & data jobs using BeautifulSoup4."""

    portal_name = "weworkremotely"
    HTML_URL = "https://weworkremotely.com/categories/remote-programming-jobs"
    RSS_URL = "https://weworkremotely.com/categories/remote-programming-jobs.rss"

    def _scrape_html(self, max_jobs: int) -> List[Dict[str, Any]]:
        resp = requests.get(self.HTML_URL, headers=DEFAULT_HEADERS, timeout=20)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        results: List[Dict[str, Any]] = []

        for li in soup.select("section.jobs li:not(.view-all)"):
            link_tag = li.select_one("a[href*='/remote-jobs/']")
            if not link_tag:
                continue
            href = link_tag.get("href", "")
            job_url = f"https://weworkremotely.com{href}" if href.startswith("/") else href
            title_el = li.select_one(".title, .new-listing__header__title")
            company_el = li.select_one(".company, .new-listing__company-name")
            region_el = li.select_one(".region, .new-listing__company-headquarters")

            title = title_el.get_text(strip=True) if title_el else link_tag.get_text(" ", strip=True)
            company = company_el.get_text(strip=True) if company_el else "Unknown Company"
            location = region_el.get_text(strip=True) if region_el else "Remote"

            searchable = f"{title} {company} {location}".lower()
            if self.keywords and not any(kw in searchable for kw in self.keywords):
                continue

            results.append(
                self.build_job(
                    job_url=job_url,
                    job_title=title,
                    company=company,
                    location=location,
                    job_description=f"{title} at {company} ({location}) via WeWorkRemotely.",
                    supports_auto_apply=False,
                )
            )
            if len(results) >= max_jobs:
                break
        return results

    def _scrape_rss(self, max_jobs: int) -> List[Dict[str, Any]]:
        resp = requests.get(self.RSS_URL, headers=DEFAULT_HEADERS, timeout=20)
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
        results: List[Dict[str, Any]] = []

        for item in root.findall(".//item"):
            raw_title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            desc_html = item.findtext("description") or ""
            description = re.sub(r"\s+", " ", BeautifulSoup(desc_html, "html.parser").get_text(" ")).strip()

            if ":" in raw_title:
                company, title = [part.strip() for part in raw_title.split(":", 1)]
            else:
                company, title = "Unknown Company", raw_title

            searchable = f"{title} {company} {description}".lower()
            if self.keywords and not any(kw in searchable for kw in self.keywords):
                continue

            results.append(
                self.build_job(
                    job_url=link,
                    job_title=title,
                    company=company,
                    location="Remote",
                    job_description=description,
                    supports_auto_apply=False,
                )
            )
            if len(results) >= max_jobs:
                break
        return results

    def _scrape_portal(self, max_jobs: int = 40) -> List[Dict[str, Any]]:
        try:
            jobs = self._scrape_html(max_jobs=max_jobs)
            if jobs:
                return jobs
        except Exception as exc:
            self.logger.warning("WeWorkRemotely HTML parse failed (%s); falling back to RSS", exc)
        return self._scrape_rss(max_jobs=max_jobs)


if __name__ == "__main__":
    scraper = WeWorkRemotelyScraper(keywords=["python", "ai", "ml", "backend"])
    for j in scraper.scrape(max_jobs=5):
        print(f"[{j['portal']}] {j['job_title']} @ {j['company']}")
