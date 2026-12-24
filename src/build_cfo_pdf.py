"""Render reports/cfo_memo.md layout into a crisp 1-page A4 PDF at 11pt."""

from __future__ import annotations

import re
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parents[1]
PDF_PATH = ROOT / "reports" / "cfo_memo.pdf"

# Register Windows Segoe UI (supports ₹, −, –, ≤, ρ natively)
pdfmetrics.registerFont(TTFont("Segoe", r"C:\Windows\Fonts\segoeui.ttf"))
pdfmetrics.registerFont(TTFont("Segoe-Bold", r"C:\Windows\Fonts\segoeuib.ttf"))
pdfmetrics.registerFont(TTFont("Segoe-Italic", r"C:\Windows\Fonts\segoeuii.ttf"))
pdfmetrics.registerFontFamily(
    "Segoe", normal="Segoe", bold="Segoe-Bold", italic="Segoe-Italic", boldItalic="Segoe-Bold"
)

NAVY = colors.HexColor("#1B365D")
SLATE = colors.HexColor("#4A5568")
ACCENT = colors.HexColor("#0F766E")
LIGHT_BG = colors.HexColor("#F1F5F9")
BORDER = colors.HexColor("#CBD5E1")
TEXT = colors.HexColor("#1E293B")


def draw_footer(canvas, doc) -> None:
    canvas.saveState()
    y = 11 * mm
    canvas.setStrokeColor(BORDER)
    canvas.setLineWidth(0.5)
    canvas.line(doc.leftMargin, y + 4 * mm, A4[0] - doc.rightMargin, y + 4 * mm)
    canvas.setFont("Segoe-Italic", 8.5)
    canvas.setFillColor(SLATE)
    canvas.drawString(
        doc.leftMargin,
        y,
        "Sources: reports/answers.md  |  reports/experiment.md  |  reports/scenarios.md  (scenario and break-even figures are estimates)",
    )
    canvas.drawRightString(A4[0] - doc.rightMargin, y, f"Page {doc.page}")
    canvas.restoreState()


def build_pdf() -> None:
    PDF_PATH.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(PDF_PATH),
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title="CFO Memo — Zippto Night Delivery",
    )

    s_title = ParagraphStyle(
        "Title", fontName="Segoe-Bold", fontSize=17, leading=21, textColor=NAVY, spaceAfter=2
    )
    s_meta = ParagraphStyle(
        "Meta", fontName="Segoe", fontSize=9.5, leading=13, textColor=SLATE, spaceAfter=6
    )
    s_h2 = ParagraphStyle(
        "H2", fontName="Segoe-Bold", fontSize=11.5, leading=14.5, textColor=NAVY, spaceBefore=8, spaceAfter=3
    )
    s_body = ParagraphStyle(
        "Body", fontName="Segoe", fontSize=11, leading=14.2, textColor=TEXT, spaceAfter=3
    )
    s_bullet = ParagraphStyle(
        "Bullet",
        fontName="Segoe",
        fontSize=11,
        leading=14.0,
        textColor=TEXT,
        leftIndent=12,
        firstLineIndent=-8,
        spaceAfter=2.5,
    )
    s_note = ParagraphStyle(
        "Note", fontName="Segoe-Italic", fontSize=9.5, leading=12.5, textColor=SLATE, spaceBefore=3, spaceAfter=4
    )
    s_th = ParagraphStyle("TH", fontName="Segoe-Bold", fontSize=10, leading=12, textColor=colors.white, alignment=TA_LEFT)
    s_thr = ParagraphStyle("THR", fontName="Segoe-Bold", fontSize=10, leading=12, textColor=colors.white, alignment=TA_RIGHT)
    s_td = ParagraphStyle("TD", fontName="Segoe", fontSize=10, leading=12.5, textColor=TEXT, alignment=TA_LEFT)
    s_tdr = ParagraphStyle("TDR", fontName="Segoe", fontSize=10, leading=12.5, textColor=TEXT, alignment=TA_RIGHT)

    def b(text: str) -> Paragraph:
        return Paragraph(f"•  {text}", s_bullet)

    story = [
        Paragraph("CFO Memo — Zippto Night Delivery", s_title),
        Paragraph(
            "<b>Date:</b> 24 December 2026 &nbsp;|&nbsp; <b>Period:</b> 28 Sep – 22 Nov 2026 (56 nights, 42,000 users, 16 night stores)",
            s_meta,
        ),
        HRFlowable(width="100%", thickness=1.5, color=NAVY, spaceAfter=6),

        Paragraph("Decision (Recommendation)", s_h2),
        b("<b>End free night delivery</b> and charge the ₹25 night delivery fee to all users. This alone does not make all-city nights profitable (est. <b>−₹446,229</b> over 8 weeks vs <b>−₹714,893</b> actual)."),
        b("<b>Close night service in Hyderabad and Gurugram</b>, subject to confirming the ₹2,300/store/night cost is avoidable."),
        b("<b>Run an 8-week paid-fee trial (1 Jan – 25 Feb 2027) in Bengaluru and Mumbai only.</b>"),

        Paragraph("Evidence", s_h2),
        b("<b>Nights lose money after store cost:</b> <b>−₹24.36/order</b> vs <b>+₹94.88/order</b> in day (Option B; ₹2.06M fixed night store cost)."),
        b("<b>Free delivery destroyed variable margin:</b> <b>−₹12.73/assigned user</b> before store cost (95% CI: −₹14.35 to −₹11.14, <i>p</i> &lt; 0.0001). Fee loss (−₹16.25/u) outweighed extra-order margin (+₹3.30/u) and mix (+₹0.22/u); break-even lift was <b>+73.2%</b> vs <b>+14.85%</b> observed."),
        b("<b>Lift faded to zero:</b> Night order lift fell from <b>+36.57%</b> in Week 1 (W9) to <b>−0.03%</b> in Week 8 (W16, <i>p</i> = 0.9951; trend <i>p</i> ≤ 0.0039)."),

        Paragraph("City Plan &amp; Stop Rule (Estimates, Option B)", s_h2),
        Spacer(1, 2),
    ]

    col_widths = [25 * mm, 37 * mm, 21 * mm, 25 * mm, 70 * mm]
    table_data = [
        [
            Paragraph("City", s_th),
            Paragraph("Expected orders/<br/>store-night (est.)", s_thr),
            Paragraph("Opt B BE<br/>(est.)", s_thr),
            Paragraph("Est. 8-Wk<br/>P&amp;L", s_thr),
            Paragraph("Action / Stop Rule (25 Feb 2027)", s_th),
        ],
        [
            Paragraph("<b>Bengaluru</b>", s_td),
            Paragraph("42.6", s_tdr),
            Paragraph("39.1", s_tdr),
            Paragraph("<b>+₹46,640</b>", s_tdr),
            Paragraph("Trial; close if trailing 4-wk &lt; <b>39.1</b>", s_td),
        ],
        [
            Paragraph("<b>Mumbai</b>", s_td),
            Paragraph("36.7", s_tdr),
            Paragraph("39.0", s_tdr),
            Paragraph("−₹30,530", s_tdr),
            Paragraph("Trial; close if trailing 4-wk &lt; <b>39.0</b>", s_td),
        ],
        [
            Paragraph("Hyderabad", s_td),
            Paragraph("21.5", s_tdr),
            Paragraph("37.6", s_tdr),
            Paragraph("−₹221,347", s_tdr),
            Paragraph("Close night service (if cost avoidable)", s_td),
        ],
        [
            Paragraph("Gurugram", s_td),
            Paragraph("21.1", s_tdr),
            Paragraph("39.6", s_tdr),
            Paragraph("−₹240,784", s_tdr),
            Paragraph("Close night service (if cost avoidable)", s_td),
        ],
    ]
    tbl = Table(table_data, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
                ("LINEBELOW", (0, 0), (-1, 0), 1.0, NAVY),
                ("LINEBELOW", (0, 1), (-1, -1), 0.4, BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(tbl)
    story.append(
        Paragraph(
            "City estimates sum to −₹446,021 vs −₹446,229 pooled (₹207 gap, 0.05%): city rows scale each city’s own control "
            "behaviour to its user base; the pooled total scales overall control totals by 42,000 / 20,902 (not forced to match).",
            s_note,
        )
    )
    story.extend(
        [
            Spacer(1, 2),
            b("<b>Only Bengaluru</b> is currently expected to break even under Option B (42.6 vs 39.1 orders/store-night)."),
            b("<b>Review date: 25 February 2027</b> — evaluate trailing 4-week average delivered orders/store-night in Bengaluru and Mumbai; close night service in either city that misses its Option B break-even above."),
            Paragraph("Key Risks", s_h2),
            b("<b>Refund rule (Option C):</b> Cost sheet defines no refund rule. Deducting 100% of refunds raises break-even to <b>47.8</b> (Bengaluru) and <b>47.5</b> (Mumbai); <b>neither city is expected to meet it</b> (est. −₹55,433 and −₹117,197)."),
            b("<b>Short window &amp; retention:</b> 8-week horizon misses seasonality and long-run retention or LTV value."),
            b("<b>Offer removal untested:</b> Taking away free delivery from existing recipients may push demand below control."),
            b("<b>Avoidable costs:</b> Leases or staffing may prevent saving the full ₹2,300/store/night immediately."),
        ]
    )

    doc.build(story, onFirstPage=draw_footer, onLaterPages=draw_footer)

    # Strict 1-page verification
    pdf_bytes = PDF_PATH.read_bytes()
    pages = len(re.findall(rb"/Type\s*/Page\b", pdf_bytes))
    print(f"SUCCESS: Wrote {PDF_PATH} ({len(pdf_bytes):,} bytes, pages={pages})")
    assert pages == 1, f"Expected exactly 1 page, got {pages}!"


if __name__ == "__main__":
    build_pdf()
