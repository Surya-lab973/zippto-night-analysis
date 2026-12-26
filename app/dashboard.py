"""Zippto Night Owl — Interactive Streamlit Dashboard (UI Polish Edition).

Reads strictly from small aggregated/anonymised files in app/data/ (no raw
customer_id, no raw order_id, safe to commit). No calculations, SQL, or metric
definitions are altered from the verified pipeline.

Launch locally:
    streamlit run app/dashboard.py
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from ask_data import (
    AskDataError,
    DEFAULT_MODEL,
    MAX_QUESTIONS_PER_SESSION,
    MAX_ROWS,
    QUERY_TIMEOUT_SEC,
    QueryTimeoutError,
    SQLValidationError,
    ask_the_data,
    get_gemini_config,
    sanitize_markdown_text,
)
from metrics import NIGHT_BAND, apply_filters, compute_kpis

DATA_DIR = APP_DIR / "data"

# ----------------------------------------------------------------------
# Consistent Night-Owl Palette (1 accent + semantic profit/loss only)
# ----------------------------------------------------------------------
ACCENT = "#F59E0B"       # Night Owl amber (night series / primary accent)
DAY_BLUE = "#60A5FA"     # Calm slate-blue (day series)
NEUTRAL_REV = "#38BDF8"  # Neutral revenue bar
COST_SLATE = "#94A3B8"   # Neutral cost bar / reference
PROFIT_GREEN = "#10B981" # Semantic profit ONLY
LOSS_RED = "#EF4444"     # Semantic loss ONLY
CARD_BG = "#131C2E"
BORDER_CLR = "#24324A"
TEXT_MAIN = "#E6ECF5"
TEXT_MUTED = "#94A3B8"
GRID_CLR = "#1E293B"

st.set_page_config(
    page_title="Zippto Night Owl",
    page_icon="🦉",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Responsive CSS for laptop & mobile widths
st.markdown(
    f"""
    <style>
      .block-container {{
        padding-top: 1.1rem;
        padding-bottom: 1.8rem;
        max-width: 1400px;
      }}
      .z-header {{
        display: flex;
        flex-wrap: wrap;
        align-items: baseline;
        justify-content: space-between;
        gap: 0.4rem;
        margin-bottom: 0.55rem;
      }}
      .z-title {{
        font-size: 1.55rem;
        font-weight: 700;
        color: {TEXT_MAIN};
        margin: 0;
        line-height: 1.2;
      }}
      .z-subtitle {{
        font-size: 0.86rem;
        color: {TEXT_MUTED};
        margin: 0;
      }}
      .z-banner {{
        background: {CARD_BG};
        border: 1px solid {BORDER_CLR};
        border-left: 4px solid {ACCENT};
        border-radius: 10px;
        padding: 0.72rem 0.95rem;
        margin-bottom: 0.85rem;
      }}
      .z-banner-tag {{
        display: inline-block;
        font-size: 0.70rem;
        font-weight: 700;
        letter-spacing: 0.04em;
        text-transform: uppercase;
        color: {ACCENT};
        margin-bottom: 0.2rem;
      }}
      .z-banner-text {{
        font-size: 0.90rem;
        color: {TEXT_MAIN};
        line-height: 1.42;
        margin: 0;
      }}
      .z-kpi-card {{
        background: {CARD_BG};
        border: 1px solid {BORDER_CLR};
        border-radius: 10px;
        padding: 0.82rem 0.95rem;
        min-height: 102px;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
      }}
      .z-kpi-label {{
        font-size: 0.78rem;
        font-weight: 600;
        color: {TEXT_MUTED};
        margin-bottom: 0.22rem;
        line-height: 1.25;
      }}
      .z-kpi-value {{
        font-size: 1.52rem;
        font-weight: 700;
        line-height: 1.15;
        margin-bottom: 0.22rem;
        word-break: break-word;
      }}
      .z-kpi-sub {{
        font-size: 0.76rem;
        color: {TEXT_MUTED};
        line-height: 1.28;
      }}
      div[data-testid="stSidebar"] section[data-testid="stSidebarContent"] {{
        padding-top: 1.0rem;
      }}
      button[data-baseweb="tab"] {{
        font-size: 0.88rem;
        padding-left: 0.65rem;
        padding-right: 0.65rem;
      }}
      @media (max-width: 768px) {{
        .block-container {{
          padding-left: 0.75rem;
          padding-right: 0.75rem;
          padding-top: 0.75rem;
        }}
        .z-title {{
          font-size: 1.25rem;
        }}
        .z-banner-text {{
          font-size: 0.82rem;
        }}
        .z-kpi-card {{
          min-height: 86px;
          padding: 0.7rem 0.8rem;
        }}
        .z-kpi-value {{
          font-size: 1.28rem;
        }}
        div[data-baseweb="tab-list"] {{
          overflow-x: auto;
          flex-wrap: nowrap;
        }}
      }}
    </style>
    """,
    unsafe_allow_html=True,
)


def configure_altair_theme() -> None:
    @alt.theme.register("night_owl_dark", enable=True)
    def _night_owl_theme() -> alt.theme.ThemeConfig:
        return alt.theme.ThemeConfig(
            {
                "config": {
                    "background": "transparent",
                    "view": {"stroke": "transparent"},
                    "axis": {
                        "labelColor": "#CBD5E1",
                        "titleColor": TEXT_MAIN,
                        "gridColor": GRID_CLR,
                        "domainColor": BORDER_CLR,
                        "tickColor": BORDER_CLR,
                        "labelLimit": 0,
                        "labelFontSize": 11,
                        "titleFontSize": 11,
                    },
                    "legend": {
                        "labelColor": "#CBD5E1",
                        "titleColor": TEXT_MAIN,
                        "orient": "top",
                        "symbolType": "circle",
                        "labelLimit": 0,
                    },
                    "title": {
                        "color": TEXT_MAIN,
                        "subtitleColor": TEXT_MUTED,
                        "fontSize": 13.5,
                        "subtitleFontSize": 11,
                        "anchor": "start",
                        "offset": 10,
                    },
                    "text": {
                        "color": TEXT_MAIN,
                        "fontSize": 11,
                    },
                }
            }
        )


configure_altair_theme()


@st.cache_data
def load_data() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, dict, dict]:
    order_cube = pd.read_parquet(DATA_DIR / "order_cube.parquet")
    store_nights = pd.read_parquet(DATA_DIR / "store_nights.parquet")
    anon_users = pd.read_parquet(DATA_DIR / "anon_user_orders.parquet")
    exp_weekly = pd.read_parquet(DATA_DIR / "experiment_weekly.parquet")
    exp_summary = json.loads((DATA_DIR / "experiment_summary.json").read_text(encoding="utf-8"))
    cost_params = json.loads((DATA_DIR / "cost_params.json").read_text(encoding="utf-8"))
    return order_cube, store_nights, anon_users, exp_weekly, exp_summary, cost_params


@st.cache_data
def load_bonus() -> tuple[dict, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    bonus_did = json.loads((DATA_DIR / "bonus_did.json").read_text(encoding="utf-8"))
    bonus_wk_did = pd.read_parquet(DATA_DIR / "bonus_weekly_did.parquet")
    bonus_hist = pd.read_parquet(DATA_DIR / "bonus_history_daily.parquet")
    bonus_fc = pd.read_parquet(DATA_DIR / "bonus_forecast_daily.parquet")
    bonus_holdout = pd.read_parquet(DATA_DIR / "bonus_holdout_metrics.parquet")
    bonus_fc_sum = json.loads((DATA_DIR / "bonus_forecast_summary.json").read_text(encoding="utf-8"))
    return bonus_did, bonus_wk_did, bonus_hist, bonus_fc, bonus_holdout, bonus_fc_sum


def _indian_int_str(n: int) -> str:
    s = str(abs(n))
    if len(s) <= 3:
        return s
    last3 = s[-3:]
    rest = s[:-3]
    groups = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    return ",".join(reversed(groups)) + "," + last3


def fmt_inr(v: float, signed: bool = False) -> str:
    sign = "+" if signed and v > 0 else ("−" if v < 0 else "")
    av = abs(v)
    whole = int(av)
    frac = f"{av:.2f}".split(".")[1]
    return f"{sign}₹{_indian_int_str(whole)}.{frac}"


def fmt_inr_short(v: float, signed: bool = False) -> str:
    sign = "+" if signed and v > 0 else ("−" if v < 0 else "")
    av = abs(v)
    if av >= 1e7:
        return f"{sign}₹{av / 1e7:.2f} Cr"
    if av >= 1e5:
        return f"{sign}₹{av / 1e5:.2f} L"
    return fmt_inr(v, signed=signed)


def ordered_week_labels(week_nums) -> list[str]:
    """Return week labels sorted numerically (W1..W16), never alphabetically."""
    return [f"W{int(w)}" for w in sorted({int(w) for w in week_nums})]


def fmt_pct(v: float, signed: bool = False) -> str:
    return f"{v:+.2f}%" if signed else f"{v:.2f}%"


def render_kpi_card(
    label: str,
    value: str,
    sub: str,
    *,
    value_color: str = TEXT_MAIN,
    sub_color: str = TEXT_MUTED,
) -> None:
    st.markdown(
        f"""
        <div class="z-kpi-card">
          <div class="z-kpi-label">{html.escape(label)}</div>
          <div class="z-kpi-value" style="color:{value_color};">{html.escape(value)}</div>
          <div class="z-kpi-sub" style="color:{sub_color};">{html.escape(sub)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


# Display-only friendly column labels & ₹/% formatting for Ask the Data outputs
_ASK_COL_LABELS = {
    "city": "City",
    "store_id": "Store",
    "week_num": "Week #",
    "week_label": "Week",
    "week_range": "Week Range",
    "hour_band": "Hour Band",
    "order_hour_ist": "Hour (IST)",
    "experiment_group": "Experiment Group",
    "is_night": "Night Order",
    "since_launch": "Since Launch",
    "orders": "Orders",
    "total_orders": "Orders",
    "delivered_orders": "Delivered Orders",
    "night_orders": "Night Orders",
    "day_orders": "Day Orders",
    "ord": "Orders",
    "night_users": "Night Users",
    "repeat_users": "Repeat Users",
    "active_users": "Active Users",
    "gross_gmv": "Gross GMV",
    "gmv": "GMV",
    "net_gmv": "Net GMV",
    "discounts": "Discounts",
    "refund_gmv": "Refund GMV",
    "delivery_fee": "Delivery Fees",
    "rider_cost": "Rider Cost",
    "packaging_cost": "Packaging Cost",
    "night_store_cost": "Night Store Cost",
    "sc": "Night Store Cost",
    "net_rev_b": "Net Revenue (Opt B)",
    "net_rev_c": "Net Revenue (Opt C)",
    "cm_per_order_b": "Margin / Order (Opt B)",
    "cm_b": "Margin / Order (Opt B)",
    "cm_per_order_c": "Margin / Order (Opt C)",
    "cm_c": "Margin / Order (Opt C)",
    "cm_total_b": "Total Margin (Opt B)",
    "cm_total_c": "Total Margin (Opt C)",
    "var_b": "Var. Margin Before Store Cost (Opt B)",
    "var_c": "Var. Margin Before Store Cost (Opt C)",
    "aov": "AOV",
    "aov_gross": "AOV (Gross GMV)",
    "ontime_pct": "On-Time %",
    "on_time_pct": "On-Time %",
    "refund_pct": "Refund Rate %",
    "refund_gmv_rate_pct": "Refund Rate %",
    "repeat_pct": "Repeat Rate %",
    "repeat_rate_pct": "Repeat Rate %",
    "night_share_pct": "Night Share %",
    "pct_lift": "% Lift",
    "p_boot": "p-value",
}

_MONEY_HINTS = ("gmv", "margin", "cm_", "rev_", "cost", "fee", "discount", "aov", "var_b", "var_c")
_PCT_HINTS = ("pct", "rate", "share", "lift")
_COUNT_HINTS = ("orders", "users", "count", "store_nights")


def _humanize_col(col: str) -> str:
    low = col.lower()
    if low in _ASK_COL_LABELS:
        return _ASK_COL_LABELS[low]
    return col.replace("_", " ").title()


def _format_ask_df(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    for col in df.columns:
        low = col.lower()
        label = _humanize_col(col)
        s = df[col]
        if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
            if any(h in low for h in _PCT_HINTS):
                out[label] = s.map(lambda v: "—" if pd.isna(v) else fmt_pct(float(v)))
            elif any(h in low for h in _MONEY_HINTS) or low in ("cm_b", "cm_c", "sc"):
                out[label] = s.map(lambda v: "—" if pd.isna(v) else (fmt_inr_short(float(v)) if abs(float(v)) >= 1e5 else fmt_inr(float(v))))
            elif any(h in low for h in _COUNT_HINTS) or low == "ord":
                out[label] = s.map(lambda v: "—" if pd.isna(v) else f"{int(round(float(v))):,}")
            else:
                out[label] = s.map(lambda v: "—" if pd.isna(v) else f"{v:,.4f}".rstrip("0").rstrip("."))
        else:
            out[label] = s
    return out


def main() -> None:
    order_cube, store_nights, anon_users, exp_weekly, exp_summary, _ = load_data()

    # ------------------------------------------------------------------
    # Compact Header + Decision Banner (clearly labeled non-filtered)
    # ------------------------------------------------------------------
    st.markdown(
        """
        <div class="z-header">
          <h1 class="z-title">🦉 Zippto Night Owl</h1>
          <p class="z-subtitle">Night-delivery operations, unit economics &amp; experiment analysis · 16 weeks (W1–W16)</p>
        </div>
        <div class="z-banner">
          <div class="z-banner-tag">Recommendation, since launch · not affected by filters</div>
          <p class="z-banner-text">
            <strong>End free night delivery</strong> (charge ₹25 night fee to all users) ·
            <strong>Close night service in Hyderabad &amp; Gurugram</strong> (if ₹2,300/store/night cost is avoidable) ·
            <strong>Run 8-week paid-fee trial (1 Jan – 25 Feb 2027) in Bengaluru &amp; Mumbai only</strong>
            (Option B stop rule: <strong>39.1</strong> / <strong>39.0</strong> orders/store-night).
          </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # ------------------------------------------------------------------
    # Sidebar Filters (exact widget order preserved for AppTest checks)
    # ------------------------------------------------------------------
    all_cities = sorted(order_cube["city"].unique().tolist())
    all_bands = sorted(order_cube["hour_band"].unique().tolist())
    all_groups = sorted(order_cube["experiment_group"].unique().tolist())
    launch_weeks = sorted(order_cube[order_cube["since_launch"]]["week_num"].unique().tolist())
    all_weeks_list = sorted(order_cube["week_num"].unique().tolist())

    def _reset_filters() -> None:
        st.session_state["f_period"] = "Since launch (W9–W16)"
        st.session_state["f_margin"] = "Option B — Primary (22% of refund)"
        st.session_state["f_cities"] = []
        st.session_state["f_bands"] = []
        st.session_state["f_weeks"] = []
        st.session_state["f_groups"] = []

    if "f_period" not in st.session_state:
        _reset_filters()

    with st.sidebar:
        st.markdown("### Filters")
        period = st.radio(
            "Period",
            ["Since launch (W9–W16)", "All 16 weeks (W1–W16)"],
            key="f_period",
        )
        since_launch_only = period.startswith("Since launch")

        margin_choice = st.radio(
            "Refund rule in margin",
            ["Option B — Primary (22% of refund)", "Option C — Sensitivity (100% of refund)"],
            key="f_margin",
        )
        margin_opt = "B" if margin_choice.startswith("Option B") else "C"

        raw_cities = st.multiselect(
            "City",
            all_cities,
            placeholder="All",
            key="f_cities",
        )
        raw_bands = st.multiselect(
            "Hour band",
            all_bands,
            placeholder="All",
            key="f_bands",
        )

        avail_weeks = launch_weeks if since_launch_only else all_weeks_list
        # Keep stored weeks aligned when switching Period radio
        valid_stored_weeks = [w for w in st.session_state.get("f_weeks", []) if w in avail_weeks]
        if valid_stored_weeks != st.session_state.get("f_weeks", []):
            st.session_state["f_weeks"] = valid_stored_weeks

        raw_weeks = st.multiselect(
            "Week",
            avail_weeks,
            format_func=lambda w: f"W{w}",
            placeholder="All",
            key="f_weeks",
        )
        raw_groups = st.multiselect(
            "Experiment group",
            all_groups,
            placeholder="All",
            key="f_groups",
        )

        # Empty selection means "All" for every filter
        sel_cities = raw_cities if raw_cities else all_cities
        sel_bands = raw_bands if raw_bands else all_bands
        sel_weeks = raw_weeks if raw_weeks else avail_weeks
        sel_groups = raw_groups if raw_groups else all_groups

        st.button("↺ Reset filters", on_click=_reset_filters, use_container_width=True)

        with st.expander("Definitions & SLA notes", expanded=False):
            st.markdown(
                "- **Empty filter = All:** Leave any box blank to include all options.\n"
                "- **Night:** `00:00–03:59 IST` (`04:00` excluded)\n"
                "- **Since launch:** `≥ 2026-09-28 00:00 IST`\n"
                "- **Repeat rate:** % of distinct active users in the filtered view with `≥ 2` delivered orders in that same view (recomputed dynamically, never averaged).\n"
                "- **Promised SLA:** **15 min** at night vs **10 min** during day (`≤` inclusive).\n"
                "- **Refund rule:** `cost_sheet.json` specifies none; Option B (22% of refund) is primary, Option C (100%) is sensitivity."
            )

    oc_f, sn_f, au_f = apply_filters(
        order_cube,
        store_nights,
        anon_users,
        since_launch_only=since_launch_only,
        cities=sel_cities,
        hour_bands=sel_bands,
        weeks=sel_weeks,
        experiment_groups=sel_groups,
    )
    kpis = compute_kpis(
        oc_f,
        sn_f,
        au_f,
        all_groups_count=len(all_groups),
        selected_groups=sel_groups,
        selected_hour_bands=sel_bands,
        margin_option=margin_opt,
    )

    # Essential warnings stay ALWAYS visible
    has_pre_launch_weeks = any(w < 9 for w in sel_weeks)
    is_single_group = len(set(sel_groups)) < len(all_groups)
    if is_single_group and has_pre_launch_weeks:
        st.warning(
            f"⚠️ **Pre-experiment weeks included:** `{sel_groups[0]}` is filtered with pre-launch week(s) "
            "(W1–W8, before `2026-09-28`). Assignment occurred on `2026-09-28`, so pre-launch rows reflect later assignment."
        )

    if kpis.orders == 0:
        st.info(
            "No data matches the selected filters. "
            "(Night delivery launched in W9 — pre-launch weeks W1–W8 have 0 night orders.)"
        )
        st.stop()

    if not kpis.store_cost_applicable and NIGHT_BAND in sel_bands:
        st.warning(f"⚠️ **{kpis.margin_label}:** {kpis.store_cost_note}")
    else:
        st.info(f"**{kpis.margin_label}** · {kpis.sla_note.replace('Note: ', '')}")

    # ------------------------------------------------------------------
    # KPI Cards — Bordered Cards in 2 Rows of 3 (red/green = loss/profit ONLY)
    # ------------------------------------------------------------------
    margin_color = PROFIT_GREEN if kpis.display_margin_per_order > 0 else (LOSS_RED if kpis.display_margin_per_order < 0 else TEXT_MAIN)

    r1c1, r1c2, r1c3 = st.columns(3)
    with r1c1:
        render_kpi_card("Delivered Orders", f"{kpis.orders:,}", f"{kpis.active_users:,} active users")
    with r1c2:
        render_kpi_card("Gross GMV", fmt_inr_short(kpis.gross_gmv), f"Net after refunds: {fmt_inr_short(kpis.net_gmv)}")
    with r1c3:
        render_kpi_card("AOV (Gross GMV)", fmt_inr(kpis.aov_gross), f"Refund rate: {fmt_pct(kpis.refund_gmv_rate_pct)}")

    st.markdown("<div style='height:0.55rem'></div>", unsafe_allow_html=True)

    r2c1, r2c2, r2c3 = st.columns(3)
    with r2c1:
        render_kpi_card(
            kpis.margin_label,
            fmt_inr(kpis.display_margin_per_order, signed=True),
            f"Total: {fmt_inr_short(kpis.display_margin_total, signed=True)}",
            value_color=margin_color,
            sub_color=margin_color,
        )
    with r2c2:
        render_kpi_card(
            "Repeat Rate (≥2 orders)",
            fmt_pct(kpis.repeat_rate_pct),
            f"{kpis.repeat_users:,} of {kpis.active_users:,} active users",
        )
    with r2c3:
        render_kpi_card(
            "On-Time % (≤ SLA)",
            fmt_pct(kpis.on_time_pct),
            f"Avg {kpis.avg_delivered_minutes:.2f} min · 15m night / 10m day",
        )

    st.markdown("<div style='height:0.9rem'></div>", unsafe_allow_html=True)

    with st.expander("Metric calculation details & store-cost note", expanded=False):
        st.markdown(
            f"- **{kpis.margin_label}:** {kpis.store_cost_note}\n"
            "- **Repeat rate:** Of distinct anonymised customers with ≥1 delivered order in the current filtered view, "
            "the % who placed ≥2 delivered orders within that same view.\n"
            "- **On-time %:** Night orders carry a **15-minute** promised SLA; day orders carry a **10-minute** promised SLA (`≤` inclusive)."
        )

    # ------------------------------------------------------------------
    # Tabs
    # ------------------------------------------------------------------
    tab_overview, tab_drill, tab_weekly, tab_exp, tab_bonus, tab_ask = st.tabs(
        [
            "Overview & Margin",
            "City → Store → Hour",
            "Weekly Trends",
            "Night Experiment",
            "Bonus: Day Lift & Forecast",
            "Ask the Data",
        ]
    )

    # --- TAB 1: Overview & Margin (True Waterfall + City Summary) ---
    with tab_overview:
        left, right = st.columns([1.22, 1.0])
        with left:
            rev_o = kpis.net_rev / kpis.orders
            rider_o = -kpis.rider_cost / kpis.orders
            pkg_o = -kpis.packaging_cost / kpis.orders
            running = rev_o
            wf_rows = [
                {"Step": "Net Revenue", "start": 0.0, "end": rev_o, "delta": rev_o, "Kind": "Revenue", "lbl": fmt_inr(rev_o)},
                {"Step": "Rider Cost", "start": running, "end": running + rider_o, "delta": rider_o, "Kind": "Cost", "lbl": fmt_inr(rider_o, True)},
            ]
            running += rider_o
            wf_rows.append(
                {"Step": "Packaging", "start": running, "end": running + pkg_o, "delta": pkg_o, "Kind": "Cost", "lbl": fmt_inr(pkg_o, True)}
            )
            running += pkg_o
            if kpis.store_cost_applicable:
                store_o = -kpis.night_store_cost / kpis.orders
                wf_rows.append(
                    {"Step": "Night Store Cost", "start": running, "end": running + store_o, "delta": store_o, "Kind": "Cost", "lbl": fmt_inr(store_o, True)}
                )
                running += store_o
            final_kind = "Profit" if running >= 0 else "Loss"
            wf_rows.append(
                {"Step": "Contribution Margin", "start": 0.0, "end": running, "delta": running, "Kind": final_kind, "lbl": fmt_inr(running, True)}
            )
            wf_df = pd.DataFrame(wf_rows)
            wf_df["top"] = wf_df[["start", "end"]].max(axis=1)
            wf_df["bottom"] = wf_df[["start", "end"]].min(axis=1)
            wf_df["lbl_y"] = wf_df.apply(lambda r: r["top"] if r["delta"] >= 0 else r["bottom"], axis=1)
            step_order = [r["Step"] for r in wf_rows]

            zero_rule = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color="#64748B", strokeDash=[4, 3], strokeWidth=1.2).encode(y="y:Q")
            wf_bars = (
                alt.Chart(wf_df)
                .mark_bar(cornerRadius=3, size=44)
                .encode(
                    x=alt.X("Step:N", sort=step_order, title=None, axis=alt.Axis(labelAngle=0, labelLimit=0, labelPadding=8)),
                    y=alt.Y("start:Q", title="₹ / Order"),
                    y2="end:Q",
                    color=alt.Color(
                        "Kind:N",
                        scale=alt.Scale(
                            domain=["Revenue", "Cost", "Profit", "Loss"],
                            range=[NEUTRAL_REV, COST_SLATE, PROFIT_GREEN, LOSS_RED],
                        ),
                        legend=None,
                    ),
                    tooltip=[
                        "Step",
                        alt.Tooltip("delta:Q", format=",.2f", title="Impact (₹ / order)"),
                        alt.Tooltip("end:Q", format=",.2f", title="Running Total (₹)"),
                    ],
                )
            )
            wf_lbl_pos = (
                alt.Chart(wf_df[wf_df["delta"] >= 0])
                .mark_text(dy=-8, fontSize=11, fontWeight="bold", color=TEXT_MAIN)
                .encode(x=alt.X("Step:N", sort=step_order), y=alt.Y("lbl_y:Q"), text="lbl:N")
            )
            wf_lbl_neg = (
                alt.Chart(wf_df[wf_df["delta"] < 0])
                .mark_text(dy=13, fontSize=11, fontWeight="bold", color=TEXT_MAIN)
                .encode(x=alt.X("Step:N", sort=step_order), y=alt.Y("lbl_y:Q"), text="lbl:N")
            )
            st.altair_chart(
                (zero_rule + wf_bars + wf_lbl_pos + wf_lbl_neg).properties(
                    height=355,
                    title=alt.TitleParams(
                        f"Per-Order Margin Waterfall (Option {margin_opt})",
                        subtitle=kpis.margin_label,
                    ),
                ),
                width="stretch",
            )

        with right:
            st.markdown("#### City Summary")
            city_rows = []
            for city in sorted(oc_f["city"].unique()):
                ck = compute_kpis(
                    oc_f[oc_f["city"] == city],
                    sn_f[sn_f["city"] == city],
                    au_f[au_f["city"] == city],
                    all_groups_count=len(all_groups),
                    selected_groups=sel_groups,
                    selected_hour_bands=sel_bands,
                    margin_option=margin_opt,
                )
                city_rows.append({
                    "City": city,
                    "Orders": f"{ck.orders:,}",
                    "Net GMV": fmt_inr_short(ck.net_gmv),
                    "AOV": fmt_inr(ck.aov_gross),
                    "On-Time": fmt_pct(ck.on_time_pct),
                    "Repeat Rate": fmt_pct(ck.repeat_rate_pct),
                    "Margin / Order": fmt_inr(ck.display_margin_per_order, signed=True),
                })
            st.dataframe(pd.DataFrame(city_rows), hide_index=True, width="stretch")
            st.caption(f"Margin / Order shows **{kpis.margin_label}**.")

    # --- TAB 2: Drill-Down City -> Store -> Hour ---
    with tab_drill:
        dc1, dc2 = st.columns(2)
        drill_city = dc1.selectbox("City", sorted(oc_f["city"].unique()))
        oc_dc = oc_f[oc_f["city"] == drill_city]
        sn_dc = sn_f[sn_f["city"] == drill_city]

        rev_col = "net_rev_b" if margin_opt == "B" else "net_rev_c"
        store_grp = (
            oc_dc.groupby(["store_id", "night_enabled"], as_index=False)
            .agg(
                orders=("orders", "sum"),
                gross_gmv=("gross_gmv", "sum"),
                net_rev=(rev_col, "sum"),
                rider_cost=("rider_cost", "sum"),
                packaging_cost=("packaging_cost", "sum"),
                on_time_orders=("on_time_orders", "sum"),
            )
        )
        store_grp = store_grp.merge(
            sn_dc.groupby("store_id", as_index=False)["night_store_cost"].sum(), on="store_id", how="left"
        )
        store_grp["night_store_cost"] = store_grp["night_store_cost"].fillna(0.0)
        store_grp["aov"] = store_grp["gross_gmv"] / store_grp["orders"]
        store_grp["on_time_pct"] = 100.0 * store_grp["on_time_orders"] / store_grp["orders"]
        store_grp["cm_before"] = (store_grp["net_rev"] - store_grp["rider_cost"] - store_grp["packaging_cost"]) / store_grp["orders"]
        if kpis.store_cost_applicable:
            store_grp["cm_disp"] = (store_grp["net_rev"] - store_grp["rider_cost"] - store_grp["packaging_cost"] - store_grp["night_store_cost"]) / store_grp["orders"]
            store_margin_lbl = "Margin / Order (After Store Cost)"
        else:
            store_grp["cm_disp"] = store_grp["cm_before"]
            store_margin_lbl = "Margin / Order (Before Store Cost)"

        drill_store = dc2.selectbox("Store (for hourly view)", sorted(store_grp["store_id"].unique()))
        st.dataframe(
            pd.DataFrame({
                "Store": store_grp["store_id"],
                "Night Store": store_grp["night_enabled"].map({True: "Yes", False: "No"}),
                "Orders": store_grp["orders"].map(lambda x: f"{int(x):,}"),
                "Gross GMV": store_grp["gross_gmv"].map(fmt_inr_short),
                "AOV": store_grp["aov"].map(fmt_inr),
                "On-Time": store_grp["on_time_pct"].map(fmt_pct),
                store_margin_lbl: store_grp["cm_disp"].map(lambda v: fmt_inr(v, signed=True)),
            }),
            hide_index=True,
            width="stretch",
        )

        oc_ds = oc_dc[oc_dc["store_id"] == drill_store]
        hr_grp = (
            oc_ds.groupby(["order_hour_ist", "is_night"], as_index=False)
            .agg(
                orders=("orders", "sum"),
                gross_gmv=("gross_gmv", "sum"),
                net_rev=(rev_col, "sum"),
                rider_cost=("rider_cost", "sum"),
                packaging_cost=("packaging_cost", "sum"),
                on_time_orders=("on_time_orders", "sum"),
            )
            .sort_values("order_hour_ist")
        )
        hr_grp["window"] = hr_grp["is_night"].map({True: "Night (15m SLA)", False: "Day (10m SLA)"})
        hr_grp["aov"] = hr_grp["gross_gmv"] / hr_grp["orders"]
        hr_grp["on_time_pct"] = 100.0 * hr_grp["on_time_orders"] / hr_grp["orders"]
        hr_grp["cm_before_ord"] = (hr_grp["net_rev"] - hr_grp["rider_cost"] - hr_grp["packaging_cost"]) / hr_grp["orders"]

        st.caption(f"Hourly view for **{drill_store}** ({drill_city}) shows margin **before night store cost** (fixed nightly cost is not split across individual hours).")
        h1, h2 = st.columns(2)
        win_scale = alt.Scale(domain=["Night (15m SLA)", "Day (10m SLA)"], range=[ACCENT, DAY_BLUE])
        with h1:
            bars = (
                alt.Chart(hr_grp)
                .mark_bar(cornerRadiusTopLeft=2, cornerRadiusTopRight=2)
                .encode(
                    x=alt.X("order_hour_ist:O", title="Hour (IST)"),
                    y=alt.Y("orders:Q", title="Delivered Orders"),
                    color=alt.Color("window:N", scale=win_scale, title=None),
                    tooltip=["order_hour_ist", "window", "orders", alt.Tooltip("aov:Q", format=",.2f", title="AOV (₹)")],
                )
            )
            st.altair_chart(bars.properties(height=280, title=alt.TitleParams(f"{drill_store} — Orders by Hour")), width="stretch")
        with h2:
            z0 = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color="#64748B", strokeDash=[4, 3]).encode(y="y:Q")
            ln = (
                alt.Chart(hr_grp)
                .mark_line(point=True, strokeWidth=2)
                .encode(
                    x=alt.X("order_hour_ist:O", title="Hour (IST)"),
                    y=alt.Y("cm_before_ord:Q", title="₹ / Order"),
                    color=alt.Color("window:N", scale=win_scale, title=None),
                    tooltip=["order_hour_ist", "window", alt.Tooltip("cm_before_ord:Q", format=",.2f", title="Var. Margin (₹/ord)"), alt.Tooltip("on_time_pct:Q", format=".1f", title="On-Time %")],
                )
            )
            st.altair_chart((z0 + ln).properties(height=280, title=alt.TitleParams(f"{drill_store} — Margin / Order", subtitle="Before night store cost")), width="stretch")

    # --- TAB 3: Weekly Trends ---
    with tab_weekly:
        rev_col = "net_rev_b" if margin_opt == "B" else "net_rev_c"
        wk_grp = (
            oc_f.groupby(["week_num", "week_label", "is_night"], as_index=False)
            .agg(
                orders=("orders", "sum"),
                gross_gmv=("gross_gmv", "sum"),
                net_rev=(rev_col, "sum"),
                rider_cost=("rider_cost", "sum"),
                packaging_cost=("packaging_cost", "sum"),
                on_time_orders=("on_time_orders", "sum"),
            )
            .sort_values(["week_num", "is_night"])
        )
        wk_grp["window"] = wk_grp["is_night"].map({True: "Night (15m SLA)", False: "Day (10m SLA)"})
        wk_grp["aov"] = wk_grp["gross_gmv"] / wk_grp["orders"]
        wk_grp["on_time_pct"] = 100.0 * wk_grp["on_time_orders"] / wk_grp["orders"]
        wk_grp["var_cm_per_ord"] = (wk_grp["net_rev"] - wk_grp["rider_cost"] - wk_grp["packaging_cost"]) / wk_grp["orders"]
        wk_order = ordered_week_labels(wk_grp["week_num"])
        win_scale = alt.Scale(domain=["Night (15m SLA)", "Day (10m SLA)"], range=[ACCENT, DAY_BLUE])

        w1, w2 = st.columns(2)
        with w1:
            st.altair_chart(
                alt.Chart(wk_grp)
                .mark_line(point=True, strokeWidth=2)
                .encode(
                    x=alt.X("week_label:O", sort=wk_order, title="Week"),
                    y=alt.Y("orders:Q", title="Delivered Orders"),
                    color=alt.Color("window:N", scale=win_scale, title=None),
                    tooltip=["week_label", "window", "orders"],
                )
                .properties(height=275, title=alt.TitleParams("Weekly Delivered Orders", subtitle="Night vs Day")),
                width="stretch",
            )
            st.altair_chart(
                alt.Chart(wk_grp)
                .mark_line(point=True, strokeWidth=2)
                .encode(
                    x=alt.X("week_label:O", sort=wk_order, title="Week"),
                    y=alt.Y("on_time_pct:Q", title="On-Time %"),
                    color=alt.Color("window:N", scale=win_scale, title=None),
                    tooltip=["week_label", "window", alt.Tooltip("on_time_pct:Q", format=".2f")],
                )
                .properties(height=275, title=alt.TitleParams("Weekly On-Time %", subtitle="15m night SLA vs 10m day SLA (≤ inclusive)")),
                width="stretch",
            )
        with w2:
            st.altair_chart(
                alt.Chart(wk_grp)
                .mark_line(point=True, strokeWidth=2)
                .encode(
                    x=alt.X("week_label:O", sort=wk_order, title="Week"),
                    y=alt.Y("aov:Q", title="AOV (₹)"),
                    color=alt.Color("window:N", scale=win_scale, title=None),
                    tooltip=["week_label", "window", alt.Tooltip("aov:Q", format=",.2f")],
                )
                .properties(height=275, title=alt.TitleParams("Weekly AOV", subtitle="Gross GMV per delivered order (₹)")),
                width="stretch",
            )
            z0 = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color="#64748B", strokeDash=[4, 3]).encode(y="y:Q")
            cm_ln = (
                alt.Chart(wk_grp)
                .mark_line(point=True, strokeWidth=2)
                .encode(
                    x=alt.X("week_label:O", sort=wk_order, title="Week"),
                    y=alt.Y("var_cm_per_ord:Q", title="₹ / Order"),
                    color=alt.Color("window:N", scale=win_scale, title=None),
                    tooltip=["week_label", "window", alt.Tooltip("var_cm_per_ord:Q", format=",.2f")],
                )
            )
            st.altair_chart(
                (z0 + cm_ln).properties(height=275, title=alt.TitleParams("Weekly Margin / Order", subtitle="Before night store cost")),
                width="stretch",
            )

    # --- TAB 4: Night Experiment ---
    with tab_exp:
        st.info("ℹ️ **Sidebar filters do not apply to this tab.** Precomputed ITT results across all 42,000 assigned users (W9–W16; B = 10,000 bootstrap, seed = 42). Margin shown before fixed night store cost.")

        ec1, ec2, ec3 = st.columns(3)
        with ec1:
            render_kpi_card(
                "Overall Night Order Lift",
                f"+{exp_summary['overall_pct_lift']:.2f}%",
                f"{exp_summary['free_delivery_night_orders_per_user']:.4f} vs {exp_summary['control_night_orders_per_user']:.4f} orders / user",
            )
        with ec2:
            dcm = exp_summary["delta_night_var_cm_per_user_b"]
            dcm_clr = PROFIT_GREEN if dcm > 0 else LOSS_RED
            render_kpi_card(
                "Δ Night Margin / Assigned User",
                fmt_inr(dcm, signed=True),
                "Before fixed store cost · Option B",
                value_color=dcm_clr,
            )
        with ec3:
            render_kpi_card(
                "Break-Even Lift vs Decay",
                f"+{exp_summary['breakeven_lift_pct_b']:.1f}%",
                f"WLS slope {exp_summary['wls_slope_per_week']:+.5f}/u/wk (p < 0.0001)",
            )

        st.markdown("<div style='height:0.5rem'></div>", unsafe_allow_html=True)
        exp_wk_sorted = exp_weekly.sort_values("week_num")
        exp_wk_order = ordered_week_labels(exp_wk_sorted["week_num"])
        ex_left, ex_right = st.columns([1.35, 1.0])
        with ex_left:
            zero_line = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(strokeDash=[5, 4], color="#64748B", strokeWidth=1.2).encode(y="y:Q")
            err_bars = (
                alt.Chart(exp_wk_sorted)
                .mark_errorbar(color=COST_SLATE, thickness=1.8)
                .encode(
                    x=alt.X("week_label:O", sort=exp_wk_order, title="Week"),
                    y=alt.Y("lift_ci_lo:Q", title="% Lift vs Control"),
                    y2="lift_ci_hi:Q",
                )
            )
            pts = (
                alt.Chart(exp_wk_sorted)
                .mark_line(point=alt.OverlayMarkDef(filled=True, size=80, color=ACCENT), color=ACCENT, strokeWidth=2.2)
                .encode(
                    x=alt.X("week_label:O", sort=exp_wk_order),
                    y="pct_lift:Q",
                    tooltip=[
                        "week_range",
                        alt.Tooltip("pct_lift:Q", format="+.2f", title="% Lift"),
                        alt.Tooltip("lift_ci_lo:Q", format="+.2f", title="95% CI Low"),
                        alt.Tooltip("lift_ci_hi:Q", format="+.2f", title="95% CI High"),
                        alt.Tooltip("p_boot:Q", format=".4f", title="p-value"),
                    ],
                )
            )
            pt_lbl = (
                alt.Chart(exp_wk_sorted)
                .mark_text(dy=-14, fontSize=10, fontWeight="bold", color=TEXT_MAIN)
                .encode(
                    x=alt.X("week_label:O", sort=exp_wk_order),
                    y="pct_lift:Q",
                    text=alt.Text("pct_lift:Q", format="+.1f"),
                )
            )
            st.altair_chart(
                (zero_line + err_bars + pts + pt_lbl).properties(
                    height=330,
                    title=alt.TitleParams("Weekly Night Order Lift (%)", subtitle="With 95% user-level bootstrap CIs · dashed line = 0%"),
                ),
                width="stretch",
            )

        with ex_right:
            decomp_rows = [
                {"Driver": "Lost Baseline Fees", "start": 0.0, "end": exp_summary["decomp_lost_fees_baseline"], "delta": exp_summary["decomp_lost_fees_baseline"], "Kind": "Loss"},
            ]
            run_e = exp_summary["decomp_lost_fees_baseline"]
            g_ext = exp_summary["decomp_extra_orders_gain"]
            g_mix = exp_summary["decomp_mix_diff"]
            tot_e = exp_summary["delta_night_var_cm_per_user_b"]
            decomp_rows.append({"Driver": "Extra Orders Gain", "start": run_e, "end": run_e + g_ext, "delta": g_ext, "Kind": "Profit"})
            run_e += g_ext
            decomp_rows.append({"Driver": "Mix Diff", "start": run_e, "end": run_e + g_mix, "delta": g_mix, "Kind": "Profit" if g_mix >= 0 else "Loss"})
            decomp_rows.append({"Driver": "Total Δ / User", "start": 0.0, "end": tot_e, "delta": tot_e, "Kind": "Profit" if tot_e >= 0 else "Loss"})
            decomp_df = pd.DataFrame(decomp_rows)
            decomp_df["lbl"] = decomp_df["delta"].map(lambda v: fmt_inr(v, signed=True))
            decomp_df["lbl_y"] = decomp_df.apply(lambda r: max(r["start"], r["end"]) if r["delta"] >= 0 else min(r["start"], r["end"]), axis=1)
            d_order = decomp_df["Driver"].tolist()

            z_d = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color="#64748B", strokeDash=[4, 3]).encode(y="y:Q")
            d_bars = (
                alt.Chart(decomp_df)
                .mark_bar(cornerRadius=3, size=38)
                .encode(
                    x=alt.X("Driver:N", sort=d_order, title=None, axis=alt.Axis(labelAngle=0, labelLimit=0)),
                    y=alt.Y("start:Q", title="₹ / Assigned User"),
                    y2="end:Q",
                    color=alt.Color("Kind:N", scale=alt.Scale(domain=["Profit", "Loss"], range=[PROFIT_GREEN, LOSS_RED]), legend=None),
                    tooltip=["Driver", alt.Tooltip("delta:Q", format="+.2f", title="₹ / user")],
                )
            )
            d_lbl_pos = (
                alt.Chart(decomp_df[decomp_df["delta"] >= 0])
                .mark_text(dy=-8, fontSize=10.5, fontWeight="bold", color=TEXT_MAIN)
                .encode(x=alt.X("Driver:N", sort=d_order), y="lbl_y:Q", text="lbl:N")
            )
            d_lbl_neg = (
                alt.Chart(decomp_df[decomp_df["delta"] < 0])
                .mark_text(dy=13, fontSize=10.5, fontWeight="bold", color=TEXT_MAIN)
                .encode(x=alt.X("Driver:N", sort=d_order), y="lbl_y:Q", text="lbl:N")
            )
            st.altair_chart(
                (z_d + d_bars + d_lbl_pos + d_lbl_neg).properties(
                    height=330,
                    title=alt.TitleParams("Margin Change Waterfall", subtitle="Δ Night var. margin / assigned user (Opt B)"),
                ),
                width="stretch",
            )

        st.dataframe(
            pd.DataFrame({
                "Week": exp_wk_sorted["week_range"],
                "Control / User": exp_wk_sorted["control_per_user"].map(lambda x: f"{x:.4f}"),
                "Free Delivery / User": exp_wk_sorted["free_delivery_per_user"].map(lambda x: f"{x:.4f}"),
                "Diff (T − C)": exp_wk_sorted["abs_diff"].map(lambda x: f"{x:+.4f}"),
                "% Lift": exp_wk_sorted["pct_lift"].map(lambda x: fmt_pct(x, signed=True)),
                "95% CI Low": exp_wk_sorted["lift_ci_lo"].map(lambda x: fmt_pct(x, signed=True)),
                "95% CI High": exp_wk_sorted["lift_ci_hi"].map(lambda x: fmt_pct(x, signed=True)),
                "p-value": exp_wk_sorted["p_boot"].map(lambda x: "<0.0001" if x < 1e-4 else f"{x:.4f}"),
            }),
            hide_index=True,
            width="stretch",
        )

    # --- TAB 5: Bonus (Day-Order DiD & 4-Week Night Forecast) ---
    with tab_bonus:
        bonus_did, bonus_wk_did, bonus_hist, bonus_fc, bonus_holdout, bonus_fc_sum = load_bonus()
        st.info("ℹ️ **Sidebar filters do not apply to this tab.** Precomputed across all 42,000 users (Bonus A) and 56 launch nights per city (Bonus B).")
        st.warning("⚠️ **Selection bias:** Do not interpret the observational DiD as causal — use the randomised experiment day-order result below as the causal check.")

        b1, b2, b3 = st.columns(3)
        with b1:
            render_kpi_card(
                "Obs. DiD (Night vs Non-Night)",
                f"{bonus_did['did_estimate']:+.4f}",
                f"Day ord/user · 95% CI [{bonus_did['did_ci_lo']:+.4f}, {bonus_did['did_ci_hi']:+.4f}]",
            )
        with b2:
            render_kpi_card(
                "RCT Day Orders Diff (Causal)",
                f"{bonus_did['rct_post_day_diff']:+.4f}",
                f"Welch p = {bonus_did['rct_post_day_p']:.4f} (no significant effect)",
            )
        with b3:
            render_kpi_card(
                "RCT Day DiD (Causal)",
                f"{bonus_did['rct_did_day_diff']:+.4f}",
                f"Welch p = {bonus_did['rct_did_day_p']:.4f} · W1–W8 pre-trend p = {bonus_did['pretrend_p']:.4f}",
            )

        bonus_wk_order = ordered_week_labels(bonus_wk_did["week_num"])
        launch_rule = (
            alt.Chart(pd.DataFrame({"week_label": ["W9"]}))
            .mark_rule(strokeDash=[4, 4], color=COST_SLATE)
            .encode(x=alt.X("week_label:O", sort=bonus_wk_order))
        )
        wk_ch = (
            alt.Chart(bonus_wk_did)
            .mark_line(point=True, strokeWidth=2)
            .encode(
                x=alt.X("week_label:O", sort=bonus_wk_order, title="Week"),
                y=alt.Y("day_orders_per_user:Q", title="Day Orders / User"),
                color=alt.Color(
                    "cohort:N",
                    scale=alt.Scale(
                        domain=["Night users (≥1 night order)", "Non-night users (0 night orders)"],
                        range=[ACCENT, DAY_BLUE],
                    ),
                    title=None,
                    legend=alt.Legend(labelLimit=0, orient="top"),
                ),
                tooltip=["week_label", "cohort", alt.Tooltip("day_orders_per_user:Q", format=".4f")],
            )
        )
        st.altair_chart(
            (wk_ch + launch_rule).properties(
                height=265,
                title=alt.TitleParams("Weekly Day Orders per User", subtitle="Dashed line = W9 night delivery launch"),
            ),
            width="stretch",
        )

        st.divider()
        fc_city = st.selectbox("Forecast city", sorted(bonus_fc["city"].unique()), key="bonus_fc_city")
        h_c = bonus_hist[bonus_hist["city"] == fc_city].copy()
        f_c = bonus_fc[bonus_fc["city"] == fc_city].copy()
        be_val = float(f_c["be_opt_b_per_store_night"].iloc[0])

        hist_line = (
            alt.Chart(h_c)
            .mark_line(color=DAY_BLUE, strokeWidth=2)
            .encode(
                x=alt.X("night_date:T", title="Date"),
                y=alt.Y("orders_per_store_night:Q", title="Orders / Store-Night"),
                tooltip=[alt.Tooltip("night_date:T", format="%Y-%m-%d"), alt.Tooltip("orders_per_store_night:Q", format=".1f", title="Actual ord/SN")],
            )
        )
        band95 = (
            alt.Chart(f_c)
            .mark_area(color=ACCENT, opacity=0.18)
            .encode(x="night_date:T", y="lo95_osn:Q", y2="hi95_osn:Q")
            .transform_calculate(lo95_osn="datum.paid_fee_lo95 / 4.0", hi95_osn="datum.paid_fee_hi95 / 4.0")
        )
        fc_offer_line = (
            alt.Chart(f_c)
            .mark_line(color=COST_SLATE, strokeDash=[2, 2], strokeWidth=1.5)
            .encode(x="night_date:T", y="forecast_orders_per_store_night:Q")
        )
        fc_paid_line = (
            alt.Chart(f_c)
            .mark_line(color=ACCENT, strokeDash=[5, 3], strokeWidth=2.2, point=True)
            .encode(
                x="night_date:T",
                y="paid_fee_orders_per_store_night:Q",
                tooltip=[
                    alt.Tooltip("night_date:T", format="%Y-%m-%d"),
                    alt.Tooltip("paid_fee_orders_per_store_night:Q", format=".1f", title="Paid-fee fcst (est.)"),
                    alt.Tooltip("forecast_orders_per_store_night:Q", format=".1f", title="With-offer fcst"),
                    alt.Tooltip("paid_fee_lo95:Q", format=".1f", title="Single-day 95% PI Low (city)"),
                    alt.Tooltip("paid_fee_hi95:Q", format=".1f", title="Single-day 95% PI High (city)"),
                ],
            )
        )
        be_line = alt.Chart(pd.DataFrame({"be": [be_val]})).mark_rule(color=PROFIT_GREEN, strokeDash=[6, 4], strokeWidth=1.8).encode(y="be:Q")
        st.altair_chart(
            (band95 + hist_line + fc_offer_line + fc_paid_line + be_line).properties(
                height=310,
                title=alt.TitleParams(
                    f"{fc_city} — Night Orders / Store-Night (History + 4-Wk Forecast)",
                    subtitle=f"Amber = paid-fee fcst (est.) w/ single-day 95% PI · Grey = with-offer fcst · Green = Opt B BE ({be_val:.1f})",
                ),
            ),
            width="stretch",
        )

        sum_df = pd.DataFrame(bonus_fc_sum["cities"])
        st.markdown("#### Paid-Fee Forecast vs Break-Even *(est.)*")
        st.dataframe(
            pd.DataFrame({
                "City": sum_df["city"],
                "Selected Model": sum_df["model_selected"],
                "With-Offer Forecast": sum_df["forecast_avg_osn"].map(lambda x: f"{x:.1f}"),
                "Paid-Fee Forecast (est.)": sum_df["paid_fee_avg_osn"].map(lambda x: f"{x:.1f}"),
                "Opt B Break-Even": sum_df["be_opt_b_osn"].map(lambda x: f"{x:.1f}"),
                "Gap vs Break-Even": sum_df["gap_vs_be_osn"].map(lambda x: f"{x:+.1f}"),
            }),
            hide_index=True,
            width="stretch",
        )

        st.markdown("<div style='height:0.5rem'></div>", unsafe_allow_html=True)

        st.markdown("#### 14-Day Holdout Metrics (W15–W16)")
        st.dataframe(
            pd.DataFrame({
                "City": bonus_holdout["city"],
                "Model": bonus_holdout["model"],
                "MAE (ord/day)": bonus_holdout["mae"].map(lambda x: f"{x:.2f}"),
                "RMSE (ord/day)": bonus_holdout["rmse"].map(lambda x: f"{x:.2f}"),
                "MAPE": bonus_holdout["mape_pct"].map(fmt_pct),
                "95% PI Cov.": bonus_holdout["cov95_pct"].map(lambda x: f"{x:.1f}%"),
            }),
            hide_index=True,
            width="stretch",
        )

        with st.expander("Forecast caveats, interval meaning & holdout bias note", expanded=False):
            st.markdown(
                "- **Limited history:** 8 weeks (56 days) cannot capture annual or festive seasonality.\n"
                "- **With-offer history:** Historical totals include the 50% `free_delivery` offer (lift faded from `+36.57%` in W9 to `−0.03%` in W16). "
                "`Gap vs Break-Even` uses the **paid-fee forecast (est.)**, scaled by each city's `control`-to-actual orders/store-night ratio.\n"
                "- **Single-day 95% PI:** Shaded intervals cover a **single day**, not the 4-week average.\n"
                "- **Holdout selection bias:** Each city's model was selected on the same 2-week holdout (`W15–W16`) used to report its error, so reported error may be optimistic."
            )

    # --- TAB 6: Ask the Data ---
    with tab_ask:
        st.info(
            "ℹ️ **Sidebar filters do not apply to this tab.** Read-only DuckDB queries run against the 8 anonymised "
            f"`app/data/` tables only (external access disabled, max {MAX_ROWS} rows, {QUERY_TIMEOUT_SEC:.0f}s timeout)."
        )

        secrets_dict = None
        try:
            secrets_dict = dict(st.secrets)
        except Exception:
            secrets_dict = None
        api_key, default_model = get_gemini_config(secrets_dict)

        if "ask_data_count" not in st.session_state:
            st.session_state["ask_data_count"] = 0
        if "ask_data_history" not in st.session_state:
            st.session_state["ask_data_history"] = []

        used = int(st.session_state["ask_data_count"])
        remaining = max(0, MAX_QUESTIONS_PER_SESSION - used)

        col_m, col_c = st.columns([2.2, 1])
        with col_m:
            model_name = st.text_input(
                "Gemini model",
                value=default_model,
                key="ask_model_name",
            )
        with col_c:
            render_kpi_card("Questions Remaining", f"{remaining} / {MAX_QUESTIONS_PER_SESSION}", "Session limit")

        if not api_key:
            st.warning(
                "🔑 **No Gemini API key configured.** Add `GEMINI_API_KEY` to `.streamlit/secrets.toml` (gitignored) "
                "or Streamlit Community Cloud **App Settings → Secrets**."
            )

        with st.form("ask_data_form", clear_on_submit=False):
            user_q = st.text_input(
                "Ask a question about the Zippto Night Owl extract:",
                placeholder="e.g., Which city has the worst night margin?",
            )
            submitted = st.form_submit_button("Run Question", disabled=(not api_key or remaining <= 0))

        if submitted:
            if remaining <= 0:
                st.error(f"Session limit reached ({MAX_QUESTIONS_PER_SESSION} questions).")
            elif not user_q.strip():
                st.warning("Please enter a question first.")
            else:
                st.session_state["ask_data_count"] = used + 1
                with st.spinner("Generating SQL, validating, executing, and explaining…"):
                    try:
                        res = ask_the_data(user_q, api_key=api_key, model=model_name.strip() or DEFAULT_MODEL)
                        st.session_state["ask_data_history"].insert(0, (user_q.strip(), res))
                    except (SQLValidationError, QueryTimeoutError, AskDataError) as exc:
                        st.error(str(exc))
                    except Exception:
                        st.error("Unexpected error while running the query. Please rephrase your question.")

        for idx_h, (q_txt, res) in enumerate(st.session_state["ask_data_history"]):
            st.markdown(f"**Q:** {q_txt}")
            if not res.answerable:
                st.warning(res.explanation)
            else:
                st.markdown(sanitize_markdown_text(res.explanation))
                with st.expander("View generated DuckDB SQL", expanded=(idx_h == 0)):
                    st.code(res.sql, language="sql")
                if res.df is not None:
                    if res.truncated:
                        st.caption(f"Showing first {MAX_ROWS} rows (truncated).")
                    st.dataframe(_format_ask_df(res.df), hide_index=True, width="stretch")
            st.divider()

        with st.expander("Allowed tables & safety rules", expanded=False):
            st.markdown(
                "- Allowed tables: `order_cube`, `store_nights`, `anon_user_orders`, `experiment_weekly`, "
                "`bonus_weekly_did`, `bonus_history_daily`, `bonus_forecast_daily`, `bonus_holdout_metrics`.\n"
                "- Single `SELECT`/`WITH` only; comments, DDL/DML, file/URL/system functions, and external access blocked."
            )


if __name__ == "__main__":
    main()
