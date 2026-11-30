"""Main CLI entry point: APScheduler daily cron, Flask monitoring dashboard, and on-demand runs."""

from __future__ import annotations

import argparse
import sys
import threading
from typing import Optional

import pytz

from agent.graph import run_pipeline
from config import settings
from dashboard.app import create_app
from database.db_manager import DatabaseManager
from logger import get_logger, setup_logging

try:
    from apscheduler.schedulers.background import BackgroundScheduler  # type: ignore
    from apscheduler.triggers.cron import CronTrigger  # type: ignore

    HAS_APSCHEDULER = True
except ImportError:
    HAS_APSCHEDULER = False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="Autonomous AI Job Application Agent (LangGraph + Gemini + Flask + APScheduler)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Run full pipeline logic without sending live emails or applying to portals.",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        default=False,
        help="Explicitly enable live email sending and browser auto-apply (overrides DRY_RUN=true).",
    )
    parser.add_argument(
        "--run-now",
        action="store_true",
        default=False,
        help="Execute the LangGraph pipeline immediately on demand.",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        default=False,
        help="Use built-in realistic sample listings instead of live web scraping (ideal for offline demos).",
    )
    parser.add_argument(
        "--dashboard",
        action="store_true",
        default=False,
        help="Launch the real-time Flask monitoring dashboard.",
    )
    parser.add_argument(
        "--schedule",
        action="store_true",
        default=False,
        help="Start APScheduler daily cron job (at SCHEDULE_TIME in TIMEZONE) alongside the dashboard.",
    )
    parser.add_argument("--host", default=settings.dashboard_host, help="Flask dashboard bind host.")
    parser.add_argument("--port", type=int, default=settings.dashboard_port, help="Flask dashboard port.")
    return parser


def _print_run_summary(final_state: dict) -> None:
    print("\n" + "=" * 68)
    print("  AUTONOMOUS AI JOB APPLICATION AGENT — RUN SUMMARY")
    print("=" * 68)
    print(f"  Mode              : {'DRY-RUN' if final_state.get('dry_run', True) else 'LIVE'}")
    print(f"  Jobs Scraped      : {final_state.get('total_scraped', 0)}")
    print(f"  New After Filter  : {final_state.get('total_new', 0)}")
    print(f"  Auto-Applied      : {final_state.get('total_applied', 0)}")
    print(f"  Job Cold Emails   : {final_state.get('total_emailed', 0)}")
    print(f"  HR Drip Emails    : {final_state.get('drip_emails_sent', 0)}")
    print(f"  Failures          : {final_state.get('total_failed', 0)}")
    print(f"  HTML Report Saved : {settings.reports_dir / 'latest_report.html'}")
    print("=" * 68 + "\n")


def start_scheduler(db: DatabaseManager, dry_run: bool, demo_mode: bool) -> Optional[object]:
    """Start APScheduler BackgroundScheduler with timezone-aware daily cron trigger."""
    logger = get_logger("scheduler")
    if not HAS_APSCHEDULER:
        logger.error("APScheduler is not installed. Run `pip install APScheduler` to enable scheduling.")
        return None

    hour_str, minute_str = (settings.schedule_time.split(":") + ["0"])[:2]
    tz = pytz.timezone(settings.timezone)
    scheduler = BackgroundScheduler(timezone=tz)
    trigger = CronTrigger(hour=int(hour_str), minute=int(minute_str), timezone=tz)

    scheduler.add_job(
        func=run_pipeline,
        trigger=trigger,
        kwargs={"dry_run": dry_run, "demo_mode": demo_mode, "db": db},
        id="daily_job_application_agent",
        replace_existing=True,
    )
    scheduler.start()
    logger.info(
        "APScheduler started: daily pipeline scheduled at %s (%s) [dry_run=%s]",
        settings.schedule_time,
        settings.timezone,
        dry_run,
    )
    return scheduler


def main(argv: Optional[list[str]] = None) -> int:
    setup_logging()
    logger = get_logger("main")
    args = build_parser().parse_args(argv)

    # Determine dry-run safely: --dry-run forces True, --live forces False, else settings.dry_run
    if args.dry_run:
        dry_run = True
    elif args.live:
        dry_run = False
    else:
        dry_run = settings.dry_run

    db = DatabaseManager()

    # Default behavior if no action flag given: show help and suggest --run-now --dry-run
    if not any([args.run_now, args.dashboard, args.schedule]):
        logger.info("No action flag provided — defaulting to immediate dry-run execution (--run-now --dry-run)")
        args.run_now = True
        dry_run = True

    if args.run_now:
        final_state = run_pipeline(dry_run=dry_run, demo_mode=args.demo, db=db)
        _print_run_summary(final_state)

    scheduler = None
    if args.schedule:
        scheduler = start_scheduler(db=db, dry_run=dry_run, demo_mode=args.demo)

    if args.dashboard or args.schedule:
        app = create_app(db=db)
        logger.info("Starting Flask dashboard at http://%s:%d", args.host, args.port)
        try:
            app.run(host=args.host, port=args.port, debug=False, use_reloader=False)
        finally:
            if scheduler is not None:
                scheduler.shutdown(wait=False)

    return 0


if __name__ == "__main__":
    sys.exit(main())
