"""Gmail SMTP SSL email sender with PDF attachment, rate limits, and dry-run support."""

from __future__ import annotations

import random
import smtplib
import ssl
import time
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Optional

from config import settings
from logger import get_logger
from tools.resume_helper import ensure_sample_resume

logger = get_logger("tools.email_sender")


class GmailSender:
    """Sends plain-text cold emails (with resume PDF) and HTML reports via Gmail SMTP SSL (465)."""

    SMTP_HOST = "smtp.gmail.com"
    SMTP_PORT = 465

    def __init__(
        self,
        gmail_address: Optional[str] = None,
        app_password: Optional[str] = None,
        dry_run: bool = True,
    ) -> None:
        self.gmail_address = (gmail_address or settings.gmail_address).strip()
        self.app_password = (app_password or settings.gmail_app_password).strip()
        self.dry_run = dry_run
        self._sent_this_session = 0

    def _build_message(
        self,
        to_email: str,
        subject: str,
        body: str,
        html: bool = False,
        attachment_path: Optional[Path] = None,
    ) -> MIMEMultipart:
        msg = MIMEMultipart("mixed")
        msg["From"] = self.gmail_address or "dry-run@job-agent.local"
        msg["To"] = to_email
        msg["Subject"] = subject

        subtype = "html" if html else "plain"
        msg.attach(MIMEText(body, subtype, "utf-8"))

        if attachment_path and attachment_path.exists():
            with attachment_path.open("rb") as f:
                part = MIMEBase("application", "pdf")
                part.set_payload(f.read())
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", f'attachment; filename="{attachment_path.name}"')
            msg.attach(part)
        return msg

    def send_cold_email(
        self,
        to_email: str,
        subject: str,
        body: str,
        resume_path: Optional[Path] = None,
        enforce_delay: bool = True,
    ) -> bool:
        """Send a personalized cold email with resume PDF attached."""
        pdf_path = resume_path or ensure_sample_resume(settings.resume_path)
        msg = self._build_message(
            to_email=to_email,
            subject=subject,
            body=body,
            html=False,
            attachment_path=pdf_path,
        )

        if self.dry_run:
            logger.info(
                "[DRY-RUN] Would send cold email to %s | Subject: '%s' | Attachment: %s",
                to_email,
                subject,
                pdf_path.name if pdf_path else "None",
            )
            self._sent_this_session += 1
            return True

        if not self.gmail_address or not self.app_password:
            logger.error("Cannot send live email: GMAIL_ADDRESS or GMAIL_APP_PASSWORD not configured")
            return False

        if enforce_delay and self._sent_this_session > 0:
            delay = random.uniform(settings.email_delay_min_sec, settings.email_delay_max_sec)
            logger.info("Sleeping %.1fs before sending next email to respect Gmail limits", delay)
            time.sleep(delay)

        try:
            context = ssl.create_default_context()
            with smtplib.SMTP_SSL(self.SMTP_HOST, self.SMTP_PORT, context=context, timeout=25) as server:
                server.login(self.gmail_address, self.app_password)
                server.sendmail(self.gmail_address, [to_email], msg.as_string())
            self._sent_this_session += 1
            logger.info("Sent cold email to %s (subject='%s')", to_email, subject)
            return True
        except Exception as exc:
            logger.error("SMTP send failed for %s: %s", to_email, exc)
            return False

    def send_html_report(self, to_email: str, subject: str, html_body: str) -> bool:
        """Send the daily HTML summary report via Gmail SMTP SSL."""
        target = to_email or settings.report_recipient_email or self.gmail_address
        if self.dry_run:
            logger.info("[DRY-RUN] Would send HTML report to %s | Subject: '%s'", target or "configured-user", subject)
            return True

        if not target or not self.gmail_address or not self.app_password:
            logger.warning("Skipping live report email: Gmail SMTP credentials or recipient missing")
            return False

        msg = self._build_message(to_email=target, subject=subject, body=html_body, html=True)
        try:
            context = ssl.create_default_context()
            with smtplib.SMTP_SSL(self.SMTP_HOST, self.SMTP_PORT, context=context, timeout=25) as server:
                server.login(self.gmail_address, self.app_password)
                server.sendmail(self.gmail_address, [target], msg.as_string())
            logger.info("Delivered daily HTML summary report to %s", target)
            return True
        except Exception as exc:
            logger.error("Failed to deliver HTML report email: %s", exc)
            return False
