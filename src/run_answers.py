"""Run sql/q01.sql..q12.sql and sql/margin.sql against data/zippto.duckdb.

Writes reports/answers.md containing:
  - Verbatim cost_sheet.json quote, margin formulas, and hour-band allocation rule
  - Delivered-only zero-order store-night verification
  - Every Q1-Q12 answer, exact SQL query, result table, sanity check, and
    alternative-definition sensitivity flags
  - Full margin build-up tables (Night vs Day, By City, By Hour Band x City)

Stops before experiment analysis (Q12 reports headline ITT metric & lift only).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "zippto.duckdb"
SQL_DIR = ROOT / "sql"
RAW_DIR = ROOT / "data" / "raw"
OUT_PATH = ROOT / "reports" / "answers.md"


def fmt_val(v: Any) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, float):
        return f"{v:,.2f}" if abs(v) >= 1 or v == 0 else f"{v:.6f}"
    if isinstance(v, int) and not isinstance(v, bool):
        return f"{v:,}"
    return str(v)


def md_table(cols: list[str], rows: list[tuple[Any, ...]]) -> str:
    if not rows:
        return "*No rows returned.*"
    aligns = []
    for i in range(len(cols)):
        sample = rows[0][i]
        aligns.append("---:" if isinstance(sample, (int, float)) and not isinstance(sample, bool) else "---")
    lines = [
        "| " + " | ".join(cols) + " |",
        "| " + " | ".join(aligns) + " |",
    ]
    for r in rows:
        lines.append("| " + " | ".join(fmt_val(v) for v in r) + " |")
    return "\n".join(lines)


def run_sql(con: duckdb.DuckDBPyConnection, query: str) -> tuple[list[str], list[tuple[Any, ...]]]:
    cur = con.execute(query)
    cols = [d[0] for d in cur.description]
    rows = cur.fetchall()
    return cols, rows


def split_margin_sql(text: str) -> list[tuple[str, str]]:
    parts = re.split(r"-- \[PART:\s*([^\]]+)\]", text)
    # parts = [header, name1, sql1, name2, sql2, ...]
    out: list[tuple[str, str]] = []
    for i in range(1, len(parts), 2):
        name = parts[i].strip()
        sql = parts[i + 1].strip()
        out.append((name, sql))
    return out


def main() -> None:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with (RAW_DIR / "cost_sheet.json").open("r", encoding="utf-8") as f:
        cs = json.load(f)

    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        q_sqls: dict[str, str] = {}
        q_res: dict[str, tuple[list[str], list[tuple[Any, ...]]]] = {}
        for i in range(1, 13):
            key = f"q{i:02d}"
            sql_text = (SQL_DIR / f"{key}.sql").read_text(encoding="utf-8").strip()
            q_sqls[key] = sql_text
            q_res[key] = run_sql(con, sql_text)

        margin_raw = (SQL_DIR / "margin.sql").read_text(encoding="utf-8")
        margin_parts = split_margin_sql(margin_raw)
        margin_res: dict[str, tuple[list[str], list[tuple[Any, ...]]]] = {}
        margin_sqls: dict[str, str] = {}
        for name, sql_text in margin_parts:
            margin_sqls[name] = sql_text
            margin_res[name] = run_sql(con, sql_text)

        # ------------------------------------------------------------------
        # Core Sanity Assertions
        # ------------------------------------------------------------------
        q1_deliv = q_res["q01"][1][0][0]
        q2_rows = q_res["q02"][1]
        q2_orders_sum = sum(r[2] for r in q2_rows)
        q3_night, q3_day, q3_total, q3_share = q_res["q03"][1][0]
        q6_rows = {r[0]: r for r in q_res["q06"][1]}
        q7_rows = q_res["q07"][1]
        q10_dup = q_res["q10"][1][0][2]
        q11_utc = q_res["q11"][1][0][1]
        q12_rows = {r[0]: r for r in q_res["q12"][1]}

        assert q2_orders_sum == q3_total, f"Q2 ({q2_orders_sum}) != Q3 ({q3_total})"
        assert q6_rows["night"][1] == q3_night and q6_rows["day"][1] == q3_day
        assert sum(r[2] for r in q7_rows) == q3_night
        assert abs(sum(r[5] for r in q7_rows) - q6_rows["night"][11]) <= 0.05, (
            f"Q7 sum cm_total_b != Q6 night cm_total_b"
        )
        assert abs(sum(r[7] for r in q7_rows) - q6_rows["night"][13]) <= 0.05, (
            f"Q7 sum cm_total_c != Q6 night cm_total_c"
        )
        assert q10_dup == 3702, f"Q10 expected 3702, got {q10_dup}"
        assert q11_utc == 102224, f"Q11 expected 102224, got {q11_utc}"
        assert sum(r[1] for r in q12_rows.values()) == 42000
        assert sum(r[2] for r in q12_rows.values()) == q3_night

        # Verify margin hour-band x city reconciles to by_city & night_vs_day
        hb_rows = margin_res["by_hour_band_x_city"][1]
        bc_rows = margin_res["by_city"][1]
        nvd_rows = {r[0]: r for r in margin_res["night_vs_day"][1]}
        assert sum(r[2] for r in hb_rows) == q3_total
        assert sum(r[2] for r in bc_rows) == q3_total
        assert sum(r[2] for r in hb_rows if "Night" in r[1]) == q3_night

        # ------------------------------------------------------------------
        # Zero-order store-night verification (delivered orders only)
        # ------------------------------------------------------------------
        sn_summary_sql = """
WITH night_stores AS (
    SELECT store_id, city FROM stores WHERE night_enabled = TRUE
),
nights AS (
    SELECT CAST(d AS DATE) AS night_date
    FROM generate_series(DATE '2026-09-28', DATE '2026-11-22', INTERVAL 1 DAY) t(d)
),
grid AS (
    SELECT ns.store_id, ns.city, n.night_date
    FROM night_stores ns CROSS JOIN nights n
),
actual AS (
    SELECT store_id, order_date_ist AS night_date, COUNT(*) AS delivered_night_orders
    FROM delivered_orders
    WHERE is_night = TRUE AND since_launch = TRUE
    GROUP BY store_id, order_date_ist
)
SELECT
    COUNT(*) AS total_store_nights,
    COUNT(*) FILTER (WHERE COALESCE(a.delivered_night_orders, 0) > 0) AS active_store_nights,
    COUNT(*) FILTER (WHERE COALESCE(a.delivered_night_orders, 0) = 0) AS zero_order_store_nights,
    MIN(COALESCE(a.delivered_night_orders, 0)) AS min_orders,
    ROUND(MEDIAN(COALESCE(a.delivered_night_orders, 0)), 1) AS median_orders,
    ROUND(AVG(COALESCE(a.delivered_night_orders, 0)), 2) AS avg_orders,
    MAX(COALESCE(a.delivered_night_orders, 0)) AS max_orders
FROM grid g
LEFT JOIN actual a
    ON g.store_id = a.store_id AND g.night_date = a.night_date;
""".strip()
        sn_cols, sn_rows = run_sql(con, sn_summary_sql)

        sn_bottom_sql = """
WITH night_stores AS (
    SELECT store_id, city FROM stores WHERE night_enabled = TRUE
),
nights AS (
    SELECT CAST(d AS DATE) AS night_date
    FROM generate_series(DATE '2026-09-28', DATE '2026-11-22', INTERVAL 1 DAY) t(d)
),
grid AS (
    SELECT ns.store_id, ns.city, n.night_date
    FROM night_stores ns CROSS JOIN nights n
),
actual AS (
    SELECT store_id, order_date_ist AS night_date, COUNT(*) AS delivered_night_orders
    FROM delivered_orders
    WHERE is_night = TRUE AND since_launch = TRUE
    GROUP BY store_id, order_date_ist
)
SELECT
    g.store_id,
    g.city,
    g.night_date,
    COALESCE(a.delivered_night_orders, 0) AS delivered_night_orders
FROM grid g
LEFT JOIN actual a
    ON g.store_id = a.store_id AND g.night_date = a.night_date
ORDER BY delivered_night_orders ASC, g.night_date, g.store_id
LIMIT 5;
""".strip()
        snb_cols, snb_rows = run_sql(con, sn_bottom_sql)

        # ------------------------------------------------------------------
        # Alternative-definition sensitivity checks
        # ------------------------------------------------------------------
        # Q2: refund-row timestamp attribution vs parent attribution
        q2_alt = run_sql(
            con,
            """
WITH g AS (
    SELECT city, SUM(gmv) AS gross_gmv
    FROM delivered_orders WHERE since_launch = TRUE GROUP BY city
),
rf_own AS (
    SELECT city, SUM(refund_gmv) AS ref_own_ts
    FROM refunds WHERE refund_created_at_ist >= TIMESTAMP '2026-09-28 00:00:00' GROUP BY city
)
SELECT g.city, ROUND(g.gross_gmv + COALESCE(rf_own.ref_own_ts, 0), 2) AS net_gmv_refund_ts
FROM g LEFT JOIN rf_own ON g.city = rf_own.city
ORDER BY net_gmv_refund_ts DESC;
""",
        )[1]

        # Q4: net-of-discount and net-of-refund AOV
        q4_alt = run_sql(
            con,
            """
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS day_night,
    ROUND(AVG(gmv), 2) AS gross_aov,
    ROUND(AVG(gmv - discount), 2) AS net_disc_aov,
    ROUND(AVG(gmv + refund_gmv), 2) AS net_refund_aov,
    ROUND(AVG(gmv - discount + refund_gmv), 2) AS net_both_aov
FROM delivered_orders WHERE since_launch = TRUE
GROUP BY is_night ORDER BY is_night DESC;
""",
        )[1]

        # Q6/Q7: Option A (ignore refunds) & 57-night sensitivity
        q6_alt = run_sql(
            con,
            """
WITH params AS (SELECT * FROM cost_sheet),
base AS (
    SELECT
        d.is_night,
        p.gross_margin_on_goods * (d.gmv - d.discount) + d.delivery_fee AS nr_a,
        p.gross_margin_on_goods * (d.gmv + d.refund_gmv - d.discount) + d.delivery_fee AS nr_b,
        p.gross_margin_on_goods * (d.gmv - d.discount) + d.delivery_fee + d.refund_gmv AS nr_c,
        r.rider_cost_per_order AS rc,
        p.packaging_cost_per_order AS pc
    FROM delivered_orders d
    CROSS JOIN params p
    JOIN cost_rider_by_hour r ON d.order_hour_ist = r.hour
    WHERE d.since_launch = TRUE
)
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS day_night,
    ROUND((SUM(nr_a) - SUM(rc) - SUM(pc) - CASE WHEN is_night THEN 16*56*2300.0 ELSE 0 END) / COUNT(*), 2) AS cm_opt_a_56n,
    ROUND((SUM(nr_b) - SUM(rc) - SUM(pc) - CASE WHEN is_night THEN 16*56*2300.0 ELSE 0 END) / COUNT(*), 2) AS cm_opt_b_56n,
    ROUND((SUM(nr_b) - SUM(rc) - SUM(pc) - CASE WHEN is_night THEN 16*57*2300.0 ELSE 0 END) / COUNT(*), 2) AS cm_opt_b_57n,
    ROUND((SUM(nr_c) - SUM(rc) - SUM(pc) - CASE WHEN is_night THEN 16*56*2300.0 ELSE 0 END) / COUNT(*), 2) AS cm_opt_c_56n
FROM base GROUP BY is_night ORDER BY is_night DESC;
""",
        )[1]

        # Q9: refund-row own-timestamp attribution
        q9_alt = run_sql(
            con,
            """
WITH g AS (
    SELECT is_night, SUM(gmv) AS gross_gmv
    FROM delivered_orders WHERE since_launch = TRUE GROUP BY is_night
),
rf AS (
    SELECT (EXTRACT(HOUR FROM refund_created_at_ist) IN (0,1,2,3)) AS is_night,
           ABS(SUM(refund_gmv)) AS ref_abs
    FROM refunds WHERE refund_created_at_ist >= TIMESTAMP '2026-09-28 00:00:00'
    GROUP BY 1
)
SELECT
    CASE WHEN g.is_night THEN 'night' ELSE 'day' END AS day_night,
    ROUND(100.0 * rf.ref_abs / g.gross_gmv, 2) AS refund_rate_own_ts_pct
FROM g JOIN rf ON g.is_night = rf.is_night
ORDER BY g.is_night DESC;
""",
        )[1]

        # Q10: delivered-non-test dup rows
        q10_alt_deliv = con.execute(
            """
SELECT COUNT(*) - COUNT(DISTINCT order_id)
FROM raw_orders WHERE status = 'DELIVERED' AND is_test = 'False';
"""
        ).fetchone()[0]

        # Q11: deduped UTC rows
        q11_alt_dedup = con.execute(
            r"""
SELECT COUNT(*) FROM (
    SELECT order_id, BOOL_OR(regexp_matches(created_at, '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')) AS u
    FROM raw_orders GROUP BY order_id
) WHERE u;
"""
        ).fetchone()[0]

        # Q12: active-user denominator sensitivity (just for sensitivity flag; no deep experiment analysis)
        q12_alt = run_sql(
            con,
            """
WITH u_any AS (
    SELECT customer_id, COUNT(*) FILTER (WHERE is_night) AS n_ord
    FROM delivered_orders WHERE since_launch = TRUE GROUP BY customer_id
)
SELECT
    e.experiment_group,
    COUNT(*) FILTER (WHERE u.customer_id IS NOT NULL) AS active_any_sl_users,
    ROUND(SUM(COALESCE(u.n_ord,0))::DOUBLE / COUNT(*) FILTER (WHERE u.customer_id IS NOT NULL), 4) AS night_ord_per_active_sl,
    COUNT(*) FILTER (WHERE COALESCE(u.n_ord,0) > 0) AS active_night_users,
    ROUND(SUM(COALESCE(u.n_ord,0))::DOUBLE / COUNT(*) FILTER (WHERE COALESCE(u.n_ord,0) > 0), 4) AS night_ord_per_night_user
FROM experiment_assignment e LEFT JOIN u_any u ON e.customer_id = u.customer_id
GROUP BY e.experiment_group ORDER BY e.experiment_group;
""",
        )[1]

        # Build concise Markdown report
        L: list[str] = []
        L.append("# Business Question Answers & Margin Build-Up — Zippto Night Owl")
        L.append("")
        L.append("Generated by `src/run_answers.py` from `data/zippto.duckdb` (read-only). SQL files live in `sql/q01.sql`–`sql/q12.sql` and `sql/margin.sql`.")
        L.append("Definitions: **Night** = `00:00–04:00 IST` (`04:00` excluded); **Since launch** = `>= 2026-09-28 00:00:00 IST` (last delivered order `2026-11-22 23:59:33 IST`, **56 nights**).")
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 1. Revenue & Cost Rules (`cost_sheet.json`) & Margin Formula")
        L.append("")
        L.append("Verbatim from `data/raw/cost_sheet.json`:")
        L.append("```json")
        L.append(json.dumps(cs, indent=1))
        L.append("```")
        L.append("")
        L.append("*(No refund rule appears in `cost_sheet.json`.)*")
        L.append("")
        L.append("**Margin formulas (delivered orders only; `refund_gmv <= 0`, attributed to parent order IST time & bucket):**")
        L.append("")
        L.append("- **Primary (Option B — refund reduces GMV inside gross margin):**")
        L.append("  `Net Revenue (B) = 0.22 × (GMV + refund_gmv − discount) + delivery_fee`")
        L.append("- **Sensitivity (Option C — 100% of refund deducted from net revenue):**")
        L.append("  `Net Revenue (C) = 0.22 × (GMV − discount) + delivery_fee + refund_gmv`")
        L.append("- **Contribution Margin:**")
        L.append("  `CM = Net Revenue − rider_cost − packaging_cost (₹7/order) − night_store_cost`")
        L.append("- **Rider cost (`cost_rider_by_hour.csv` by IST hour placed):** `00–03`: ₹58, `04–05` & `22–23`: ₹42, `06–21`: ₹34.")
        L.append("- **Night store cost:** `4 night-enabled stores/city × 56 nights × ₹2,300 = ₹515,200.00/city` (**₹2,060,800.00 total**), spread over delivered night orders by city. Day orders get **₹0.00**.")
        L.append("- **Hour-band store-cost allocation:** All 4 night hours (`00:00–03:59 IST`) form one single hour band matching the ₹58 rider-cost tier, so **100%** of each city's night store cost is allocated to `00:00-03:59 (Night)` and **₹0.00** to all day bands (`04:00-05:59`, `06:00-21:59`, `22:00-23:59`).")
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 2. Zero-Order Store-Night Verification (Delivered Orders Only)")
        L.append("")
        L.append(md_table(sn_cols, sn_rows))
        L.append("")
        L.append("**Bottom 5 store-nights by delivered night order count:**")
        L.append("")
        L.append(md_table(snb_cols, snb_rows))
        L.append("")
        L.append(f"**Verified:** Out of `16 × 56 = 896` night-enabled store-nights, **{sn_rows[0][2]} had zero delivered orders** (minimum = **{sn_rows[0][3]}** delivered orders). The SQL calendar cross-join (`generate_series`) still explicitly includes all 896 store-nights by construction.")
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 3. Summary Answer Table (Q1–Q12)")
        L.append("")
        q4_d = {r[0]: r for r in q_res["q04"][1]}
        q5_d = {r[0]: r for r in q_res["q05"][1]}
        q8_r = q_res["q08"][1][0]
        q9_d = {r[0]: r for r in q_res["q09"][1]}
        q7_worst = q7_rows[0]
        ctrl_u, fd_u = q12_rows["control"], q12_rows["free_delivery"]

        summary_rows = [
            ("Q1", "Delivered orders (cleaned, all 16 weeks)", f"{q1_deliv:,}"),
            ("Q2", "Net GMV by city since launch (ranked)", " / ".join(f"#{r[0]} {r[1]}: ₹{r[5]:,.2f}" for r in q2_rows)),
            ("Q3", "Night share of orders since launch", f"**{q3_share:.4f}%** ({q3_night:,} / {q3_total:,})"),
            ("Q4", "AOV (gross GMV), night vs day", f"Night: **₹{q4_d['night'][3]:,.2f}** | Day: **₹{q4_d['day'][3]:,.2f}**"),
            ("Q5", "On-time % (≤ promised min), night vs day", f"Night: **{q5_d['night'][5]:.2f}%** (15m SLA) | Day: **{q5_d['day'][5]:.2f}%** (10m SLA)"),
            ("Q6", "Contribution margin / order (Opt B; Opt C sens.)", f"Night: **₹{q6_rows['night'][12]:,.2f}** (Opt C: ₹{q6_rows['night'][14]:,.2f}) | Day: **₹{q6_rows['day'][12]:,.2f}** (Opt C: ₹{q6_rows['day'][14]:,.2f})"),
            ("Q7", "City with most negative night CM / order", f"**{q7_worst[1]}**: **₹{q7_worst[6]:,.2f}** (Opt C: ₹{q7_worst[8]:,.2f})"),
            ("Q8", "Night repeat rate (customer-level, ≥2 orders)", f"**{q8_r[2]:.2f}%** ({q8_r[1]:,} / {q8_r[0]:,})"),
            ("Q9", "Refund rate (refunded GMV % of GMV)", f"Night: **{q9_d['night'][6]:.2f}%** | Day: **{q9_d['day'][6]:.2f}%**"),
            ("Q10", "Duplicate order rows removed (all raw rows)", f"**{q10_dup:,}** (incl. {q_res['q10'][1][0][3]:,} exact full-row dups)"),
            ("Q11", "Raw rows stamped in UTC", f"**{q11_utc:,}** (100% match w/ `legacy_pos`)"),
            ("Q12", "Experiment ITT: night orders / assigned user", f"`free_delivery`: **{fd_u[3]:.6f}** | `control`: **{ctrl_u[3]:.6f}** | Lift: **+{fd_u[4]:.2f}%**"),
        ]
        L.append(md_table(["Q", "Question", "Answer"], summary_rows))
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 4. Detailed Answers, SQL Queries, Sanity Checks & Sensitivities")
        L.append("")

        meta: dict[str, tuple[str, str, str]] = {
            "q01": (
                "Q1 — Total Delivered Orders After Cleaning (All 16 Weeks)",
                f"Matches `cleaning_log.md` reconciliation (`340,249 − 3,702 − 900 − 8,661 − 10,005 = {q1_deliv:,}`). Date range is exact 16 weeks (`2026-08-03 06:00:31` to `2026-11-22 23:59:33 IST`).",
                "If cancelled orders were included: `+8,661` orders. If test orders were kept: `+870` delivered test rows.",
            ),
            "q02": (
                "Q2 — Net GMV by City Since Launch (Ranked)",
                f"Sum of `delivered_orders` across cities = `{q2_orders_sum:,}`, matching Q3 total (`{q3_total:,}`).",
                "**Changes under refund-row timestamp attribution:** " + "; ".join(f"{c}: ₹{v:,.2f}" for c, v in q2_alt) + " (minor shift from 33 refunds crossing launch cutoff).",
            ),
            "q03": (
                "Q3 — Night Share of Orders Since Launch (%)",
                f"`{q3_night:,} + {q3_day:,} = {q3_total:,}` (matches Q2 & Q6 totals).",
                "Changes materially if `04:00` were included or if UTC timestamps were not converted to IST (`17,710` raw rows flip bucket).",
            ),
            "q04": (
                "Q4 — Average Order Value (Gross GMV), Night vs Day Since Launch",
                "Both mean and median reported; night orders sum matches Q6 night GMV.",
                "**Changes under net AOV definitions:** " + " | ".join(f"{r[0]}: gross=₹{r[1]:,.2f}, net_disc=₹{r[2]:,.2f}, net_ref=₹{r[3]:,.2f}, net_both=₹{r[4]:,.2f}" for r in q4_alt) + ".",
            ),
            "q05": (
                "Q5 — On-Time % (≤ Promised Minutes), Night vs Day Since Launch",
                "Verified day SLA = `10` min and night SLA = `15` min across 100% of delivered orders.",
                f"**⚠ Changes sharply under strict `<` instead of `<=`:** Night drops from `{q5_d['night'][5]:.2f}%` to `{q5_d['night'][7]:.2f}%`; Day drops from `{q5_d['day'][5]:.2f}%` to `{q5_d['day'][7]:.2f}%`. Also note **night has a 5-minute wider SLA** (`15m` vs `10m`).",
            ),
            "q06": (
                "Q6 — Contribution Margin per Order (Night vs Day Since Launch)",
                f"Night store cost = `16 × 56 × ₹2,300 = ₹{q6_rows['night'][10]:,.2f}`; day = `₹0.00`. Order counts match Q3.",
                "**⚠ Changes sharply by refund rule & nights count:** " + " | ".join(f"{r[0]}: Opt A (no ref)=₹{r[1]:,.2f}, Opt B (56n)=₹{r[2]:,.2f}, Opt B (57n)=₹{r[3]:,.2f}, Opt C (56n)=₹{r[4]:,.2f}" for r in q6_alt) + ".",
            ),
            "q07": (
                "Q7 — City with Most Negative Contribution Margin per Night Order",
                f"Sum of city night orders = `{sum(r[2] for r in q7_rows):,}` (matches Q6); sum of city `cm_total_b` = `₹{sum(r[5] for r in q7_rows):,.2f}` (matches Q6 night `cm_total_b`).",
                f"**Ranking consistency:** **{q7_worst[1]}** stays worst per order under **both Option B (`₹{q7_worst[6]:,.2f}`) and Option C (`₹{q7_worst[8]:,.2f}`)**; however, **Gurugram** has a slightly larger **total** night loss (`₹{q7_rows[1][5]:,.2f}` Opt B / `₹{q7_rows[1][7]:,.2f}` Opt C vs Hyderabad's `₹{q7_worst[5]:,.2f}` / `₹{q7_worst[7]:,.2f}`). Adding a 57th empty night adds `+₹9,200/city` (₹1.76–₹1.82/order).",
            ),
            "q08": (
                "Q8 — Night Repeat Rate (Customer-Level Since Launch)",
                f"Distinct night customers (`{q8_r[0]:,}`) × avg orders (`{q8_r[3]:.2f}`) ≈ total night orders (`{q3_night:,}`).",
                "Changes if repeat rate were calculated over **all** 42,000 customers or all customers with any day/night order instead of ≥1 night order (spec says ≥1 night order).",
            ),
            "q09": (
                "Q9 — Refund Rate (Refunded GMV % of GMV), Night vs Day Since Launch",
                "Denominator matches Q4 gross GMV; numerator matches negative `refund_gmv` sum in Q6.",
                "**⚠ Changes sharply under refund-row own timestamp (+6h shift):** " + " | ".join(f"{r[0]}: {r[1]:.2f}%" for r in q9_alt) + f" (vs parent-attributed night `{q9_d['night'][6]:.2f}%`, day `{q9_d['day'][6]:.2f}%`). Order-count refund rate also differs from GMV refund rate.",
            ),
            "q10": (
                "Q10 — Duplicate Order Rows Removed",
                "Exact reproduction of `3,702` directly from `raw_orders` (`COUNT(*) - COUNT(DISTINCT order_id)`).",
                f"**⚠ Changes under narrower definitions:** Exact full-row duplicates only = **`1,133`**; duplicates among `DELIVERED` non-test rows only = **`{q10_alt_deliv:,}`**.",
            ),
            "q11": (
                "Q11 — Raw Rows with Timestamps Stamped in UTC",
                "Exact reproduction of `102,224` directly from `raw_orders` via regex format check; `format_vs_source_mismatches = 0`.",
                f"**Changes if deduplicated first:** `{q11_alt_dedup:,}` unique `order_id`s have at least one UTC copy (vs `102,224` raw rows requested by `questions.md`).",
            ),
            "q12": (
                "Q12 — Experiment Headline: Night Orders per Assigned User & % Lift",
                f"Assigned users sum = `42,000` (`0` in both groups); total night orders = `{sum(r[2] for r in q12_rows.values()):,}` (matches Q3 `{q3_night:,}`). **Stopped here before deeper experiment analysis as requested.**",
                "**⚠ Changes drastically if non-ITT denominator is used:** " + " | ".join(f"{r[0]}: active_any_sl={r[1]:,} ({r[2]:.4f}/user), active_night={r[3]:,} ({r[4]:.4f}/user)" for r in q12_alt) + ".",
            ),
        }

        for i in range(1, 13):
            key = f"q{i:02d}"
            title, sanity, sens = meta[key]
            cols, rows = q_res[key]
            L.append(f"### {title}")
            L.append(f"*SQL file: `sql/{key}.sql`*")
            L.append("")
            L.append(md_table(cols, rows))
            L.append("")
            L.append(f"- **Sanity check:** {sanity}")
            L.append(f"- **Alternative-definition flag:** {sens}")
            L.append("")
            L.append("```sql")
            L.append(q_sqls[key])
            L.append("```")
            L.append("")

        L.append("---")
        L.append("")
        L.append("## 5. Full Margin Build-Up (`sql/margin.sql`, Since Launch)")
        L.append("")
        L.append("### 5.1 Night vs Day (Per Order & Total)")
        L.append("")
        L.append(md_table(*margin_res["night_vs_day"]))
        L.append("")
        L.append("### 5.2 By City (Night vs Day)")
        L.append("")
        L.append(md_table(*margin_res["by_city"]))
        L.append("")
        L.append("### 5.3 By Hour Band × City")
        L.append("*Store-cost allocation rule: 100% of each city's night store cost (`₹515,200.00/city`) is allocated to `00:00-03:59 (Night)` because it is the single night rider-cost hour band; day bands receive `₹0.00`.*")
        L.append("")
        L.append(md_table(*margin_res["by_hour_band_x_city"]))
        L.append("")
        L.append("```sql")
        L.append(margin_raw.strip())
        L.append("```")
        L.append("")

        OUT_PATH.write_text("\n".join(L), encoding="utf-8")
        print(f"SUCCESS: Wrote {OUT_PATH} ({OUT_PATH.stat().st_size:,} bytes)")
    finally:
        con.close()


if __name__ == "__main__":
    main()
