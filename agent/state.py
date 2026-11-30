"""Shared LangGraph AgentState TypedDict contract."""

from __future__ import annotations

from typing import Any, Dict, List, TypedDict


class AgentState(TypedDict, total=False):
    """Typed state dictionary shared across all 9 nodes in the LangGraph pipeline."""

    # Memory
    memory_context: str

    # Scrape
    raw_jobs: List[Dict[str, Any]]
    total_scraped: int

    # Filter
    new_jobs: List[Dict[str, Any]]
    total_new: int

    # Score
    scored_jobs: List[Dict[str, Any]]
    jobs_to_apply: List[Dict[str, Any]]

    # Apply
    application_results: List[Dict[str, Any]]
    jobs_for_email: List[Dict[str, Any]]
    total_applied: int
    total_failed: int

    # Email
    emails_sent: List[Dict[str, Any]]
    total_emailed: int

    # HR Drip
    drip_emails_sent: int

    # Report
    reply_summary: Dict[str, Any]
    report_html: str

    # Runtime control
    dry_run: bool
    demo_mode: bool
    started_at: float
    errors: List[str]
