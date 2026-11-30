"""Validate email syntax and live DNS MX records for any HR contacts CSV/PDF."""

from __future__ import annotations

import sys
from pathlib import Path

from config import settings
from database.db_manager import DatabaseManager
from tools.email_finder import HREmailFinder
from tools.resume_helper import load_hr_contacts_from_file


def validate_file(csv_path: Path) -> tuple[int, int]:
    db = DatabaseManager()
    finder = HREmailFinder(db=db)
    contacts = load_hr_contacts_from_file(csv_path)
    valid_count = 0
    invalid_count = 0

    print(f"Validating {len(contacts)} contacts from {csv_path}...\n")
    for c in contacts:
        email = c["email"]
        domain = email.split("@", 1)[1] if "@" in email else ""
        # Clear any previously cached offline MX result before live DNS lookup
        with db._connect() as conn:
            conn.execute("DELETE FROM api_cache WHERE cache_key = ?", (f"mx:{domain.lower()}",))
        fmt_ok = finder.validate_format(email)
        mx_ok = finder.check_mx_record(domain) if fmt_ok else False
        status = "VALID (MX OK)" if (fmt_ok and mx_ok) else "INVALID / NO MX"
        if fmt_ok and mx_ok:
            valid_count += 1
        else:
            invalid_count += 1
        print(f"  [{status:15}] {email:<32} | {c.get('company', '')}")

    print(f"\nSummary: {valid_count} valid, {invalid_count} invalid")
    return valid_count, invalid_count


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else settings.hr_contacts_csv_path
    validate_file(target)
