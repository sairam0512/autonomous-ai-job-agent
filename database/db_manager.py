"""Centralized SQLite database manager for the Autonomous AI Job Application Agent.

Implements the four required tables:
- applications
- hr_contacts
- daily_stats
- drip_outreach

Plus supporting tables for cross-session memory, API quota caching, and IMAP reply tracking:
- session_memories
- api_cache
- inbox_replies
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional

from config import settings
from logger import get_logger

logger = get_logger("database")


def compute_job_hash(job_url: str) -> str:
    """Return SHA-256[:16] hex digest of a normalized job URL."""
    normalized = (job_url or "").strip().lower().rstrip("/")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


class DatabaseManager:
    """Single centralized manager for all SQLite CRUD and analytics operations."""

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        self.db_path = Path(db_path) if db_path else settings.database_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Generator[sqlite3.Connection, None, None]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        """Create all required and supporting SQLite tables if they do not exist."""
        with self._connect() as conn:
            conn.executescript(
                """
                -- 1. Required table: applications
                CREATE TABLE IF NOT EXISTS applications (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_hash        TEXT UNIQUE NOT NULL,
                    job_url         TEXT,
                    job_title       TEXT,
                    company         TEXT,
                    location        TEXT,
                    portal          TEXT,
                    job_description TEXT,
                    status          TEXT DEFAULT 'new',
                    applied_date    TEXT,
                    hr_email        TEXT,
                    email_sent      INTEGER DEFAULT 0,
                    relevance_score REAL DEFAULT 0,
                    notes           TEXT,
                    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
                );

                -- 2. Required table: hr_contacts
                CREATE TABLE IF NOT EXISTS hr_contacts (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    company         TEXT,
                    company_domain  TEXT,
                    hr_name         TEXT,
                    hr_email        TEXT,
                    source          TEXT,
                    verified        INTEGER DEFAULT 0,
                    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(company_domain, hr_email)
                );

                -- 3. Required table: daily_stats
                CREATE TABLE IF NOT EXISTS daily_stats (
                    date             TEXT PRIMARY KEY,
                    total_scraped    INTEGER DEFAULT 0,
                    total_new        INTEGER DEFAULT 0,
                    total_applied    INTEGER DEFAULT 0,
                    total_emailed    INTEGER DEFAULT 0,
                    total_failed     INTEGER DEFAULT 0,
                    run_time_seconds REAL DEFAULT 0
                );

                -- 4. Required table: drip_outreach
                CREATE TABLE IF NOT EXISTS drip_outreach (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    email       TEXT UNIQUE NOT NULL,
                    name        TEXT,
                    company     TEXT,
                    designation TEXT,
                    sent_date   TEXT,
                    status      TEXT DEFAULT 'pending'
                );

                -- 5. Supporting table: session_memories (cross-session context)
                CREATE TABLE IF NOT EXISTS session_memories (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_date    TEXT NOT NULL,
                    summary     TEXT NOT NULL,
                    metadata    TEXT,
                    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
                );

                -- 6. Supporting table: api_cache (quota protection)
                CREATE TABLE IF NOT EXISTS api_cache (
                    cache_key   TEXT PRIMARY KEY,
                    response    TEXT NOT NULL,
                    expires_at  TEXT NOT NULL,
                    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
                );

                -- 7. Supporting table: inbox_replies (IMAP monitoring)
                CREATE TABLE IF NOT EXISTS inbox_replies (
                    id             INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_id     TEXT UNIQUE NOT NULL,
                    sender         TEXT,
                    subject        TEXT,
                    classification TEXT,
                    snippet        TEXT,
                    received_at    TEXT,
                    created_at     TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(status);
                CREATE INDEX IF NOT EXISTS idx_applications_portal ON applications(portal);
                CREATE INDEX IF NOT EXISTS idx_applications_created ON applications(created_at);
                CREATE INDEX IF NOT EXISTS idx_hr_contacts_domain ON hr_contacts(company_domain);
                CREATE INDEX IF NOT EXISTS idx_drip_status ON drip_outreach(status);
                """
            )
        logger.debug("SQLite schema initialized at %s", self.db_path)

    # ------------------------------------------------------------------
    # Applications CRUD
    # ------------------------------------------------------------------

    def job_exists(self, job_hash: str) -> bool:
        """Check whether a job_hash already exists in applications."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM applications WHERE job_hash = ? LIMIT 1",
                (job_hash,),
            ).fetchone()
            return row is not None

    def get_existing_job_hashes(self) -> set[str]:
        """Return the set of all stored job hashes for fast in-memory deduplication."""
        with self._connect() as conn:
            rows = conn.execute("SELECT job_hash FROM applications").fetchall()
            return {r["job_hash"] for r in rows}

    def is_already_processed(self, job_hash: str) -> bool:
        """Return True if the job has already been applied to or emailed."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT status, email_sent FROM applications WHERE job_hash = ?",
                (job_hash,),
            ).fetchone()
            if not row:
                return False
            return row["status"] in {"applied", "email_sent"} or bool(row["email_sent"])

    def insert_job(self, job: Dict[str, Any]) -> Optional[int]:
        """Insert a new job listing. Returns row id if inserted, None if duplicate."""
        job_url = job.get("job_url") or job.get("url") or ""
        job_hash = job.get("job_hash") or compute_job_hash(job_url)
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO applications (
                    job_hash, job_url, job_title, company, location,
                    portal, job_description, status, relevance_score, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_hash,
                    job_url,
                    job.get("job_title") or job.get("title") or "Untitled Role",
                    job.get("company") or "Unknown Company",
                    job.get("location") or "Remote",
                    job.get("portal") or "unknown",
                    job.get("job_description") or job.get("description") or "",
                    job.get("status") or "new",
                    float(job.get("relevance_score", 0.0)),
                    job.get("notes") or "",
                ),
            )
            return cursor.lastrowid if cursor.rowcount > 0 else None

    def update_job_score(self, job_hash: str, score: float, notes: str = "") -> None:
        """Store LLM relevance score and optional scoring breakdown notes."""
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE applications
                SET relevance_score = ?, notes = CASE WHEN ? != '' THEN ? ELSE notes END
                WHERE job_hash = ?
                """,
                (float(score), notes, notes, job_hash),
            )

    def update_application_status(
        self,
        job_hash: str,
        status: str,
        hr_email: Optional[str] = None,
        email_sent: Optional[int] = None,
        notes: Optional[str] = None,
    ) -> None:
        """Update job processing status, applied_date, email flags, and notes."""
        applied_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S") if status in {"applied", "email_sent"} else None
        fields = ["status = ?"]
        params: List[Any] = [status]

        if applied_date is not None:
            fields.append("applied_date = ?")
            params.append(applied_date)
        if hr_email is not None:
            fields.append("hr_email = ?")
            params.append(hr_email)
        if email_sent is not None:
            fields.append("email_sent = ?")
            params.append(int(email_sent))
        if notes is not None:
            fields.append("notes = ?")
            params.append(notes)

        params.append(job_hash)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE applications SET {', '.join(fields)} WHERE job_hash = ?",
                params,
            )

    def get_applications(
        self,
        status: Optional[str] = None,
        portal: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        """Query applications with optional filters for the dashboard and reports."""
        clauses: List[str] = []
        params: List[Any] = []
        if status and status != "all":
            clauses.append("status = ?")
            params.append(status)
        if portal and portal != "all":
            clauses.append("portal = ?")
            params.append(portal)
        if search:
            clauses.append("(LOWER(job_title) LIKE ? OR LOWER(company) LIKE ? OR LOWER(location) LIKE ?)")
            term = f"%{search.lower()}%"
            params.extend([term, term, term])

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM applications
                {where}
                ORDER BY relevance_score DESC, created_at DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    def get_emailed_applications(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Return jobs for which cold emails were sent."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM applications
                WHERE email_sent = 1 OR status = 'email_sent'
                ORDER BY applied_date DESC, created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def count_emails_sent_today(self) -> int:
        """Count total cold emails + drip emails sent on the current date."""
        today = datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            app_count = conn.execute(
                "SELECT COUNT(*) AS c FROM applications WHERE email_sent = 1 AND applied_date LIKE ?",
                (f"{today}%",),
            ).fetchone()["c"]
            drip_count = conn.execute(
                "SELECT COUNT(*) AS c FROM drip_outreach WHERE status = 'sent' AND sent_date LIKE ?",
                (f"{today}%",),
            ).fetchone()["c"]
            return int(app_count) + int(drip_count)

    # ------------------------------------------------------------------
    # HR Contacts Cache CRUD
    # ------------------------------------------------------------------

    def get_cached_hr_contacts(self, company_domain: str) -> List[Dict[str, Any]]:
        """Retrieve cached HR contacts for a company domain."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM hr_contacts
                WHERE LOWER(company_domain) = LOWER(?)
                ORDER BY verified DESC, created_at DESC
                """,
                (company_domain,),
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_hr_contact(
        self,
        company: str,
        company_domain: str,
        hr_email: str,
        source: str,
        hr_name: str = "",
        verified: int = 0,
    ) -> None:
        """Insert or update an HR contact record."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO hr_contacts (company, company_domain, hr_name, hr_email, source, verified)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_domain, hr_email) DO UPDATE SET
                    verified = MAX(verified, excluded.verified),
                    hr_name = CASE WHEN excluded.hr_name != '' THEN excluded.hr_name ELSE hr_name END
                """,
                (company, company_domain.lower(), hr_name, hr_email.lower(), source, int(verified)),
            )

    def get_all_hr_contacts(self, limit: int = 200) -> List[Dict[str, Any]]:
        """List discovered HR contacts."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM hr_contacts ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Daily Stats CRUD
    # ------------------------------------------------------------------

    def record_daily_stats(
        self,
        total_scraped: int,
        total_new: int,
        total_applied: int,
        total_emailed: int,
        total_failed: int,
        run_time_seconds: float,
        stat_date: Optional[str] = None,
    ) -> None:
        """Accumulate or insert daily statistics for YYYY-MM-DD."""
        date_str = stat_date or datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO daily_stats (
                    date, total_scraped, total_new, total_applied,
                    total_emailed, total_failed, run_time_seconds
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(date) DO UPDATE SET
                    total_scraped = total_scraped + excluded.total_scraped,
                    total_new = total_new + excluded.total_new,
                    total_applied = total_applied + excluded.total_applied,
                    total_emailed = total_emailed + excluded.total_emailed,
                    total_failed = total_failed + excluded.total_failed,
                    run_time_seconds = run_time_seconds + excluded.run_time_seconds
                """,
                (
                    date_str,
                    int(total_scraped),
                    int(total_new),
                    int(total_applied),
                    int(total_emailed),
                    int(total_failed),
                    round(float(run_time_seconds), 2),
                ),
            )

    def get_daily_stats(self, days: int = 7) -> List[Dict[str, Any]]:
        """Return the last N days of daily_stats ordered chronologically."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM daily_stats
                ORDER BY date DESC
                LIMIT ?
                """,
                (days,),
            ).fetchall()
            return list(reversed([dict(r) for r in rows]))

    def get_overview_metrics(self) -> Dict[str, Any]:
        """Compute live overview metrics: today vs. all-time + success rate + portal breakdown."""
        today = datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            today_row = conn.execute("SELECT * FROM daily_stats WHERE date = ?", (today,)).fetchone()
            all_time = conn.execute(
                """
                SELECT
                    COALESCE(SUM(total_scraped), 0) AS total_scraped,
                    COALESCE(SUM(total_new), 0) AS total_new,
                    COALESCE(SUM(total_applied), 0) AS total_applied,
                    COALESCE(SUM(total_emailed), 0) AS total_emailed,
                    COALESCE(SUM(total_failed), 0) AS total_failed
                FROM daily_stats
                """
            ).fetchone()

            status_counts = {
                row["status"]: row["cnt"]
                for row in conn.execute("SELECT status, COUNT(*) AS cnt FROM applications GROUP BY status").fetchall()
            }
            portal_counts = {
                row["portal"]: row["cnt"]
                for row in conn.execute("SELECT portal, COUNT(*) AS cnt FROM applications GROUP BY portal").fetchall()
            }
            drip_counts = {
                row["status"]: row["cnt"]
                for row in conn.execute("SELECT status, COUNT(*) AS cnt FROM drip_outreach GROUP BY status").fetchall()
            }
            reply_counts = {
                row["classification"]: row["cnt"]
                for row in conn.execute(
                    "SELECT classification, COUNT(*) AS cnt FROM inbox_replies GROUP BY classification"
                ).fetchall()
            }

            total_success = int(all_time["total_applied"]) + int(all_time["total_emailed"])
            total_attempts = total_success + int(all_time["total_failed"])
            success_rate = round((total_success / total_attempts) * 100, 1) if total_attempts > 0 else 0.0

            return {
                "today": dict(today_row)
                if today_row
                else {
                    "date": today,
                    "total_scraped": 0,
                    "total_new": 0,
                    "total_applied": 0,
                    "total_emailed": 0,
                    "total_failed": 0,
                    "run_time_seconds": 0.0,
                },
                "all_time": {
                    "total_scraped": int(all_time["total_scraped"]),
                    "total_new": int(all_time["total_new"]),
                    "total_applied": int(all_time["total_applied"]),
                    "total_emailed": int(all_time["total_emailed"]),
                    "total_failed": int(all_time["total_failed"]),
                    "success_rate": success_rate,
                },
                "status_counts": status_counts,
                "portal_counts": portal_counts,
                "drip_counts": drip_counts,
                "reply_counts": reply_counts,
            }

    # ------------------------------------------------------------------
    # Drip Outreach CRUD
    # ------------------------------------------------------------------

    def sync_drip_contacts(self, contacts: List[Dict[str, str]]) -> int:
        """Insert HR drip contacts (ignoring duplicates by email). Returns inserted count."""
        inserted = 0
        with self._connect() as conn:
            for c in contacts:
                email = (c.get("email") or "").strip().lower()
                if not email:
                    continue
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO drip_outreach (email, name, company, designation, status)
                    VALUES (?, ?, ?, ?, 'pending')
                    """,
                    (
                        email,
                        (c.get("name") or "").strip(),
                        (c.get("company") or "").strip(),
                        (c.get("designation") or "").strip(),
                    ),
                )
                if cur.rowcount > 0:
                    inserted += 1
        return inserted

    def get_pending_drip_batch(self, limit: int = 5) -> List[Dict[str, Any]]:
        """Fetch next sequential batch of pending drip contacts."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM drip_outreach
                WHERE status = 'pending'
                ORDER BY id ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_drip_status(self, email: str, status: str) -> None:
        """Update status of a drip contact: pending | sent | invalid | failed."""
        sent_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S") if status == "sent" else None
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE drip_outreach
                SET status = ?, sent_date = COALESCE(?, sent_date)
                WHERE LOWER(email) = LOWER(?)
                """,
                (status, sent_date, email),
            )

    def get_all_drip_contacts(self, limit: int = 200) -> List[Dict[str, Any]]:
        """Return drip outreach records."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM drip_outreach ORDER BY id ASC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Session Memory, API Cache & Inbox Replies
    # ------------------------------------------------------------------

    def save_session_memory(self, summary: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        """Persist a daily session summary."""
        run_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO session_memories (run_date, summary, metadata) VALUES (?, ?, ?)",
                (run_date, summary, json.dumps(metadata or {})),
            )

    def get_recent_memories(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Retrieve recent session summaries."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM session_memories ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def prune_old_memories(self, keep_last: int = 60) -> int:
        """Prune older session memories to keep storage bounded (Bonus feature)."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                DELETE FROM session_memories
                WHERE id NOT IN (
                    SELECT id FROM session_memories ORDER BY id DESC LIMIT ?
                )
                """,
                (keep_last,),
            )
            return cur.rowcount

    def get_api_cache(self, cache_key: str) -> Optional[Any]:
        """Return cached JSON value if present and not expired."""
        now_iso = datetime.now().isoformat()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT response, expires_at FROM api_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if not row:
                return None
            if row["expires_at"] < now_iso:
                conn.execute("DELETE FROM api_cache WHERE cache_key = ?", (cache_key,))
                return None
            try:
                return json.loads(row["response"])
            except json.JSONDecodeError:
                return None

    def set_api_cache(self, cache_key: str, value: Any, ttl_hours: int = 24) -> None:
        """Store JSON-serializable response in local cache."""
        expires_at = (datetime.now() + timedelta(hours=ttl_hours)).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO api_cache (cache_key, response, expires_at)
                VALUES (?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    response = excluded.response,
                    expires_at = excluded.expires_at,
                    created_at = CURRENT_TIMESTAMP
                """,
                (cache_key, json.dumps(value), expires_at),
            )

    def insert_inbox_reply(
        self,
        message_id: str,
        sender: str,
        subject: str,
        classification: str,
        snippet: str,
        received_at: str,
    ) -> None:
        """Record a classified recruiter reply from IMAP inbox monitoring."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO inbox_replies (
                    message_id, sender, subject, classification, snippet, received_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (message_id, sender, subject, classification, snippet, received_at),
            )

    def get_inbox_replies(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Fetch recent classified inbox replies."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM inbox_replies ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]
