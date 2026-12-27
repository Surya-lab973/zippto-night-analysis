"""Assemble reports/report.md and reports/report.pdf strictly from verified files.

Sources read:
  - reports/cfo_memo.md (headline decision & trial)
  - reports/cleaning_log.md (exact before/after row reconciliation)
  - reports/data_audit.md (audit findings — already ID-masked)
  - reports/answers.md (Q1-Q12 answers, margin build-up, sensitivities)
  - reports/experiment.md (experiment analysis)
  - reports/scenarios.md (estimated P&L scenarios)
  - sql/q01.sql..sql/q12.sql (verbatim SQL queries)
  - data/raw/cost_sheet.json (verbatim rules)

Guarantees zero table or SQL clipping in reports/report.pdf by using dynamic
proportional column widths within A4 printable width (184 mm) and soft-wrapping
SQL code lines inside Consolas code blocks.
"""

from __future__ import annotations

import html
import json
import re
import textwrap
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
SQL_DIR = ROOT / "sql"
OUT_MD = REPORTS / "report.md"
OUT_PDF = REPORTS / "report.pdf"

# Register Windows TTF fonts (Segoe UI supports ₹, −, –, ≤, ρ; Consolas for SQL)
pdfmetrics.registerFont(TTFont("Segoe", r"C:\Windows\Fonts\segoeui.ttf"))
pdfmetrics.registerFont(TTFont("Segoe-Bold", r"C:\Windows\Fonts\segoeuib.ttf"))
pdfmetrics.registerFont(TTFont("Segoe-Italic", r"C:\Windows\Fonts\segoeuii.ttf"))
pdfmetrics.registerFont(TTFont("Consolas", r"C:\Windows\Fonts\consola.ttf"))
pdfmetrics.registerFontFamily(
    "Segoe", normal="Segoe", bold="Segoe-Bold", italic="Segoe-Italic", boldItalic="Segoe-Bold"
)

NAVY = colors.HexColor("#1B365D")
SLATE = colors.HexColor("#475569")
TEXT = colors.HexColor("#1E293B")
LIGHT_BG = colors.HexColor("#F1F5F9")
CODE_BG = colors.HexColor("#F8FAFC")
BORDER = colors.HexColor("#CBD5E1")
TEAL = colors.HexColor("#0F766E")

PAGE_W, PAGE_H = A4
MARGIN_LR = 13 * mm
USABLE_W = PAGE_W - 2 * MARGIN_LR  # 184 mm


class NumberedCanvas(rl_canvas.Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict] = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_chrome(total)
            super().showPage()
        super().save()

    def _draw_chrome(self, total_pages: int) -> None:
        self.saveState()
        # Header (skip page 1)
        if self._pageNumber > 1:
            self.setStrokeColor(BORDER)
            self.setLineWidth(0.4)
            self.line(MARGIN_LR, PAGE_H - 12 * mm, PAGE_W - MARGIN_LR, PAGE_H - 12 * mm)
            self.setFont("Segoe", 7.8)
            self.setFillColor(SLATE)
            self.drawString(MARGIN_LR, PAGE_H - 10.5 * mm, "Zippto Night Owl — Final Analysis Report")
        # Footer
        self.setStrokeColor(BORDER)
        self.setLineWidth(0.4)
        self.line(MARGIN_LR, 12 * mm, PAGE_W - MARGIN_LR, 12 * mm)
        self.setFont("Segoe-Italic", 7.8)
        self.setFillColor(SLATE)
        self.drawString(MARGIN_LR, 8.5 * mm, "Verified from repository artifacts (all scenario figures are estimates).")
        self.drawRightString(PAGE_W - MARGIN_LR, 8.5 * mm, f"Page {self._pageNumber} of {total_pages}")
        self.restoreState()


def extract_section(md: str, heading: str) -> str:
    """Return body under an exact markdown heading until the next heading of same or higher level."""
    lvl = len(heading) - len(heading.lstrip("#"))
    pat = re.compile(rf"^{re.escape(heading)}\s*$", re.MULTILINE)
    m = pat.search(md)
    if not m:
        raise ValueError(f"Heading not found: {heading}")
    start = m.end()
    next_pat = re.compile(rf"^#{{1,{lvl}}}\s+", re.MULTILINE)
    m2 = next_pat.search(md, start)
    end = m2.start() if m2 else len(md)
    return md[start:end].strip()


def build_report_markdown() -> str:
    answers_md = (REPORTS / "answers.md").read_text(encoding="utf-8")
    cleaning_md = (REPORTS / "cleaning_log.md").read_text(encoding="utf-8")
    exp_md = (REPORTS / "experiment.md").read_text(encoding="utf-8")
    scen_md = (REPORTS / "scenarios.md").read_text(encoding="utf-8")
    cs = json.loads((ROOT / "data" / "raw" / "cost_sheet.json").read_text(encoding="utf-8"))

    # Pull verified sections directly from existing reports
    reconciliation = extract_section(cleaning_md, "## 1. Step-by-Step Row Reconciliation")
    verif_checks = extract_section(cleaning_md, "## 2. Explicit Verification Checks")
    q_summary_raw = extract_section(answers_md, "## 3. Summary Answer Table (Q1–Q12)")
    # Replace literal ' | ' inside Answer cells with ' · ' so Markdown & PDF tables stay 3-column
    q_sum_lines = []
    for ln in q_summary_raw.splitlines():
        if ln.startswith("| Q"):
            parts = ln.strip().strip("|").split("|")
            if len(parts) > 3:
                fixed = [parts[0].strip(), parts[1].strip(), " · ".join(p.strip() for p in parts[2:])]
                ln = "| " + " | ".join(fixed) + " |"
        q_sum_lines.append(ln)
    q_summary = "\n".join(q_sum_lines)
    m_nvd = extract_section(answers_md, "### 5.1 Night vs Day (Per Order & Total)")
    m_city = extract_section(answers_md, "### 5.2 By City (Night vs Day)")
    m_hb_raw = extract_section(answers_md, "### 5.3 By Hour Band × City")
    m_hb = re.split(r"```sql", m_hb_raw)[0].strip()
    exp_rand = extract_section(exp_md, "## 1. Randomisation & Assignment Integrity")
    exp_out = extract_section(exp_md, "## 2. Since-Launch Night Outcomes (All 42,000 Assigned Users)")
    exp_cann = extract_section(exp_md, "## 3. Cannibalisation Check (Day & Total Orders / Margin per User, Incl. Pre-Launch Δ)")
    exp_econ = extract_section(exp_md, "## 4. Economics: Margin Decomposition & Fully Allocated View")
    exp_nov = extract_section(exp_md, "## 5. Novelty Effect — Weekly Lift (All 8 Weeks Since Launch)")
    exp_het = extract_section(exp_md, "## 6. Exploratory City Heterogeneity (Diagnostic Only)")
    exp_threats = extract_section(exp_md, "## 7. How This Result Could Be Wrong (Threats to Validity)")
    scen_tbl = extract_section(scen_md, "## 1. Headline 8-Week Night P&L Comparison (42,000 Users, 16 Night Stores, 56 Nights)")
    scen_city = extract_section(scen_md, "## 2. Estimated All-Paid Night P&L by City (4 Night Stores × 56 Nights = ₹515,200/city)")

    # Build Q1-Q12 section with exact SQL files
    q_titles = {
        1: "Delivered orders after cleaning (all 16 weeks)",
        2: "Net GMV by city since launch (ranked)",
        3: "Night share of orders since launch (%)",
        4: "Average order value (gross GMV), night vs day",
        5: "On-time % (≤ promised minutes), night vs day",
        6: "Contribution margin per order, night vs day",
        7: "City with most negative night CM per order",
        8: "Night repeat rate (customer-level, ≥ 2 orders)",
        9: "Refund rate (refunded GMV % of GMV), night vs day",
        10: "Duplicate order rows removed (all raw rows)",
        11: "Raw rows stamped in UTC",
        12: "Experiment ITT: night orders per assigned user & % lift",
    }
    q_blocks = []
    for i in range(1, 13):
        qsql = (SQL_DIR / f"q{i:02d}.sql").read_text(encoding="utf-8").strip()
        q_blocks.append(f"#### Q{i}: {q_titles[i]}\n\n```sql\n{qsql}\n```")

    L: list[str] = [
        "# Zippto Night Owl — Final Analysis Report",
        "",
        "**Date:** 24 December 2026 | **Dataset:** Zippto Night Owl v1.1 (`2026-08-03` to `2026-11-22`, 16 weeks; night launch `2026-09-28`, 56 nights, 42,000 customers, 28 stores incl. 16 night-enabled, 240 riders)",
        "**Definitions:** Night = `00:00–03:59 IST` (`04:00` excluded); Day = `04:00–23:59 IST`; Since launch = `>= 2026-09-28 00:00:00 IST`.",
        "**Companion deliverables:** [CFO Memo (MD)](cfo_memo.md) · [CFO Memo (PDF)](cfo_memo.pdf) · [Live Dashboard](https://zippto-night-analysis-project.streamlit.app/)",
        "",
        "---",
        "",
        "## 1. Summary & Decision",
        "",
        "**Recommendation:**",
        "- **End free night delivery** and charge the **₹25 night delivery fee** to all users. Ending free delivery alone does not make all-city nights profitable (estimated **−₹446,229** over 8 weeks vs **−₹714,893** actual, Option B).",
        "- **Close night service in Hyderabad and Gurugram**, subject to confirming the ₹2,300/store/night cost is avoidable.",
        "- **Run an 8-week paid-fee trial (1 January – 25 February 2027) in Bengaluru and Mumbai only**, reviewed on **25 February 2027** using trailing 4-week delivered orders/store-night against each city's Option B break-even (**Bengaluru: 39.1**, **Mumbai: 39.0**). Close night service in either city if missed.",
        "",
        "**Core evidence:**",
        "- Night margin is **−₹24.36/order** after store cost (**+₹45.87/order** before store cost), vs **+₹94.88/order** in day (Option B).",
        "- Free delivery changed night variable margin before store cost by **−₹12.73/assigned user** (95% CI: **−₹14.35 to −₹11.14**, *p* < 0.0001). Break-even lift needed **+73.2%** (Option B) vs **+14.85%** observed.",
        "- Weekly night order lift faded from **+36.57%** in Week 1 (W9) to **−0.03%** in Week 8 (W16, *p* = 0.9951; WLS trend *p* < 0.0001).",
        "- *(Estimate, control-group behaviour)* Only **Bengaluru** is already expected to clear Option B break-even at the ₹25 night delivery fee (**42.6** vs **39.1**, est. **+₹46,640**); **Mumbai** is close (**36.7** vs **39.0**, est. **−₹30,530**). Under Option C, **no city** breaks even.",
        "",
        "---",
        "",
        "## 2. Data Quality & Cleaning Pipeline",
        "",
        "### 2.1 Issues Found, Rows Affected & Fixes (`src/audit.py`, `src/clean.py`)",
        "",
        "| Issue | Raw Rows Affected | Fix Applied | Result / Verification |",
        "| --- | ---: | --- | --- |",
        "| Exact full-row duplicates | 1,133 (0.33%) | Dedup on `order_id` after city & IST normalisation | Subset of 3,702 `order_id` dups (`0` outside) |",
        "| Same `order_id` duplicates | 3,702 (1.09%) | Deterministic `ROW_NUMBER()` (prefer `app`) | `0` semantic diffs after IST & city std; `1,133 + 2,569 = 3,702` |",
        "| City spelling variants | 102,359 (30.08%) | `TRIM(LOWER(city))` mapped to 4 canonical names | 13 raw variants → 4 cities; `0` cross-table mismatches |",
        "| UTC timestamps (`legacy_pos`) | 102,224 (30.04%) | Regex detect `...T...Z` → add `+05:30`; keep raw | 100% match w/ `legacy_pos`; flips 17,710 day/night, 201 launch |",
        "| Refunds (`<order_id>-R`, −GMV) | 10,128 raw (10,005 dedup) | Split, aggregate per parent, `LEFT JOIN` to parent | 1:1 w/ delivered parents; logged +6.0h later (`4,303` bucket flips) |",
        "| Test orders (`is_test=True`) | 917 raw (900 dedup) | Exclude after raw Q10/Q11 counts | `870` `DELIVERED`, `30` `CANCELLED`; 100% of orphans & `discount>gmv` |",
        "| Orphan `customer_id` (`C_TEST_QA`) | 917 raw | Resolved by removing `is_test=True` | `0` orphans across all dimensions after cleaning |",
        "| `discount > gmv` | 171 raw | Resolved by removing `is_test=True` (`gmv=1.0`) | `0` non-test rows have `discount > gmv` |",
        "| Cancelled orders | 8,793 raw (8,661 dedup) | Split to `cancelled_orders` (excluded from KPIs) | Excluded so positive `gmv`/`fee` don't inflate delivered metrics |",
        "| Blanks (`promo_code`, `delivered_minutes`) | 280,899 / 18,921 | Keep as SQL `NULL` | `0` `DELIVERED` rows lack `delivered_minutes` |",
        "| SLA difference (day vs night) | All non-refund rows | Flagged in reports & dashboard | Day SLA = `10` min; Night SLA = `15` min (`34,251` exact boundary) |",
        "| Promos & fee fidelity | 0 anomalies | Validated in QA | `SAVE15`/`NIGHT15` = 15% capped at ₹75; night fees ₹25/₹0 |",
        "| Experiment assignment | 0 issues | Joined 1:1 (`customer_id`) | 42,000 users, `0` users in both groups, `0` dup rows |",
        "",
        "### 2.2 Step-by-Step Row Reconciliation",
        "",
        reconciliation,
        "",
        "### 2.3 Key Cleaning Verifications",
        "",
        verif_checks,
        "",
        "---",
        "",
        "## 3. Unit Economics & Margin Build-Up (Since Launch)",
        "",
        "### 3.1 Cost Sheet Rules (Verbatim) & Margin Formulas",
        "",
        "```json",
        json.dumps(cs, indent=1),
        "```",
        "",
        "- **No refund rule is specified in `cost_sheet.json`.** Primary (**Option B**): `0.22 × (GMV + refund_gmv − discount) + delivery_fee − rider − ₹7 − night_store_cost`. Sensitivity (**Option C**): `0.22 × (GMV − discount) + delivery_fee + refund_gmv − rider − ₹7 − night_store_cost` (where `refund_gmv <= 0`).",
        "- **Rider cost (`cost_rider_by_hour.csv`, IST hour placed):** `00–03`: ₹58 | `04–05` & `22–23`: ₹42 | `06–21`: ₹34.",
        "- **Night store cost:** `16` night-enabled stores (`4/city`) × `56` nights × `₹2,300` = **₹2,060,800.00** (**₹515,200/city**). All `896` store-nights are active (`0` zero-order store-nights; min `10` orders). Day bands carry `₹0.00`. Because `00:00–03:59` is a single rider-cost band, **100%** of each city's night store cost allocates to `00:00-03:59 (Night)`.",
        "",
        "### 3.2 Are Night Orders Margin-Positive? (Before vs After Night Store Cost)",
        "",
        "| Segment | Orders | Var. CM / Ord Before Store *(Opt B)* | CM / Ord After Store *(Opt B)* | Var. CM / Ord Before Store *(Opt C)* | CM / Ord After Store *(Opt C)* | Margin-Positive? |",
        "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
        "| **Night (overall)** | 29,343 | **+₹45.87** | **−₹24.36** | +₹35.79 | −₹34.44 | **Yes before / No after** |",
        "| **Day (overall)** | 144,383 | +₹94.88 | +₹94.88 | +₹86.76 | +₹86.76 | Yes (no store cost) |",
        "| Night — Bengaluru | 10,070 | +₹46.47 | −₹4.69 | +₹36.11 | −₹15.06 | Yes before / No after |",
        "| Night — Gurugram | 5,239 | +₹44.85 | −₹53.49 | +₹34.81 | −₹63.53 | Yes before / No after |",
        "| Night — Hyderabad | 5,061 | +₹47.12 | −₹54.67 | +₹38.16 | −₹63.64 | Yes before / No after |",
        "| Night — Mumbai | 8,973 | +₹45.08 | −₹12.34 | +₹34.69 | −₹22.73 | Yes before / No after |",
        "",
        "*Hyderabad has the **highest** variable margin per night order (+₹47.12 Opt B) yet the **worst** post-store-cost margin (−₹54.67) because its lower volume spreads ₹515,200 over only 5,061 orders (₹101.80/order vs Bengaluru's ₹51.16/order).*",
        "",
        "### 3.3 Night vs Day Build-Up",
        "",
        m_nvd,
        "",
        "### 3.4 By City (Night vs Day)",
        "",
        m_city,
        "",
        "### 3.5 By Hour Band × City",
        "",
        m_hb,
        "",
        "### 3.6 Counterfactual Night P&L Scenarios *(ESTIMATES ONLY)*",
        "",
        scen_tbl,
        "",
        scen_city,
        "",
        "*Note: Sum of the four city-level estimates = **−₹446,021** vs **−₹446,229** pooled (**₹207** gap, 0.05%). City rows scale each city's own control behaviour to its user base; pooled scales overall control totals by 42,000 / 20,902 (not forced to match).*",
        "",
        "---",
        "",
        "## 4. The 12 Business Questions & Exact SQL Queries",
        "",
        "### 4.1 Answer Table",
        "",
        q_summary,
        "",
        "### 4.2 Exact SQL Queries (`sql/q01.sql`–`sql/q12.sql`)",
        "",
        "\n\n".join(q_blocks),
        "",
        "---",
        "",
        "## 5. Free Night Delivery Experiment (`free_delivery` vs `control`)",
        "",
        "Unit of analysis: assigned user (**all 42,000 assigned users**, including zero-order users; `B = 10,000` user-level bootstrap, fixed `seed = 42`). Pre-launch = `2026-08-03`–`2026-09-27` (56 days); Since launch = `2026-09-28`–`2026-11-22` (56 days).",
        "",
        "### 5.1 Randomisation & Assignment Integrity",
        "",
        exp_rand,
        "",
        "### 5.2 Since-Launch Night Outcomes (Conversion, Frequency, AOV, Margin)",
        "",
        exp_out,
        "",
        "### 5.3 Cannibalisation Check (Day & Total Orders / Margin, Incl. Pre-Launch Δ)",
        "",
        exp_cann,
        "",
        "### 5.4 Economics: Margin Decomposition & Fully Allocated View",
        "",
        exp_econ,
        "",
        "### 5.5 Novelty Effect — Weekly Lift (Weeks 9–16)",
        "",
        exp_nov,
        "",
        "### 5.6 Exploratory City Heterogeneity",
        "",
        exp_het,
        "",
        "### 5.7 Ways This Result Could Be Wrong",
        "",
        exp_threats,
        "",
        "---",
        "",
        "## 6. Assumptions & Sensitivities",
        "",
        "| Assumption / Choice | Primary Rule | Alternative / Sensitivity Tested | Impact |",
        "| --- | --- | --- | --- |",
        "| Refund rule in CM (no rule in `cost_sheet.json`) | Option B (`22%` of refund) | Option C (`100%` of refund) / Option A (ignored) | Night CM/ord: `−₹24.36` (B) vs `−₹34.44` (C) vs `−₹21.52` (A); Bengaluru all-paid est.: `+₹46,640` (B) vs `−₹55,433` (C) |",
        "| Nights since launch (`2026-11-23` has 0 orders, 36 delayed refunds) | 56 nights (`2026-09-28`–`11-22`) | 57 nights (incl. empty `2026-11-23`) | `+₹36,800` total (`+₹9,200`/city); Night CM/ord Opt B: `−₹25.62` |",
        "| Refund timestamp attribution | Parent order IST time & bucket | Refund row own timestamp (+6.0h lag) | Refund rate: Night `2.72%` (parent) vs `3.71%` (own TS); Day `1.81%` vs `1.66%` |",
        "| On-time % boundary (Q5) | `delivered_minutes <= promised_minutes` | Strict `< promised_minutes` | Night drops `80.31% → 71.66%`; Day drops `66.58% → 55.62%` (night has 15m vs 10m SLA) |",
        "| AOV definition (Q4) | Gross `gmv` | Net of discount / refunds | Night `₹475.08` gross vs `₹451.32` net both; Day `₹575.30` vs `₹553.16` |",
        "| Duplicate scope (Q10) | All raw `order_id` dups (`3,702`) | Exact full-row (`1,133`) / delivered non-test (`3,461`) | Counting exact dups only misses `2,569` city/source copies |",
        "| UTC row scope (Q11) | All raw UTC rows (`102,224`) | Unique `order_id`s w/ UTC copy (`101,914`) | 100% match between regex format and `source_system = 'legacy_pos'` |",
        "| Experiment denominator (Q12) | ITT: all `42,000` assigned users | Active users only (`18,698`/`18,882` any; `4,426`/`4,542` night) | Non-ITT inflates orders/user sharply (`3.07`/`3.47` among night buyers) |",
        "| City sum vs pooled P&L (`scenarios.md`) | Reported transparently side by side | City-scaled vs `42,000/20,902` pooled | `−₹446,021` vs `−₹446,229` (`₹207` gap, 0.05%) — not forced to match |",
        "| Scenario estimates | Control behaviour at ₹25 fee | Actual offer removal untested | Removing free delivery may push demand below control baseline |",
        "",
        "---",
        "",
        "## 7. AI Judgment — Where AI Helped, Verification & Logged Mistakes",
        "",
        "### Where AI Helped",
        "- Fast schema/domain profiling across 340,249 raw rows (`src/audit.py`), uncovering the exact +6.0h refund lag, city-variant/cross-source duplicates, and `10m` vs `15m` SLA difference before modelling.",
        "- Writing rerunnable DuckDB SQL transformations (`src/clean.py`, `sql/q01.sql`–`sql/q12.sql`, `sql/margin.sql`), vectorized user-level bootstrap analysis (`src/experiment.py`, `B = 10,000`), and the interactive Streamlit + Altair dashboard (`app/dashboard.py`) with anonymised `app/data/` extracts.",
        "- Automating end-to-end checks (`tests/test_dashboard.py`, 14 tests incl. Streamlit `AppTest` and live DuckDB parity).",
        "",
        "### How AI Output Was Checked",
        "- Every business ambiguity was escalated and recorded in `AGENTS.md` before coding; `cost_sheet.json` was quoted verbatim rather than paraphrased.",
        "- Raw files were SHA-256 verified after copying into `data/raw/` and never modified; `src/clean.py` ran twice consecutively with exact arithmetic reconciliation (`340,249 − 3,702 − 900 − 8,661 − 10,005 = 316,981`).",
        "- Cross-query assertions verified Q2/Q3/Q6/Q7/Q12 totals match, Q10 (`3,702`) and Q11 (`102,224`) reproduce directly from `raw_orders`, and `app/data/` contains `0` raw customer/order IDs.",
        "- All 14 tests in `tests/test_dashboard.py` passed (`python -m unittest discover -s tests -v`), including exact target checks and empty/pre-launch edge cases.",
        "",
        "### Specific Mistakes Caught & Fixed (from `AI_LOG.md` & review)",
        "1. **`.gitignore` rule `data/` would have excluded `app/data/`:** Fixed by anchoring `/data/` (and ignoring `/1797833337810-zippto_night_owl_v1.1/`) so `app/data/` stays tracked while raw data and DuckDB remain ignored.",
        "2. **Early break-even estimate of ~50 orders/store-night used the free-delivery mix:** Recomputed using control-group behaviour with the ₹25 night delivery fee charged, giving **~39 orders/store-night** (Option B: `38.9` pooled, `37.6–39.6` by city).",
        "3. **DuckDB 2.0 interval syntax error in `src/clean.py`:** `INTERVAL 5 HOUR 30 MINUTE` failed parsing; fixed to `INTERVAL 330 MINUTE`.",
        "4. **Exact-duplicate subset assertion bug in `src/clean.py`:** Comparing arbitrary `ROW_NUMBER()` outputs across two differently ordered windows failed; fixed to check `oid_group_size = 1`.",
        "5. **Unmasked sample IDs in initial `reports/data_audit.md`:** 35 unique synthetic sample customer/order IDs appeared across 61 example lines; added `mask_ids_in_text()` in `src/audit.py` (retaining `C_TEST_QA`) and regenerated.",
        "6. **Dashboard UI polish issues:** Early drafts used green delta arrows on neutral KPI context lines, truncated the `\"Contribution Margin\"` label and long Weekly Trends titles, omitted a notice that sidebar filters don't apply to `Night Experiment`, and lacked pre-experiment warnings. Fixed and verified via `AppTest`.",
        "7. **First draft of `reports/cfo_memo.md`:** Called ₹25 the \"standard fee\" (fixed to **₹25 night delivery fee**), used `26 Feb 2027` instead of exact 56-day **`25 Feb 2027`**, used a pooled stop rule instead of **per-city Option B break-evens**, and omitted the Bengaluru break-even callout and ₹207 city-sum vs pooled gap explanation.",
        "8. **First Bonus B forecast draft:** Computed `Gap vs BE` from the **with-offer** (50% `free_delivery`) forecast rather than a **paid-fee** forecast (making Mumbai look `+0.7` above BE instead of `−2.6` below), omitted the holdout model-selection-bias note, and did not clarify that the 95% PI covers a single day rather than the 4-week average. Fixed in `src/bonus.py`, `reports/bonus.md`, and `app/dashboard.py`.",
        "9. **Ask the Data tab mistakes:** (a) Initial prompt did not default \"worst/best margin\" to **per order after night store cost** or require returning all cities with both per-order and total margin — risking ranking Gurugram (`−₹280,221.90` total) ahead of Hyderabad (`−₹54.67/order`) or using `LIMIT 1`. (b) Explanations allowed `$` characters that Streamlit rendered as garbled LaTeX math instead of `₹`, and volunteered unrelated SLA context. Fixed with strict prompt rules (always `₹`, never `$`, whole-number counts, never label totals as \"per order\", return all cities without `LIMIT 1`, no unrelated remarks) plus `sanitize_markdown_text()` escaping bare `$` → `\\$` before display.",
        "",
    ]
    return "\n".join(L) + "\n"


def clean_inline(text: str) -> str:
    """Convert minimal Markdown inline syntax to ReportLab Paragraph XML safely."""
    s = html.escape(text, quote=False)
    # Remove markdown link syntax [label](url) -> label (url kept readable or plain label)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", s)
    # Bold + italic
    s = re.sub(r"\*\*\*([^*]+)\*\*\*", r"<b><i>\1</i></b>", s)
    # Bold
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    # Italic (avoid touching multiplication signs with spaces)
    s = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"<i>\1</i>", s)
    # Inline code
    s = re.sub(r"`([^`]+)`", r'<font name="Consolas" size="7.8">\1</font>', s)
    return s


def compute_col_widths(
    rows: list[list[str]],
    total_w: float,
    fsize: float | None = None,
    hpad: float = 2.7,
) -> list[float]:
    n_cols = len(rows[0])
    # For wide tables (>= 10 cols), guarantee exact single-line width for numeric data cells
    # so no number ever wraps mid-digit onto a second line.
    if n_cols >= 10 and fsize is not None:
        num_pat = re.compile(r"^[₹+\-−]?\d[\d,\.\s%]*$")
        min_ws: list[float] = []
        pref_ws: list[float] = []
        for c in range(n_cols):
            data_plain = [re.sub(r"[*`]", "", r[c]) for r in rows[1:]] if len(rows) > 1 else []
            data_fonts = ["Segoe-Bold" if "**" in r[c] else "Segoe" for r in rows[1:]] if len(rows) > 1 else []
            max_dw = max(
                (pdfmetrics.stringWidth(t, fn, fsize) for t, fn in zip(data_plain, data_fonts)),
                default=0.0,
            )
            hdr_plain = re.sub(r"[*`]", "", rows[0][c])
            hdr_w = pdfmetrics.stringWidth(hdr_plain, "Segoe-Bold", fsize)
            is_numeric_col = bool(data_plain) and all(num_pat.match(t) or t in ("—", "") for t in data_plain)
            if is_numeric_col:
                req_min = max_dw + 2 * hpad + 1.4
            elif n_cols >= 12:
                # Short categorical labels (city, day_night, hour_band) stay single-line too
                req_min = max_dw + 2 * hpad + 1.4
            else:
                req_min = min(max_dw, 54.0) + 2 * hpad + 1.4
            # Also track minimum longest header token so headers wrap cleanly at spaces/_
            hdr_toks = [t for t in re.split(r"[\s_]+", hdr_plain) if t]
            hdr_tok_w = max((pdfmetrics.stringWidth(t, "Segoe-Bold", fsize) for t in hdr_toks), default=0.0) + 2 * hpad + 1.6
            col_min = max(req_min, min(hdr_tok_w, req_min + 10.0) if n_cols >= 12 else hdr_tok_w)
            min_ws.append(col_min)
            pref_ws.append(max(col_min, max(max_dw, hdr_w) + 2 * hpad + 1.6))

        sum_min = sum(min_ws)
        if sum_min <= total_w:
            extra = total_w - sum_min
            gaps = [max(0.0, p - m) for p, m in zip(pref_ws, min_ws)]
            sum_gaps = sum(gaps)
            if sum_gaps > 0:
                return [m + extra * (g / sum_gaps) for m, g in zip(min_ws, gaps)]
            return [m + extra / n_cols for m in min_ws]
        # Scale proportionally only as absolute last resort (checked by caller)
        return [total_w * m / sum_min for m in min_ws]

    # Measure max readable word/content lengths per column (capped so one verbose column doesn't crush others)
    weights = []
    for c in range(n_cols):
        lens = [len(re.sub(r"[*`]", "", r[c])) for r in rows]
        mx = max(lens) if lens else 5
        # Soft-compress huge cells while giving short numeric cols tight width
        w = max(5.0, min(mx, 44) ** 0.78)
        weights.append(w)
    s = sum(weights)
    return [total_w * w / s for w in weights]


def wrap_header_xml(text: str, max_w: float, fsize: float) -> str:
    """Wrap snake_case header labels cleanly at '_' only when wider than cell width (no text altered)."""
    plain = re.sub(r"[*`]", "", text)
    if "_" not in plain or " " in plain:
        return clean_inline(text)
    if pdfmetrics.stringWidth(plain, "Segoe-Bold", fsize) <= max_w:
        return clean_inline(text)
    parts = plain.split("_")
    lines: list[str] = []
    cur = parts[0]
    for nxt in parts[1:]:
        cand = cur + "_" + nxt
        if pdfmetrics.stringWidth(cand, "Segoe-Bold", fsize) <= max_w:
            cur = cand
        else:
            lines.append(cur + "_")
            cur = nxt
    lines.append(cur)
    return "<br/>".join(html.escape(ln, quote=False) for ln in lines)


def wrap_code_block(code: str, max_chars: int = 98) -> str:
    out_lines: list[str] = []
    for raw_line in code.splitlines():
        if len(raw_line) <= max_chars:
            out_lines.append(raw_line)
        else:
            indent = len(raw_line) - len(raw_line.lstrip(" "))
            sub_indent = " " * (indent + 2)
            wrapped = textwrap.wrap(
                raw_line,
                width=max_chars,
                subsequent_indent=sub_indent,
                break_long_words=True,
                break_on_hyphens=False,
            )
            out_lines.extend(wrapped if wrapped else [""])
    return "\n".join(out_lines)


def build_pdf_from_markdown(md_text: str) -> None:
    doc = SimpleDocTemplate(
        str(OUT_PDF),
        pagesize=A4,
        leftMargin=MARGIN_LR,
        rightMargin=MARGIN_LR,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title="Zippto Night Owl — Final Analysis Report",
    )

    s_title = ParagraphStyle("RTitle", fontName="Segoe-Bold", fontSize=18, leading=22, textColor=NAVY, spaceAfter=4)
    s_h2 = ParagraphStyle("RH2", fontName="Segoe-Bold", fontSize=12.5, leading=16, textColor=NAVY, spaceBefore=12, spaceAfter=4, keepWithNext=True)
    s_h3 = ParagraphStyle("RH3", fontName="Segoe-Bold", fontSize=10, leading=13, textColor=TEAL, spaceBefore=8, spaceAfter=3, keepWithNext=True)
    s_h4 = ParagraphStyle("RH4", fontName="Segoe-Bold", fontSize=9, leading=11.5, textColor=NAVY, spaceBefore=6, spaceAfter=3, keepWithNext=True)
    s_body = ParagraphStyle("RBody", fontName="Segoe", fontSize=8.7, leading=11.8, textColor=TEXT, spaceAfter=3)
    s_bullet = ParagraphStyle("RBullet", fontName="Segoe", fontSize=8.6, leading=11.6, textColor=TEXT, leftIndent=11, firstLineIndent=-7, spaceAfter=2)
    s_code = ParagraphStyle("RCode", fontName="Consolas", fontSize=6.8, leading=8.8, textColor=TEXT)

    story = []
    lines = md_text.splitlines()
    i = 0
    in_code = False
    code_buf: list[str] = []
    pending_h4 = None
    current_h3 = ""

    def enforce_no_midword_wrap(rows: list[list[str]], col_ws: list[float], fsize: float, hpad: float) -> list[float]:
        """Raise column floors to fit the widest single token (incl. Consolas inline code) inside total_w."""
        total_w = sum(col_ws)
        n_cols = len(rows[0])
        floors: list[float] = []
        for c in range(n_cols):
            mx = 0.0
            for r_idx, r in enumerate(rows):
                if c >= len(r):
                    continue
                cell = r[c]
                if r_idx == 0 and n_cols >= 12:
                    # Wide margin tables wrap snake_case headers cleanly at '_' via wrap_header_xml
                    for t in re.split(r"[\s_]+", re.sub(r"[*`]", "", cell)):
                        if t:
                            mx = max(mx, pdfmetrics.stringWidth(t, "Segoe-Bold", fsize))
                    continue
                for code_tok in re.findall(r"`([^`]+)`", cell):
                    for t in code_tok.split():
                        mx = max(mx, pdfmetrics.stringWidth(t, "Consolas", 7.8))
                plain = re.sub(r"`[^`]+`", " ", cell)
                plain = re.sub(r"[*]", "", plain)
                fn = "Segoe-Bold" if (r_idx == 0 or "**" in cell) else "Segoe"
                for t in plain.split():
                    mx = max(mx, pdfmetrics.stringWidth(t, fn, fsize))
            floors.append(mx + 2 * hpad + 1.8)
        deficit = sum(max(0.0, fl - w) for fl, w in zip(floors, col_ws))
        if deficit <= 0:
            return col_ws
        # Take deficit strictly from columns that have slack above their own floor
        out = [max(fl, w) for fl, w in zip(floors, col_ws)]
        slacks = [max(0.0, o - fl) for o, fl in zip(out, floors)]
        sum_slack = sum(slacks)
        if sum_slack >= deficit and sum_slack > 0:
            out = [o - deficit * (s / sum_slack) for o, s in zip(out, slacks)]
        return out

    def flush_pending_h4() -> None:
        nonlocal pending_h4
        if pending_h4 is not None:
            story.append(pending_h4)
            pending_h4 = None

    def flush_table(tbl_lines: list[str]) -> None:
        parsed = []
        aligns = []
        for idx_r, tl in enumerate(tbl_lines):
            cells = [c.strip() for c in tl.strip().strip("|").split("|")]
            if idx_r == 1 and all(re.match(r"^:?-{2,}:?$", c) for c in cells):
                aligns = [TA_RIGHT if c.endswith(":") else TA_LEFT for c in cells]
                continue
            parsed.append(cells)
        if not parsed:
            return
        n_cols = len(parsed[0])
        if len(aligns) != n_cols:
            aligns = [TA_LEFT] * n_cols
        # Dynamically scale table font size down for very wide tables so nothing wraps awkwardly
        if n_cols >= 12:
            fsize, lead, pad = 5.4, 6.9, 1.8
        elif n_cols >= 9:
            fsize, lead, pad = 6.0, 7.6, 2.2
        elif n_cols >= 7:
            fsize, lead, pad = 6.9, 8.6, 3.0
        else:
            fsize, lead, pad = 7.6, 9.6, 3.5

        hpad = pad + 0.4
        col_ws = compute_col_widths(parsed, USABLE_W, fsize=fsize, hpad=hpad)
        # Enforce exact single-token floor on ALL tables so no word breaks mid-word
        col_ws = enforce_no_midword_wrap(parsed, col_ws, fsize=fsize, hpad=hpad)
        # Assert strictly within printable width
        assert abs(sum(col_ws) - USABLE_W) < 0.1

        rl_rows = []
        for r_idx, row in enumerate(parsed):
            # Pad short rows safely
            if len(row) < n_cols:
                row = row + [""] * (n_cols - len(row))
            row = row[:n_cols]
            rl_cells = []
            for c_idx, cell in enumerate(row):
                st = ParagraphStyle(
                    f"C_{r_idx}_{c_idx}",
                    fontName="Segoe-Bold" if r_idx == 0 else "Segoe",
                    fontSize=fsize,
                    leading=lead,
                    textColor=colors.white if r_idx == 0 else TEXT,
                    alignment=aligns[c_idx],
                    wordWrap="LTR",
                )
                if r_idx == 0 and n_cols >= 10:
                    cell_xml = wrap_header_xml(cell, col_ws[c_idx] - 2 * hpad - 0.5, fsize)
                else:
                    cell_xml = clean_inline(cell)
                rl_cells.append(Paragraph(cell_xml, st))
            rl_rows.append(rl_cells)

        t = Table(rl_rows, colWidths=col_ws, repeatRows=1)
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.8, NAVY),
                    ("LINEBELOW", (0, 1), (-1, -1), 0.3, BORDER),
                    ("TOPPADDING", (0, 0), (-1, -1), pad),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
                    ("LEFTPADDING", (0, 0), (-1, -1), hpad),
                    ("RIGHTPADDING", (0, 0), (-1, -1), hpad),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(Spacer(1, 2))
        story.append(t)
        story.append(Spacer(1, 4))

    max_code_len = 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            if not in_code:
                in_code = True
                code_buf = []
            else:
                in_code = False
                wrapped = wrap_code_block("\n".join(code_buf), max_chars=96)
                wlines = wrapped.splitlines()
                for wl in wlines:
                    max_code_len = max(max_code_len, len(wl))
                # Split tall code blocks into <=30-line chunks so ReportLab can paginate cleanly
                # while guaranteeing any preceding #### Q heading stays on the same page as chunk 0.
                chunks = [wlines[start:start + 30] for start in range(0, len(wlines), 30)] or [[""]]
                code_style_base = [
                    ("BACKGROUND", (0, 0), (-1, -1), CODE_BG),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ]
                for c_idx, chunk in enumerate(chunks):
                    ct = Table([[Preformatted("\n".join(chunk), s_code)]], colWidths=[USABLE_W])
                    box_lines = [("LINEBEFORE", (0, 0), (0, -1), 0.4, BORDER), ("LINEAFTER", (-1, 0), (-1, -1), 0.4, BORDER)]
                    if c_idx == 0:
                        box_lines.append(("LINEABOVE", (0, 0), (-1, 0), 0.4, BORDER))
                    if c_idx == len(chunks) - 1:
                        box_lines.append(("LINEBELOW", (0, -1), (-1, -1), 0.4, BORDER))
                    ct.setStyle(TableStyle(code_style_base + box_lines))
                    if c_idx == 0 and pending_h4 is not None:
                        story.append(KeepTogether([pending_h4, ct]))
                        pending_h4 = None
                    else:
                        if c_idx == 0:
                            story.append(Spacer(1, 1.5))
                        story.append(ct)
                story.append(Spacer(1, 3.5))
            i += 1
            continue

        if in_code:
            code_buf.append(line)
            i += 1
            continue

        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        if stripped == "---":
            flush_pending_h4()
            story.append(HRFlowable(width="100%", thickness=0.6, color=BORDER, spaceBefore=4, spaceAfter=4))
            i += 1
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            flush_pending_h4()
            tbl_buf = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                tbl_buf.append(lines[i])
                i += 1
            flush_table(tbl_buf)
            continue
        if stripped.startswith("# "):
            flush_pending_h4()
            story.append(Paragraph(clean_inline(stripped[2:]), s_title))
            i += 1
            continue
        if stripped.startswith("## "):
            flush_pending_h4()
            if stripped.startswith("## 4.") or stripped.startswith("## 5."):
                story.append(PageBreak())
            story.append(Paragraph(clean_inline(stripped[3:]), s_h2))
            i += 1
            continue
        if stripped.startswith("### "):
            flush_pending_h4()
            current_h3 = stripped[4:].strip()
            story.append(Paragraph(clean_inline(current_h3), s_h3))
            i += 1
            continue
        if stripped.startswith("#### "):
            flush_pending_h4()
            pending_h4 = Paragraph(clean_inline(stripped[5:]), s_h4)
            i += 1
            continue
        if stripped.startswith("- ") or re.match(r"^\d+\.\s+", stripped):
            flush_pending_h4()
            bullet_txt = re.sub(r"^- ", "•  ", stripped)
            story.append(Paragraph(clean_inline(bullet_txt), s_bullet))
            i += 1
            continue

        flush_pending_h4()
        story.append(Paragraph(clean_inline(stripped), s_body))
        i += 1

    flush_pending_h4()

    doc.build(story, canvasmaker=NumberedCanvas)
    pdf_bytes = OUT_PDF.read_bytes()
    pages = len(re.findall(rb"/Type\s*/Page\b", pdf_bytes))
    assert max_code_len <= 96, f"SQL line exceeded wrap limit: {max_code_len}"
    print(f"SUCCESS: Wrote {OUT_PDF} ({len(pdf_bytes):,} bytes, pages={pages}, max_sql_line={max_code_len})")


def main() -> None:
    md = build_report_markdown()
    OUT_MD.write_text(md, encoding="utf-8")
    print(f"SUCCESS: Wrote {OUT_MD} ({len(md):,} bytes)")
    build_pdf_from_markdown(md)


if __name__ == "__main__":
    main()
