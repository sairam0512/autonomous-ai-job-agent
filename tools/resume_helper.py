"""Utilities for resume PDF generation and HR contact CSV/PDF extraction."""

from __future__ import annotations

import csv
import re
import textwrap
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import settings
from logger import get_logger

logger = get_logger("tools.resume_helper")

try:
    import pdfplumber  # type: ignore

    HAS_PDFPLUMBER = True
except ImportError:
    HAS_PDFPLUMBER = False

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")


def _pdf_escape(text: str) -> str:
    safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def generate_resume_pdf(profile: Dict[str, Any], output_path: Path) -> Path:
    """Render a clean, ATS-friendly single-page PDF resume from user_profile.json."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    ops: List[str] = []
    y = 758
    left = 48

    def draw_text(text: str, font: str = "F1", size: int = 10, dy: int = 14, x: int = left) -> None:
        nonlocal y
        if y < 45:
            return
        ops.append(f"BT /{font} {size} Tf {x} {y} Td ({_pdf_escape(text)}) Tj ET")
        y -= dy

    def draw_rule() -> None:
        nonlocal y
        ops.append(f"0.6 w 0.78 0.82 0.88 RG {left} {y + 6} m 564 {y + 6} l S 0 0 0 RG")
        y -= 6

    def draw_section(title: str) -> None:
        nonlocal y
        y -= 6
        draw_text(title.upper(), font="F2", size=11, dy=13)
        draw_rule()

    name = str(profile.get("name") or "Candidate").upper()
    role_title = str(profile.get("title") or "Software Engineer")
    contact_parts = [
        p
        for p in [
            profile.get("location"),
            profile.get("phone"),
            profile.get("email"),
        ]
        if p
    ]
    links = profile.get("links") or {}
    link_parts = [f"{k.capitalize()}: {v}" for k, v in links.items() if v]

    draw_text(name, font="F2", size=16, dy=18)
    draw_text(role_title, font="F2", size=11, dy=15)
    if contact_parts:
        draw_text(" | ".join(contact_parts), font="F1", size=9, dy=13)
    if link_parts:
        for wrapped in textwrap.wrap(" | ".join(link_parts), width=95):
            draw_text(wrapped, font="F1", size=8.5, dy=12)

    # Summary / Career Objective
    summary = str(profile.get("summary") or "")
    if summary:
        draw_section("Career Objective")
        for line in textwrap.wrap(summary, width=92):
            draw_text(line, font="F1", size=9.5, dy=13)

    # Skills
    skills = profile.get("skills") or []
    if skills:
        draw_section("Technical Skills")
        for line in textwrap.wrap(", ".join(skills), width=92):
            draw_text(line, font="F1", size=9.5, dy=13)

    # Projects
    projects = profile.get("projects") or []
    if projects:
        draw_section("Projects")
        for proj in projects[:4]:
            title_line = proj.get("name", "Project")
            if proj.get("type"):
                title_line += f" | {proj['type']}"
            draw_text(title_line, font="F2", size=10, dy=13)
            tech = proj.get("tech_stack") or []
            if tech:
                draw_text(f"Tech Stack: {', '.join(tech)}", font="F1", size=9, dy=12, x=left + 6)
            desc = str(proj.get("description") or "")
            for line in textwrap.wrap(desc, width=88):
                draw_text(f"- {line}" if line == textwrap.wrap(desc, width=88)[0] else f"  {line}", font="F1", size=9.2, dy=12.5, x=left + 6)
            y -= 4

    # Education
    education = profile.get("education")
    if education:
        draw_section("Education")
        if isinstance(education, list):
            for edu in education:
                line = f"{edu.get('degree', '')} - {edu.get('institution', '')} ({edu.get('years', '')})"
                if edu.get("cgpa"):
                    line += f" | CGPA: {edu['cgpa']}"
                draw_text(line, font="F1", size=9.5, dy=13)
        else:
            draw_text(str(education), font="F1", size=9.5, dy=13)

    stream_text = "\n".join(ops)
    objects = [
        "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        "2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        "3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        "/Contents 4 0 R /Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream_text.encode('latin-1'))} >>\nstream\n{stream_text}\nendstream\nendobj\n",
        "5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        "6 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n",
    ]

    body = "%PDF-1.4\n"
    offsets = [0]
    for obj in objects:
        offsets.append(len(body.encode("latin-1")))
        body += obj
    xref_pos = len(body.encode("latin-1"))
    xref = f"xref\n0 {len(offsets)}\n0000000000 65535 f \n"
    for off in offsets[1:]:
        xref += f"{off:010d} 00000 n \n"
    trailer = f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"

    output_path.write_bytes((body + xref + trailer).encode("latin-1"))
    logger.info("Generated resume PDF at %s", output_path)
    return output_path


def ensure_sample_resume(resume_path: Path, profile: Optional[Dict[str, Any]] = None) -> Path:
    """Return resume_path if it exists; otherwise generate one from user_profile.json."""
    if resume_path.exists():
        return resume_path
    loaded = profile or settings.load_user_profile()
    return generate_resume_pdf(loaded, resume_path)


def load_hr_contacts_from_file(file_path: Path) -> List[Dict[str, str]]:
    """Load HR contact rows from CSV or PDF (using pdfplumber if PDF)."""
    if not file_path.exists():
        logger.warning("HR contacts file not found at %s", file_path)
        return []

    suffix = file_path.suffix.lower()
    if suffix == ".csv":
        contacts: List[Dict[str, str]] = []
        with file_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                email_val = (row.get("email") or row.get("Email") or "").strip().lower()
                if email_val:
                    contacts.append(
                        {
                            "name": (row.get("name") or row.get("Name") or "").strip(),
                            "email": email_val,
                            "company": (row.get("company") or row.get("Company") or "").strip(),
                            "designation": (row.get("designation") or row.get("Designation") or "Recruiter").strip(),
                        }
                    )
        return contacts

    if suffix == ".pdf" and HAS_PDFPLUMBER:
        contacts = []
        seen = set()
        with pdfplumber.open(str(file_path)) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                for found in EMAIL_RE.findall(text):
                    em = found.lower()
                    if em not in seen:
                        seen.add(em)
                        domain = em.split("@", 1)[1].split(".")[0].capitalize()
                        contacts.append(
                            {
                                "name": "",
                                "email": em,
                                "company": domain,
                                "designation": "HR / Recruiter",
                            }
                        )
        return contacts

    logger.warning("Unsupported HR contact file format: %s", file_path)
    return []
