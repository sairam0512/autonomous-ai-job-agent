"""Internshala headless Playwright scraper (with optional stealth & BS4 fallback)."""

from __future__ import annotations

from typing import Any, Dict, List

import requests
from bs4 import BeautifulSoup

from config import settings
from scrapers.base_scraper import BaseScraper, DEFAULT_HEADERS

try:
    from playwright.sync_api import sync_playwright  # type: ignore

    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False

try:
    from playwright_stealth import stealth_sync  # type: ignore

    HAS_STEALTH = True
except ImportError:
    HAS_STEALTH = False


class InternshalaScraper(BaseScraper):
    """Scrapes AI/ML/Python internships & fresher jobs from Internshala using Playwright."""

    portal_name = "internshala"
    TARGET_URLS = [
        "https://internshala.com/internships/artificial-intelligence-ai,machine-learning,python-django-internship/",
        "https://internshala.com/jobs/artificial-intelligence-ai,machine-learning,python-django-jobs/",
    ]

    def _parse_html(self, html: str, max_jobs: int) -> List[Dict[str, Any]]:
        soup = BeautifulSoup(html, "html.parser")
        results: List[Dict[str, Any]] = []

        cards = soup.select(".individual_internship, .internship_meta, div[internshipid]")
        for card in cards:
            title_el = card.select_one(".job-internship-name, .profile h3, h3.job-internship-name a, a.job-title-href")
            company_el = card.select_one(".company-name, .company_name, p.company-name")
            loc_el = card.select_one(".locations, .location_link, #location_names")
            link_el = card.select_one("a.job-title-href, a.view_detail_button, h3 a")

            if not title_el or not link_el:
                continue

            href = link_el.get("href", "")
            job_url = f"https://internshala.com{href}" if href.startswith("/") else href
            title = title_el.get_text(" ", strip=True)
            company = company_el.get_text(" ", strip=True) if company_el else "Internshala Employer"
            location = loc_el.get_text(" ", strip=True) if loc_el else "India / Remote"

            results.append(
                self.build_job(
                    job_url=job_url,
                    job_title=title,
                    company=company,
                    location=location,
                    job_description=f"{title} at {company} ({location}) listed on Internshala.",
                    supports_auto_apply=True,
                )
            )
            if len(results) >= max_jobs:
                break
        return results

    def _scrape_with_playwright(self, max_jobs: int) -> List[Dict[str, Any]]:
        all_jobs: List[Dict[str, Any]] = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(user_agent=DEFAULT_HEADERS["User-Agent"])
            page = context.new_page()
            if settings.use_playwright_stealth and HAS_STEALTH:
                stealth_sync(page)
                self.logger.debug("Playwright stealth mode enabled for Internshala")

            for url in self.TARGET_URLS:
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=25000)
                    page.wait_for_timeout(1500)
                    html = page.content()
                    all_jobs.extend(self._parse_html(html, max_jobs=max_jobs - len(all_jobs)))
                    if len(all_jobs) >= max_jobs:
                        break
                except Exception as exc:
                    self.logger.warning("Playwright failed on %s: %s", url, exc)

            browser.close()
        return all_jobs

    def _scrape_with_requests(self, max_jobs: int) -> List[Dict[str, Any]]:
        all_jobs: List[Dict[str, Any]] = []
        for url in self.TARGET_URLS:
            try:
                resp = requests.get(url, headers=DEFAULT_HEADERS, timeout=20)
                resp.raise_for_status()
                all_jobs.extend(self._parse_html(resp.text, max_jobs=max_jobs - len(all_jobs)))
                if len(all_jobs) >= max_jobs:
                    break
            except Exception as exc:
                self.logger.warning("Requests fallback failed on %s: %s", url, exc)
        return all_jobs

    def _scrape_portal(self, max_jobs: int = 40) -> List[Dict[str, Any]]:
        if HAS_PLAYWRIGHT:
            try:
                jobs = self._scrape_with_playwright(max_jobs=max_jobs)
                if jobs:
                    return jobs
            except Exception as exc:
                self.logger.warning("Playwright launch failed (%s); falling back to requests+BS4", exc)
        else:
            self.logger.info("Playwright not installed; using requests+BeautifulSoup fallback for Internshala")
        return self._scrape_with_requests(max_jobs=max_jobs)


if __name__ == "__main__":
    scraper = InternshalaScraper(keywords=["python", "ai", "ml"])
    for j in scraper.scrape(max_jobs=5):
        print(f"[{j['portal']}] {j['job_title']} @ {j['company']}")
