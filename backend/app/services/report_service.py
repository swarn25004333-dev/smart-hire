"""Professional screening report generator (PDF).

Renders a polished, multi-section candidate report with:

  - header + candidate summary
  - ATS score gauge
  - score breakdown bar chart
  - matched / missing skills
  - strengths & weaknesses
  - AI summary + recommendation
  - interview questions

Uses PyMuPDF (already a project dependency) so no extra packages are needed.
"""

import json
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from app.models.schemas import CandidateAnalysis, JobAnalysis

logger = logging.getLogger("smart-hire.reports")

REPORTS_DIR = Path(__file__).resolve().parent.parent.parent / "reports"

# Palette
CYAN = (0.0, 0.898, 1.0)
INDIGO = (0.31, 0.275, 0.898)
VIOLET = (0.486, 0.227, 0.93)
DARK = (0.08, 0.1, 0.17)
TEXT = (0.24, 0.28, 0.38)
MUTED = (0.45, 0.5, 0.62)
GREEN = (0.03, 0.59, 0.4)
RED = (0.86, 0.17, 0.17)
AMBER = (0.85, 0.6, 0.04)


def _score_color(score: float):
    if score >= 90:
        return GREEN
    if score >= 75:
        return CYAN
    if score >= 60:
        return AMBER
    return RED


def _wrap_lines(doc, text, fontname, size, max_width):
    import fitz

    words = text.split()
    lines = []
    current = ""
    for word in words:
        trial = (current + " " + word).strip()
        if fitz.get_text_length(trial, fontname=fontname, fontsize=size) <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _draw_textbox(page, rect, lines, fontname, size, color=TEXT, lineheight=1.3):
    page.insert_textbox(
        rect,
        "\n".join(lines),
        fontname=fontname,
        fontsize=size,
        color=color,
        lineheight=lineheight,
    )


def generate_candidate_report(
    candidate: CandidateAnalysis,
    job: JobAnalysis,
    resume_name: str = "",
) -> Dict[str, Any]:
    """Build and persist a PDF report; returns report metadata."""
    import fitz
    import math

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report_id = f"rep-{uuid.uuid4().hex[:8]}"
    date_str = datetime.now().strftime("%d %b %Y, %H:%M")
    file_name = f"{report_id}.pdf"
    out_path = REPORTS_DIR / file_name

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)

    # Header
    page.draw_rect((0, 0, 595, 96), color=None, fill=DARK)
    page.draw_rect((0, 96, 595, 100), color=None, fill=CYAN)
    page.insert_text((40, 34), "SMART HIRE AI", fontname="hebo", fontsize=12, color=CYAN)
    page.insert_text((40, 58), "Candidate Screening Report", fontname="hebo", fontsize=21, color=(1, 1, 1))
    page.insert_text((40, 79), f"Generated {date_str}", fontname="helv", fontsize=9, color=(0.7, 0.75, 0.85))

    # ATS Score badge + circular progress ring (fully contained inside header)
    score = max(0.0, min(100.0, candidate.overallScore))
    score_color = _score_color(score)
    gauge_cx, gauge_cy, gauge_r = 520, 48, 25
    # Background ring
    page.draw_circle((gauge_cx, gauge_cy), gauge_r, color=(0.2, 0.25, 0.36), width=4.5)
    # Filled arc from top (-90 deg) clockwise proportional to score
    steps = max(1, int(round(36 * (score / 100.0))))
    for i in range(steps):
        a1 = (-90 + i * 10) * math.pi / 180.0
        a2 = (-90 + (i + 1) * 10) * math.pi / 180.0
        page.draw_line(
            (gauge_cx + gauge_r * math.cos(a1), gauge_cy + gauge_r * math.sin(a1)),
            (gauge_cx + gauge_r * math.cos(a2), gauge_cy + gauge_r * math.sin(a2)),
            color=score_color,
            width=4.5,
        )
    score_txt = f"{score:.0f}%"
    score_tw = fitz.get_text_length(score_txt, fontname="hebo", fontsize=13)
    page.insert_text((gauge_cx - score_tw / 2, gauge_cy + 5), score_txt, fontname="hebo", fontsize=13, color=(1, 1, 1))
    label_tw = fitz.get_text_length("ATS SCORE", fontname="hebo", fontsize=7.5)
    page.insert_text((gauge_cx - label_tw / 2, 86), "ATS SCORE", fontname="hebo", fontsize=7.5, color=(0.7, 0.75, 0.85))

    y = 120

    def ensure_space(needed: float) -> None:
        nonlocal page, y
        if y + needed > 800:
            page = doc.new_page(width=595, height=842)
            y = 44

    def section(title: str) -> float:
        nonlocal y
        ensure_space(40)
        page.insert_text((40, y + 12), title.upper(), fontname="hebo", fontsize=11.5, color=DARK)
        page.draw_line((40, y + 17), (555, y + 17), color=(0.88, 0.91, 0.95), width=0.8)
        page.draw_line((40, y + 17), (130, y + 17), color=CYAN, width=2.2)
        y += 28
        return y

    def body(text: str, size: float = 9.5, color=TEXT) -> None:
        nonlocal y
        lines = _wrap_lines(doc, text, "helv", size, 515)
        if not lines:
            return
        line_step = size * 1.4
        height = len(lines) * line_step + 4
        ensure_space(height)
        for line in lines:
            page.insert_text((40, y + size), line, fontname="helv", fontsize=size, color=color)
            y += line_step
        y += 4

    # Candidate summary
    section("Candidate")
    body(f"{candidate.name}  |  {candidate.email}  |  {candidate.phone}", size=10, color=DARK)
    if candidate.location:
        body(f"Location: {candidate.location}")
    body(
        f"Experience: {candidate.experienceYears:.0f} years  |  "
        f"Education: {candidate.educationLevel}  |  "
        f"Notice: {candidate.noticePeriod}  |  "
        f"Expected: {candidate.expectedSalary}"
    )
    y += 10

    # Score breakdown bar chart
    section("Score Breakdown")
    breakdown = candidate.scoreBreakdown.model_dump()
    labels = [
        ("requiredSkills", "Required Skills", CYAN),
        ("experience", "Experience", INDIGO),
        ("projects", "Projects", VIOLET),
        ("education", "Education", (0.02, 0.75, 0.83)),
        ("certifications", "Certifications", (0.03, 0.65, 0.42)),
        ("preferredSkills", "Preferred", AMBER),
    ]
    ensure_space(len(labels) * 22 + 12)
    chart_x0, chart_x1 = 165, 515
    for idx, (key, label, color) in enumerate(labels):
        row_y = y + idx * 22
        value = max(0.0, min(100.0, float(breakdown.get(key, 0))))
        page.insert_text((40, row_y + 9), label, fontname="helv", fontsize=9, color=MUTED)
        # Track background
        page.draw_rect((chart_x0, row_y + 1, chart_x1, row_y + 10), color=None, fill=(0.93, 0.95, 0.97))
        bar_w = (chart_x1 - chart_x0) * (value / 100.0)
        if bar_w > 0:
            page.draw_rect((chart_x0, row_y + 1, chart_x0 + bar_w, row_y + 10), color=None, fill=color)
        page.insert_text((chart_x1 + 8, row_y + 9), f"{value:.0f}%", fontname="hebo", fontsize=8.5, color=DARK)
    y += len(labels) * 22 + 12

    # Skills
    section("Skills")
    matched = candidate.matchedSkills or candidate.skillsMatch or []
    missing = candidate.missingSkills or []
    if matched:
        body("Matched Skills: " + ", ".join(matched))
    if missing:
        body("Missing Skills: " + ", ".join(missing), size=9.5)
    if not matched and not missing:
        body("No skill tags recorded.")
    y += 8

    # Strengths & Weaknesses (two columns)
    section("Strengths & Weaknesses")
    strengths = candidate.strengths or []
    weaknesses = candidate.weaknesses or []

    def _measure_col(items: List[str], width: float) -> float:
        total_h = 0.0
        for item in items:
            wrapped = _wrap_lines(doc, item, "helv", 9, width - 14) or [item]
            total_h += len(wrapped) * 12.5 + 4
        return total_h

    col_h = max(_measure_col(strengths, 240), _measure_col(weaknesses, 235), 20.0)
    ensure_space(col_h + 24)

    page.insert_text((40, y + 10), "STRENGTHS", fontname="hebo", fontsize=9.5, color=GREEN)
    page.insert_text((310, y + 10), "WEAKNESSES", fontname="hebo", fontsize=9.5, color=RED)
    y += 20

    def _draw_bullet_col(items: List[str], x_start: float, width: float, dot_color) -> float:
        cy = y
        if not items:
            page.insert_text((x_start, cy + 9), "None recorded.", fontname="helv", fontsize=9, color=MUTED)
            return cy + 16
        for item in items:
            wrapped = _wrap_lines(doc, item, "helv", 9, width - 14) or [item]
            page.draw_circle((x_start + 3, cy + 6), 2.2, color=None, fill=dot_color)
            for line in wrapped:
                page.insert_text((x_start + 12, cy + 9), line, fontname="helv", fontsize=9, color=TEXT)
                cy += 12.5
            cy += 4
        return cy

    left_end = _draw_bullet_col(strengths, 40, 240, GREEN)
    right_end = _draw_bullet_col(weaknesses, 310, 235, RED)
    y = max(left_end, right_end) + 12

    # AI summary + recommendation
    section("AI Summary & Recommendation")
    body(candidate.aiSummary or candidate.recommendationExplanation or "No AI summary available.")
    ensure_space(24)
    rec_color = _score_color(score)
    page.insert_text((40, y + 10), "Recommendation:", fontname="hebo", fontsize=10, color=DARK)
    page.insert_text((135, y + 10), candidate.recommendation.upper(), fontname="hebo", fontsize=10, color=rec_color)
    y += 24

    # Interview questions
    questions = candidate.interviewQuestions or []
    if questions:
        y += 6
        section("Suggested Interview Questions")
        for i, q in enumerate(questions[:6], 1):
            body(f"{i}. {q}", size=9)
            y += 2

    doc.save(str(out_path))
    doc.close()

    metadata = {
        "reportId": report_id,
        "candidateName": candidate.name,
        "resumeName": resume_name,
        "jobTitle": job.title,
        "atsScore": candidate.overallScore,
        "recommendation": candidate.recommendation,
        "reportPath": str(out_path),
        "createdAt": date_str,
    }
    return metadata


def simple_job(job_title: str = "Professional") -> JobAnalysis:
    """Minimal JobAnalysis used when reporting on a stored candidate."""
    return JobAnalysis(title=job_title or "Professional")


def build_report_json(
    candidate: CandidateAnalysis,
    job: JobAnalysis,
    resume_name: str = "",
) -> Dict[str, Any]:
    """Return a JSON-safe report payload (used for the Reports page + DB)."""
    return {
        "candidate": candidate.model_dump(),
        "job": job.model_dump(),
        "resumeName": resume_name,
        "generatedAt": datetime.now().isoformat(),
    }
