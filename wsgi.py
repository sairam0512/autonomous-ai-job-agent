"""Production WSGI entry point for Gunicorn (Render / Railway / Fly.io)."""

from __future__ import annotations

import os

from config import settings
from dashboard.app import create_app
from database.db_manager import DatabaseManager
from logger import setup_logging
from main import start_scheduler

setup_logging()
_db = DatabaseManager()

# Start APScheduler inside the single Gunicorn worker when ENABLE_SCHEDULER=true
if os.getenv("ENABLE_SCHEDULER", "true").strip().lower() in {"1", "true", "yes"}:
    start_scheduler(db=_db, dry_run=settings.dry_run, demo_mode=False)

app = create_app(db=_db)
