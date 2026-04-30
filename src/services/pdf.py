from __future__ import annotations

import io
from datetime import datetime

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib.enums import TA_CENTER
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    HRFlowable,
)
from reportlab.lib.colors import HexColor

from src.db.repository import Lookup


def _date_heading(date_str: str) -> str:
    """Convert YYYY-MM-DD to a human-readable date string."""
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        return dt.strftime("%A, %B %d, %Y")
    except ValueError:
        return date_str


def generate_pdf(lookups: list[Lookup], date_str: str) -> bytes:
    """Generate a vocabulary digest PDF and return it as bytes."""
    buf = io.BytesIO()

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=2 * cm,
        bottomMargin=2 * cm,
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "DigestTitle",
        parent=styles["Normal"],
        fontSize=12,
        alignment=TA_CENTER,
        textColor=HexColor("#555555"),
        spaceAfter=20,
    )
    word_style = ParagraphStyle(
        "Word",
        parent=styles["Normal"],
        fontSize=16,
        leading=20,
        spaceAfter=6,
        textColor=HexColor("#1a1a1a"),
    )
    meaning_style = ParagraphStyle(
        "Meaning",
        parent=styles["Normal"],
        fontSize=11,
        leading=15,
        spaceAfter=6,
    )
    usage_style = ParagraphStyle(
        "Usage",
        parent=styles["Normal"],
        fontSize=10,
        leading=14,
        spaceAfter=8,
        textColor=HexColor("#444444"),
    )
    example_style = ParagraphStyle(
        "Example",
        parent=styles["Normal"],
        fontSize=10,
        leading=14,
        leftIndent=12,
        spaceAfter=3,
    )

    story: list = []

    heading = _date_heading(date_str)
    story.append(Paragraph(f"Vocabulary &mdash; {heading}", title_style))
    story.append(Spacer(1, 10))

    for i, lookup in enumerate(lookups):
        story.append(Paragraph(f"<b>{_escape_xml(lookup.word)}</b>", word_style))
        story.append(Paragraph(_escape_xml(lookup.meaning), meaning_style))
        story.append(Paragraph(f"<i>{_escape_xml(lookup.usage)}</i>", usage_style))

        for ex in lookup.examples:
            story.append(Paragraph(f"&bull; {_escape_xml(ex)}", example_style))

        if i < len(lookups) - 1:
            story.append(Spacer(1, 8))
            story.append(HRFlowable(width="100%", thickness=0.5, color=HexColor("#cccccc")))
            story.append(Spacer(1, 8))

    doc.build(story)
    return buf.getvalue()


def _escape_xml(text: str) -> str:
    """Escape XML special characters for ReportLab paragraphs."""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
