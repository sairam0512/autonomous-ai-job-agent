"""HR email discovery waterfall: Cache -> Apollo/Snov/Tavily -> Pattern -> MX Validation."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import requests

from config import settings
from database.db_manager import DatabaseManager
from logger import get_logger

logger = get_logger("tools.email_finder")

try:
    import dns.resolver  # type: ignore

    HAS_DNSPYTHON = True
except ImportError:
    HAS_DNSPYTHON = False

try:
    from email_validator import EmailNotValidError, validate_email  # type: ignore

    HAS_EMAIL_VALIDATOR = True
except ImportError:
    HAS_EMAIL_VALIDATOR = False

EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
GENERIC_PORTAL_DOMAINS = {
    "remoteok.com",
    "remotive.com",
    "weworkremotely.com",
    "internshala.com",
    "linkedin.com",
    "naukri.com",
    "wellfound.com",
    "indeed.com",
    "greenhouse.io",
    "lever.co",
}


class HREmailFinder:
    """Discovers and validates recruiter/HR email addresses via a multi-stage waterfall."""

    HR_PREFIXES = ("careers", "hr", "talent", "recruiting", "jobs", "hiring")

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def infer_company_domain(self, company: str, job_url: str = "") -> str:
        """Infer a clean company domain from job URL (if direct) or company name."""
        if job_url:
            host = urlparse(job_url).netloc.lower().replace("www.", "")
            if host and not any(host.endswith(p) for p in GENERIC_PORTAL_DOMAINS):
                return host

        cleaned = re.sub(
            r"\b(inc|llc|ltd|limited|corp|corporation|pvt|private|technologies|tech|labs|systems|solutions|ai|io)\b",
            "",
            (company or "").lower(),
        )
        slug = re.sub(r"[^a-z0-9]", "", cleaned)
        if not slug:
            slug = re.sub(r"[^a-z0-9]", "", (company or "company").lower()) or "company"
        return f"{slug}.com"

    def validate_format(self, email: str) -> bool:
        """Validate email syntax using email-validator (with regex fallback)."""
        if not email or "@" not in email:
            return False
        if HAS_EMAIL_VALIDATOR:
            try:
                validate_email(email, check_deliverability=False)
                return True
            except EmailNotValidError:
                return False
        return bool(EMAIL_REGEX.fullmatch(email.strip()))

    def check_mx_record(self, domain: str) -> bool:
        """Verify domain has valid DNS MX records using dnspython."""
        if not domain or domain.endswith(".example") or domain.endswith(".invalid"):
            return False
        if not HAS_DNSPYTHON:
            logger.debug("dnspython not installed; skipping live MX lookup for %s", domain)
            return True

        cache_key = f"mx:{domain.lower()}"
        cached = self.db.get_api_cache(cache_key)
        if cached is not None:
            return bool(cached)

        try:
            resolver = dns.resolver.Resolver()
            resolver.lifetime = 4.0
            answers = resolver.resolve(domain, "MX")
            valid = len(answers) > 0
            self.db.set_api_cache(cache_key, valid, ttl_hours=72)
            return valid
        except Exception as exc:
            logger.debug("MX lookup failed for %s: %s", domain, exc)
            self.db.set_api_cache(cache_key, False, ttl_hours=24)
            return False

    def _search_apollo(self, company: str, domain: str) -> Optional[Dict[str, str]]:
        if not settings.apollo_api_key:
            return None
        try:
            resp = requests.post(
                "https://api.apollo.io/v1/mixed_people/search",
                headers={"X-Api-Key": settings.apollo_api_key, "Content-Type": "application/json"},
                json={
                    "q_organization_domains": domain,
                    "person_titles": ["Recruiter", "Talent Acquisition", "HR Manager"],
                    "per_page": 3,
                },
                timeout=12,
            )
            if resp.status_code != 200:
                return None
            for person in resp.json().get("people", []):
                email = (person.get("email") or "").strip().lower()
                if email and self.validate_format(email):
                    return {
                        "hr_email": email,
                        "hr_name": person.get("name") or "",
                        "source": "apollo",
                    }
        except Exception as exc:
            logger.warning("Apollo API lookup failed for %s: %s", domain, exc)
        return None

    def _search_snov(self, domain: str) -> Optional[Dict[str, str]]:
        if not (settings.snov_client_id and settings.snov_client_secret):
            return None
        try:
            token_resp = requests.post(
                "https://api.snov.io/v1/oauth/access_token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": settings.snov_client_id,
                    "client_secret": settings.snov_client_secret,
                },
                timeout=10,
            )
            token = token_resp.json().get("access_token")
            if not token:
                return None
            resp = requests.get(
                "https://api.snov.io/v2/domain-emails-with-info",
                params={"domain": domain, "type": "all", "limit": 5, "access_token": token},
                timeout=12,
            )
            for item in resp.json().get("emails", []):
                email = (item.get("email") or "").strip().lower()
                if email and self.validate_format(email):
                    return {
                        "hr_email": email,
                        "hr_name": f"{item.get('firstName', '')} {item.get('lastName', '')}".strip(),
                        "source": "snov",
                    }
        except Exception as exc:
            logger.warning("Snov.io lookup failed for %s: %s", domain, exc)
        return None

    def _extract_from_description(self, description: str) -> Optional[str]:
        if not description:
            return None
        for match in EMAIL_REGEX.findall(description):
            lower = match.lower()
            if not any(bad in lower for bad in ("noreply", "no-reply", "example.com", "support@remoteok")):
                if self.validate_format(lower):
                    return lower
        return None

    def discover_hr_email(
        self,
        company: str,
        job_url: str = "",
        job_description: str = "",
        dry_run: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Run full waterfall: Description -> SQLite Cache -> Apollo -> Snov -> Pattern + MX."""
        domain = self.infer_company_domain(company, job_url)

        # 0. Direct email inside job description
        desc_email = self._extract_from_description(job_description)
        if desc_email:
            desc_domain = desc_email.split("@", 1)[1]
            verified = 1 if (dry_run or self.check_mx_record(desc_domain)) else 0
            self.db.upsert_hr_contact(company, desc_domain, desc_email, source="description", verified=verified)
            return {
                "company": company,
                "company_domain": desc_domain,
                "hr_email": desc_email,
                "hr_name": "",
                "source": "description",
                "verified": bool(verified),
            }

        # 1. SQLite cache
        cached = self.db.get_cached_hr_contacts(domain)
        if cached:
            best = cached[0]
            logger.debug("Using cached HR email %s for %s", best["hr_email"], company)
            return {
                "company": company,
                "company_domain": best["company_domain"],
                "hr_email": best["hr_email"],
                "hr_name": best.get("hr_name", ""),
                "source": f"cache:{best.get('source', 'db')}",
                "verified": bool(best.get("verified", 0)),
            }

        # 2. API waterfall: Apollo -> Snov
        for finder_fn in (lambda: self._search_apollo(company, domain), lambda: self._search_snov(domain)):
            found = finder_fn()
            if found:
                mx_ok = True if dry_run else self.check_mx_record(domain)
                self.db.upsert_hr_contact(
                    company=company,
                    company_domain=domain,
                    hr_email=found["hr_email"],
                    source=found["source"],
                    hr_name=found.get("hr_name", ""),
                    verified=1 if mx_ok else 0,
                )
                return {
                    "company": company,
                    "company_domain": domain,
                    "hr_email": found["hr_email"],
                    "hr_name": found.get("hr_name", ""),
                    "source": found["source"],
                    "verified": mx_ok,
                }

        # 3. Pattern generation + MX validation
        mx_valid = self.check_mx_record(domain)
        candidate_email = f"{self.HR_PREFIXES[0]}@{domain}"
        if not self.validate_format(candidate_email):
            return None

        self.db.upsert_hr_contact(
            company=company,
            company_domain=domain,
            hr_email=candidate_email,
            source="pattern",
            verified=1 if mx_valid else 0,
        )

        # In live mode require MX validity; in dry-run return simulated pattern so logic is demonstrable
        if not mx_valid and not dry_run:
            logger.info("Skipping %s — no valid MX records found for domain %s", candidate_email, domain)
            return None

        return {
            "company": company,
            "company_domain": domain,
            "hr_email": candidate_email,
            "hr_name": "",
            "source": "pattern",
            "verified": mx_valid,
        }
