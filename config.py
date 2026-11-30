"""Centralized configuration loader for the Autonomous AI Job Application Agent."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _parse_csv_env(name: str, default: str) -> List[str]:
    raw = os.getenv(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


def _parse_bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _resolve_path(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (BASE_DIR / p)


@dataclass
class Settings:
    """Application settings loaded from environment variables and defaults."""

    # LLM / Gemini
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", "").strip())
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip())
    gemini_max_rpm: int = field(default_factory=lambda: int(os.getenv("GEMINI_MAX_RPM", "12")))

    # Gmail SMTP / IMAP
    gmail_address: str = field(default_factory=lambda: os.getenv("GMAIL_ADDRESS", "").strip())
    gmail_app_password: str = field(default_factory=lambda: os.getenv("GMAIL_APP_PASSWORD", "").strip())
    report_recipient_email: str = field(
        default_factory=lambda: os.getenv("REPORT_RECIPIENT_EMAIL", os.getenv("GMAIL_ADDRESS", "")).strip()
    )

    # Optional APIs
    tavily_api_key: str = field(default_factory=lambda: os.getenv("TAVILY_API_KEY", "").strip())
    mem0_api_key: str = field(default_factory=lambda: os.getenv("MEM0_API_KEY", "").strip())
    apollo_api_key: str = field(default_factory=lambda: os.getenv("APOLLO_API_KEY", "").strip())
    snov_client_id: str = field(default_factory=lambda: os.getenv("SNOV_CLIENT_ID", "").strip())
    snov_client_secret: str = field(default_factory=lambda: os.getenv("SNOV_CLIENT_SECRET", "").strip())

    # Portal credentials (optional for auto-apply)
    internshala_email: str = field(default_factory=lambda: os.getenv("INTERNSHALA_EMAIL", "").strip())
    internshala_password: str = field(default_factory=lambda: os.getenv("INTERNSHALA_PASSWORD", "").strip())

    # Scraping & Filter rules
    search_keywords: List[str] = field(
        default_factory=lambda: _parse_csv_env(
            "SEARCH_KEYWORDS",
            "python,ai,machine learning,data science,nlp,backend,genai,llm",
        )
    )
    search_locations: List[str] = field(
        default_factory=lambda: _parse_csv_env(
            "SEARCH_LOCATIONS",
            "remote,india,bangalore,hyderabad,pune",
        )
    )
    whitelist_keywords: List[str] = field(
        default_factory=lambda: _parse_csv_env(
            "WHITELIST_KEYWORDS",
            "python,machine learning,deep learning,nlp,ai,genai,llm,langchain,langgraph,"
            "data science,data engineer,ml engineer,backend,fastapi,flask,pytorch,"
            "tensorflow,rag,agent,software engineer,developer",
        )
    )
    blacklist_keywords: List[str] = field(
        default_factory=lambda: _parse_csv_env(
            "BLACKLIST_KEYWORDS",
            "java,php,wordpress,sales,bpo,telecalling,ruby,drupal,sap,cobol,"
            "manual testing,business development,marketing,recruiter,hr executive,accounting",
        )
    )
    senior_exclude_keywords: List[str] = field(
        default_factory=lambda: _parse_csv_env(
            "SENIOR_EXCLUDE_KEYWORDS",
            "senior,sr.,lead,principal,staff,director,vp,vice president,cto,chief,"
            "architect,manager,head of,5+ years,6+ years,7+ years,8+ years,10+ years",
        )
    )

    # Thresholds & Limits
    score_threshold: float = field(default_factory=lambda: float(os.getenv("SCORE_THRESHOLD", "6.5")))
    max_apply_per_day: int = field(default_factory=lambda: int(os.getenv("MAX_APPLY_PER_DAY", "10")))
    max_emails_per_day: int = field(default_factory=lambda: int(os.getenv("MAX_EMAILS_PER_DAY", "15")))
    hr_drip_daily_batch: int = field(default_factory=lambda: int(os.getenv("HR_DRIP_DAILY_BATCH", "5")))
    email_delay_min_sec: int = field(default_factory=lambda: int(os.getenv("EMAIL_DELAY_MIN_SEC", "15")))
    email_delay_max_sec: int = field(default_factory=lambda: int(os.getenv("EMAIL_DELAY_MAX_SEC", "30")))

    # Paths
    database_path: Path = field(default_factory=lambda: _resolve_path(os.getenv("DATABASE_PATH", "data/job_agent.db")))
    user_profile_path: Path = field(default_factory=lambda: _resolve_path(os.getenv("USER_PROFILE_PATH", "user_profile.json")))
    resume_path: Path = field(default_factory=lambda: _resolve_path(os.getenv("RESUME_PATH", "data/sample_resume.pdf")))
    hr_contacts_csv_path: Path = field(
        default_factory=lambda: _resolve_path(os.getenv("HR_CONTACTS_CSV_PATH", "data/hr_contacts_sample.csv"))
    )
    log_dir: Path = field(default_factory=lambda: _resolve_path(os.getenv("LOG_DIR", "logs")))
    reports_dir: Path = field(default_factory=lambda: _resolve_path(os.getenv("REPORTS_DIR", "reports")))

    # Scheduler & Dashboard
    schedule_time: str = field(default_factory=lambda: os.getenv("SCHEDULE_TIME", "09:00").strip())
    timezone: str = field(default_factory=lambda: os.getenv("TIMEZONE", "Asia/Kolkata").strip())
    dashboard_host: str = field(
        default_factory=lambda: os.getenv("DASHBOARD_HOST", "0.0.0.0" if os.getenv("PORT") else "127.0.0.1").strip()
    )
    dashboard_port: int = field(
        default_factory=lambda: int(os.getenv("PORT", os.getenv("DASHBOARD_PORT", "5000")))
    )
    use_playwright_stealth: bool = field(default_factory=lambda: _parse_bool_env("USE_PLAYWRIGHT_STEALTH", False))
    dry_run: bool = field(default_factory=lambda: _parse_bool_env("DRY_RUN", True))

    def load_user_profile(self) -> Dict[str, Any]:
        """Load the candidate profile JSON from disk."""
        if not self.user_profile_path.exists():
            return {
                "name": "Candidate",
                "email": self.gmail_address or "candidate@example.com",
                "experience_level": "Fresher / Junior (0-2 years)",
                "years_of_experience": 1,
                "target_roles": ["AI/ML Engineer", "Python Developer"],
                "skills": ["Python", "Machine Learning", "NLP", "LLM", "SQL"],
                "preferences": {"work_modes": ["remote"], "avoid_senior_roles": True},
                "links": {},
                "summary": "Entry-level AI and Python engineer.",
            }
        with self.user_profile_path.open("r", encoding="utf-8") as f:
            return json.load(f)


def get_settings() -> Settings:
    """Create a fresh Settings instance reflecting current environment variables."""
    return Settings()


settings = get_settings()
