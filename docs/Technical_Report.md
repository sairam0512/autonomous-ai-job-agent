# Technical Report: Autonomous AI Job Application Agent

**Author:** Pasham Bugga Sai Ram Reddy  
**Education:** B.Tech (CSE), TKR Engineering College (2023–2026)  
**GitHub:** https://github.com/sairam0512 | **Portfolio:** https://sairam-portfoilo.vercel.app/  
**Date:** November 2026

---

## 1. Problem Statement & Motivation

Searching for entry-level software engineering and AI roles across multiple job boards is repetitive, fragmented, and time-intensive. Fresh graduates routinely spend 4–6 hours daily browsing portals, filtering out senior or off-stack postings, customizing outreach emails, and tracking follow-ups manually.

To solve this end-to-end, this project implements a production-grade **Autonomous AI Job Application Agent** — a scheduled, SQLite-backed, 9-node multi-agent Python system orchestrated with **LangGraph** that:
1. Scrapes job listings from 4+ live portals using public JSON APIs, HTML/RSS parsers, and headless browser automation.
2. Deduplicates listings via SHA-256 URL hashing and applies configurable whitelist, blacklist, and senior-role exclusion filters.
3. Evaluates candidate fit in a single batched LLM prompt with semantic similarity and skills-gap detection.
4. Attempts browser-based auto-apply on supported portals or routes unsupported portals to an automated HR email discovery & personalized cold-email channel.
5. Executes a sequential daily HR drip campaign, persists cross-session memory, classifies IMAP recruiter replies, sends a formatted daily HTML email report, and exposes live analytics on a Flask dashboard.

---

## 2. System Architecture & Design Decisions

### 2.1 Stateful LangGraph Orchestration (`agent/graph.py`)
The pipeline is modeled as a typed **LangGraph `StateGraph`** sharing a single `AgentState` (`TypedDict`) contract across 9 specialized agent nodes:

`START -> load_memory -> scrape -> filter -> [conditional] -> score -> apply -> email -> hr_drip -> save_memory -> report -> END`

- **Conditional Routing (`route_after_filter`)**: If `total_new == 0` after deduplication and filtering, the graph skips `score -> apply -> email` and jumps directly to `hr_drip`. This guarantees zero wasted LLM tokens while ensuring daily outreach and reporting still execute.
- **Fault Isolation**: Every portal scraper inherits from `BaseScraper`, wrapping execution in a strict exception boundary so an individual portal outage, HTTP 403, or DOM layout shift never crashes the pipeline.

### 2.2 Centralized SQLite Persistence (`database/db_manager.py`)
SQLite was selected for zero-server operational simplicity and ACID transactional safety. All CRUD operations are centralized in `DatabaseManager` across four required tables (`applications`, `hr_contacts`, `daily_stats`, `drip_outreach`) plus three supporting tables (`session_memories`, `api_cache`, `inbox_replies`).
- `applications.job_hash` (`TEXT UNIQUE NOT NULL`, `SHA-256[:16]` of normalized URL) enforces idempotent deduplication across daily runs.
- `hr_contacts` caches discovered emails per `(company_domain, hr_email)` to minimize external API calls.
- `drip_outreach` enforces `UNIQUE(email)` and sequential ordering (`ORDER BY id ASC`) so no recruiter is ever emailed twice.

### 2.3 Email Discovery Waterfall & Delivery Safety (`tools/email_finder.py`, `tools/email_sender.py`)
HR discovery runs a 4-stage waterfall: (1) direct email extraction from job descriptions, (2) SQLite `hr_contacts` cache, (3) optional Apollo/Snov API lookup, and (4) standard pattern generation (`careers@`, `hr@`, `talent@`) validated with `email-validator` and live DNS MX checks via `dnspython`. Outgoing emails attach the candidate resume PDF using `MIMEBase` multipart encoding over Gmail SMTP SSL (port 465) with App Password authentication, daily quota enforcement (`MAX_EMAILS_PER_DAY`), randomized 15–30s inter-email delays, and `--dry-run` safety by default.

---

## 3. LLM Prompt Design & Rate-Limit Resilience

To stay well within Gemini free-tier rate limits (`15 RPM` / `1,500 RPD`), `GeminiLLMClient` (`tools/llm_client.py`) implements:
- **Single-Prompt Batching**: All filtered jobs are compacted (hash, title, company, location, 500-char description) and scored in **one** Gemini Flash API call rather than one call per listing.
- **Strict Structured JSON Output**: Prompts conclude with `"Return ONLY valid JSON. No markdown, no explanation."` and responses pass through `strip_markdown_fences()` before `json.loads()`.
- **Hybrid Scoring & Skills-Gap Detection**: LLM scores are blended with bag-of-words cosine semantic similarity against `user_profile.json`, producing a breakdown (`relevance`, `seniority_penalty`, `skills_match_ratio`, `missing_skills`).
- **Rate-Limit Guard & Fallback**: A sliding-window throttle caps calls at `GEMINI_MAX_RPM = 12`, with exponential backoff (`5s -> 10s -> 20s -> 40s`) strictly for HTTP 429 / quota errors. If the LLM API is unreachable, unbilled, or returns malformed JSON, a deterministic local heuristic scorer and personalized email template take over seamlessly so the pipeline never fails.

---

## 4. Challenges Encountered & How They Were Resolved

| Challenge | Root Cause | Resolution |
|---|---|---|
| **False 429 retry loop on non-quota errors** | Initial retry condition checked `"rate" in err_str`, which accidentally matched `"generateContent"` inside 403 endpoint error messages and triggered 75s backoff delays. | Narrowed rate-limit matching strictly to `"429"`, `"resource_exhausted"`, `"rate limit"`, `"rate_limit"`, and `"quota"`. Non-quota errors now fail over in `<1s`. |
| **Vertex AI Express vs. AI Studio API Keys** | Keys prefixed with `AQ.` require `vertexai=True` in `google-genai`, whereas `AIza*` keys target AI Studio directly; Vertex projects without billing return `403 BILLING_DISABLED`. | Added prefix auto-detection in `GeminiLLMClient` plus seamless fallback to deterministic heuristic scoring so runs never crash. |
| **Playwright browser binary absence on fresh setups** | Launching Playwright headless Chromium fails when `playwright install chromium` has not yet been run. | Implemented automatic fallback inside `InternshalaScraper` to `requests` + `BeautifulSoup4`, which successfully retrieved 25 live listings immediately. |
| **Profile-specific filter tuning** | Generic blacklist defaults included `java`, which conflicted with the candidate's actual skills (Java, Python, React, Node.js, Flask). | Made whitelist, blacklist, and senior exclusion rules fully configurable via `.env` and aligned them with `user_profile.json`. |

---

## 5. Live & Automated Test Run Results

### 5.1 Automated Verification (`python -m pytest -v`)
All **6/6 unit and end-to-end integration tests** pass in `8.40s`, validating:
- SQLite `applications` SHA-256 deduplication and `drip_outreach` non-repeating sequential batches.
- Filter rules (blacklist rejection, `5+ years` & title senior exclusion, whitelist matching).
- Markdown JSON fence stripping, batched scoring, skills-gap flags, cold email generation, and IMAP reply classification (`positive`, `bounce`, `auto-reply`).
- LangGraph conditional routing (`total_new > 0 -> score`, `total_new == 0 -> hr_drip`).
- All Flask dashboard REST APIs (`/`, `/api/overview`, `/api/jobs`, `/api/emails`, `/api/trends`, `/api/report`, `/api/logs`).

### 5.2 Live Multi-Portal Dry-Run (`python main.py --run-now --dry-run`)
Executed end-to-end across 4 live job portals with `DRY_RUN=true` in **15.1 seconds** (`0` failures):
- **Total Scraped:** `90` live listings (`RemoteOK: 25`, `Remotive: 15`, `WeWorkRemotely: 25`, `Internshala: 25`)
- **Filtered Out:** `67` listings (`13` duplicates, `17` blacklisted, `35` senior roles, `2` non-matching)
- **Retained & Scored:** `23` fresh entry-level / target-stack jobs stored in SQLite
- **Top-Ranked Roles Selected (`score >= 6.5`):**
  1. *Full-Stack Developer* — Fluence International, Inc. (`remotive`)
  2. *AI Product Engineer* — 3Y Health (`weworkremotely`)
  3. *Software Engineer I - Backend* — Abnormal (`weworkremotely`)
- **Daily Cap Protection:** Enforced `MAX_EMAILS_PER_DAY=10` automatically after earlier dry-run outreach reached the daily limit, and generated `reports/latest_report.html` with embedded 7-day SVG trend chart.

---

## 6. Future Improvements

1. **Dense Vector Semantic Memory**: Upgrade TF cosine similarity in `tools/memory_store.py` to dense embeddings (ChromaDB / FAISS) for richer cross-session recall of recruiter feedback and interview outcomes.
2. **AI-Driven ATS Form Filling**: Use Playwright accessibility snapshots + Gemini structured extraction to map arbitrary Greenhouse/Lever/Workday ATS fields automatically from `user_profile.json`.
3. **Resume Tailoring Per Role**: Dynamically reorder project bullets and skills summary per job description before generating the per-application PDF attachment.
4. **Cloud 24/7 Deployment**: Deploy the Flask dashboard and APScheduler worker to Render or Railway alongside the included `.github/workflows/daily_agent.yml` CI workflow.
