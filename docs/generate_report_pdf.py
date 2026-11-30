"""Generate docs/Technical_Report.pdf from docs/Technical_Report.md with zero extra dependencies."""

from __future__ import annotations

import textwrap
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
INPUT_MD = BASE_DIR / "Technical_Report.md"
OUTPUT_PDF = BASE_DIR / "Technical_Report.pdf"


def _esc(text: str) -> str:
    safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf(md_path: Path = INPUT_MD, out_path: Path = OUTPUT_PDF) -> Path:
    md_text = md_path.read_text(encoding="utf-8")
    pages: list[str] = []
    ops: list[str] = []
    y = 748.0
    left = 50

    def new_page() -> None:
        nonlocal ops, y
        if ops:
            pages.append("\n".join(ops))
        ops = []
        y = 748.0

    def ensure_space(needed: float = 24.0) -> None:
        if y < 58.0 + needed:
            new_page()

    def draw(
        text: str,
        font: str = "F1",
        size: float = 9.5,
        dy: float = 13.5,
        x: int = left,
        color: tuple[float, float, float] = (0.10, 0.12, 0.16),
    ) -> None:
        nonlocal y
        ensure_space(dy)
        r, g, b = color
        ops.append(f"{r:.2f} {g:.2f} {b:.2f} rg BT /{font} {size} Tf {x} {y:.1f} Td ({_esc(text)}) Tj ET")
        y -= dy

    def draw_rule() -> None:
        nonlocal y
        ops.append(f"0.6 w 0.80 0.84 0.90 RG {left} {y + 6:.1f} m 562 {y + 6:.1f} l S")
        y -= 6.0

    for raw_line in md_text.splitlines():
        line = raw_line.strip()
        if not line:
            y -= 4.5
            continue
        if line == "---":
            draw_rule()
            continue

        clean = line.replace("**", "").replace("*", "").replace("`", "").replace("—", "-").replace("–", "-")

        if line.startswith("# "):
            draw(clean[2:], font="F2", size=15.5, dy=21.0, color=(0.06, 0.09, 0.18))
        elif line.startswith("## "):
            ensure_space(45.0)
            y -= 5.0
            draw(clean[3:], font="F2", size=12.0, dy=16.0, color=(0.24, 0.22, 0.72))
            draw_rule()
        elif line.startswith("### "):
            ensure_space(32.0)
            y -= 3.0
            draw(clean[4:], font="F2", size=10.2, dy=14.5, color=(0.12, 0.16, 0.26))
        elif line.startswith("|---"):
            continue
        elif line.startswith("|"):
            cells = [c.strip() for c in clean.strip("|").split("|")]
            is_header = cells and cells[0].lower() == "challenge"
            row_text = "  |  ".join(cells)
            for idx, wrapped in enumerate(textwrap.wrap(row_text, width=92)):
                draw(
                    wrapped,
                    font="F2" if is_header else "F1",
                    size=8.8,
                    dy=12.4,
                    x=left + (10 if idx > 0 else 0),
                )
            y -= 2.5
        elif line.startswith("- ") or (len(line) > 3 and line[0].isdigit() and line[1:3] == ". "):
            for idx, wrapped in enumerate(textwrap.wrap(clean, width=90)):
                draw(wrapped, font="F1", size=9.4, dy=13.0, x=left + (14 if idx > 0 else 6))
        else:
            for wrapped in textwrap.wrap(clean, width=92):
                draw(wrapped, font="F1", size=9.4, dy=13.2)

    if ops:
        pages.append("\n".join(ops))

    total = len(pages)
    final_pages: list[str] = []
    for idx, page_ops in enumerate(pages, start=1):
        footer_left = _esc("Technical Report - Autonomous AI Job Application Agent | Pasham Bugga Sai Ram Reddy")
        footer = (
            f"0.45 0.50 0.58 rg BT /F1 8.5 Tf 50 32 Td ({footer_left}) Tj ET\n"
            f"0.45 0.50 0.58 rg BT /F1 8.5 Tf 512 32 Td (Page {idx} of {total}) Tj ET"
        )
        final_pages.append(page_ops + "\n" + footer)

    objs: list[str] = [
        "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        f"2 0 obj\n<< /Type /Pages /Kids [{' '.join(f'{4 + i * 2} 0 R' for i in range(total))}] /Count {total} >>\nendobj\n",
        "3 0 obj\n<< /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> "
        "/F2 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >> >> >>\nendobj\n",
    ]
    for i, content in enumerate(final_pages):
        page_id = 4 + i * 2
        stream_id = page_id + 1
        objs.append(
            f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources 3 0 R /Contents {stream_id} 0 R >>\nendobj\n"
        )
        byte_len = len(content.encode("latin-1"))
        objs.append(f"{stream_id} 0 obj\n<< /Length {byte_len} >>\nstream\n{content}\nendstream\nendobj\n")

    body = "%PDF-1.4\n"
    offsets = [0]
    for obj in objs:
        offsets.append(len(body.encode("latin-1")))
        body += obj

    xref_pos = len(body.encode("latin-1"))
    xref = f"xref\n0 {len(offsets)}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets[1:])
    trailer = f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    out_path.write_bytes((body + xref + trailer).encode("latin-1"))
    print(f"Generated {out_path} ({total} pages, {out_path.stat().st_size} bytes)")
    return out_path


if __name__ == "__main__":
    build_pdf()
