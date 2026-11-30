"""Gemini LLM client with RPM throttling, exponential backoff, JSON parsing & fallbacks."""

from __future__ import annotations

import json
import math
import re
import time
from collections import Counter, deque
from typing import Any, Deque, Dict, List, Optional, Tuple

from config import settings
from logger import get_logger

logger = get_logger("tools.llm_client")

try:
    from google import genai  # type: ignore

    HAS_GOOGLE_GENAI = True
except ImportError:
    HAS_GOOGLE_GENAI = False


def strip_markdown_fences(raw_text: str) -> str:
    """Strip ```json ... ``` or ``` ... ``` markdown wrappers before json.loads()."""
    text = (raw_text or "").strip()
    match = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return text


def compute_cosine_similarity(text_a: str, text_b: str) -> float:
    """Lightweight bag-of-words TF cosine similarity (0.0 to 1.0) for bonus semantic scoring."""
    tokens_a = re.findall(r"[a-zA-Z0-9+#]{2,}", (text_a or "").lower())
    tokens_b = re.findall(r"[a-zA-Z0-9+#]{2,}", (text_b or "").lower())
    if not tokens_a or not tokens_b:
        return 0.0
    vec_a = Counter(tokens_a)
    vec_b = Counter(tokens_b)
    common = set(vec_a.keys()) & set(vec_b.keys())
    dot = sum(vec_a[t] * vec_b[t] for t in common)
    mag_a = math.sqrt(sum(v * v for v in vec_a.values()))
    mag_b = math.sqrt(sum(v * v for v in vec_b.values()))
    if mag_a == 0 or mag_b == 0:
        return 0.0
    return round(dot / (mag_a * mag_b), 3)


class GeminiLLMClient:
    """Wrapper around Google Gemini Flash with free-tier rate limit protection & fallbacks."""

    BACKOFF_DELAYS = (5, 10, 20, 40)

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        max_rpm: Optional[int] = None,
    ) -> None:
        self.api_key = (api_key if api_key is not None else settings.gemini_api_key).strip()
        self.model_name = model_name or settings.gemini_model
        self.max_rpm = max_rpm or settings.gemini_max_rpm
        self._call_timestamps: Deque[float] = deque()
        self._client = None

        if self.api_key and HAS_GOOGLE_GENAI:
            try:
                self._client = genai.Client(api_key=self.api_key)
                logger.info("Initialized Gemini client (model=%s, max_rpm=%d)", self.model_name, self.max_rpm)
            except Exception as exc:
                logger.warning("Failed to initialize google-genai client: %s", exc)
        elif not self.api_key:
            logger.info("GEMINI_API_KEY not set — LLM calls will use deterministic local fallback")
        elif not HAS_GOOGLE_GENAI:
            logger.warning("google-genai not installed — LLM calls will use deterministic local fallback")

    @property
    def is_live(self) -> bool:
        return self._client is not None

    def _throttle(self) -> None:
        """Enforce conservative GEMINI_MAX_RPM sliding window."""
        now = time.monotonic()
        while self._call_timestamps and (now - self._call_timestamps[0]) > 60.0:
            self._call_timestamps.popleft()
        if len(self._call_timestamps) >= self.max_rpm:
            sleep_for = 60.0 - (now - self._call_timestamps[0]) + 0.25
            if sleep_for > 0:
                logger.info("Rate limit guard: sleeping %.1fs to stay within %d RPM", sleep_for, self.max_rpm)
                time.sleep(sleep_for)
        self._call_timestamps.append(time.monotonic())

    def generate_text(self, prompt: str) -> Optional[str]:
        """Call Gemini with exponential backoff on 429 rate-limit errors."""
        if not self._client:
            return None

        for attempt, backoff in enumerate((0,) + self.BACKOFF_DELAYS):
            if backoff > 0:
                logger.warning("Retrying Gemini API after %ds backoff (attempt %d)", backoff, attempt)
                time.sleep(backoff)
            try:
                self._throttle()
                response = self._client.models.generate_content(
                    model=self.model_name,
                    contents=prompt,
                )
                text = getattr(response, "text", None)
                if text:
                    return text.strip()
                return None
            except Exception as exc:
                err_str = str(exc).lower()
                is_retryable = (
                    "429" in err_str
                    or "503" in err_str
                    or "unavailable" in err_str
                    or "resource_exhausted" in err_str
                    or "rate limit" in err_str
                    or "rate_limit" in err_str
                    or "quota" in err_str
                )
                if is_retryable and attempt < len(self.BACKOFF_DELAYS):
                    logger.warning("Gemini transient/rate-limit error (retrying): %s", exc)
                    continue
                logger.error("Gemini API error (falling back safely): %s", exc)
                return None
        return None

    # ------------------------------------------------------------------
    # Batched Job Scoring (F3 + Bonus Breakdown & Skills-Gap Detection)
    # ------------------------------------------------------------------

    def score_jobs_batch(
        self,
        jobs: List[Dict[str, Any]],
        user_profile: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Score all filtered jobs in a SINGLE batched LLM call (with robust fallback)."""
        if not jobs:
            return []

        profile_text = " ".join(
            [
                user_profile.get("summary", ""),
                " ".join(user_profile.get("target_roles", [])),
                " ".join(user_profile.get("skills", [])),
            ]
        )

        # Precompute deterministic semantic similarity & skill match ratio for every job
        candidate_skills = [s.lower() for s in user_profile.get("skills", [])]
        compact_jobs = []
        for idx, job in enumerate(jobs):
            compact_jobs.append(
                {
                    "index": idx,
                    "job_hash": job["job_hash"],
                    "job_title": job["job_title"],
                    "company": job["company"],
                    "location": job["location"],
                    "portal": job["portal"],
                    "description": (job.get("job_description") or "")[:500],
                }
            )

        llm_scores_by_hash: Dict[str, Dict[str, Any]] = {}
        if self.is_live:
            prompt = (
                "You are an expert technical career advisor scoring job listings for a candidate.\n"
                f"CANDIDATE PROFILE:\n{json.dumps(user_profile, indent=2)}\n\n"
                f"JOB LISTINGS TO SCORE:\n{json.dumps(compact_jobs, indent=2)}\n\n"
                "Score every job from 0.0 to 10.0 based on skills alignment, experience level fit "
                "(penalize senior/5+ yr roles heavily), and role/location preference.\n"
                "Return a JSON array where each element has:\n"
                '  {"job_hash": "<hash>", "score": <float 0-10>, "relevance": <float 0-10>, '
                '"seniority_penalty": <float 0-5>, "skills_match_ratio": <float 0-1>, '
                '"missing_skills": ["skill1"], "reason": "<one concise sentence>"}\n'
                "Return ONLY valid JSON. No markdown, no explanation."
            )
            raw_resp = self.generate_text(prompt)
            if raw_resp:
                try:
                    cleaned = strip_markdown_fences(raw_resp)
                    parsed = json.loads(cleaned)
                    if isinstance(parsed, dict) and "scores" in parsed:
                        parsed = parsed["scores"]
                    if isinstance(parsed, list):
                        for item in parsed:
                            if isinstance(item, dict) and item.get("job_hash"):
                                llm_scores_by_hash[str(item["job_hash"])] = item
                        logger.info("Parsed batched Gemini scores for %d/%d jobs", len(llm_scores_by_hash), len(jobs))
                except json.JSONDecodeError as exc:
                    logger.warning("Failed to parse Gemini JSON scores (%s); falling back to heuristic scorer", exc)

        scored: List[Dict[str, Any]] = []
        known_tech_vocab = {
            "python", "pytorch", "tensorflow", "langchain", "langgraph", "rag", "llm", "nlp",
            "fastapi", "flask", "django", "sql", "sqlite", "postgresql", "docker", "kubernetes",
            "aws", "gcp", "azure", "spark", "airflow", "scikit-learn", "transformers", "playwright",
            "react", "typescript", "golang", "rust", "c++", "mlops",
        }

        for job in jobs:
            job_copy = dict(job)
            job_text = f"{job.get('job_title', '')} {job.get('job_description', '')} {job.get('location', '')}"
            job_lower = job_text.lower()
            sem_sim = compute_cosine_similarity(profile_text, job_text)

            matched_skills = [s for s in candidate_skills if s in job_lower]
            mentioned_tech = [t for t in known_tech_vocab if re.search(rf"\b{re.escape(t)}\b", job_lower)]
            missing_skills = [t for t in mentioned_tech if t not in candidate_skills][:5]
            skills_ratio = round(len(matched_skills) / max(len(mentioned_tech), 1), 2) if mentioned_tech else round(
                min(len(matched_skills) / 4.0, 1.0), 2
            )

            llm_item = llm_scores_by_hash.get(job["job_hash"])
            if llm_item is not None:
                base_score = max(0.0, min(10.0, float(llm_item.get("score", 5.0))))
                # Blend 85% LLM + 15% semantic similarity bonus
                blended = round(min(10.0, base_score * 0.85 + (sem_sim * 10.0) * 0.15 + 0.5), 2)
                breakdown = {
                    "llm_score": round(base_score, 2),
                    "semantic_similarity": sem_sim,
                    "relevance": round(float(llm_item.get("relevance", base_score)), 2),
                    "seniority_penalty": round(float(llm_item.get("seniority_penalty", 0.0)), 2),
                    "skills_match_ratio": round(float(llm_item.get("skills_match_ratio", skills_ratio)), 2),
                    "missing_skills": llm_item.get("missing_skills", missing_skills),
                    "reason": str(llm_item.get("reason", "Scored by Gemini Flash")),
                    "scorer": "gemini",
                }
                final_score = round(min(10.0, max(0.0, blended)), 2)
            else:
                final_score, breakdown = self._heuristic_score(
                    job=job_copy,
                    user_profile=user_profile,
                    matched_skills=matched_skills,
                    missing_skills=missing_skills,
                    skills_ratio=skills_ratio,
                    sem_sim=sem_sim,
                )

            job_copy["relevance_score"] = final_score
            job_copy["score_breakdown"] = breakdown
            job_copy["notes"] = (
                f"Score {final_score}/10 | Match {int(breakdown['skills_match_ratio']*100)}% | "
                f"SemSim {sem_sim} | Gap: {', '.join(breakdown['missing_skills']) or 'None'} | "
                f"{breakdown['reason']}"
            )
            scored.append(job_copy)

        scored.sort(key=lambda j: j["relevance_score"], reverse=True)
        return scored

    def _heuristic_score(
        self,
        job: Dict[str, Any],
        user_profile: Dict[str, Any],
        matched_skills: List[str],
        missing_skills: List[str],
        skills_ratio: float,
        sem_sim: float,
    ) -> Tuple[float, Dict[str, Any]]:
        """Deterministic fallback scorer when Gemini API is unavailable."""
        title_lower = (job.get("job_title") or "").lower()
        desc_lower = (job.get("job_description") or "").lower()
        loc_lower = (job.get("location") or "").lower()

        role_bonus = 0.0
        for role in user_profile.get("target_roles", []):
            role_tokens = [w for w in role.lower().split() if len(w) > 2]
            if any(tok in title_lower for tok in role_tokens):
                role_bonus = 2.2
                break

        junior_bonus = 1.2 if any(k in title_lower or k in desc_lower for k in ("junior", "intern", "fresher", "entry", "0-2", "graduate")) else 0.3
        loc_bonus = 0.8 if any(loc.lower() in loc_lower for loc in user_profile.get("preferences", {}).get("preferred_locations", ["remote"])) else 0.0
        seniority_penalty = 3.5 if any(k in title_lower for k in ("senior", "lead", "principal", "director", "staff")) else 0.0

        skill_points = min(4.2, len(matched_skills) * 0.85)
        sem_points = min(1.8, sem_sim * 5.0)
        raw_score = 1.5 + role_bonus + junior_bonus + loc_bonus + skill_points + sem_points - seniority_penalty
        final_score = round(max(0.0, min(10.0, raw_score)), 2)

        breakdown = {
            "llm_score": None,
            "semantic_similarity": sem_sim,
            "relevance": final_score,
            "seniority_penalty": seniority_penalty,
            "skills_match_ratio": skills_ratio,
            "missing_skills": missing_skills,
            "reason": (
                f"Fallback scorer: matched {len(matched_skills)} skills "
                f"({', '.join(matched_skills[:4]) or 'general fit'})"
            ),
            "scorer": "heuristic_fallback",
        }
        return final_score, breakdown

    # ------------------------------------------------------------------
    # Personalized Cold Email Generation (F5)
    # ------------------------------------------------------------------

    def generate_cold_email(
        self,
        job: Dict[str, Any],
        user_profile: Dict[str, Any],
        hr_name: str = "",
    ) -> Dict[str, str]:
        """Generate a tailored, conversational cold email subject & body with safe fallback."""
        candidate_name = user_profile.get("name", "Candidate")
        skills = ", ".join(user_profile.get("skills", [])[:6])
        github = user_profile.get("links", {}).get("github", "")
        portfolio = user_profile.get("links", {}).get("portfolio", "")
        projects = user_profile.get("projects", [])
        highlight_project = projects[0]["name"] if projects else "production AI automation projects"

        if self.is_live:
            prompt = (
                "Write a concise, genuine, conversational cold email (under 140 words) from a job candidate "
                "applying directly to a hiring manager / recruiter. Avoid generic clichés.\n"
                f"Candidate: {json.dumps(user_profile)}\n"
                f"Target Role: {job.get('job_title')} at {job.get('company')} ({job.get('location')})\n"
                f"Job Summary: {(job.get('job_description') or '')[:600]}\n"
                f"Recipient Name: {hr_name or 'Hiring Team'}\n\n"
                'Return a JSON object with exactly two keys: {"subject": "...", "body": "..."}\n'
                "Return ONLY valid JSON. No markdown, no explanation."
            )
            raw = self.generate_text(prompt)
            if raw:
                try:
                    parsed = json.loads(strip_markdown_fences(raw))
                    if isinstance(parsed, dict) and parsed.get("subject") and parsed.get("body"):
                        return {
                            "subject": str(parsed["subject"]).strip(),
                            "body": str(parsed["body"]).strip(),
                            "generator": "gemini",
                        }
                except json.JSONDecodeError as exc:
                    logger.warning("Cold email JSON parse failed (%s); using template fallback", exc)

        # Hardcoded high-quality fallback template
        greeting = f"Hi {hr_name}," if hr_name else f"Hi {job.get('company', 'Hiring')} Team,"
        role_title = job.get("job_title", "AI/Python Engineer")
        company = job.get("company", "your team")
        links_line = " | ".join(x for x in [github, portfolio] if x)
        body = (
            f"{greeting}\n\n"
            f"I came across the {role_title} opening at {company} and was excited by how closely it aligns "
            f"with my recent work in {skills}.\n\n"
            f"Recently, I built {highlight_project} and have hands-on experience shipping clean, reliable Python "
            f"and AI systems end-to-end. I've attached my resume for a quick look and would love a brief 10-minute "
            f"chat to discuss how I could contribute to {company}.\n\n"
            f"Best regards,\n"
            f"{candidate_name}\n"
            f"{links_line}"
        ).strip()
        return {
            "subject": f"Application: {role_title} — {candidate_name}",
            "body": body,
            "generator": "template_fallback",
        }

    # ------------------------------------------------------------------
    # Recruiter Reply Classification (Bonus F5 / F9)
    # ------------------------------------------------------------------

    def classify_email_reply(self, subject: str, body_snippet: str) -> str:
        """Classify an incoming recruiter email into: positive | bounce | auto-reply."""
        combined = f"{subject} {body_snippet}".lower()

        bounce_markers = (
            "delivery status notification",
            "undeliverable",
            "address not found",
            "mailer-daemon",
            "mail delivery failed",
            "550 5.1.1",
            "mailbox unavailable",
        )
        if any(m in combined for m in bounce_markers):
            return "bounce"

        auto_markers = (
            "out of office",
            "automatic reply",
            "auto-reply",
            "thank you for your application",
            "we have received your application",
            "do not reply",
            "noreply",
        )
        if any(m in combined for m in auto_markers):
            return "auto-reply"

        positive_markers = (
            "interview",
            "schedule a call",
            "next steps",
            "shortlisted",
            "would love to chat",
            "availability",
            "technical round",
            "assessment link",
        )
        if any(m in combined for m in positive_markers):
            return "positive"

        if self.is_live:
            prompt = (
                "Classify this email reply to a job application into EXACTLY one label: "
                '"positive", "bounce", or "auto-reply".\n'
                f"Subject: {subject}\nSnippet: {body_snippet[:400]}\n"
                'Return ONLY valid JSON: {"label": "..."}. No markdown, no explanation.'
            )
            raw = self.generate_text(prompt)
            if raw:
                try:
                    parsed = json.loads(strip_markdown_fences(raw))
                    label = str(parsed.get("label", "")).strip().lower()
                    if label in {"positive", "bounce", "auto-reply"}:
                        return label
                except Exception:
                    pass

        return "auto-reply"
