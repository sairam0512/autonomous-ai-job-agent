"""Node 05: Automated application engine with Playwright auto-apply & cold-email routing."""

from __future__ import annotations

import random
import time
from typing import Any, Dict, List

from agent.state import AgentState
from config import settings
from database.db_manager import DatabaseManager
from logger import get_logger

logger = get_logger("agent.nodes.apply")

AUTO_APPLY_PORTALS = {"internshala"}

try:
    from playwright.sync_api import sync_playwright  # type: ignore

    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False


def _attempt_playwright_apply(job: Dict[str, Any], user_profile: Dict[str, Any]) -> tuple[str, str]:
    """Attempt browser-based auto-apply for supported portals with human-like delays."""
    if not HAS_PLAYWRIGHT:
        return "manual_required", "Playwright not installed — routed to cold email fallback"

    if not (settings.internshala_email and settings.internshala_password):
        return "manual_required", "Portal credentials not configured — routed to cold email fallback"

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context()
            page = context.new_page()
            page.goto(job["apply_url"], wait_until="domcontentloaded", timeout=25000)
            time.sleep(random.uniform(1.5, 3.5))

            # Inspect for common Apply CTA buttons
            apply_btn = page.locator("button:has-text('Apply now'), a:has-text('Apply now'), #easy_apply_button").first
            if apply_btn.count() == 0:
                browser.close()
                return "manual_required", "Auto-apply CTA not found on page — routed to cold email"

            # Fill cover note if textarea is present
            cover_text = (
                f"Hi {job.get('company', 'Hiring')} Team, I am {user_profile.get('name', 'a candidate')} "
                f"with hands-on experience in {', '.join(user_profile.get('skills', [])[:5])}. "
                f"Excited to apply for {job.get('job_title')}."
            )
            apply_btn.click()
            time.sleep(random.uniform(1.2, 2.8))
            textarea = page.locator("textarea").first
            if textarea.count() > 0:
                textarea.fill(cover_text)
                time.sleep(random.uniform(1.0, 2.0))

            submit_btn = page.locator("button[type='submit'], input[type='submit']").first
            if submit_btn.count() > 0:
                submit_btn.click()
                time.sleep(random.uniform(1.5, 2.5))
                browser.close()
                return "applied", "Auto-applied via Playwright browser automation"

            browser.close()
            return "manual_required", "Submission form required manual verification — routed to cold email"
    except Exception as exc:
        logger.warning("Playwright auto-apply failed for %s: %s", job.get("job_url"), exc)
        return "failed", f"Playwright auto-apply error: {exc}"


def make_apply_node(db: DatabaseManager):
    """Create Node 05 (`apply`) with strict duplicate protection and portal routing."""

    def apply_node(state: AgentState) -> Dict[str, Any]:
        jobs_to_apply = state.get("jobs_to_apply") or []
        dry_run = bool(state.get("dry_run", True))
        user_profile = settings.load_user_profile()

        logger.info("[Node 05: apply] Processing %d top-ranked jobs (dry_run=%s)", len(jobs_to_apply), dry_run)

        results: List[Dict[str, Any]] = []
        jobs_for_email: List[Dict[str, Any]] = []
        total_applied = 0
        total_failed = 0

        for job in jobs_to_apply:
            job_hash = job["job_hash"]
            portal = str(job.get("portal") or "").lower()

            # Strict duplicate protection — never apply twice
            if db.is_already_processed(job_hash):
                logger.info("Skipping already processed job '%s' (%s)", job.get("job_title"), job_hash)
                continue

            supports_auto = portal in AUTO_APPLY_PORTALS or bool(job.get("supports_auto_apply"))
            if supports_auto:
                if dry_run:
                    status = "applied"
                    note = f"[DRY-RUN] Simulated Playwright auto-apply on portal '{portal}'"
                    logger.info("%s for '%s' @ %s", note, job.get("job_title"), job.get("company"))
                else:
                    time.sleep(random.uniform(1.0, 3.0))
                    status, note = _attempt_playwright_apply(job, user_profile)

                db.update_application_status(job_hash=job_hash, status=status, notes=note)
                results.append(
                    {
                        "job_hash": job_hash,
                        "job_title": job.get("job_title"),
                        "company": job.get("company"),
                        "portal": portal,
                        "status": status,
                        "note": note,
                    }
                )
                if status == "applied":
                    total_applied += 1
                elif status == "failed":
                    total_failed += 1
                    jobs_for_email.append(job)
                else:
                    # manual_required -> route to cold email fallback
                    jobs_for_email.append(job)
            else:
                # Unsupported portal -> route directly to cold email channel
                logger.info(
                    "Portal '%s' does not support auto-apply — routing '%s' @ %s to cold email",
                    portal,
                    job.get("job_title"),
                    job.get("company"),
                )
                jobs_for_email.append(job)
                results.append(
                    {
                        "job_hash": job_hash,
                        "job_title": job.get("job_title"),
                        "company": job.get("company"),
                        "portal": portal,
                        "status": "routed_to_email",
                        "note": "Routed to HR cold email discovery channel",
                    }
                )

        logger.info(
            "[Node 05: apply] Complete: applied=%d, routed_to_email=%d, failed=%d",
            total_applied,
            len(jobs_for_email),
            total_failed,
        )
        return {
            "application_results": results,
            "jobs_for_email": jobs_for_email,
            "total_applied": total_applied,
            "total_failed": total_failed,
        }

    return apply_node
