"""Node 06: HR email discovery, LLM personalization, and SMTP cold email delivery."""

from __future__ import annotations

from typing import Any, Dict, List

from agent.state import AgentState
from config import settings
from database.db_manager import DatabaseManager
from logger import get_logger
from tools.email_finder import HREmailFinder
from tools.email_sender import GmailSender
from tools.llm_client import GeminiLLMClient

logger = get_logger("agent.nodes.email")


def make_email_node(db: DatabaseManager, llm: GeminiLLMClient):
    """Create Node 06 (`email`) for job-specific cold email outreach."""
    finder = HREmailFinder(db=db)

    def email_node(state: AgentState) -> Dict[str, Any]:
        jobs_for_email = state.get("jobs_for_email") or []
        dry_run = bool(state.get("dry_run", True))
        user_profile = settings.load_user_profile()
        sender = GmailSender(dry_run=dry_run)

        logger.info("[Node 06: email] Starting cold email outreach for %d jobs (dry_run=%s)", len(jobs_for_email), dry_run)

        sent_today = db.count_emails_sent_today()
        emails_sent: List[Dict[str, Any]] = []
        total_emailed = 0
        total_failed = int(state.get("total_failed", 0))

        for job in jobs_for_email:
            if sent_today + total_emailed >= settings.max_emails_per_day:
                logger.warning(
                    "Reached MAX_EMAILS_PER_DAY=%d; stopping remaining job cold emails",
                    settings.max_emails_per_day,
                )
                break

            job_hash = job["job_hash"]
            if db.is_already_processed(job_hash):
                continue

            contact = finder.discover_hr_email(
                company=job.get("company", ""),
                job_url=job.get("job_url", ""),
                job_description=job.get("job_description", ""),
                dry_run=dry_run,
            )
            if not contact:
                db.update_application_status(
                    job_hash=job_hash,
                    status="manual_required",
                    notes="No verified HR email discovered — manual application recommended",
                )
                continue

            draft = llm.generate_cold_email(
                job=job,
                user_profile=user_profile,
                hr_name=contact.get("hr_name", ""),
            )

            delivered = sender.send_cold_email(
                to_email=contact["hr_email"],
                subject=draft["subject"],
                body=draft["body"],
            )
            if delivered:
                total_emailed += 1
                mode_tag = "[DRY-RUN] " if dry_run else ""
                db.update_application_status(
                    job_hash=job_hash,
                    status="email_sent",
                    hr_email=contact["hr_email"],
                    email_sent=1,
                    notes=f"{mode_tag}Cold email sent via {contact['source']} ({draft['generator']})",
                )
                emails_sent.append(
                    {
                        "job_hash": job_hash,
                        "job_title": job.get("job_title"),
                        "company": job.get("company"),
                        "hr_email": contact["hr_email"],
                        "source": contact["source"],
                        "subject": draft["subject"],
                        "body": draft["body"],
                        "generator": draft["generator"],
                    }
                )
            else:
                total_failed += 1
                db.update_application_status(
                    job_hash=job_hash,
                    status="failed",
                    hr_email=contact["hr_email"],
                    email_sent=0,
                    notes="SMTP delivery failed",
                )

        logger.info("[Node 06: email] Sent %d personalized job cold emails", total_emailed)
        return {
            "emails_sent": emails_sent,
            "total_emailed": total_emailed,
            "total_failed": total_failed,
        }

    return email_node
