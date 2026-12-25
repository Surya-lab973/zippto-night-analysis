"""Zippto Night Owl — Interactive Streamlit Dashboard.

Reads strictly from small aggregated/anonymised files in app/data/ (no raw
customer_id, no raw order_id, safe to commit).

Launch locally:
    streamlit run app/dashboard.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from metrics import NIGHT_BAND, apply_filters, compute_kpis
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

DATA_DIR = APP_DIR / "data"

st.set_page_config(
    page_title="Zippto Night Owl — Analytics Dashboard",
    page_icon="🦉",
    layout="wide",
    initial_sidebar_state="expanded",
)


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


def fmt_inr(v: float) -> str:
    sign = "−" if v < 0 else ""
    av = abs(v)
    whole = int(av)
    frac = f"{av:.2f}".split(".")[1]
    return f"{sign}₹{_indian_int_str(whole)}.{frac}"


def fmt_inr_short(v: float) -> str:
    sign = "−" if v < 0 else ""
    av = abs(v)
    if av >= 1e7:
        return f"{sign}₹{av / 1e7:.2f} Cr"
    if av >= 1e5:
        return f"{sign}₹{av / 1e5:.2f} L"
    return fmt_inr(v)


def fmt_pct(v: float, signed: bool = False) -> str:
    if signed:
        return f"{v:+.2f}%"
    return f"{v:.2f}%"


def main() -> None:
    order_cube, store_nights, anon_users, exp_weekly, exp_summary, _ = load_data()

    st.title("🦉 Zippto Night Owl — Operations & Experiment Dashboard")
    st.caption(
        "Built from anonymised, aggregated extracts in `app/data/` (no raw customer or order IDs). "
        "All ratios — including repeat rate, AOV, on-time %, and margin/order — are recomputed directly from filtered sums."
    )

    # ------------------------------------------------------------------
    # Sidebar Filters
    # ------------------------------------------------------------------
    with st.sidebar:
        st.header("Filters")
        period = st.radio(
            "Period",
            ["Since launch (W9–W16)", "All 16 weeks (W1–W16)"],
            index=0,
        )
        since_launch_only = period.startswith("Since launch")

        margin_choice = st.radio(
            "Refund rule in margin",
            ["Option B — Primary (22% of refund)", "Option C — Sensitivity (100% of refund)"],
            index=0,
        )
        margin_opt = "B" if margin_choice.startswith("Option B") else "C"

        all_cities = sorted(order_cube["city"].unique().tolist())
        sel_cities = st.multiselect("City", all_cities, default=all_cities)

        all_bands = sorted(order_cube["hour_band"].unique().tolist())
        sel_bands = st.multiselect("Hour band", all_bands, default=all_bands)

        avail_weeks = sorted(
            order_cube[order_cube["since_launch"]]["week_num"].unique().tolist()
            if since_launch_only
            else order_cube["week_num"].unique().tolist()
        )
        sel_weeks = st.multiselect(
            "Week",
            avail_weeks,
            default=avail_weeks,
            format_func=lambda w: f"W{w}",
        )

        all_groups = sorted(order_cube["experiment_group"].unique().tolist())
        sel_groups = st.multiselect("Experiment group", all_groups, default=all_groups)

        st.divider()
        st.markdown(
            "**Definitions**\n"
            "- **Night:** `00:00–03:59 IST` (`04:00` excluded)\n"
            "- **Since launch:** `≥ 2026-09-28 00:00 IST`\n"
            "- **Repeat rate:** % of distinct active users in the current filter with `≥ 2` delivered orders in the current filter\n"
            "- **Promised SLA:** **15 min** at night vs **10 min** during day (`≤` inclusive)"
        )

    if not sel_cities or not sel_bands or not sel_weeks or not sel_groups:
        st.info("No data — select at least one value in every filter to display metrics.")
        st.stop()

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

    # Pre-experiment warning when a single experiment group is combined with pre-launch weeks
    has_pre_launch_weeks = any(w < 9 for w in sel_weeks)
    is_single_group = len(set(sel_groups)) < len(all_groups)
    if is_single_group and has_pre_launch_weeks:
        st.warning(
            f"⚠️ **Pre-experiment weeks included:** You selected `{sel_groups[0]}` only along with pre-launch week(s) "
            "(W1–W8, before `2026-09-28`). Experiment assignment happened on `2026-09-28`, so pre-launch rows "
            "reflect users' later assignment rather than active treatment."
        )

    if kpis.orders == 0:
        st.info(
            "No data matches the selected filters. "
            "(Night delivery launched in W9 — pre-launch weeks W1–W8 have 0 night orders.)"
        )
        st.stop()

    # Store-cost allocation banner & SLA note
    if not kpis.store_cost_applicable and NIGHT_BAND in sel_bands:
        st.warning(f"⚠️ **{kpis.margin_label}:** {kpis.store_cost_note}")
    else:
        st.info(f"ℹ️ **{kpis.margin_label}:** {kpis.store_cost_note}  |  {kpis.sla_note}")

    # ------------------------------------------------------------------
    # Headline KPIs (plain captions — no arrows, no green delta styling)
    # ------------------------------------------------------------------
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    with c1:
        st.metric("Delivered Orders", f"{kpis.orders:,}")
        st.caption(f"{kpis.active_users:,} active users")
    with c2:
        st.metric("Gross GMV", fmt_inr_short(kpis.gross_gmv))
        st.caption(f"Net: {fmt_inr_short(kpis.net_gmv)}")
    with c3:
        st.metric("AOV (Gross GMV)", fmt_inr(kpis.aov_gross))
        st.caption(f"Refund rate: {fmt_pct(kpis.refund_gmv_rate_pct)}")
    with c4:
        st.metric(
            kpis.margin_label.replace("Margin / Order ", "Margin/Ord "),
            fmt_inr(kpis.display_margin_per_order),
        )
        st.caption(f"Total: {fmt_inr_short(kpis.display_margin_total)}")
    with c5:
        st.metric("Repeat Rate (≥2 ord)", fmt_pct(kpis.repeat_rate_pct))
        st.caption(f"{kpis.repeat_users:,} / {kpis.active_users:,} active users")
    with c6:
        st.metric("On-Time % (≤ SLA)", fmt_pct(kpis.on_time_pct))
        st.caption(f"Avg {kpis.avg_delivered_minutes:.2f}m (15m night / 10m day)")

    st.caption(
        "**Repeat rate definition:** Of all distinct anonymised customers with ≥ 1 delivered order in the current filtered view, "
        "the % who placed ≥ 2 delivered orders within that same filtered view. **On-time % note:** Night orders have a **15-minute** promised SLA "
        "while day orders have a **10-minute** promised SLA."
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

    # --- TAB 1: Overview & Margin ---
    with tab_overview:
        left, right = st.columns([1.25, 1.0])
        with left:
            st.subheader(f"Per-Order Unit Economics (Option {margin_opt})")
            st.caption(f"Currently showing **{kpis.margin_label}**.")
            bu_data = [
                {"Component": "Net Revenue", "INR_per_order": kpis.net_rev / kpis.orders, "Type": "Revenue"},
                {"Component": "Rider Cost", "INR_per_order": -kpis.rider_cost / kpis.orders, "Type": "Cost"},
                {"Component": "Packaging", "INR_per_order": -kpis.packaging_cost / kpis.orders, "Type": "Cost"},
            ]
            if kpis.store_cost_applicable:
                bu_data.append(
                    {"Component": "Night Store Cost", "INR_per_order": -kpis.night_store_cost / kpis.orders, "Type": "Cost"}
                )
            bu_data.append(
                {"Component": "Contribution Margin", "INR_per_order": kpis.display_margin_per_order, "Type": "Margin"}
            )
            bu_df = pd.DataFrame(bu_data)
            chart_bu = (
                alt.Chart(bu_df)
                .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                .encode(
                    x=alt.X(
                        "Component:N",
                        sort=[r["Component"] for r in bu_data],
                        title=None,
                        axis=alt.Axis(labelAngle=0, labelLimit=0, labelPadding=8),
                    ),
                    y=alt.Y("INR_per_order:Q", title="₹ / Order"),
                    color=alt.Color(
                        "Type:N",
                        scale=alt.Scale(domain=["Revenue", "Cost", "Margin"], range=["#2a9d8f", "#e76f51", "#264653"]),
                        legend=None,
                    ),
                    tooltip=["Component", alt.Tooltip("INR_per_order:Q", format=",.2f", title="₹ / order")],
                )
                .properties(height=330)
            )
            st.altair_chart(chart_bu, width="stretch")

        with right:
            st.subheader("City Summary (Filtered)")
            city_rows = []
            for city in sorted(oc_f["city"].unique()):
                oc_c = oc_f[oc_f["city"] == city]
                sn_c = sn_f[sn_f["city"] == city]
                au_c = au_f[au_f["city"] == city]
                ck = compute_kpis(
                    oc_c, sn_c, au_c,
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
                    "On-Time %": fmt_pct(ck.on_time_pct),
                    "Repeat %": fmt_pct(ck.repeat_rate_pct),
                    "Margin/Ord": fmt_inr(ck.display_margin_per_order),
                })
            city_tbl = pd.DataFrame(city_rows)
            st.dataframe(city_tbl, hide_index=True, width="stretch")
            st.caption(f"Margin column shows **{kpis.margin_label}**.")

    # --- TAB 2: Drill-Down City -> Store -> Hour ---
    with tab_drill:
        st.subheader("Interactive Drill-Down: City → Store → Hour")
        dc1, dc2 = st.columns(2)
        drill_city = dc1.selectbox("Select city", sorted(oc_f["city"].unique()))
        oc_dc = oc_f[oc_f["city"] == drill_city]
        sn_dc = sn_f[sn_f["city"] == drill_city]

        # Store table for selected city
        rev_col = "net_rev_b" if margin_opt == "B" else "net_rev_c"
        store_grp = (
            oc_dc.groupby(["store_id", "night_enabled"], as_index=False)
            .agg(
                orders=("orders", "sum"),
                gross_gmv=("gross_gmv", "sum"),
                refund_gmv=("refund_gmv", "sum"),
                net_rev=(rev_col, "sum"),
                rider_cost=("rider_cost", "sum"),
                packaging_cost=("packaging_cost", "sum"),
                on_time_orders=("on_time_orders", "sum"),
            )
        )
        sn_by_store = sn_dc.groupby("store_id", as_index=False)["night_store_cost"].sum()
        store_grp = store_grp.merge(sn_by_store, on="store_id", how="left")
        store_grp["night_store_cost"] = store_grp["night_store_cost"].fillna(0.0)
        store_grp["aov"] = store_grp["gross_gmv"] / store_grp["orders"]
        store_grp["on_time_pct"] = 100.0 * store_grp["on_time_orders"] / store_grp["orders"]
        store_grp["cm_before_store"] = (store_grp["net_rev"] - store_grp["rider_cost"] - store_grp["packaging_cost"]) / store_grp["orders"]
        if kpis.store_cost_applicable:
            store_grp["cm_after_store"] = (
                store_grp["net_rev"] - store_grp["rider_cost"] - store_grp["packaging_cost"] - store_grp["night_store_cost"]
            ) / store_grp["orders"]
            store_margin_col = "cm_after_store"
            store_margin_lbl = "Margin/Ord (After Night Store Cost)"
        else:
            store_margin_col = "cm_before_store"
            store_margin_lbl = "Margin/Ord (Before Night Store Cost)"

        drill_store = dc2.selectbox("Select store (for hourly view)", sorted(store_grp["store_id"].unique()))

        st.markdown(f"**Stores in {drill_city}** (`{store_margin_lbl}`)")
        store_display = pd.DataFrame({
            "Store": store_grp["store_id"],
            "Night Enabled": store_grp["night_enabled"],
            "Orders": store_grp["orders"].map(lambda x: f"{int(x):,}"),
            "Gross GMV": store_grp["gross_gmv"].map(fmt_inr_short),
            "AOV": store_grp["aov"].map(fmt_inr),
            "On-Time %": store_grp["on_time_pct"].map(fmt_pct),
            store_margin_lbl: store_grp[store_margin_col].map(fmt_inr),
        })
        st.dataframe(store_display, hide_index=True, width="stretch")

        # Hourly view for selected store — ALWAYS before night store cost (not split across individual hours)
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
        hr_grp["cm_before_store_per_ord"] = (hr_grp["net_rev"] - hr_grp["rider_cost"] - hr_grp["packaging_cost"]) / hr_grp["orders"]

        st.markdown(f"**Hourly Profile — `{drill_store}` ({drill_city})**")
        st.caption(
            "⚠️ **Before Night Store Cost:** Individual hours inside `00:00–03:59` share a fixed nightly store cost (`₹2,300/store/night`), "
            "so hourly margin is shown **before night store cost** to avoid arbitrary hour-level allocation."
        )
        h1, h2 = st.columns(2)
        with h1:
            ch_ord = (
                alt.Chart(hr_grp)
                .mark_bar()
                .encode(
                    x=alt.X("order_hour_ist:O", title="Hour (IST)"),
                    y=alt.Y("orders:Q", title="Delivered Orders"),
                    color=alt.Color("window:N", scale=alt.Scale(range=["#e76f51", "#2a9d8f"]), title="Window"),
                    tooltip=["order_hour_ist", "window", "orders", alt.Tooltip("aov:Q", format=",.2f")],
                )
                .properties(height=280, title="Orders by Hour")
            )
            st.altair_chart(ch_ord, width="stretch")
        with h2:
            ch_cm = (
                alt.Chart(hr_grp)
                .mark_line(point=True)
                .encode(
                    x=alt.X("order_hour_ist:O", title="Hour (IST)"),
                    y=alt.Y("cm_before_store_per_ord:Q", title="Var. CM / Order Before Store Cost (₹)"),
                    color=alt.Color("window:N", scale=alt.Scale(range=["#e76f51", "#2a9d8f"]), title="Window"),
                    tooltip=["order_hour_ist", "window", alt.Tooltip("cm_before_store_per_ord:Q", format=",.2f"), alt.Tooltip("on_time_pct:Q", format=".1f")],
                )
                .properties(height=280, title="Variable CM / Order (Before Store Cost)")
            )
            st.altair_chart(ch_cm, width="stretch")

    # --- TAB 3: Weekly Trends ---
    with tab_weekly:
        st.subheader("Weekly Trends (Night vs Day)")
        st.caption(
            "All weekly ratios computed from weekly sums. Margin trend shows **variable CM / order BEFORE night store cost** "
            "for clean week-over-week comparison across windows. Note: **15m SLA (night) vs 10m SLA (day)**."
        )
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

        w1, w2 = st.columns(2)
        with w1:
            st.altair_chart(
                alt.Chart(wk_grp)
                .mark_line(point=True)
                .encode(
                    x=alt.X("week_label:O", sort=alt.EncodingSortField("week_num"), title="Week"),
                    y=alt.Y("orders:Q", title="Delivered Orders"),
                    color=alt.Color("window:N", title="Window"),
                    tooltip=["week_label", "window", "orders", alt.Tooltip("aov:Q", format=",.2f")],
                )
                .properties(
                    height=280,
                    title=alt.TitleParams(
                        "Weekly Delivered Orders",
                        subtitle="Night vs Day",
                        anchor="start",
                        fontSize=14,
                        subtitleFontSize=11,
                        subtitleColor="#666",
                        offset=10,
                    ),
                ),
                width="stretch",
            )
            st.altair_chart(
                alt.Chart(wk_grp)
                .mark_line(point=True)
                .encode(
                    x=alt.X("week_label:O", sort=alt.EncodingSortField("week_num"), title="Week"),
                    y=alt.Y("on_time_pct:Q", title="On-Time % (≤ SLA)"),
                    color=alt.Color("window:N", title="Window"),
                    tooltip=["week_label", "window", alt.Tooltip("on_time_pct:Q", format=".2f")],
                )
                .properties(
                    height=280,
                    title=alt.TitleParams(
                        "Weekly On-Time %",
                        subtitle="15m Night SLA vs 10m Day SLA (≤ inclusive)",
                        anchor="start",
                        fontSize=14,
                        subtitleFontSize=11,
                        subtitleColor="#666",
                        offset=10,
                    ),
                ),
                width="stretch",
            )
        with w2:
            st.altair_chart(
                alt.Chart(wk_grp)
                .mark_line(point=True)
                .encode(
                    x=alt.X("week_label:O", sort=alt.EncodingSortField("week_num"), title="Week"),
                    y=alt.Y("aov:Q", title="AOV — Gross GMV (₹)"),
                    color=alt.Color("window:N", title="Window"),
                    tooltip=["week_label", "window", alt.Tooltip("aov:Q", format=",.2f")],
                )
                .properties(
                    height=280,
                    title=alt.TitleParams(
                        "Weekly AOV",
                        subtitle="Gross GMV per delivered order (₹)",
                        anchor="start",
                        fontSize=14,
                        subtitleFontSize=11,
                        subtitleColor="#666",
                        offset=10,
                    ),
                ),
                width="stretch",
            )
            st.altair_chart(
                alt.Chart(wk_grp)
                .mark_line(point=True)
                .encode(
                    x=alt.X("week_label:O", sort=alt.EncodingSortField("week_num"), title="Week"),
                    y=alt.Y("var_cm_per_ord:Q", title="Var. CM / Order (₹)"),
                    color=alt.Color("window:N", title="Window"),
                    tooltip=["week_label", "window", alt.Tooltip("var_cm_per_ord:Q", format=",.2f")],
                )
                .properties(
                    height=280,
                    title=alt.TitleParams(
                        "Weekly Var. CM / Order",
                        subtitle="Before night store cost",
                        anchor="start",
                        fontSize=14,
                        subtitleFontSize=11,
                        subtitleColor="#666",
                        offset=10,
                    ),
                ),
                width="stretch",
            )

    # --- TAB 4: Night Experiment ---
    with tab_exp:
        st.subheader("Night Free-Delivery Experiment (`free_delivery` vs `control`)")
        st.info(
            "ℹ️ **Sidebar filters do not apply to this tab.** These are precomputed intent-to-treat (ITT) results "
            "across **all 42,000 assigned users** (both groups, all 4 cities, W9–W16; B = 10,000 user-level bootstrap, seed = 42). "
            "Margin is shown **before fixed night store cost** (incurred in both arms)."
        )
        e1, e2, e3, e4 = st.columns(4)
        with e1:
            st.metric("Overall Night Order Lift", f"+{exp_summary['overall_pct_lift']:.2f}%")
            st.caption(f"{exp_summary['free_delivery_night_orders_per_user']:.4f} vs {exp_summary['control_night_orders_per_user']:.4f} / user")
        with e2:
            st.metric("Δ Night Var. CM / User (Opt B)", fmt_inr(exp_summary["delta_night_var_cm_per_user_b"]))
            st.caption("Before fixed store cost")
        with e3:
            st.metric("Break-Even Lift Required", f"+{exp_summary['breakeven_lift_pct_b']:.1f}%")
            st.caption(f"At {fmt_inr(exp_summary['control_ex_fee_cm_per_order_b'])} ex-fee CM/ord")
        with e4:
            st.metric("Novelty Decay (WLS Slope)", f"{exp_summary['wls_slope_per_week']:+.5f}/u/wk")
            st.caption(f"p < 0.0001 | Spearman ρ = {exp_summary['spearman_rho']:+.3f}")

        ex_left, ex_right = st.columns([1.4, 1.0])
        with ex_left:
            st.markdown("**Weekly % Lift in Night Orders / Assigned User (95% Bootstrap CI)**")
            zero_line = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(strokeDash=[5, 4], color="#666").encode(y="y:Q")
            err_bars = (
                alt.Chart(exp_weekly)
                .mark_errorbar(color="#264653", thickness=2)
                .encode(
                    x=alt.X("week_range:O", sort=exp_weekly["week_range"].tolist(), title=None, axis=alt.Axis(labelLimit=0)),
                    y=alt.Y("lift_ci_lo:Q", title="% Lift vs Control"),
                    y2="lift_ci_hi:Q",
                )
            )
            pts = (
                alt.Chart(exp_weekly)
                .mark_line(point=alt.OverlayMarkDef(filled=True, size=80), color="#e76f51")
                .encode(
                    x=alt.X("week_range:O", sort=exp_weekly["week_range"].tolist(), title=None, axis=alt.Axis(labelLimit=0)),
                    y=alt.Y("pct_lift:Q"),
                    tooltip=[
                        "week_range",
                        alt.Tooltip("pct_lift:Q", format="+.2f", title="% Lift"),
                        alt.Tooltip("lift_ci_lo:Q", format="+.2f", title="95% CI Low"),
                        alt.Tooltip("lift_ci_hi:Q", format="+.2f", title="95% CI High"),
                        alt.Tooltip("p_boot:Q", format=".4f", title="p (boot)"),
                    ],
                )
            )
            st.altair_chart((zero_line + err_bars + pts).properties(height=340), width="stretch")

        with ex_right:
            st.markdown("**Δ Night Var. CM / User Decomposition (Opt B)**")
            decomp_df = pd.DataFrame([
                {"Driver": "Lost Baseline Fees", "INR": exp_summary["decomp_lost_fees_baseline"], "Kind": "Negative"},
                {"Driver": "Extra Orders Gain", "INR": exp_summary["decomp_extra_orders_gain"], "Kind": "Positive"},
                {"Driver": "Mix Diff", "INR": exp_summary["decomp_mix_diff"], "Kind": "Positive"},
                {"Driver": "Total Δ CM / User", "INR": exp_summary["delta_night_var_cm_per_user_b"], "Kind": "Total"},
            ])
            st.altair_chart(
                alt.Chart(decomp_df)
                .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                .encode(
                    x=alt.X("Driver:N", sort=decomp_df["Driver"].tolist(), title=None, axis=alt.Axis(labelAngle=-15, labelLimit=0)),
                    y=alt.Y("INR:Q", title="₹ / Assigned User"),
                    color=alt.Color("Kind:N", scale=alt.Scale(domain=["Negative", "Positive", "Total"], range=["#e76f51", "#2a9d8f", "#264653"]), legend=None),
                    tooltip=["Driver", alt.Tooltip("INR:Q", format="+.2f", title="₹ / user")],
                )
                .properties(height=340),
                width="stretch",
            )

        exp_tbl = pd.DataFrame({
            "Week": exp_weekly["week_range"],
            "Control / User": exp_weekly["control_per_user"].map(lambda x: f"{x:.4f}"),
            "Free Delivery / User": exp_weekly["free_delivery_per_user"].map(lambda x: f"{x:.4f}"),
            "Diff (T−C)": exp_weekly["abs_diff"].map(lambda x: f"{x:+.4f}"),
            "% Lift": exp_weekly["pct_lift"].map(lambda x: fmt_pct(x, signed=True)),
            "CI Low (%)": exp_weekly["lift_ci_lo"].map(lambda x: fmt_pct(x, signed=True)),
            "CI High (%)": exp_weekly["lift_ci_hi"].map(lambda x: fmt_pct(x, signed=True)),
            "p (boot)": exp_weekly["p_boot"].map(lambda x: "<0.0001" if x < 1e-4 else f"{x:.4f}"),
        })
        st.dataframe(exp_tbl, hide_index=True, width="stretch")

    # --- TAB 5: Bonus (Day-Order DiD & 4-Week Night Forecast) ---
    with tab_bonus:
        bonus_did, bonus_wk_did, bonus_hist, bonus_fc, bonus_holdout, bonus_fc_sum = load_bonus()
        st.info(
            "ℹ️ **Sidebar filters do not apply to this tab.** Both bonus analyses use precomputed datasets "
            "across all 42,000 assigned users (Bonus A) and 56 launch nights per city (Bonus B)."
        )

        st.subheader("Bonus A — Do Night Users Order More During the Day? (DiD)")
        st.warning(
            "⚠️ **Selection bias warning:** Do **not** interpret the observational DiD as causal — "
            "cohort membership (`≥1` night order since launch) is self-selected post-launch. "
            "Use the **randomised experiment day-order result** below as the causal check."
        )
        b1, b2, b3, b4 = st.columns(4)
        with b1:
            st.metric("Obs. DiD (Day Ord / User)", f"{bonus_did['did_estimate']:+.4f}")
            st.caption(f"95% CI [{bonus_did['did_ci_lo']:+.4f}, {bonus_did['did_ci_hi']:+.4f}] (p={bonus_did['did_p_boot']:.4f})")
        with b2:
            st.metric("Pre-Trend Slope (W1–W8)", f"{bonus_did['pretrend_slope_per_week']:+.5f}/wk")
            st.caption(f"p = {bonus_did['pretrend_p']:.4f}")
        with b3:
            st.metric("RCT Post Day Diff (T−C)", f"{bonus_did['rct_post_day_diff']:+.4f}")
            st.caption(f"Causal check | Welch p = {bonus_did['rct_post_day_p']:.4f}")
        with b4:
            st.metric("RCT Day DiD (Post−Pre)", f"{bonus_did['rct_did_day_diff']:+.4f}")
            st.caption(f"Causal check | Welch p = {bonus_did['rct_did_day_p']:.4f}")

        launch_rule = alt.Chart(pd.DataFrame({"week_label": ["W9"]})).mark_rule(strokeDash=[4, 4], color="#666").encode(x="week_label:O")
        wk_ch = (
            alt.Chart(bonus_wk_did)
            .mark_line(point=True)
            .encode(
                x=alt.X("week_label:O", sort=alt.EncodingSortField("week_num"), title="Week"),
                y=alt.Y("day_orders_per_user:Q", title="Day Orders / User"),
                color=alt.Color("cohort:N", title="Cohort"),
                tooltip=["week_label", "cohort", alt.Tooltip("day_orders_per_user:Q", format=".4f")],
            )
            .properties(
                height=260,
                title=alt.TitleParams(
                    "Weekly Day Orders per User",
                    subtitle="Night users vs non-night users (dashed line = W9 night launch)",
                    anchor="start",
                    fontSize=13,
                    subtitleFontSize=11,
                    subtitleColor="#666",
                    offset=8,
                ),
            )
        )
        st.altair_chart(wk_ch + launch_rule, width="stretch")

        st.divider()
        st.subheader("Bonus B — 4-Week Daily Night Order Forecast by City")
        st.caption(
            "⚠️ **Caveats:** **8 weeks (56 days) of history is limited** (no annual/holiday seasonality), and "
            "**historical data includes the 50% `free_delivery` offer** (lift faded from +36.57% in W9 to −0.03% in W16). "
            "Forecast totals therefore reflect blended history rather than a pure paid-fee steady state."
        )
        fc_city = st.selectbox("Select city for forecast chart", sorted(bonus_fc["city"].unique()), key="bonus_fc_city")
        h_c = bonus_hist[bonus_hist["city"] == fc_city].copy()
        h_c["series"] = "Actual (blended history)"
        f_c = bonus_fc[bonus_fc["city"] == fc_city].copy()
        be_val = float(f_c["be_opt_b_per_store_night"].iloc[0])

        hist_line = (
            alt.Chart(h_c)
            .mark_line(color="#264653", strokeWidth=2)
            .encode(
                x=alt.X("night_date:T", title="Date"),
                y=alt.Y("orders_per_store_night:Q", title="Orders / Store-Night"),
                tooltip=[alt.Tooltip("night_date:T", format="%Y-%m-%d"), alt.Tooltip("orders_per_store_night:Q", format=".1f", title="Actual ord/SN")],
            )
        )
        band95 = (
            alt.Chart(f_c)
            .mark_area(color="#e76f51", opacity=0.18)
            .encode(
                x="night_date:T",
                y=alt.Y("lo95_osn:Q"),
                y2="hi95_osn:Q",
            )
            .transform_calculate(lo95_osn="datum.paid_fee_lo95 / 4.0", hi95_osn="datum.paid_fee_hi95 / 4.0")
        )
        fc_paid_line = (
            alt.Chart(f_c)
            .mark_line(color="#e76f51", strokeDash=[5, 3], strokeWidth=2, point=True)
            .encode(
                x="night_date:T",
                y="paid_fee_orders_per_store_night:Q",
                tooltip=[
                    alt.Tooltip("night_date:T", format="%Y-%m-%d"),
                    alt.Tooltip("paid_fee_orders_per_store_night:Q", format=".1f", title="Paid-fee fcst (est.)"),
                    alt.Tooltip("forecast_orders_per_store_night:Q", format=".1f", title="With-offer fcst"),
                    alt.Tooltip("paid_fee_lo95:Q", format=".1f", title="Daily 95% PI Low (city)"),
                    alt.Tooltip("paid_fee_hi95:Q", format=".1f", title="Daily 95% PI High (city)"),
                ],
            )
        )
        fc_offer_line = (
            alt.Chart(f_c)
            .mark_line(color="#94a3b8", strokeDash=[2, 2], strokeWidth=1.5)
            .encode(
                x="night_date:T",
                y="forecast_orders_per_store_night:Q",
            )
        )
        be_line = (
            alt.Chart(pd.DataFrame({"be": [be_val]}))
            .mark_rule(color="#0f766e", strokeDash=[6, 4], strokeWidth=1.8)
            .encode(y="be:Q")
        )
        st.altair_chart(
            (band95 + hist_line + fc_offer_line + fc_paid_line + be_line).properties(
                height=310,
                title=alt.TitleParams(
                    f"{fc_city} — Daily Night Orders / Store-Night (8-Wk History + 4-Wk Forecast)",
                    subtitle=(
                        f"Orange = paid-fee forecast (est.) w/ single-day 95% PI · Grey = with-offer forecast · "
                        f"Teal = Opt B break-even ({be_val:.1f} ord/SN)"
                    ),
                    anchor="start",
                    fontSize=13,
                    subtitleFontSize=11,
                    subtitleColor="#666",
                    offset=8,
                ),
            ),
            width="stretch",
        )

        # Summary vs Break-Even & Holdout Tables
        bl, br = st.columns([1.25, 1.0])
        with bl:
            st.markdown("**4-Week Paid-Fee Forecast vs Break-Even (Orders / Store-Night, *est.*)**")
            sum_df = pd.DataFrame(bonus_fc_sum["cities"])
            st.dataframe(
                pd.DataFrame({
                    "City": sum_df["city"],
                    "Model": sum_df["model_selected"],
                    "With-Offer Fcst": sum_df["forecast_avg_osn"].map(lambda x: f"{x:.1f}"),
                    "Paid-Fee Fcst (est.)": sum_df["paid_fee_avg_osn"].map(lambda x: f"{x:.1f}"),
                    "Opt B BE": sum_df["be_opt_b_osn"].map(lambda x: f"{x:.1f}"),
                    "Gap vs BE (paid)": sum_df["gap_vs_be_osn"].map(lambda x: f"{x:+.1f}"),
                }),
                hide_index=True,
                width="stretch",
            )
            st.caption(
                "**Gap vs BE** uses the **paid-fee forecast (est.)**. Shaded 95% band covers a **single day**, not the 4-week average."
            )
        with br:
            st.markdown("**14-Day Holdout Metrics (W15–W16)**")
            st.dataframe(
                pd.DataFrame({
                    "City": bonus_holdout["city"],
                    "Model": bonus_holdout["model"],
                    "MAE": bonus_holdout["mae"].map(lambda x: f"{x:.2f}"),
                    "RMSE": bonus_holdout["rmse"].map(lambda x: f"{x:.2f}"),
                    "MAPE": bonus_holdout["mape_pct"].map(fmt_pct),
                    "95% Cov.": bonus_holdout["cov95_pct"].map(lambda x: f"{x:.1f}%"),
                }),
                hide_index=True,
                width="stretch",
            )
            st.caption(
                "Each city's model was chosen on this same 2-week holdout, so the selected model's error may be **optimistic**."
            )

    # --- TAB 6: Ask the Data (Gemini NL-to-SQL on app/data only) ---
    with tab_ask:
        st.subheader("Ask the Data (Gemini API + Sandboxed DuckDB)")
        st.info(
            "ℹ️ **Sidebar filters do not apply to this tab.** Queries run read-only against the 8 anonymised "
            f"tables in `app/data/` only (external access disabled, max {MAX_ROWS} rows, {QUERY_TIMEOUT_SEC:.0f}s timeout). "
            "No raw customer or order IDs exist in this extract."
        )

        # Read key safely from st.secrets or env; NEVER print or display the key.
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

        col_m, col_c = st.columns([2, 1])
        with col_m:
            model_name = st.text_input(
                "Gemini model (configurable)",
                value=default_model,
                key="ask_model_name",
                help="Defaults to a free-tier Flash-Lite model (`gemini-3.5-flash-lite`). Override via GEMINI_MODEL in secrets or here.",
            )
        with col_c:
            st.metric("Questions Left", f"{remaining} / {MAX_QUESTIONS_PER_SESSION}")
            st.caption("Session cap")

        if not api_key:
            st.warning(
                "🔑 **No Gemini API key configured.** Add your real key to `.streamlit/secrets.toml` locally "
                "(gitignored) or in Streamlit Community Cloud **App Settings → Secrets**:\n\n"
                "```toml\nGEMINI_API_KEY = \"your-key\"\nGEMINI_MODEL = \"gemini-3.5-flash-lite\"\n```"
            )

        sample_qs = (
            "Examples: *What is the night vs day AOV since launch?* · "
            "*Which city has the worst night contribution margin per order after store cost (Option B)?* · "
            "*What is the night repeat rate since launch?*"
        )
        st.caption(sample_qs)

        with st.form("ask_data_form", clear_on_submit=False):
            user_q = st.text_input(
                "Ask a business question about the Zippto Night Owl extract:",
                placeholder="e.g., What is the net GMV by city since launch?",
            )
            submitted = st.form_submit_button(
                "Run Question",
                disabled=(not api_key or remaining <= 0),
            )

        if submitted:
            if remaining <= 0:
                st.error(f"Session limit reached ({MAX_QUESTIONS_PER_SESSION} questions). Refresh the page to reset.")
            elif not user_q.strip():
                st.warning("Please type a question first.")
            else:
                st.session_state["ask_data_count"] = used + 1
                with st.spinner("Generating SQL, validating, running on sandboxed DuckDB, and explaining results…"):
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
                        st.caption(f"Showing first {MAX_ROWS} rows (result truncated).")
                    st.dataframe(res.df, hide_index=True, width="stretch")
            st.divider()


if __name__ == "__main__":
    main()
