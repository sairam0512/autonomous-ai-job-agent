"""Node 04: Batched LLM-powered job scoring and Top-N selection node."""

from __future__ import annotations

from typing import Any, Dict, List

from agent.state import AgentState
from config import settings
from database.db_manager import DatabaseManager
from logger import get_logger
from tools.llm_client import GeminiLLMClient

logger = get_logger("agent.nodes.score")


def make_score_node(db: DatabaseManager, llm: GeminiLLMClient):
    """Create Node 04 (`score`) using a single batched LLM prompt with SQLite persistence."""

    def score_node(state: AgentState) -> Dict[str, Any]:
        new_jobs = state.get("new_jobs") or []
        if not new_jobs:
            logger.info("[Node 04: score] No new jobs to score")
            return {"scored_jobs": [], "jobs_to_apply": []}

        user_profile = settings.load_user_profile()
        logger.info("[Node 04: score] Scoring %d new jobs in a single batch", len(new_jobs))

        scored_jobs = llm.score_jobs_batch(jobs=new_jobs, user_profile=user_profile)

        for job in scored_jobs:
            db.update_job_score(
                job_hash=job["job_hash"],
                score=job["relevance_score"],
                notes=job.get("notes", ""),
            )

        selected: List[Dict[str, Any]] = [
            job for job in scored_jobs if float(job.get("relevance_score", 0.0)) >= settings.score_threshold
        ][: settings.max_apply_per_day]

        logger.info(
            "[Node 04: score] Selected %d/%d jobs meeting threshold >= %.1f (max_per_day=%d)",
            len(selected),
            len(scored_jobs),
            settings.score_threshold,
            settings.max_apply_per_day,
        )
        return {
            "scored_jobs": scored_jobs,
            "jobs_to_apply": selected,
        }

    return score_node
