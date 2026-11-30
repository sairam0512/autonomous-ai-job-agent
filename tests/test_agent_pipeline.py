"""Automated unit and end-to-end integration tests for the Autonomous AI Job Application Agent."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from agent.graph import route_after_filter, run_pipeline
from agent.nodes.filter_node import evaluate_job_filters
from config import settings
from database.db_manager import DatabaseManager, compute_job_hash
from dashboard.app import create_app
from tools.email_finder import HREmailFinder
from tools.llm_client import GeminiLLMClient, strip_markdown_fences


class TestDatabaseManager(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = DatabaseManager(Path(self.tmp.name) / "test_agent.db")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_insert_and_deduplicate_job(self) -> None:
        job = {
            "job_url": "https://remoteok.com/remote-jobs/test-ai-1",
            "job_title": "Junior AI Engineer",
            "company": "TestAI",
            "location": "Remote",
            "portal": "remoteok",
            "job_description": "Python and LangGraph",
        }
        first_id = self.db.insert_job(job)
        second_id = self.db.insert_job(job)
        self.assertIsNotNone(first_id)
        self.assertIsNone(second_id)
        self.assertTrue(self.db.job_exists(compute_job_hash(job["job_url"])))

    def test_drip_outreach_sequential_no_repeat(self) -> None:
        contacts = [
            {"name": "A", "email": "a@company.example", "company": "CoA", "designation": "HR"},
            {"name": "B", "email": "b@company.example", "company": "CoB", "designation": "HR"},
            {"name": "A dup", "email": "a@company.example", "company": "CoA", "designation": "HR"},
        ]
        added = self.db.sync_drip_contacts(contacts)
        self.assertEqual(added, 2)

        batch1 = self.db.get_pending_drip_batch(limit=1)
        self.assertEqual(len(batch1), 1)
        self.assertEqual(batch1[0]["email"], "a@company.example")

        self.db.update_drip_status("a@company.example", "sent")
        batch2 = self.db.get_pending_drip_batch(limit=5)
        self.assertEqual([c["email"] for c in batch2], ["b@company.example"])


class TestFilterAndLLM(unittest.TestCase):
    def test_filter_rules(self) -> None:
        wl = ["python", "machine learning", "nlp", "langgraph"]
        bl = ["php", "wordpress", "sales"]
        senior = ["senior", "lead", "director", "vp", "cto"]

        ok, _ = evaluate_job_filters(
            {"job_title": "Junior Python & NLP Engineer", "job_description": "0-2 years Python"},
            wl,
            bl,
            senior,
        )
        self.assertTrue(ok)

        ok_bl, reason_bl = evaluate_job_filters(
            {"job_title": "WordPress & PHP Developer", "job_description": "Python optional"},
            wl,
            bl,
            senior,
        )
        self.assertFalse(ok_bl)
        self.assertIn("blacklist", reason_bl)

        ok_sr, reason_sr = evaluate_job_filters(
            {"job_title": "Python ML Engineer", "job_description": "Must have 6+ years experience"},
            wl,
            bl,
            senior,
        )
        self.assertFalse(ok_sr)
        self.assertIn("senior", reason_sr)

    def test_strip_markdown_fences_and_fallback_llm(self) -> None:
        wrapped = '```json\n[{"job_hash": "abc", "score": 8.5}]\n```'
        self.assertEqual(strip_markdown_fences(wrapped), '[{"job_hash": "abc", "score": 8.5}]')

        llm = GeminiLLMClient(api_key="")  # force deterministic local fallback
        profile = settings.load_user_profile()
        scored = llm.score_jobs_batch(
            [
                {
                    "job_hash": "h1",
                    "job_title": "Junior Generative AI & LangGraph Engineer",
                    "company": "NeuralScale",
                    "location": "Remote",
                    "portal": "remoteok",
                    "job_description": "Python, LangGraph, Gemini API, RAG, FastAPI, Docker, Kubernetes",
                }
            ],
            profile,
        )
        self.assertEqual(len(scored), 1)
        self.assertGreaterEqual(scored[0]["relevance_score"], 6.0)
        self.assertIn("kubernetes", scored[0]["score_breakdown"]["missing_skills"])

        email_draft = llm.generate_cold_email(scored[0], profile, hr_name="Priya")
        self.assertIn("NeuralScale", email_draft["body"])
        self.assertIn("Junior Generative AI", email_draft["subject"])

        self.assertEqual(llm.classify_email_reply("Delivery Status Notification (Failure)", "550 5.1.1"), "bounce")
        self.assertEqual(llm.classify_email_reply("Interview Invitation", "Let's schedule a call"), "positive")
        self.assertEqual(llm.classify_email_reply("Out of Office", "Automatic reply"), "auto-reply")


class TestEndToEndPipelineAndDashboard(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = DatabaseManager(Path(self.tmp.name) / "e2e.db")
        self.llm = GeminiLLMClient(api_key="")
        self._orig_hr_csv = settings.hr_contacts_csv_path
        settings.hr_contacts_csv_path = Path("data/hr_contacts_sample.csv").resolve()

    def tearDown(self) -> None:
        settings.hr_contacts_csv_path = self._orig_hr_csv
        self.tmp.cleanup()

    def test_conditional_routing_and_full_dry_run(self) -> None:
        # Verify conditional edge helper directly
        self.assertEqual(route_after_filter({"total_new": 3}), "score")
        self.assertEqual(route_after_filter({"total_new": 0}), "hr_drip")

        # Run 1: Demo listings pass filter -> score -> apply -> email -> hr_drip -> save_memory -> report
        state1 = run_pipeline(dry_run=True, demo_mode=True, db=self.db, llm=self.llm)
        self.assertEqual(state1["total_scraped"], 6)
        # 2 of the 6 demo jobs are Senior VP Architect and WordPress/PHP Sales -> 4 remain
        self.assertEqual(state1["total_new"], 4)
        self.assertGreaterEqual(state1["total_applied"], 1)  # Internshala auto-apply simulated
        self.assertGreaterEqual(state1["total_emailed"], 1)  # Unsupported portals routed to cold email
        self.assertGreaterEqual(state1["drip_emails_sent"], 1)
        self.assertIn("Autonomous AI Job Application Agent", state1["report_html"])

        # Run 2: Exact same demo listings -> 0 new jobs -> conditional jump directly to hr_drip!
        state2 = run_pipeline(dry_run=True, demo_mode=True, db=self.db, llm=self.llm)
        self.assertEqual(state2["total_new"], 0)
        self.assertEqual(len(state2["scored_jobs"]), 0)
        self.assertEqual(state2["total_applied"], 0)
        self.assertEqual(state2["total_emailed"], 0)
        # Remaining pending contacts in hr_contacts_sample.csv (7 total - 5 sent in Run 1 = 2)
        self.assertEqual(state2["drip_emails_sent"], 2)

        # Verify Flask Dashboard REST API endpoints return live SQLite data
        app = create_app(db=self.db)
        client = app.test_client()

        self.assertEqual(client.get("/").status_code, 200)
        ov = client.get("/api/overview").get_json()
        self.assertEqual(ov["metrics"]["all_time"]["total_new"], 4)
        self.assertGreater(len(ov["memories"]), 0)

        jobs_res = client.get("/api/jobs").get_json()
        self.assertEqual(jobs_res["count"], 4)

        emails_res = client.get("/api/emails").get_json()
        self.assertGreater(len(emails_res["cold_emails"]), 0)
        self.assertEqual(len(emails_res["drip_contacts"]), 7)

        trends_res = client.get("/api/trends?days=7").get_json()
        self.assertGreaterEqual(len(trends_res["days"]), 1)

        report_res = client.get("/api/report").get_json()
        self.assertTrue(report_res["exists"])

        logs_res = client.get("/api/logs").get_json()
        self.assertGreater(logs_res["count"], 0)

    def test_email_finder_description_and_cache(self) -> None:
        finder = HREmailFinder(db=self.db)
        found = finder.discover_hr_email(
            company="Acme Labs",
            job_url="https://remoteok.com/remote-jobs/acme-1",
            job_description="Send resume to hiring@acmelabs.io for fast review!",
            dry_run=True,
        )
        self.assertIsNotNone(found)
        self.assertEqual(found["hr_email"], "hiring@acmelabs.io")
        self.assertEqual(found["source"], "description")


if __name__ == "__main__":
    unittest.main()
