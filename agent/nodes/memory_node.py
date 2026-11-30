"""Nodes 01 & 08: Cross-session memory load and save nodes."""

from __future__ import annotations

import time
from typing import Any, Dict

from agent.state import AgentState
from database.db_manager import DatabaseManager
from logger import get_logger
from tools.memory_store import CrossSessionMemory

logger = get_logger("agent.nodes.memory")


def make_load_memory_node(db: DatabaseManager):
    """Create Node 01 (`load_memory`) bound to the shared DatabaseManager."""
    memory_store = CrossSessionMemory(db=db)

    def load_memory_node(state: AgentState) -> Dict[str, Any]:
        logger.info("[Node 01: load_memory] Loading cross-session context and SQLite stats")
        context = memory_store.load_context()
        logger.info("[Node 01: load_memory] Loaded memory context (%d chars)", len(context))
        return {
            "memory_context": context,
            "started_at": state.get("started_at") or time.monotonic(),
            "errors": list(state.get("errors") or []),
        }

    return load_memory_node


def make_save_memory_node(db: DatabaseManager):
    """Create Node 08 (`save_memory`) bound to the shared DatabaseManager."""
    memory_store = CrossSessionMemory(db=db)

    def save_memory_node(state: AgentState) -> Dict[str, Any]:
        logger.info("[Node 08: save_memory] Persisting daily statistics and session summary")
        elapsed = round(time.monotonic() - float(state.get("started_at", time.monotonic())), 2)
        total_scraped = int(state.get("total_scraped", 0))
        total_new = int(state.get("total_new", 0))
        total_applied = int(state.get("total_applied", 0))
        total_emailed = int(state.get("total_emailed", 0))
        total_failed = int(state.get("total_failed", 0))
        drip_sent = int(state.get("drip_emails_sent", 0))
        mode = "DRY-RUN" if state.get("dry_run", True) else "LIVE"

        db.record_daily_stats(
            total_scraped=total_scraped,
            total_new=total_new,
            total_applied=total_applied,
            total_emailed=total_emailed + drip_sent,
            total_failed=total_failed,
            run_time_seconds=elapsed,
        )

        summary = (
            f"[{mode}] Scraped {total_scraped} jobs ({total_new} new after filtering), "
            f"auto-applied to {total_applied}, sent {total_emailed} job cold emails + "
            f"{drip_sent} HR drip emails, {total_failed} failures in {elapsed:.1f}s."
        )
        memory_store.save_session(
            summary=summary,
            metadata={
                "mode": mode,
                "total_scraped": total_scraped,
                "total_new": total_new,
                "total_applied": total_applied,
                "total_emailed": total_emailed,
                "drip_emails_sent": drip_sent,
                "total_failed": total_failed,
                "run_time_seconds": elapsed,
            },
        )
        logger.info("[Node 08: save_memory] %s", summary)
        return {"memory_context": summary}

    return save_memory_node
