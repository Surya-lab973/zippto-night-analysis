"""Shared metric calculation helpers for app/dashboard.py and tests/.

All ratios (AOV, on-time %, margin/order, refund rate, repeat rate) are
computed from filtered sums / distinct anonymised user counts — never by
averaging pre-computed averages.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import pandas as pd

NIGHT_BAND = "00:00-03:59 (Night)"


@dataclass
class FilterKPIs:
    orders: int
    gross_gmv: float
    net_gmv: float
    discounts: float
    refund_gmv: float
    delivery_fee: float
    net_rev: float
    rider_cost: float
    packaging_cost: float
    night_store_cost: float
    margin_before_store_total: float
    margin_after_store_total: float
    aov_gross: float
    margin_per_order_before_store: float
    margin_per_order_after_store: float
    display_margin_per_order: float
    display_margin_total: float
    margin_label: str
    store_cost_applicable: bool
    store_cost_note: str
    on_time_pct: float
    refund_gmv_rate_pct: float
    active_users: int
    repeat_users: int
    repeat_rate_pct: float
    avg_delivered_minutes: float
    sla_note: str


def apply_filters(
    order_cube: pd.DataFrame,
    store_nights: pd.DataFrame,
    anon_users: pd.DataFrame,
    *,
    since_launch_only: bool = True,
    cities: Sequence[str] | None = None,
    hour_bands: Sequence[str] | None = None,
    weeks: Sequence[int] | None = None,
    experiment_groups: Sequence[str] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    oc = order_cube
    sn = store_nights
    au = anon_users

    if since_launch_only:
        oc = oc[oc["since_launch"]]
        au = au[au["since_launch"]]
    if cities is not None:
        oc = oc[oc["city"].isin(cities)]
        sn = sn[sn["city"].isin(cities)]
        au = au[au["city"].isin(cities)]
    if hour_bands is not None:
        oc = oc[oc["hour_band"].isin(hour_bands)]
        au = au[au["hour_band"].isin(hour_bands)]
    if weeks is not None:
        oc = oc[oc["week_num"].isin(weeks)]
        sn = sn[sn["week_num"].isin(weeks)]
        au = au[au["week_num"].isin(weeks)]
    if experiment_groups is not None:
        oc = oc[oc["experiment_group"].isin(experiment_groups)]
        au = au[au["experiment_group"].isin(experiment_groups)]

    return oc, sn, au


def compute_kpis(
    oc: pd.DataFrame,
    sn: pd.DataFrame,
    au: pd.DataFrame,
    *,
    all_groups_count: int = 2,
    selected_groups: Sequence[str] | None = None,
    selected_hour_bands: Sequence[str] | None = None,
    margin_option: str = "B",
) -> FilterKPIs:
    """Compute exact aggregated KPIs for a filtered view."""
    assert margin_option in ("B", "C")
    orders = int(oc["orders"].sum())
    gross_gmv = float(oc["gross_gmv"].sum())
    discounts = float(oc["discounts"].sum())
    refund_gmv = float(oc["refund_gmv"].sum())
    net_gmv = gross_gmv + refund_gmv
    delivery_fee = float(oc["delivery_fee"].sum())
    net_rev = float(oc["net_rev_b"].sum() if margin_option == "B" else oc["net_rev_c"].sum())
    rider_cost = float(oc["rider_cost"].sum())
    packaging_cost = float(oc["packaging_cost"].sum())
    on_time_orders = int(oc["on_time_orders"].sum())
    deliv_min_sum = float(oc["delivered_minutes_sum"].sum())

    margin_before_total = net_rev - rider_cost - packaging_cost

    # Determine whether fixed night store cost allocation is valid for this filter state
    n_selected_groups = all_groups_count if selected_groups is None else len(set(selected_groups))
    has_night_band = (
        (NIGHT_BAND in set(selected_hour_bands))
        if selected_hour_bands is not None
        else bool(oc["is_night"].any())
    )
    has_day_band = (
        any(b != NIGHT_BAND for b in selected_hour_bands)
        if selected_hour_bands is not None
        else bool((~oc["is_night"]).any())
    )

    if not has_night_band:
        store_cost_applicable = False
        night_store_cost = 0.0
        margin_label = "Margin / Order (Before Night Store Cost)"
        store_cost_note = "Day-only selection: fixed night store cost (₹2,300/store/night) does not apply to day orders (₹0.00)."
    elif n_selected_groups < all_groups_count:
        store_cost_applicable = False
        night_store_cost = 0.0
        margin_label = "Margin / Order (Before Night Store Cost)"
        store_cost_note = (
            "Filtered to a single experiment group: fixed night store cost is shared across all users and "
            "cannot be fairly allocated to one arm alone. Showing margin BEFORE night store cost."
        )
    else:
        store_cost_applicable = True
        night_store_cost = float(sn["night_store_cost"].sum())
        margin_label = "Margin / Order (After Night Store Cost)"
        if has_day_band:
            store_cost_note = (
                f"Includes ₹{night_store_cost:,.0f} fixed night store cost across selected night-enabled stores & weeks "
                "(applied to night orders; day orders carry ₹0)."
            )
        else:
            store_cost_note = (
                f"After ₹{night_store_cost:,.0f} fixed night store cost across selected night-enabled stores & weeks "
                "(including zero-order store-nights by calendar scaffold)."
            )

    margin_after_total = margin_before_total - night_store_cost

    aov = gross_gmv / orders if orders > 0 else 0.0
    mpo_before = margin_before_total / orders if orders > 0 else 0.0
    mpo_after = margin_after_total / orders if orders > 0 else 0.0
    on_time_pct = (100.0 * on_time_orders / orders) if orders > 0 else 0.0
    refund_gmv_rate_pct = (100.0 * abs(refund_gmv) / gross_gmv) if gross_gmv > 0 else 0.0
    avg_dm = (deliv_min_sum / orders) if orders > 0 else 0.0

    # Exact customer-level repeat rate from filtered anonymised user-order rows
    if len(au) > 0:
        user_totals = au.groupby("anon_user_key", observed=True)["orders"].sum()
        active_users = int(len(user_totals))
        repeat_users = int((user_totals >= 2).sum())
        repeat_rate_pct = (100.0 * repeat_users / active_users) if active_users > 0 else 0.0
    else:
        active_users = 0
        repeat_users = 0
        repeat_rate_pct = 0.0

    if has_night_band and has_day_band:
        sla_note = "Note: Promised SLA is **15 min** at night (00:00–03:59) vs **10 min** during day (<= inclusive)."
    elif has_night_band:
        sla_note = "Note: Night orders carry a **15-minute** promised SLA (<= inclusive)."
    else:
        sla_note = "Note: Day orders carry a **10-minute** promised SLA (<= inclusive)."

    return FilterKPIs(
        orders=orders,
        gross_gmv=gross_gmv,
        net_gmv=net_gmv,
        discounts=discounts,
        refund_gmv=refund_gmv,
        delivery_fee=delivery_fee,
        net_rev=net_rev,
        rider_cost=rider_cost,
        packaging_cost=packaging_cost,
        night_store_cost=night_store_cost,
        margin_before_store_total=margin_before_total,
        margin_after_store_total=margin_after_total,
        aov_gross=aov,
        margin_per_order_before_store=mpo_before,
        margin_per_order_after_store=mpo_after,
        display_margin_per_order=mpo_after if store_cost_applicable else mpo_before,
        display_margin_total=margin_after_total if store_cost_applicable else margin_before_total,
        margin_label=margin_label,
        store_cost_applicable=store_cost_applicable,
        store_cost_note=store_cost_note,
        on_time_pct=on_time_pct,
        refund_gmv_rate_pct=refund_gmv_rate_pct,
        active_users=active_users,
        repeat_users=repeat_users,
        repeat_rate_pct=repeat_rate_pct,
        avg_delivered_minutes=avg_dm,
        sla_note=sla_note,
    )
