"""LangGraph StateGraph wiring for the 9-node Autonomous AI Job Application pipeline."""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, Optional

from agent.nodes import (
    make_apply_node,
    make_email_node,
    make_filter_node,
    make_hr_drip_node,
    make_load_memory_node,
    make_report_node,
    make_save_memory_node,
    make_score_node,
    make_scrape_node,
)
from agent.state import AgentState
from database.db_manager import DatabaseManager
from logger import get_logger
from tools.llm_client import GeminiLLMClient

logger = get_logger("agent.graph")

try:
    from langgraph.graph import END, START, StateGraph  # type: ignore

    HAS_LANGGRAPH = True
except ImportError:
    HAS_LANGGRAPH = False
    START = "__start__"
    END = "__end__"

    class _CompiledFallbackGraph:
        """Minimal LangGraph-compatible runtime fallback when langgraph is not installed."""

        def __init__(
            self,
            nodes: Dict[str, Callable[[AgentState], Dict[str, Any]]],
            edges: Dict[str, str],
            cond_edges: Dict[str, tuple[Callable[[AgentState], str], Dict[str, str]]],
        ) -> None:
            self._nodes = nodes
            self._edges = edges
            self._cond_edges = cond_edges

        def invoke(self, initial_state: AgentState) -> AgentState:
            state: Dict[str, Any] = dict(initial_state)
            current = self._edges.get(START, END)
            visited = 0
            while current != END and visited < 50:
                visited += 1
                node_fn = self._nodes[current]
                updates = node_fn(state)  # type: ignore[arg-type]
                if updates:
                    state.update(updates)
                if current in self._cond_edges:
                    router_fn, mapping = self._cond_edges[current]
                    branch = router_fn(state)  # type: ignore[arg-type]
                    current = mapping[branch]
                else:
                    current = self._edges.get(current, END)
            return state  # type: ignore[return-value]

    class StateGraph:  # type: ignore[no-redef]
        def __init__(self, _state_schema: Any) -> None:
            self._nodes: Dict[str, Callable[[AgentState], Dict[str, Any]]] = {}
            self._edges: Dict[str, str] = {}
            self._cond_edges: Dict[str, tuple[Callable[[AgentState], str], Dict[str, str]]] = {}

        def add_node(self, name: str, fn: Callable[[AgentState], Dict[str, Any]]) -> None:
            self._nodes[name] = fn

        def add_edge(self, src: str, dst: str) -> None:
            self._edges[src] = dst

        def add_conditional_edges(
            self,
            src: str,
            router: Callable[[AgentState], str],
            mapping: Dict[str, str],
        ) -> None:
            self._cond_edges[src] = (router, mapping)

        def compile(self) -> _CompiledFallbackGraph:
            return _CompiledFallbackGraph(self._nodes, self._edges, self._cond_edges)


def route_after_filter(state: AgentState) -> str:
    """Conditional edge after Node 03 (`filter`).

    If no new jobs pass filtering, skip `score -> apply -> email` and jump directly
    to `hr_drip` so daily outreach always executes regardless of scraping yield.
    """
    total_new = int(state.get("total_new", 0))
    if total_new > 0:
        logger.info("[Conditional Edge] %d new jobs found -> routing to 'score'", total_new)
        return "score"
    logger.info("[Conditional Edge] 0 new jobs found -> skipping score/apply/email, jumping to 'hr_drip'")
    return "hr_drip"


def build_agent_graph(
    db: Optional[DatabaseManager] = None,
    llm: Optional[GeminiLLMClient] = None,
):
    """Build and compile the 9-node stateful LangGraph pipeline."""
    database = db or DatabaseManager()
    llm_client = llm or GeminiLLMClient()

    workflow = StateGraph(AgentState)

    # Register all 9 specialized agent nodes
    workflow.add_node("load_memory", make_load_memory_node(database))
    workflow.add_node("scrape", make_scrape_node(database))
    workflow.add_node("filter", make_filter_node(database))
    workflow.add_node("score", make_score_node(database, llm_client))
    workflow.add_node("apply", make_apply_node(database))
    workflow.add_node("email", make_email_node(database, llm_client))
    workflow.add_node("hr_drip", make_hr_drip_node(database, llm_client))
    workflow.add_node("save_memory", make_save_memory_node(database))
    workflow.add_node("report", make_report_node(database, llm_client))

    # Wire directed edges
    workflow.add_edge(START, "load_memory")
    workflow.add_edge("load_memory", "scrape")
    workflow.add_edge("scrape", "filter")

    # Conditional routing after filter
    workflow.add_conditional_edges(
        "filter",
        route_after_filter,
        {
            "score": "score",
            "hr_drip": "hr_drip",
        },
    )

    workflow.add_edge("score", "apply")
    workflow.add_edge("apply", "email")
    workflow.add_edge("email", "hr_drip")
    workflow.add_edge("hr_drip", "save_memory")
    workflow.add_edge("save_memory", "report")
    workflow.add_edge("report", END)

    engine_name = "LangGraph" if HAS_LANGGRAPH else "FallbackStateGraph (install langgraph for native runtime)"
    logger.info("Compiled 9-node agent pipeline using %s", engine_name)
    return workflow.compile()


def run_pipeline(
    dry_run: bool = True,
    demo_mode: bool = False,
    db: Optional[DatabaseManager] = None,
    llm: Optional[GeminiLLMClient] = None,
) -> AgentState:
    """Execute one full end-to-end run of the Autonomous AI Job Application Agent."""
    database = db or DatabaseManager()
    compiled = build_agent_graph(db=database, llm=llm)
    initial_state: AgentState = {
        "memory_context": "",
        "raw_jobs": [],
        "total_scraped": 0,
        "new_jobs": [],
        "total_new": 0,
        "scored_jobs": [],
        "jobs_to_apply": [],
        "application_results": [],
        "jobs_for_email": [],
        "total_applied": 0,
        "total_failed": 0,
        "emails_sent": [],
        "total_emailed": 0,
        "drip_emails_sent": 0,
        "reply_summary": {},
        "report_html": "",
        "dry_run": dry_run,
        "demo_mode": demo_mode,
        "started_at": time.monotonic(),
        "errors": [],
    }
    logger.info("=== Pipeline execution started (dry_run=%s, demo_mode=%s) ===", dry_run, demo_mode)
    final_state = compiled.invoke(initial_state)
    logger.info("=== Pipeline execution finished ===")
    return final_state
