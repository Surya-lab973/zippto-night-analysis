"""Build small aggregated/anonymised dashboard extracts in app/data/.

Safe to commit: contains NO raw customer_id, NO raw order_id, NO exact
timestamps, and NO user-to-customer mapping. Reads data/zippto.duckdb
read-only.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "zippto.duckdb"
OUT_DIR = ROOT / "app" / "data"

SEED = 42
ANON_SEED = 20261223
N_BOOT = 10_000
CHUNK = 250


def build_order_cube(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    return con.execute(
        """
        WITH params AS (SELECT * FROM cost_sheet)
        SELECT
            (1 + FLOOR(DATE_DIFF('day', DATE '2026-08-03', d.order_date_ist) / 7.0))::INTEGER AS week_num,
            'W' || (1 + FLOOR(DATE_DIFF('day', DATE '2026-08-03', d.order_date_ist) / 7.0))::INTEGER AS week_label,
            d.city,
            d.store_id,
            s.night_enabled,
            d.order_hour_ist,
            CASE
                WHEN d.order_hour_ist BETWEEN 0 AND 3 THEN '00:00-03:59 (Night)'
                WHEN d.order_hour_ist BETWEEN 4 AND 5 THEN '04:00-05:59 (Early AM)'
                WHEN d.order_hour_ist BETWEEN 6 AND 21 THEN '06:00-21:59 (Core Day)'
                ELSE '22:00-23:59 (Late Eve)'
            END AS hour_band,
            d.is_night,
            d.since_launch,
            e.experiment_group,
            COUNT(*)::INTEGER AS orders,
            SUM(d.gmv) AS gross_gmv,
            SUM(d.discount) AS discounts,
            SUM(d.refund_gmv) AS refund_gmv,
            SUM(d.delivery_fee) AS delivery_fee,
            SUM(p.gross_margin_on_goods * (d.gmv + d.refund_gmv - d.discount) + d.delivery_fee) AS net_rev_b,
            SUM(p.gross_margin_on_goods * (d.gmv - d.discount) + d.delivery_fee + d.refund_gmv) AS net_rev_c,
            SUM(r.rider_cost_per_order) AS rider_cost,
            SUM(p.packaging_cost_per_order) AS packaging_cost,
            COUNT(*) FILTER (WHERE d.delivered_minutes <= d.promised_minutes)::INTEGER AS on_time_orders,
            SUM(d.delivered_minutes) AS delivered_minutes_sum,
            SUM(d.promised_minutes)::DOUBLE AS promised_minutes_sum,
            COUNT(*) FILTER (WHERE d.has_refund)::INTEGER AS refunded_orders
        FROM delivered_orders d
        CROSS JOIN params p
        INNER JOIN stores s ON d.store_id = s.store_id
        INNER JOIN experiment_assignment e ON d.customer_id = e.customer_id
        INNER JOIN cost_rider_by_hour r ON d.order_hour_ist = r.hour
        GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9, 10
        ORDER BY 1, 3, 4, 6, 10;
        """
    ).fetchdf()


def build_store_nights(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    return con.execute(
        """
        WITH nights AS (
            SELECT CAST(d AS DATE) AS night_date
            FROM generate_series(DATE '2026-09-28', DATE '2026-11-22', INTERVAL 1 DAY) t(d)
        )
        SELECT
            (1 + FLOOR(DATE_DIFF('day', DATE '2026-08-03', n.night_date) / 7.0))::INTEGER AS week_num,
            'W' || (1 + FLOOR(DATE_DIFF('day', DATE '2026-08-03', n.night_date) / 7.0))::INTEGER AS week_label,
            s.city,
            s.store_id,
            1::INTEGER AS store_nights,
            (SELECT night_store_cost_per_store_per_night_inr FROM cost_sheet) AS night_store_cost
        FROM stores s
        CROSS JOIN nights n
        WHERE s.night_enabled = TRUE
        ORDER BY 1, 3, 4;
        """
    ).fetchdf()


def build_anon_user_orders(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    # Assign shuffled surrogate integer IDs (0..N-1) in memory; never persist mapping.
    cust_ids = con.execute("SELECT customer_id FROM customers ORDER BY customer_id;").fetchdf()["customer_id"].to_numpy()
    rng = np.random.default_rng(ANON_SEED)
    perm = rng.permutation(len(cust_ids))
    key_map = pd.DataFrame({"customer_id": cust_ids, "anon_user_key": perm.astype(np.int32)})
    con.register("tmp_key_map", key_map)
    try:
        df = con.execute(
            """
            SELECT
                m.anon_user_key,
                (1 + FLOOR(DATE_DIFF('day', DATE '2026-08-03', d.order_date_ist) / 7.0))::INTEGER AS week_num,
                d.city,
                CASE
                    WHEN d.order_hour_ist BETWEEN 0 AND 3 THEN '00:00-03:59 (Night)'
                    WHEN d.order_hour_ist BETWEEN 4 AND 5 THEN '04:00-05:59 (Early AM)'
                    WHEN d.order_hour_ist BETWEEN 6 AND 21 THEN '06:00-21:59 (Core Day)'
                    ELSE '22:00-23:59 (Late Eve)'
                END AS hour_band,
                d.is_night,
                d.since_launch,
                e.experiment_group,
                COUNT(*)::INTEGER AS orders
            FROM delivered_orders d
            INNER JOIN tmp_key_map m ON d.customer_id = m.customer_id
            INNER JOIN experiment_assignment e ON d.customer_id = e.customer_id
            GROUP BY 1, 2, 3, 4, 5, 6, 7
            ORDER BY 1, 2;
            """
        ).fetchdf()
    finally:
        con.unregister("tmp_key_map")
    return df


def build_experiment_artifacts(con: duckdb.DuckDBPyConnection) -> tuple[pd.DataFrame, dict]:
    wk_df = con.execute(
        """
        WITH wk_ord AS (
            SELECT
                customer_id,
                (1 + FLOOR(DATE_DIFF('day', DATE '2026-09-28', order_date_ist) / 7.0))::INTEGER AS exp_week,
                COUNT(*) AS night_orders
            FROM delivered_orders
            WHERE since_launch = TRUE AND is_night = TRUE
            GROUP BY 1, 2
        ),
        weeks AS (SELECT generate_series::INTEGER AS exp_week FROM generate_series(1, 8))
        SELECT
            w.exp_week,
            e.customer_id,
            e.experiment_group,
            COALESCE(o.night_orders, 0)::DOUBLE AS night_orders
        FROM weeks w
        CROSS JOIN experiment_assignment e
        LEFT JOIN wk_ord o ON w.exp_week = o.exp_week AND e.customer_id = o.customer_id
        ORDER BY w.exp_week, e.customer_id;
        """
    ).fetchdf()

    c_mat = wk_df[wk_df["experiment_group"] == "control"].pivot(index="customer_id", columns="exp_week", values="night_orders").to_numpy(dtype=np.float64)
    t_mat = wk_df[wk_df["experiment_group"] == "free_delivery"].pivot(index="customer_id", columns="exp_week", values="night_orders").to_numpy(dtype=np.float64)
    n_c, n_t = c_mat.shape[0], t_mat.shape[0]

    rng = np.random.default_rng(SEED + 1)
    diffs_b: list[np.ndarray] = []
    lifts_b: list[np.ndarray] = []
    done = 0
    while done < N_BOOT:
        sz = min(CHUNK, N_BOOT - done)
        wc = rng.multinomial(n_c, np.full(n_c, 1.0 / n_c), size=sz).astype(np.float64)
        wt = rng.multinomial(n_t, np.full(n_t, 1.0 / n_t), size=sz).astype(np.float64)
        cm = (wc @ c_mat) / n_c
        tm = (wt @ t_mat) / n_t
        diffs_b.append(tm - cm)
        lifts_b.append(100.0 * (tm / cm - 1.0))
        done += sz
    diff_arr = np.vstack(diffs_b)
    lift_arr = np.vstack(lifts_b)

    wk_ranges = [
        "W9 (Sep 28–Oct 04)",
        "W10 (Oct 05–Oct 11)",
        "W11 (Oct 12–Oct 18)",
        "W12 (Oct 19–Oct 25)",
        "W13 (Oct 26–Nov 01)",
        "W14 (Nov 02–Nov 08)",
        "W15 (Nov 09–Nov 15)",
        "W16 (Nov 16–Nov 22)",
    ]
    rows = []
    x_w = np.arange(1, 9, dtype=np.float64)
    diffs_pt = np.zeros(8)
    lifts_pt = np.zeros(8)
    ses = np.zeros(8)
    for w in range(8):
        cw = float(c_mat[:, w].mean())
        tw = float(t_mat[:, w].mean())
        d = tw - cw
        lf = 100.0 * (tw / cw - 1.0)
        diffs_pt[w] = d
        lifts_pt[w] = lf
        ses[w] = float(np.std(diff_arr[:, w], ddof=1))
        centered = diff_arr[:, w] - float(np.mean(diff_arr[:, w]))
        p_b = float(min(1.0, (np.sum(np.abs(centered) >= abs(d)) + 1.0) / (N_BOOT + 1.0)))
        rows.append({
            "week_num": w + 9,
            "week_label": f"W{w + 9}",
            "week_range": wk_ranges[w],
            "control_per_user": cw,
            "free_delivery_per_user": tw,
            "abs_diff": d,
            "diff_ci_lo": float(np.percentile(diff_arr[:, w], 2.5)),
            "diff_ci_hi": float(np.percentile(diff_arr[:, w], 97.5)),
            "pct_lift": lf,
            "lift_ci_lo": float(np.percentile(lift_arr[:, w], 2.5)),
            "lift_ci_hi": float(np.percentile(lift_arr[:, w], 97.5)),
            "p_boot": p_b,
        })
    exp_wk = pd.DataFrame(rows)

    wls_w = 1.0 / (ses ** 2)
    x_bar = float(np.sum(wls_w * x_w) / np.sum(wls_w))
    y_bar = float(np.sum(wls_w * diffs_pt) / np.sum(wls_w))
    slope_wls = float(np.sum(wls_w * (x_w - x_bar) * (diffs_pt - y_bar)) / np.sum(wls_w * (x_w - x_bar) ** 2))
    se_wls = float(1.0 / math.sqrt(np.sum(wls_w * (x_w - x_bar) ** 2)))
    p_wls = float(2 * stats.norm.sf(abs(slope_wls / se_wls)))
    ols_res = stats.linregress(x_w, lifts_pt)
    spear_r, spear_p = stats.spearmanr(x_w, lifts_pt)

    # Headline summary & decomposition from DuckDB (exact ITT on 42,000 users)
    headline = con.execute(
        """
        WITH params AS (SELECT * FROM cost_sheet),
        u_night AS (
            SELECT
                d.customer_id,
                COUNT(*) AS n_ord,
                SUM(d.gmv) AS gmv,
                SUM(d.discount) AS disc,
                SUM(d.refund_gmv) AS ref,
                SUM(d.delivery_fee) AS fee,
                SUM(p.gross_margin_on_goods * (d.gmv + d.refund_gmv - d.discount) + d.delivery_fee - r.rider_cost_per_order - p.packaging_cost_per_order) AS cm_b,
                SUM(p.gross_margin_on_goods * (d.gmv + d.refund_gmv - d.discount) - r.rider_cost_per_order - p.packaging_cost_per_order) AS cm_ex_fee_b
            FROM delivered_orders d
            CROSS JOIN params p
            JOIN cost_rider_by_hour r ON d.order_hour_ist = r.hour
            WHERE d.since_launch = TRUE AND d.is_night = TRUE
            GROUP BY 1
        )
        SELECT
            e.experiment_group,
            COUNT(*)::INTEGER AS assigned_users,
            COALESCE(SUM(u.n_ord), 0)::INTEGER AS night_orders,
            COALESCE(SUM(u.gmv), 0.0) AS gmv,
            COALESCE(SUM(u.fee), 0.0) AS fee,
            COALESCE(SUM(u.cm_b), 0.0) AS cm_b,
            COALESCE(SUM(u.cm_ex_fee_b), 0.0) AS cm_ex_fee_b
        FROM experiment_assignment e
        LEFT JOIN u_night u ON e.customer_id = u.customer_id
        GROUP BY 1 ORDER BY 1;
        """
    ).fetchdf().set_index("experiment_group")

    q_c = float(headline.loc["control", "night_orders"] / headline.loc["control", "assigned_users"])
    q_t = float(headline.loc["free_delivery", "night_orders"] / headline.loc["free_delivery", "assigned_users"])
    f_c = float(headline.loc["control", "fee"] / headline.loc["control", "night_orders"])
    f_t = float(headline.loc["free_delivery", "fee"] / headline.loc["free_delivery", "night_orders"])
    m_c = float(headline.loc["control", "cm_ex_fee_b"] / headline.loc["control", "night_orders"])
    m_t = float(headline.loc["free_delivery", "cm_ex_fee_b"] / headline.loc["free_delivery", "night_orders"])
    cm_u_c = float(headline.loc["control", "cm_b"] / headline.loc["control", "assigned_users"])
    cm_u_t = float(headline.loc["free_delivery", "cm_b"] / headline.loc["free_delivery", "assigned_users"])

    summary = {
        "assigned_users_total": int(n_c + n_t),
        "control_users": int(n_c),
        "free_delivery_users": int(n_t),
        "control_night_orders_per_user": q_c,
        "free_delivery_night_orders_per_user": q_t,
        "overall_pct_lift": 100.0 * (q_t / q_c - 1.0),
        "control_night_var_cm_per_user_b": cm_u_c,
        "free_delivery_night_var_cm_per_user_b": cm_u_t,
        "delta_night_var_cm_per_user_b": cm_u_t - cm_u_c,
        "decomp_lost_fees_baseline": (f_t - f_c) * q_c,
        "decomp_extra_orders_gain": m_c * (q_t - q_c),
        "decomp_mix_diff": (m_t - m_c) * q_t,
        "control_ex_fee_cm_per_order_b": m_c,
        "breakeven_lift_pct_b": 100.0 * f_c / m_c,
        "wls_slope_per_week": slope_wls,
        "wls_p": p_wls,
        "ols_lift_slope_pp_per_week": float(ols_res.slope),
        "ols_lift_p": float(ols_res.pvalue),
        "spearman_rho": float(spear_r),
        "spearman_p": float(spear_p),
        "srm_chi2": float(stats.chisquare([n_c, n_t], [(n_c + n_t) / 2.0, (n_c + n_t) / 2.0])[0]),
        "srm_p": float(stats.chisquare([n_c, n_t], [(n_c + n_t) / 2.0, (n_c + n_t) / 2.0])[1]),
    }
    return exp_wk, summary


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        order_cube = build_order_cube(con)
        store_nights = build_store_nights(con)
        anon_users = build_anon_user_orders(con)
        exp_wk, exp_summary = build_experiment_artifacts(con)
        cs = con.execute("SELECT * FROM cost_sheet;").fetchdf().iloc[0].to_dict()
        rbh = con.execute("SELECT hour, rider_cost_per_order FROM cost_rider_by_hour ORDER BY hour;").fetchall()

        order_cube.to_parquet(OUT_DIR / "order_cube.parquet", index=False)
        store_nights.to_parquet(OUT_DIR / "store_nights.parquet", index=False)
        anon_users.to_parquet(OUT_DIR / "anon_user_orders.parquet", index=False)
        exp_wk.to_parquet(OUT_DIR / "experiment_weekly.parquet", index=False)
        (OUT_DIR / "experiment_summary.json").write_text(json.dumps(exp_summary, indent=2), encoding="utf-8")
        (OUT_DIR / "cost_params.json").write_text(
            json.dumps(
                {
                    "gross_margin_on_goods": float(cs["gross_margin_on_goods"]),
                    "packaging_cost_per_order": float(cs["packaging_cost_per_order"]),
                    "night_store_cost_per_store_per_night_inr": float(cs["night_store_cost_per_store_per_night_inr"]),
                    "rider_cost_by_hour": {str(int(h)): float(c) for h, c in rbh},
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        # Print size summary
        total_bytes = sum(p.stat().st_size for p in OUT_DIR.iterdir() if p.is_file())
        print(f"SUCCESS: Built {OUT_DIR} ({total_bytes / 1024:.1f} KB total)")
        for p in sorted(OUT_DIR.iterdir()):
            if p.is_file():
                print(f"  - {p.name}: {p.stat().st_size / 1024:.1f} KB")
    finally:
        con.close()


if __name__ == "__main__":
    main()
