# Autonomous AI Job Application Agent

A production-grade, multi-agentic AI job hunting platform built with **LangGraph**, **Google Gemini Flash**, **Playwright**, **SQLite**, **APScheduler**, and **Flask**.

It scrapes multiple job portals daily, deduplicates and filters listings, scores relevance in a single batched LLM prompt, auto-applies or sends personalized cold emails with your resume attached, executes a sequential HR drip campaign, classifies recruiter replies via IMAP, and streams live analytics to a real-time Flask dashboard and daily HTML email report.

---

## System Architecture

The orchestration backbone is a **9-node stateful LangGraph `StateGraph`** (`agent/graph.py`) sharing a single typed `AgentState` (`agent/state.py`):

```mermaid
flowchart TD
    START([START]) --> N1[01 load_memory]
    N1 --> N2[02 scrape]
    N2 --> N3[03 filter]
    N3 -->|total_new > 0| N4[04 score]
    N3 -->|total_new == 0| N7[07 hr_drip]
    N4 --> N5[05 apply]
    N5 --> N6[06 email]
    N6 --> N7
    N7 --> N8[08 save_memory]
    N8 --> N9[09 report]
    N9 --> END([END])
```

### Pipeline Nodes
| # | Node | Module | Responsibility |
|---|---|---|---|
| 01 | `load_memory` | `agent/nodes/memory_node.py` | Loads lifetime SQLite stats & semantically retrieved session memories (plus optional `mem0`). |
| 02 | `scrape` | `agent/nodes/scrape_node.py` | Runs fault-isolated scrapers across RemoteOK API, Remotive API, WeWorkRemotely (BS4/RSS), Internshala (Playwright), and optional Tavily AI search. |
| 03 | `filter` | `agent/nodes/filter_node.py` | SHA-256[:16] URL deduplication, whitelist/blacklist rules, and senior-role exclusion (`5+ years`, Lead, Director, VP, CTO). |
| 04 | `score` | `agent/nodes/score_node.py` | Single batched Gemini Flash prompt returning 0–10 structured JSON scores + semantic similarity, skills-gap flags, and top-N selection. |
| 05 | `apply` | `agent/nodes/apply_node.py` | Playwright auto-apply on supported portals (`internshala`) with randomized delays; routes unsupported portals to cold email. |
| 06 | `email` | `agent/nodes/email_node.py` | HR email waterfall (`description` → SQLite cache → Apollo/Snov → pattern + DNS MX check), LLM email generation, Gmail SMTP SSL (465) with resume PDF. |
| 07 | `hr_drip` | `agent/nodes/hr_drip_node.py` | Sequential daily batch outreach from CSV/PDF HR contact list (`drip_outreach` table ensures contacts are never emailed twice). |
| 08 | `save_memory` | `agent/nodes/memory_node.py` | Updates `daily_stats`, persists session summary, and prunes old memories. |
| 09 | `report` | `agent/nodes/report_node.py` | IMAP reply classification (`positive`/`bounce`/`auto-reply`), 7-day SVG trend mini-chart, HTML report saved to `reports/latest_report.html` and emailed. |

---

## Project Structure

```text
.
├── agent/
│   ├── state.py                # Shared AgentState TypedDict contract
│   ├── graph.py                # LangGraph StateGraph wiring + conditional edges
│   └── nodes/                  # One module per pipeline node
│       ├── memory_node.py
│       ├── scrape_node.py
│       ├── filter_node.py
│       ├── score_node.py
│       ├── apply_node.py
│       ├── email_node.py
│       ├── hr_drip_node.py
│       └── report_node.py
├── scrapers/                   # Fault-isolated portal scrapers
│   ├── base_scraper.py
│   ├── remoteok_scraper.py     # Public JSON API
│   ├── remotive_scraper.py     # Public JSON API
│   ├── weworkremotely_scraper.py # requests + BeautifulSoup4 + RSS
│   ├── internshala_scraper.py  # Playwright + optional stealth + BS4 fallback
│   └── tavily_scraper.py       # Bonus: Tavily AI search with 24h cache
├── tools/
│   ├── llm_client.py           # Gemini Flash + 12 RPM guard + 429 backoff + fallbacks
│   ├── email_finder.py         # Waterfall HR discovery + email-validator + dnspython MX
│   ├── email_sender.py         # Gmail SMTP SSL (465) + MIME PDF attachment
│   ├── inbox_monitor.py        # Bonus: Gmail IMAP reply classifier
│   ├── memory_store.py         # SQLite + semantic retrieval + pruning + optional mem0
│   └── resume_helper.py        # Resume PDF helper & CSV/PDF HR contact loader
├── database/
│   └── db_manager.py           # Centralized SQLite schema & CRUD (4 required + 3 helper tables)
├── dashboard/
│   ├── app.py                  # Flask server & REST API endpoints
│   ├── templates/index.html    # 5-view SPA (Overview, Jobs, Emails, Report, Logs)
│   └── static/                 # Dark-mode CSS & AJAX + Chart.js frontend
├── data/
│   └── hr_contacts_sample.csv  # Sample HR drip contact list
├── tests/
│   └── test_agent_pipeline.py  # Automated unit & integration tests
├── .github/workflows/
│   └── daily_agent.yml         # Bonus: Automated cloud daily run via GitHub Actions
├── config.py                   # Centralized .env & user_profile.json settings
├── logger.py                   # Daily rotating log files + colorlog console output
├── main.py                     # CLI entry point + APScheduler + Flask launcher
├── user_profile.json           # Candidate profile (skills, projects, preferences)
├── .env.template               # Environment variable template (never commit .env)
└── requirements.txt
```

---

## Quick Start

### 1. Create a Virtual Environment & Install Dependencies
```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
playwright install chromium
```

### 2. Configure Environment & Candidate Profile
```bash
cp .env.template .env
```
1. Edit `.env` with your free-tier **Gemini API Key** (`aistudio.google.com`) and **Gmail App Password** (`Google Account → Security → 2FA → App Passwords`).
2. Edit `user_profile.json` with your skills, target roles, projects, and links.
3. Place your resume PDF at `data/sample_resume.pdf` (or update `RESUME_PATH` in `.env`).

### 3. Run in Safe Dry-Run Mode First
```bash
# Instant offline dry-run demo (populates SQLite, logs, and HTML report):
python main.py --run-now --dry-run --demo

# Live web scraping in dry-run mode (scrapes real portals, does NOT apply or send real emails):
python main.py --run-now --dry-run
```

### 4. Launch the Real-Time Flask Dashboard
```bash
python main.py --dashboard
# Open http://127.0.0.1:5000 in your browser
```

### 5. Run Daily Scheduled Automation + Dashboard
```bash
# Runs at SCHEDULE_TIME (default 09:00 Asia/Kolkata) via APScheduler while serving the dashboard:
python main.py --schedule --dry-run

# When fully verified and ready for live applications & outreach:
python main.py --schedule --live
```

---

## Environment Variables Guide

| Variable | Required | Default | Description |
|---|---|---|---|
| `GEMINI_API_KEY` | For live LLM | *(empty)* | Free-tier key from Google AI Studio (falls back to local heuristic scorer if unset). |
| `GEMINI_MODEL` | No | `gemini-2.0-flash` | Gemini model name. |
| `GEMINI_MAX_RPM` | No | `12` | Conservative requests-per-minute guard (free tier is 15 RPM). |
| `GMAIL_ADDRESS` | For live email | *(empty)* | Your Gmail address. |
| `GMAIL_APP_PASSWORD` | For live email | *(empty)* | 16-char Google App Password (never use your real account password). |
| `REPORT_RECIPIENT_EMAIL` | No | `GMAIL_ADDRESS` | Recipient for daily HTML summary reports. |
| `TAVILY_API_KEY` | Optional | *(empty)* | Enables Tavily AI search bonus scraper. |
| `MEM0_API_KEY` | Optional | *(empty)* | Enables cloud `mem0` semantic memory alongside SQLite. |
| `APOLLO_API_KEY` | Optional | *(empty)* | Enables Apollo.io in the HR email discovery waterfall. |
| `SCORE_THRESHOLD` | No | `6.5` | Minimum 0–10 relevance score to apply/outreach. |
| `MAX_APPLY_PER_DAY` | No | `10` | Daily cap on top-ranked jobs processed. |
| `MAX_EMAILS_PER_DAY` | No | `15` | Daily cap across cold emails + HR drip emails. |
| `HR_DRIP_DAILY_BATCH` | No | `5` | Number of sequential contacts emailed per day from CSV/PDF. |
| `SCHEDULE_TIME` | No | `09:00` | Daily cron trigger time (`HH:MM`). |
| `TIMEZONE` | No | `Asia/Kolkata` | Timezone for APScheduler (`pytz`). |
| `DRY_RUN` | No | `true` | Safety default preventing accidental live sends. |

---

## Running Tests

```bash
python -m unittest discover -s tests -v
```

---

## Safety & Ethics Notes
- `.env` and `data/*.db` are strictly excluded in `.gitignore`. Never commit secrets or personal credentials.
- Always test with `--dry-run` before passing `--live`.
- Respect Gmail daily sending limits (`15–30s` randomized delays are built into `tools/email_sender.py`) and job portal Terms of Service.
