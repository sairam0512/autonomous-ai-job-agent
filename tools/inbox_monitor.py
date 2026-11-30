"""Bonus: Gmail IMAP inbox monitor that reads and classifies recruiter replies."""

from __future__ import annotations

import email
import imaplib
from datetime import datetime, timedelta
from email.header import decode_header
from typing import Any, Dict, List, Optional

from config import settings
from database.db_manager import DatabaseManager
from logger import get_logger
from tools.llm_client import GeminiLLMClient

logger = get_logger("tools.inbox_monitor")


def _decode_mime_header(value: Optional[str]) -> str:
    if not value:
        return ""
    decoded_parts = decode_header(value)
    result = []
    for part, charset in decoded_parts:
        if isinstance(part, bytes):
            result.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            result.append(str(part))
    return "".join(result).strip()


def _extract_snippet(msg: email.message.Message) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition", "")):
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", errors="replace").strip()[:300]
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            return payload.decode(msg.get_content_charset() or "utf-8", errors="replace").strip()[:300]
    return ""


class InboxMonitor:
    """Connects to Gmail IMAP SSL to fetch recent job-related replies and classify them."""

    IMAP_HOST = "imap.gmail.com"
    IMAP_PORT = 993

    def __init__(self, db: DatabaseManager, llm: GeminiLLMClient, dry_run: bool = True) -> None:
        self.db = db
        self.llm = llm
        self.dry_run = dry_run

    def check_replies(self, lookback_days: int = 3, max_messages: int = 20) -> Dict[str, Any]:
        """Scan Gmail inbox and return reply counts + classified records."""
        summary = {"positive": 0, "bounce": 0, "auto-reply": 0, "replies": []}

        if self.dry_run or not settings.gmail_address or not settings.gmail_app_password:
            logger.info("IMAP inbox check skipped (%s)", "dry-run mode" if self.dry_run else "credentials not set")
            existing = self.db.get_inbox_replies(limit=20)
            for item in existing:
                cls = item.get("classification", "auto-reply")
                if cls in summary:
                    summary[cls] += 1
            summary["replies"] = existing
            return summary

        try:
            since_date = (datetime.now() - timedelta(days=lookback_days)).strftime("%d-%b-%Y")
            with imaplib.IMAP4_SSL(self.IMAP_HOST, self.IMAP_PORT) as mail:
                mail.login(settings.gmail_address, settings.gmail_app_password)
                mail.select("INBOX")
                status, data = mail.search(None, f'(SINCE "{since_date}")')
                if status != "OK" or not data or not data[0]:
                    return summary

                msg_ids = data[0].split()[-max_messages:]
                for raw_id in reversed(msg_ids):
                    res, msg_data = mail.fetch(raw_id, "(RFC822)")
                    if res != "OK" or not msg_data:
                        continue
                    raw_bytes = msg_data[0][1]
                    if not isinstance(raw_bytes, bytes):
                        continue
                    msg = email.message_from_bytes(raw_bytes)
                    subject = _decode_mime_header(msg.get("Subject"))
                    sender = _decode_mime_header(msg.get("From"))
                    message_id = (msg.get("Message-ID") or f"imap-{raw_id.decode()}").strip()
                    received_at = _decode_mime_header(msg.get("Date"))
                    snippet = _extract_snippet(msg)

                    # Only classify emails relevant to job applications or bounces
                    relevant_hint = f"{subject} {sender} {snippet}".lower()
                    if not any(
                        kw in relevant_hint
                        for kw in (
                            "application", "interview", "role", "position", "career", "hiring",
                            "recruiter", "delivery status", "undeliverable", "mailer-daemon",
                        )
                    ):
                        continue

                    label = self.llm.classify_email_reply(subject, snippet)
                    self.db.insert_inbox_reply(
                        message_id=message_id,
                        sender=sender,
                        subject=subject,
                        classification=label,
                        snippet=snippet,
                        received_at=received_at,
                    )
                    summary[label] += 1
                    summary["replies"].append(
                        {
                            "sender": sender,
                            "subject": subject,
                            "classification": label,
                            "snippet": snippet,
                            "received_at": received_at,
                        }
                    )
            logger.info(
                "IMAP scan complete: positive=%d, bounce=%d, auto-reply=%d",
                summary["positive"],
                summary["bounce"],
                summary["auto-reply"],
            )
        except Exception as exc:
            logger.warning("IMAP inbox check failed gracefully: %s", exc)

        return summary
