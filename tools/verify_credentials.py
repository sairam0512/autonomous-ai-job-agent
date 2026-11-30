"""Safely verify live Gemini API, Gmail SMTP SSL, and Gmail IMAP SSL credentials."""

from __future__ import annotations

import imaplib
import smtplib
import ssl

from config import settings
from tools.llm_client import GeminiLLMClient


def main() -> None:
    print("1) Checking Gemini API...")
    llm = GeminiLLMClient()
    if not llm.is_live:
        print("   [FAIL] Gemini client not initialized (check GEMINI_API_KEY)")
    else:
        reply = llm.generate_text('Return ONLY valid JSON: {"status": "ok"}')
        if reply:
            print(f"   [OK] Gemini responded (model={llm.model_name}): {reply}")
        else:
            print("   [FAIL] Gemini call returned no text (see logs above)")

    print("2) Checking Gmail SMTP SSL (port 465)...")
    if not settings.gmail_address or not settings.gmail_app_password:
        print("   [SKIP] GMAIL_ADDRESS or GMAIL_APP_PASSWORD missing")
    else:
        try:
            ctx = ssl.create_default_context()
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ctx, timeout=15) as server:
                server.login(settings.gmail_address, settings.gmail_app_password)
            print(f"   [OK] Gmail SMTP login succeeded for {settings.gmail_address}")
        except Exception as exc:
            print(f"   [FAIL] Gmail SMTP login failed: {exc}")

    print("3) Checking Gmail IMAP SSL (port 993)...")
    if not settings.gmail_address or not settings.gmail_app_password:
        print("   [SKIP] GMAIL_ADDRESS or GMAIL_APP_PASSWORD missing")
    else:
        try:
            with imaplib.IMAP4_SSL("imap.gmail.com", 993) as mail:
                mail.login(settings.gmail_address, settings.gmail_app_password)
                mail.select("INBOX", readonly=True)
            print(f"   [OK] Gmail IMAP login succeeded for {settings.gmail_address}")
        except Exception as exc:
            print(f"   [FAIL] Gmail IMAP login failed: {exc}")


if __name__ == "__main__":
    main()
