"""Node 09: IMAP reply classification + Daily HTML summary report generation & email delivery."""

from __future__ import annotations

import html
import time
from datetime import datetime
from typing import Any, Dict, List

from agent.state import AgentState
from config import settings
from database.db_manager import DatabaseManager
from logger import get_logger
from tools.email_sender import GmailSender
from tools.inbox_monitor import InboxMonitor
from tools.llm_client import GeminiLLMClient

logger = get_logger("agent.nodes.report")


def _build_svg_trend_chart(daily_stats: List[Dict[str, Any]]) -> str:
    """Build an inline 7-day SVG bar mini-chart for the HTML report (Bonus F9)."""
    if not daily_stats:
        return "<p style='color:#64748b;font-size:13px;'>Not enough historical data for 7-day trend chart yet.</p>"

    max_val = max(
        [max(int(d.get("total_applied", 0)) + int(d.get("total_emailed", 0)), int(d.get("total_new", 0)), 1) for d in daily_stats]
    )
    bar_width = 36
    gap = 20
    chart_height = 95
    total_width = max(360, len(daily_stats) * (bar_width + gap) + 30)

    bars = []
    for idx, day in enumerate(daily_stats):
        x = 20 + idx * (bar_width + gap)
        outreach = int(day.get("total_applied", 0)) + int(day.get("total_emailed", 0))
        h = max(4, int((outreach / max_val) * (chart_height - 25)))
        y = chart_height - h - 18
        label = str(day.get("date", ""))[5:]  # MM-DD
        bars.append(
            f"<rect x='{x}' y='{y}' width='{bar_width}' height='{h}' rx='4' fill='#4f46e5' />"
            f"<text x='{x + bar_width/2}' y='{y - 4}' text-anchor='middle' font-size='11' fill='#1e293b' font-weight='600'>{outreach}</text>"
            f"<text x='{x + bar_width/2}' y='{chart_height - 3}' text-anchor='middle' font-size='10' fill='#64748b'>{label}</text>"
        )

    return (
        f"<svg width='100%' viewBox='0 0 {total_width} {chart_height}' xmlns='http://www.w3.org/2000/svg' "
        f"style='max-width:{total_width}px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:6px;'>"
        + "".join(bars)
        + "</svg>"
    )


def render_daily_report_html(
    state: AgentState,
    daily_stats: List[Dict[str, Any]],
    reply_summary: Dict[str, Any],
    elapsed_sec: float,
) -> str:
    """Render a polished, responsive HTML email summary report."""
    now_str = datetime.now().strftime("%B %d, %Y %H:%M")
    mode_badge = "DRY-RUN MODE" if state.get("dry_run", True) else "LIVE MODE"
    badge_bg = "#f59e0b" if state.get("dry_run", True) else "#10b981"

    scraped = int(state.get("total_scraped", 0))
    new_jobs = int(state.get("total_new", 0))
    applied = int(state.get("total_applied", 0))
    emailed = int(state.get("total_emailed", 0))
    drip = int(state.get("drip_emails_sent", 0))
    failed = int(state.get("total_failed", 0))

    scored_jobs = state.get("scored_jobs") or []
    top_rows = ""
    for job in scored_jobs[:10]:
        top_rows += (
            "<tr>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;font-weight:600;'>{html.escape(str(job.get('job_title', '')))}</td>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;'>{html.escape(str(job.get('company', '')))}</td>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;'>{html.escape(str(job.get('portal', '')))}</td>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;text-align:center;font-weight:700;color:#4f46e5;'>{job.get('relevance_score', 0)}/10</td>"
            "</tr>"
        )
    if not top_rows:
        top_rows = (
            "<tr><td colspan='4' style='padding:12px;text-align:center;color:#64748b;'>"
            "No new matching jobs discovered in this run — HR drip outreach executed directly."
            "</td></tr>"
        )

    emails_sent = state.get("emails_sent") or []
    email_rows = ""
    for item in emails_sent[:8]:
        email_rows += (
            "<tr>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;'>{html.escape(str(item.get('company', '')))}</td>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;'>{html.escape(str(item.get('hr_email', '')))}</td>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;'>{html.escape(str(item.get('subject', '')))}</td>"
            "</tr>"
        )
    if not email_rows:
        email_rows = "<tr><td colspan='3' style='padding:12px;text-align:center;color:#64748b;'>No emails dispatched in this run.</td></tr>"

    trend_svg = _build_svg_trend_chart(daily_stats)

    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Daily Job Agent Summary — {now_str}</title></head>
<body style="margin:0;padding:20px;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#0f172a;">
  <div style="max-width:740px;margin:0 auto;background:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #e2e8f0;">
    <div style="background:#0f172a;color:#ffffff;padding:24px 28px;">
      <span style="display:inline-block;background:{badge_bg};color:#ffffff;font-size:11px;font-weight:700;padding:3px 10px;border-radius:999px;letter-spacing:0.5px;">{mode_badge}</span>
      <h1 style="margin:10px 0 4px;font-size:22px;">Autonomous AI Job Application Agent</h1>
      <p style="margin:0;color:#94a3b8;font-size:13px;">Daily Pipeline Summary &bull; {now_str} &bull; Duration: {elapsed_sec:.2f}s</p>
    </div>

    <div style="padding:24px 28px;">
      <table style="width:100%;border-collapse:separate;border-spacing:8px;margin-bottom:20px;">
        <tr>
          <td style="background:#eef2ff;padding:12px;border-radius:8px;text-align:center;">
            <div style="font-size:22px;font-weight:700;color:#4338ca;">{scraped}</div>
            <div style="font-size:11px;color:#475569;text-transform:uppercase;">Scraped</div>
          </td>
          <td style="background:#ecfdf5;padding:12px;border-radius:8px;text-align:center;">
            <div style="font-size:22px;font-weight:700;color:#047857;">{applied}</div>
            <div style="font-size:11px;color:#475569;text-transform:uppercase;">Applied</div>
          </td>
          <td style="background:#f0f9ff;padding:12px;border-radius:8px;text-align:center;">
            <div style="font-size:22px;font-weight:700;color:#0369a1;">{emailed}</div>
            <div style="font-size:11px;color:#475569;text-transform:uppercase;">Cold Emails</div>
          </td>
          <td style="background:#faf5ff;padding:12px;border-radius:8px;text-align:center;">
            <div style="font-size:22px;font-weight:700;color:#7e22ce;">{drip}</div>
            <div style="font-size:11px;color:#475569;text-transform:uppercase;">HR Drip</div>
          </td>
          <td style="background:#fef2f2;padding:12px;border-radius:8px;text-align:center;">
            <div style="font-size:22px;font-weight:700;color:#b91c1c;">{failed}</div>
            <div style="font-size:11px;color:#475569;text-transform:uppercase;">Failures</div>
          </td>
        </tr>
      </table>

      <h3 style="margin:0 0 8px;font-size:15px;color:#1e293b;">Recruiter Reply Classification (IMAP)</h3>
      <p style="margin:0 0 18px;font-size:13px;color:#475569;">
        <strong style="color:#047857;">Positive:</strong> {reply_summary.get('positive', 0)} &nbsp;|&nbsp;
        <strong style="color:#b91c1c;">Bounce:</strong> {reply_summary.get('bounce', 0)} &nbsp;|&nbsp;
        <strong style="color:#64748b;">Auto-Reply:</strong> {reply_summary.get('auto-reply', 0)} &nbsp;|&nbsp;
        <strong>New Jobs Passed Filter:</strong> {new_jobs}
      </p>

      <h3 style="margin:0 0 8px;font-size:15px;color:#1e293b;">7-Day Outreach Trend (Applied + Emailed)</h3>
      <div style="margin-bottom:22px;">{trend_svg}</div>

      <h3 style="margin:0 0 8px;font-size:15px;color:#1e293b;">Top Scored Job Listings</h3>
      <table style="width:100%;border-collapse:collapse;font-size:13px;margin-bottom:22px;">
        <thead>
          <tr style="background:#f8fafc;text-align:left;">
            <th style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">Role</th>
            <th style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">Company</th>
            <th style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">Portal</th>
            <th style="padding:8px 10px;border-bottom:2px solid #cbd5e1;text-align:center;">Score</th>
          </tr>
        </thead>
        <tbody>{top_rows}</tbody>
      </table>

      <h3 style="margin:0 0 8px;font-size:15px;color:#1e293b;">Cold Emails &amp; HR Drip Dispatched</h3>
      <table style="width:100%;border-collapse:collapse;font-size:13px;">
        <thead>
          <tr style="background:#f8fafc;text-align:left;">
            <th style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">Company</th>
            <th style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">Recipient</th>
            <th style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">Subject</th>
          </tr>
        </thead>
        <tbody>{email_rows}</tbody>
      </table>
    </div>
  </div>
</body>
</html>"""


def make_report_node(db: DatabaseManager, llm: GeminiLLMClient):
    """Create Node 09 (`report`) to scan IMAP replies, render HTML report, save locally, and email it."""

    def report_node(state: AgentState) -> Dict[str, Any]:
        dry_run = bool(state.get("dry_run", True))
        logger.info("[Node 09: report] Checking IMAP replies and generating daily HTML report")

        monitor = InboxMonitor(db=db, llm=llm, dry_run=dry_run)
        reply_summary = monitor.check_replies()

        elapsed = round(time.monotonic() - float(state.get("started_at", time.monotonic())), 2)
        daily_stats = db.get_daily_stats(days=7)
        report_html = render_daily_report_html(
            state=state,
            daily_stats=daily_stats,
            reply_summary=reply_summary,
            elapsed_sec=elapsed,
        )

        # Persist latest report to reports/ directory for dashboard inline rendering & test evidence
        settings.reports_dir.mkdir(parents=True, exist_ok=True)
        latest_path = settings.reports_dir / "latest_report.html"
        dated_path = settings.reports_dir / f"report_{datetime.now().strftime('%Y-%m-%d')}.html"
        latest_path.write_text(report_html, encoding="utf-8")
        dated_path.write_text(report_html, encoding="utf-8")
        logger.info("[Node 09: report] Saved HTML report to %s", latest_path)

        sender = GmailSender(dry_run=dry_run)
        subject = (
            f"Daily Job Agent Report ({datetime.now().strftime('%Y-%m-%d')}) — "
            f"{state.get('total_applied', 0)} Applied, "
            f"{int(state.get('total_emailed', 0)) + int(state.get('drip_emails_sent', 0))} Emailed"
        )
        sender.send_html_report(
            to_email=settings.report_recipient_email,
            subject=subject,
            html_body=report_html,
        )

        return {
            "reply_summary": reply_summary,
            "report_html": report_html,
        }

    return report_node
