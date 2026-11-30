"""Node 07: Sequential daily HR drip campaign from CSV/PDF contact list."""

from __future__ import annotations

from typing import Any, Dict

from agent.state import AgentState
from config import settings
from database.db_manager import DatabaseManager
from logger import get_logger
from tools.email_finder import HREmailFinder
from tools.email_sender import GmailSender
from tools.llm_client import GeminiLLMClient
from tools.resume_helper import load_hr_contacts_from_file

logger = get_logger("agent.nodes.hr_drip")


def make_hr_drip_node(db: DatabaseManager, llm: GeminiLLMClient):
    """Create Node 07 (`hr_drip`) sending a fixed sequential daily batch without repeats."""
    finder = HREmailFinder(db=db)

    def hr_drip_node(state: AgentState) -> Dict[str, Any]:
        dry_run = bool(state.get("dry_run", True))
        logger.info("[Node 07: hr_drip] Running sequential HR drip campaign (batch=%d, dry_run=%s)", settings.hr_drip_daily_batch, dry_run)

        # Sync contact file (CSV or PDF) into SQLite drip_outreach table
        contacts = load_hr_contacts_from_file(settings.hr_contacts_csv_path)
        if contacts:
            added = db.sync_drip_contacts(contacts)
            if added:
                logger.info("[Node 07: hr_drip] Synced %d new contacts into drip_outreach", added)

        sent_today = db.count_emails_sent_today()
        remaining_quota = max(0, settings.max_emails_per_day - sent_today)
        batch_limit = min(settings.hr_drip_daily_batch, remaining_quota)
        if batch_limit <= 0:
            logger.info("[Node 07: hr_drip] Daily email quota reached (%d); skipping drip batch", settings.max_emails_per_day)
            return {"drip_emails_sent": 0}

        batch = db.get_pending_drip_batch(limit=batch_limit)
        if not batch:
            logger.info("[Node 07: hr_drip] No pending HR drip contacts remaining")
            return {"drip_emails_sent": 0}

        user_profile = settings.load_user_profile()
        sender = GmailSender(dry_run=dry_run)
        drip_sent = 0
        emails_sent = list(state.get("emails_sent") or [])

        for contact in batch:
            email_addr = contact["email"]
            domain = email_addr.split("@", 1)[1] if "@" in email_addr else ""

            if not finder.validate_format(email_addr) or (not dry_run and not finder.check_mx_record(domain)):
                db.update_drip_status(email_addr, "invalid")
                logger.warning("[Node 07: hr_drip] Marked invalid email: %s", email_addr)
                continue

            synthetic_job = {
                "job_title": (user_profile.get("target_roles") or ["AI/ML & Python Engineer"])[0],
                "company": contact.get("company") or "your engineering team",
                "location": "Remote / Hybrid",
                "job_description": (
                    f"Proactive outreach to {contact.get('designation') or 'HR / Recruiting'} at "
                    f"{contact.get('company') or 'the company'} regarding entry-level AI/ML and Python roles."
                ),
            }
            draft = llm.generate_cold_email(
                job=synthetic_job,
                user_profile=user_profile,
                hr_name=contact.get("name") or "",
            )

            delivered = sender.send_cold_email(
                to_email=email_addr,
                subject=draft["subject"],
                body=draft["body"],
            )
            if delivered:
                db.update_drip_status(email_addr, "sent")
                drip_sent += 1
                emails_sent.append(
                    {
                        "job_hash": f"drip-{contact['id']}",
                        "job_title": f"HR Drip ({contact.get('designation') or 'Recruiter'})",
                        "company": contact.get("company") or domain,
                        "hr_email": email_addr,
                        "source": "hr_drip_csv",
                        "subject": draft["subject"],
                        "body": draft["body"],
                        "generator": draft["generator"],
                    }
                )
            else:
                db.update_drip_status(email_addr, "failed")

        logger.info("[Node 07: hr_drip] Completed sequential batch: sent=%d", drip_sent)
        return {
            "drip_emails_sent": drip_sent,
            "emails_sent": emails_sent,
        }

    return hr_drip_node
