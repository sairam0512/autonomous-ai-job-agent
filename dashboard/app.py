"""Real-time Flask monitoring dashboard with REST API layer & inline daily report view."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from flask import Flask, jsonify, render_template, request
from flask_cors import CORS

from agent.graph import run_pipeline
from config import settings
from database.db_manager import DatabaseManager
from logger import get_logger

logger = get_logger("dashboard.app")


def _read_recent_logs(log_dir: Path, max_lines: int = 200) -> list[str]:
    log_file = log_dir / "job_agent.log"
    if not log_file.exists():
        return ["No log entries found yet. Run the pipeline to generate logs."]
    try:
        lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        return lines[-max_lines:]
    except Exception as exc:
        return [f"Failed to read log file: {exc}"]


def create_app(db: Optional[DatabaseManager] = None) -> Flask:
    """Flask application factory for the real-time monitoring dashboard."""
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    CORS(app)
    database = db or DatabaseManager()

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/health")
    def health():
        return jsonify({"status": "ok", "service": "autonomous-ai-job-agent"}), 200

    @app.route("/api/overview")
    def api_overview():
        metrics = database.get_overview_metrics()
        memories = database.get_recent_memories(limit=5)
        return jsonify({"metrics": metrics, "memories": memories})

    @app.route("/api/trends")
    def api_trends():
        days = int(request.args.get("days", 7))
        stats = database.get_daily_stats(days=max(1, min(days, 30)))
        return jsonify({"days": stats})

    @app.route("/api/jobs")
    def api_jobs():
        status = request.args.get("status", "all")
        portal = request.args.get("portal", "all")
        search = request.args.get("search", "").strip()
        limit = int(request.args.get("limit", 200))
        jobs = database.get_applications(status=status, portal=portal, search=search, limit=limit)
        return jsonify({"jobs": jobs, "count": len(jobs)})

    @app.route("/api/emails")
    def api_emails():
        cold_emails = database.get_emailed_applications(limit=100)
        drip_contacts = database.get_all_drip_contacts(limit=100)
        hr_contacts = database.get_all_hr_contacts(limit=100)
        replies = database.get_inbox_replies(limit=50)
        return jsonify(
            {
                "cold_emails": cold_emails,
                "drip_contacts": drip_contacts,
                "hr_contacts": hr_contacts,
                "replies": replies,
            }
        )

    @app.route("/api/logs")
    def api_logs():
        limit = int(request.args.get("limit", 200))
        lines = _read_recent_logs(settings.log_dir, max_lines=max(10, min(limit, 1000)))
        return jsonify({"lines": lines, "count": len(lines)})

    @app.route("/api/report")
    def api_report():
        latest_path = settings.reports_dir / "latest_report.html"
        if latest_path.exists():
            return jsonify({"exists": True, "html": latest_path.read_text(encoding="utf-8")})
        return jsonify(
            {
                "exists": False,
                "html": (
                    "<div style='padding:24px;font-family:sans-serif;color:#64748b;'>"
                    "No daily HTML report generated yet. Trigger a dry-run from the dashboard or CLI."
                    "</div>"
                ),
            }
        )

    @app.route("/api/run", methods=["POST"])
    def api_trigger_run():
        payload = request.get_json(silent=True) or {}
        demo_mode = bool(payload.get("demo_mode", True))
        # Dashboard button always defaults safely to dry_run=True
        dry_run = bool(payload.get("dry_run", True))
        logger.info("Dashboard triggered pipeline run (dry_run=%s, demo_mode=%s)", dry_run, demo_mode)
        final_state = run_pipeline(dry_run=dry_run, demo_mode=demo_mode, db=database)
        return jsonify(
            {
                "status": "completed",
                "total_scraped": final_state.get("total_scraped", 0),
                "total_new": final_state.get("total_new", 0),
                "total_applied": final_state.get("total_applied", 0),
                "total_emailed": final_state.get("total_emailed", 0),
                "drip_emails_sent": final_state.get("drip_emails_sent", 0),
                "total_failed": final_state.get("total_failed", 0),
            }
        )

    return app


if __name__ == "__main__":
    flask_app = create_app()
    flask_app.run(host=settings.dashboard_host, port=settings.dashboard_port, debug=False)
