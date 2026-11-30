"""Node 03: Intelligent filter & SHA-256 deduplication engine."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from agent.state import AgentState
from config import settings
from database.db_manager import DatabaseManager, compute_job_hash
from logger import get_logger

logger = get_logger("agent.nodes.filter")

YEARS_SENIOR_PATTERN = re.compile(r"\b([5-9]|1[0-9])\s*\+?\s*(?:years?|yrs?)\b", re.IGNORECASE)


def _contains_keyword(text: str, keywords: List[str]) -> str | None:
    """Return the first keyword matched as a whole word/phrase in text, or None."""
    lowered = text.lower()
    for kw in keywords:
        token = kw.lower().strip()
        if not token:
            continue
        pattern = rf"(?<!\w){re.escape(token)}(?!\w)"
        if re.search(pattern, lowered):
            return token
    return None


def evaluate_job_filters(
    job: Dict[str, Any],
    whitelist: List[str],
    blacklist: List[str],
    senior_keywords: List[str],
) -> Tuple[bool, str]:
    """Return (accepted, reason) after checking blacklist, senior-role exclusion, and whitelist."""
    title = str(job.get("job_title") or "")
    desc = str(job.get("job_description") or "")
    tags = " ".join(str(t) for t in (job.get("tags") or []))
    title_and_tags = f"{title} {tags}"
    full_text = f"{title} {tags} {desc}"

    # 1. Blacklist rejection (check title primarily, and obvious non-tech descriptions)
    bad_title = _contains_keyword(title_and_tags, blacklist)
    if bad_title:
        return False, f"blacklisted keyword in title: '{bad_title}'"

    # 2. Senior role exclusion (title keywords or explicit 5+ years requirement)
    senior_hit = _contains_keyword(title, senior_keywords)
    if senior_hit:
        return False, f"senior role excluded: '{senior_hit}'"
    years_match = YEARS_SENIOR_PATTERN.search(full_text)
    if years_match:
        return False, f"senior experience requirement excluded: '{years_match.group(0)}'"

    # 3. Whitelist check (must match target tech stack)
    if whitelist:
        good_hit = _contains_keyword(full_text, whitelist)
        if not good_hit:
            return False, "no whitelist target-stack match"

    return True, "accepted"


def make_filter_node(db: DatabaseManager):
    """Create Node 03 (`filter`) with SHA-256 deduplication + rule-based filtering."""

    def filter_node(state: AgentState) -> Dict[str, Any]:
        raw_jobs = state.get("raw_jobs") or []
        logger.info("[Node 03: filter] Filtering %d scraped jobs", len(raw_jobs))

        existing_hashes = db.get_existing_job_hashes()
        seen_in_batch: set[str] = set()
        accepted_jobs: List[Dict[str, Any]] = []
        rejected_stats = {"duplicate": 0, "blacklist": 0, "senior": 0, "whitelist": 0}

        for job in raw_jobs:
            url = str(job.get("job_url") or "")
            job_hash = job.get("job_hash") or compute_job_hash(url)
            job["job_hash"] = job_hash

            if job_hash in existing_hashes or job_hash in seen_in_batch:
                rejected_stats["duplicate"] += 1
                continue
            seen_in_batch.add(job_hash)

            ok, reason = evaluate_job_filters(
                job=job,
                whitelist=settings.whitelist_keywords,
                blacklist=settings.blacklist_keywords,
                senior_keywords=settings.senior_exclude_keywords,
            )
            if not ok:
                if "blacklist" in reason:
                    rejected_stats["blacklist"] += 1
                elif "senior" in reason:
                    rejected_stats["senior"] += 1
                else:
                    rejected_stats["whitelist"] += 1
                logger.debug("Rejected '%s' @ %s (%s)", job.get("job_title"), job.get("company"), reason)
                continue

            # Persist newly discovered valid jobs in SQLite immediately for dedup guarantee
            db.insert_job(job)
            accepted_jobs.append(job)

        logger.info(
            "[Node 03: filter] Retained %d new jobs (rejected: dup=%d, blacklist=%d, senior=%d, non-match=%d)",
            len(accepted_jobs),
            rejected_stats["duplicate"],
            rejected_stats["blacklist"],
            rejected_stats["senior"],
            rejected_stats["whitelist"],
        )
        return {
            "new_jobs": accepted_jobs,
            "total_new": len(accepted_jobs),
        }

    return filter_node
