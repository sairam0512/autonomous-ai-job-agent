"""Cross-session memory manager (SQLite + semantic retrieval + optional mem0 + pruning)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from config import settings
from database.db_manager import DatabaseManager
from logger import get_logger
from tools.llm_client import compute_cosine_similarity

logger = get_logger("tools.memory_store")

try:
    from mem0 import MemoryClient  # type: ignore

    HAS_MEM0 = True
except ImportError:
    HAS_MEM0 = False


class CrossSessionMemory:
    """Manages persistent cross-session summaries with semantic search and storage pruning."""

    def __init__(self, db: DatabaseManager, user_id: str = "job_application_agent") -> None:
        self.db = db
        self.user_id = user_id
        self._mem0_client = None
        if settings.mem0_api_key and HAS_MEM0:
            try:
                self._mem0_client = MemoryClient(api_key=settings.mem0_api_key)
                logger.info("Connected optional mem0 semantic memory client")
            except Exception as exc:
                logger.warning("mem0 initialization failed (continuing with SQLite memory): %s", exc)

    def load_context(self, query: str = "recent job applications and outreach", limit: int = 5) -> str:
        """Load recent + semantically relevant past session memories and lifetime stats."""
        overview = self.db.get_overview_metrics()
        all_time = overview["all_time"]
        memories = self.db.get_recent_memories(limit=25)

        # Rank past memories semantically against the query (Bonus: semantic retrieval)
        scored_memories = sorted(
            memories,
            key=lambda m: (compute_cosine_similarity(query, m["summary"]), m["id"]),
            reverse=True,
        )[:limit]

        lines = [
            f"Lifetime stats: scraped={all_time['total_scraped']}, applied={all_time['total_applied']}, "
            f"emailed={all_time['total_emailed']}, failed={all_time['total_failed']}, "
            f"success_rate={all_time['success_rate']}%."
        ]

        if scored_memories:
            lines.append("Recent session history:")
            for mem in scored_memories:
                lines.append(f"- [{mem['run_date']}] {mem['summary']}")
        else:
            lines.append("No prior session memories recorded yet (initial run).")

        # Optional mem0 retrieval (cached for 24h to protect free-tier quota)
        if self._mem0_client:
            cache_key = f"mem0_search:{self.user_id}"
            cached_mem0 = self.db.get_api_cache(cache_key)
            if cached_mem0 is None:
                try:
                    raw = self._mem0_client.search(query, user_id=self.user_id, limit=3)
                    cached_mem0 = [item.get("memory", "") for item in (raw or []) if isinstance(item, dict)]
                    self.db.set_api_cache(cache_key, cached_mem0, ttl_hours=24)
                except Exception as exc:
                    logger.warning("mem0 search failed gracefully: %s", exc)
                    cached_mem0 = []
            if cached_mem0:
                lines.append("mem0 semantic notes: " + "; ".join(cached_mem0))

        return "\n".join(lines)

    def save_session(self, summary: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        """Persist today's summary to SQLite (and optional mem0), then prune old entries."""
        self.db.save_session_memory(summary=summary, metadata=metadata)
        pruned = self.db.prune_old_memories(keep_last=60)
        if pruned > 0:
            logger.info("Memory pruning removed %d old session entries", pruned)

        if self._mem0_client:
            try:
                self._mem0_client.add(summary, user_id=self.user_id)
            except Exception as exc:
                logger.warning("mem0 add failed gracefully: %s", exc)
