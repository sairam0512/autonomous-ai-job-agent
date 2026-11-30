"""Scrapers package exposing all portal scrapers and deterministic demo fixtures."""

from __future__ import annotations

from typing import Any, Dict, List

from database.db_manager import compute_job_hash
from scrapers.base_scraper import BaseScraper
from scrapers.internshala_scraper import InternshalaScraper
from scrapers.remoteok_scraper import RemoteOKScraper
from scrapers.remotive_scraper import RemotiveScraper
from scrapers.tavily_scraper import TavilyJobScraper
from scrapers.weworkremotely_scraper import WeWorkRemotelyScraper


def get_demo_jobs() -> List[Dict[str, Any]]:
    """Return realistic sample job listings for offline dry-run demos and testing."""
    raw = [
        {
            "job_url": "https://remoteok.com/remote-jobs/junior-genai-engineer-neuralscale-1001",
            "job_title": "Junior Generative AI & LangGraph Engineer",
            "company": "NeuralScale AI",
            "location": "Remote (India / Global)",
            "portal": "remoteok",
            "job_description": (
                "Looking for a Junior AI Engineer (0-2 years) skilled in Python, LangGraph, "
                "LangChain, RAG pipelines, Gemini API, FastAPI, and SQLite/PostgreSQL."
            ),
            "supports_auto_apply": False,
        },
        {
            "job_url": "https://internshala.com/internship/detail/ai-ml-intern-datavortex-1002",
            "job_title": "Machine Learning & NLP Intern",
            "company": "DataVortex Labs",
            "location": "Bengaluru / Hybrid",
            "portal": "internshala",
            "job_description": (
                "6-month internship for fresh graduates passionate about Python, PyTorch, NLP, "
                "transformers, Scikit-learn, and building Flask microservices."
            ),
            "supports_auto_apply": True,
        },
        {
            "job_url": "https://weworkremotely.com/remote-jobs/python-backend-ai-cloudpulse-1003",
            "job_title": "Python Backend Developer (AI Automation)",
            "company": "CloudPulse Systems",
            "location": "Remote",
            "portal": "weworkremotely",
            "job_description": (
                "Entry-level Python developer to build Playwright scrapers, REST APIs with Flask "
                "and FastAPI, Docker containers, and LLM workflow automation."
            ),
            "supports_auto_apply": False,
        },
        {
            "job_url": "https://remotive.com/remote-jobs/software-dev/junior-data-scientist-vectorforge-1004",
            "job_title": "Junior Data Scientist - LLM Evaluation",
            "company": "VectorForge AI",
            "location": "Remote",
            "portal": "remotive",
            "job_description": (
                "Seeking a fresh graduate Data Scientist with Python, SQL, deep learning, "
                "embedding models, and evaluation pipelines. Experience with Kubernetes is a plus."
            ),
            "supports_auto_apply": False,
        },
        {
            "job_url": "https://remoteok.com/remote-jobs/senior-vp-ai-architect-megacorp-1005",
            "job_title": "Senior Principal AI Architect (8+ years)",
            "company": "MegaCorp Enterprise",
            "location": "Remote",
            "portal": "remoteok",
            "job_description": "Requires 8+ years leading enterprise AI architecture and managing large teams.",
            "supports_auto_apply": False,
        },
        {
            "job_url": "https://weworkremotely.com/remote-jobs/php-wordpress-sales-agency-1006",
            "job_title": "WordPress & PHP Developer / Sales Support",
            "company": "WebShop Agency",
            "location": "Remote",
            "portal": "weworkremotely",
            "job_description": "Maintain WordPress sites in PHP and assist inbound BPO sales inquiries.",
            "supports_auto_apply": False,
        },
    ]
    for job in raw:
        job["job_hash"] = compute_job_hash(job["job_url"])
        job["apply_url"] = job["job_url"]
    return raw


__all__ = [
    "BaseScraper",
    "RemoteOKScraper",
    "RemotiveScraper",
    "WeWorkRemotelyScraper",
    "InternshalaScraper",
    "TavilyJobScraper",
    "get_demo_jobs",
]
