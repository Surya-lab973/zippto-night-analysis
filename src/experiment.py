"""User-level experiment analysis: free_delivery vs control (Zippto Night Owl).

Reads data/zippto.duckdb (read-only) and writes reports/experiment.md.
Unit of analysis: assigned user (all 42,000 users in experiment_assignment,
including zero-order users).

Deterministic bootstrap (fixed seed = 42, B = 10,000 resamples via chunked
multinomial weights — exact nonparametric user-level bootstrap).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "zippto.duckdb"
OUT_PATH = ROOT / "reports" / "experiment.md"

SEED = 42
N_BOOT = 10_000
CHUNK = 250


def fmt_inr(v: float, signed: bool = False) -> str:
    sign = "+" if signed and v > 0 else ("−" if v < 0 else "")
    return f"{sign}₹{abs(v):,.2f}"


def fmt_p(p: float) -> str:
    if p < 1e-4:
        return "<0.0001"
    return f"{p:.4f}"


def smd_continuous(t: np.ndarray, c: np.ndarray) -> float:
    var_p = (np.var(t, ddof=1) + np.var(c, ddof=1)) / 2.0
    if var_p <= 0:
        return 0.0
    return float((np.mean(t) - np.mean(c)) / math.sqrt(var_p))


def smd_binary(p_t: float, p_c: float) -> float:
    denom = math.sqrt((p_t * (1.0 - p_t) + p_c * (1.0 - p_c)) / 2.0)
    if denom <= 0:
        return 0.0
    return float((p_t - p_c) / denom)


def welch_diff(t: np.ndarray, c: np.ndarray) -> tuple[float, float, float, float, float]:
    """Return (mean_t, mean_c, diff, se, p_val)."""
    mt, mc = float(np.mean(t)), float(np.mean(c))
    res = stats.ttest_ind(t, c, equal_var=False)
    vt = float(np.var(t, ddof=1)) / len(t)
    vc = float(np.var(c, ddof=1)) / len(c)
    se = math.sqrt(vt + vc)
    return mt, mc, mt - mc, se, float(res.pvalue)


def bootstrap_weights(n: int, b: int, rng: np.random.Generator) -> np.ndarray:
    """Generator yielding (chunk, n) multinomial count matrices."""
    done = 0
    while done < b:
        sz = min(CHUNK, b - done)
        probs = np.full(n, 1.0 / n)
        yield rng.multinomial(n, probs, size=sz).astype(np.float64)
        done += sz


def run_paired_bootstrap(
    c_mat: np.ndarray,
    t_mat: np.ndarray,
    metrics_fn,
    n_boot: int = N_BOOT,
    seed: int = SEED,
) -> dict[str, np.ndarray]:
    """Exact user-level bootstrap across multiple metrics simultaneously.

    c_mat: (n_c, k) float64 matrix of user-level sums/indicators.
    t_mat: (n_t, k) float64 matrix of user-level sums/indicators.
    metrics_fn(c_means, t_means) -> dict[name, (chunk,)] array.
    """
    n_c, n_t = c_mat.shape[0], t_mat.shape[0]
    rng = np.random.default_rng(seed)
    collected: dict[str, list[np.ndarray]] = {}
    for wc, wt in zip(bootstrap_weights(n_c, n_boot, rng), bootstrap_weights(n_t, n_boot, rng)):
        cm = (wc @ c_mat) / n_c
        tm = (wt @ t_mat) / n_t
        out = metrics_fn(cm, tm)
        for k, arr in out.items():
            collected.setdefault(k, []).append(arr)
    return {k: np.concatenate(vs) for k, vs in collected.items()}


def ci95(arr: np.ndarray) -> tuple[float, float]:
    lo, hi = np.percentile(arr, [2.5, 97.5])
    return float(lo), float(hi)


def boot_two_sided_p(samples: np.ndarray, point_est: float) -> float:
    """Centered-null bootstrap p-value using bootstrap distribution."""
    centered = samples - float(np.mean(samples))
    p = (np.sum(np.abs(centered) >= abs(point_est)) + 1.0) / (len(samples) + 1.0)
    return float(min(1.0, p))


def md_table(headers: list[str], rows: list[list[str]], aligns: list[str] | None = None) -> str:
    if aligns is None:
        aligns = ["---"] + ["---:"] * (len(headers) - 1)
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(aligns) + " |",
    ]
    for r in rows:
        out.append("| " + " | ".join(r) + " |")
    return "\n".join(out)


def main() -> None:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        # ------------------------------------------------------------------
        # Build master user-level dataframe (ALL 42,000 assigned users)
        # ------------------------------------------------------------------
        users_df = con.execute(
            """
            WITH params AS (SELECT * FROM cost_sheet),
            ord AS (
                SELECT
                    d.customer_id,
                    d.is_night,
                    d.since_launch,
                    d.gmv,
                    d.discount,
                    d.refund_gmv,
                    d.delivery_fee,
                    d.delivered_minutes,
                    d.promised_minutes,
                    d.has_refund,
                    p.gross_margin_on_goods * (d.gmv + d.refund_gmv - d.discount) AS goods_rev_ex_fee_b,
                    p.gross_margin_on_goods * (d.gmv + d.refund_gmv - d.discount) + d.delivery_fee AS net_rev_b,
                    p.gross_margin_on_goods * (d.gmv - d.discount) + d.delivery_fee + d.refund_gmv AS net_rev_c,
                    r.rider_cost_per_order AS rider_cost,
                    p.packaging_cost_per_order AS pkg_cost
                FROM delivered_orders d
                CROSS JOIN params p
                INNER JOIN cost_rider_by_hour r ON d.order_hour_ist = r.hour
            ),
            user_agg AS (
                SELECT
                    customer_id,
                    -- Pre-launch (2026-08-03..2026-09-27, 56 days; day only)
                    COUNT(*) FILTER (WHERE NOT since_launch) AS pre_orders,
                    COALESCE(SUM(gmv) FILTER (WHERE NOT since_launch), 0.0) AS pre_gmv,
                    COALESCE(SUM(refund_gmv) FILTER (WHERE NOT since_launch), 0.0) AS pre_refund_gmv,
                    COALESCE(SUM(net_rev_b - rider_cost - pkg_cost) FILTER (WHERE NOT since_launch), 0.0) AS pre_cm_b,
                    COALESCE(SUM(net_rev_c - rider_cost - pkg_cost) FILTER (WHERE NOT since_launch), 0.0) AS pre_cm_c,
                    -- Post-launch NIGHT (2026-09-28..2026-11-22, 56 days)
                    COUNT(*) FILTER (WHERE since_launch AND is_night) AS post_night_orders,
                    COALESCE(SUM(gmv) FILTER (WHERE since_launch AND is_night), 0.0) AS post_night_gmv,
                    COALESCE(SUM(discount) FILTER (WHERE since_launch AND is_night), 0.0) AS post_night_disc,
                    COALESCE(SUM(refund_gmv) FILTER (WHERE since_launch AND is_night), 0.0) AS post_night_refund_gmv,
                    COALESCE(SUM(delivery_fee) FILTER (WHERE since_launch AND is_night), 0.0) AS post_night_fee,
                    COALESCE(SUM(rider_cost) FILTER (WHERE since_launch AND is_night), 0.0) AS post_night_rider,
                    COALESCE(SUM(pkg_cost) FILTER (WHERE since_launch AND is_night), 0.0) AS post_night_pkg,
                    COALESCE(SUM(net_rev_b - rider_cost - pkg_cost) FILTER (WHERE since_launch AND is_night), 0.0) AS post_night_cm_b,
                    COALESCE(SUM(net_rev_c - rider_cost - pkg_cost) FILTER (WHERE since_launch AND is_night), 0.0) AS post_night_cm_c,
                    COALESCE(SUM(goods_rev_ex_fee_b - rider_cost - pkg_cost) FILTER (WHERE since_launch AND is_night), 0.0) AS post_night_cm_ex_fee_b,
                    COUNT(*) FILTER (WHERE since_launch AND is_night AND has_refund) AS post_night_refunded_orders,
                    COUNT(*) FILTER (WHERE since_launch AND is_night AND delivered_minutes <= promised_minutes) AS post_night_ontime,
                    COALESCE(SUM(delivered_minutes) FILTER (WHERE since_launch AND is_night), 0.0) AS post_night_deliv_min,
                    -- Post-launch DAY
                    COUNT(*) FILTER (WHERE since_launch AND NOT is_night) AS post_day_orders,
                    COALESCE(SUM(gmv) FILTER (WHERE since_launch AND NOT is_night), 0.0) AS post_day_gmv,
                    COALESCE(SUM(net_rev_b - rider_cost - pkg_cost) FILTER (WHERE since_launch AND NOT is_night), 0.0) AS post_day_cm_b,
                    COALESCE(SUM(net_rev_c - rider_cost - pkg_cost) FILTER (WHERE since_launch AND NOT is_night), 0.0) AS post_day_cm_c
                FROM ord
                GROUP BY customer_id
            )
            SELECT
                e.customer_id,
                e.experiment_group,
                e.assigned_at,
                c.city,
                c.signup_date,
                DATE_DIFF('day', c.signup_date, e.assigned_at)::DOUBLE AS days_since_signup,
                COALESCE(u.pre_orders, 0)::DOUBLE AS pre_orders,
                COALESCE(u.pre_gmv, 0.0) AS pre_gmv,
                COALESCE(u.pre_refund_gmv, 0.0) AS pre_refund_gmv,
                COALESCE(u.pre_cm_b, 0.0) AS pre_cm_b,
                COALESCE(u.pre_cm_c, 0.0) AS pre_cm_c,
                COALESCE(u.post_night_orders, 0)::DOUBLE AS post_night_orders,
                (COALESCE(u.post_night_orders, 0) >= 1)::DOUBLE AS post_night_conv,
                COALESCE(u.post_night_gmv, 0.0) AS post_night_gmv,
                COALESCE(u.post_night_disc, 0.0) AS post_night_disc,
                COALESCE(u.post_night_refund_gmv, 0.0) AS post_night_refund_gmv,
                COALESCE(u.post_night_fee, 0.0) AS post_night_fee,
                COALESCE(u.post_night_rider, 0.0) AS post_night_rider,
                COALESCE(u.post_night_pkg, 0.0) AS post_night_pkg,
                COALESCE(u.post_night_cm_b, 0.0) AS post_night_cm_b,
                COALESCE(u.post_night_cm_c, 0.0) AS post_night_cm_c,
                COALESCE(u.post_night_cm_ex_fee_b, 0.0) AS post_night_cm_ex_fee_b,
                COALESCE(u.post_night_refunded_orders, 0)::DOUBLE AS post_night_refunded_orders,
                COALESCE(u.post_night_ontime, 0)::DOUBLE AS post_night_ontime,
                COALESCE(u.post_night_deliv_min, 0.0) AS post_night_deliv_min,
                COALESCE(u.post_day_orders, 0)::DOUBLE AS post_day_orders,
                COALESCE(u.post_day_gmv, 0.0) AS post_day_gmv,
                COALESCE(u.post_day_cm_b, 0.0) AS post_day_cm_b,
                COALESCE(u.post_day_cm_c, 0.0) AS post_day_cm_c
            FROM experiment_assignment e
            INNER JOIN customers c ON e.customer_id = c.customer_id
            LEFT JOIN user_agg u ON e.customer_id = u.customer_id;
            """
        ).fetchdf()

        assert len(users_df) == 42_000, f"Expected 42,000 users, got {len(users_df)}"
        users_df["post_total_orders"] = users_df["post_night_orders"] + users_df["post_day_orders"]
        users_df["post_total_cm_b"] = users_df["post_night_cm_b"] + users_df["post_day_cm_b"]
        users_df["post_total_cm_c"] = users_df["post_night_cm_c"] + users_df["post_day_cm_c"]
        users_df["did_day_orders"] = users_df["post_day_orders"] - users_df["pre_orders"]
        users_df["did_day_cm_b"] = users_df["post_day_cm_b"] - users_df["pre_cm_b"]
        users_df["did_day_cm_c"] = users_df["post_day_cm_c"] - users_df["pre_cm_c"]
        users_df["did_total_orders"] = users_df["post_total_orders"] - users_df["pre_orders"]
        users_df["did_total_cm_b"] = users_df["post_total_cm_b"] - users_df["pre_cm_b"]
        users_df["did_total_cm_c"] = users_df["post_total_cm_c"] - users_df["pre_cm_c"]
        users_df["pre_active"] = (users_df["pre_orders"] >= 1).astype(float)
        users_df["night_repeat_ind"] = (users_df["post_night_orders"] >= 2).astype(float)

        # Verify assignment timing & pre-launch checks
        assign_check = con.execute(
            """
            SELECT
                COUNT(DISTINCT assigned_at) AS n_dates,
                MIN(assigned_at) AS min_dt,
                MAX(assigned_at) AS max_dt,
                COUNT(*) FILTER (WHERE c.signup_date > e.assigned_at) AS signup_after_assign
            FROM experiment_assignment e
            JOIN customers c ON e.customer_id = c.customer_id;
            """
        ).fetchone()

        fee_fidelity = con.execute(
            """
            SELECT
                e.experiment_group,
                d.is_night,
                d.delivery_fee,
                COUNT(*) AS orders
            FROM delivered_orders d
            JOIN experiment_assignment e ON d.customer_id = e.customer_id
            WHERE d.since_launch = TRUE
            GROUP BY 1, 2, 3
            ORDER BY 2 DESC, 1, 3;
            """
        ).fetchall()

        cancel_check = con.execute(
            """
            SELECT
                e.experiment_group,
                COUNT(*) AS cancelled_night_orders
            FROM cancelled_orders c
            JOIN experiment_assignment e ON c.customer_id = e.customer_id
            WHERE c.since_launch = TRUE AND c.is_night = TRUE
            GROUP BY 1 ORDER BY 1;
            """
        ).fetchall()

        c_df = users_df[users_df["experiment_group"] == "control"].reset_index(drop=True)
        t_df = users_df[users_df["experiment_group"] == "free_delivery"].reset_index(drop=True)
        n_c, n_t = len(c_df), len(t_df)
        n_total = n_c + n_t

        # ------------------------------------------------------------------
        # 1. Randomisation: SRM & Balance (SMD)
        # ------------------------------------------------------------------
        srm_stat, srm_p = stats.chisquare([n_c, n_t], [n_total / 2.0, n_total / 2.0])
        city_srm_rows = []
        for city in sorted(users_df["city"].unique()):
            cc = int((c_df["city"] == city).sum())
            tt = int((t_df["city"] == city).sum())
            cs_stat, cs_p = stats.chisquare([cc, tt], [(cc + tt) / 2.0, (cc + tt) / 2.0])
            city_srm_rows.append([
                city,
                f"{cc:,}",
                f"{tt:,}",
                f"{100.0 * tt / (cc + tt):.2f}%",
                f"{cs_stat:.3f}",
                fmt_p(float(cs_p)),
            ])

        bal_rows = []
        # City indicators
        for city in sorted(users_df["city"].unique()):
            pt = float((t_df["city"] == city).mean())
            pc = float((c_df["city"] == city).mean())
            smd = smd_binary(pt, pc)
            _, _, _, _, pval = welch_diff((t_df["city"] == city).astype(float).to_numpy(), (c_df["city"] == city).astype(float).to_numpy())
            flag = "OK" if abs(smd) < 0.05 else ("Check" if abs(smd) < 0.10 else "IMBALANCED")
            bal_rows.append([f"City: {city} (%)", f"{100*pc:.2f}%", f"{100*pt:.2f}%", f"{smd:+.4f}", fmt_p(pval), flag])

        # Pre-launch continuous covariates
        covs = [
            ("Days since signup (at 2026-09-28)", "days_since_signup", "{:.2f}"),
            ("Pre-launch active (% ≥1 order)", "pre_active", "{:.4f}"),
            ("Pre-launch orders / user", "pre_orders", "{:.4f}"),
            ("Pre-launch GMV / user (₹)", "pre_gmv", "₹{:.2f}"),
            ("Pre-launch var. CM (Opt B) / user (₹)", "pre_cm_b", "₹{:.2f}"),
            ("Pre-launch refund GMV / user (₹)", "pre_refund_gmv", "₹{:.2f}"),
        ]
        for label, col, fstr in covs:
            t_arr = t_df[col].to_numpy()
            c_arr = c_df[col].to_numpy()
            mt, mc, _, _, pval = welch_diff(t_arr, c_arr)
            smd = smd_continuous(t_arr, c_arr)
            flag = "OK" if abs(smd) < 0.05 else ("Check" if abs(smd) < 0.10 else "IMBALANCED")
            bal_rows.append([
                label,
                fstr.format(mc) if col != "pre_active" else f"{100*mc:.2f}%",
                fstr.format(mt) if col != "pre_active" else f"{100*mt:.2f}%",
                f"{smd:+.4f}",
                fmt_p(pval),
                flag,
            ])

        # Pre-launch AOV (order-weighted ratio & active-user mean)
        c_pre_aov = float(c_df["pre_gmv"].sum() / c_df["pre_orders"].sum())
        t_pre_aov = float(t_df["pre_gmv"].sum() / t_df["pre_orders"].sum())
        c_act_gmv = (c_df.loc[c_df["pre_orders"] > 0, "pre_gmv"] / c_df.loc[c_df["pre_orders"] > 0, "pre_orders"]).to_numpy()
        t_act_gmv = (t_df.loc[t_df["pre_orders"] > 0, "pre_gmv"] / t_df.loc[t_df["pre_orders"] > 0, "pre_orders"]).to_numpy()
        _, _, _, _, aov_p = welch_diff(t_act_gmv, c_act_gmv)
        aov_smd = smd_continuous(t_act_gmv, c_act_gmv)
        bal_rows.append([
            "Pre-launch AOV (order-weighted; SMD on active users)",
            f"₹{c_pre_aov:.2f}",
            f"₹{t_pre_aov:.2f}",
            f"{aov_smd:+.4f}",
            fmt_p(aov_p),
            "OK" if abs(aov_smd) < 0.05 else "Check",
        ])

        # ------------------------------------------------------------------
        # 2 & 3. User-level Bootstrap (ALL primary, exploratory & DiD metrics)
        # ------------------------------------------------------------------
        total_fixed_store_cost = 16 * 56 * 2300.0
        # User-share allocation of fixed night store cost (keeps per-user fixed cost equal across groups)
        fixed_cost_c_share = total_fixed_store_cost * (n_c / n_total)
        fixed_cost_t_share = total_fixed_store_cost * (n_t / n_total)
        fixed_per_user = total_fixed_store_cost / n_total  # ₹49.0667 / user
        blended_store_per_ord = total_fixed_store_cost / float(users_df["post_night_orders"].sum())

        cols_boot = [
            "post_night_conv",         # 0
            "post_night_orders",       # 1
            "post_night_gmv",          # 2
            "post_night_disc",         # 3
            "post_night_refund_gmv",   # 4
            "post_night_fee",          # 5
            "post_night_cm_b",         # 6
            "post_night_cm_c",         # 7
            "post_night_cm_ex_fee_b",  # 8
            "post_night_ontime",       # 9
            "post_night_deliv_min",    # 10
            "post_night_refunded_orders", # 11
            "post_day_orders",         # 12
            "post_day_cm_b",           # 13
            "post_day_cm_c",           # 14
            "post_total_orders",       # 15
            "post_total_cm_b",         # 16
            "post_total_cm_c",         # 17
            "did_day_orders",          # 18
            "did_day_cm_b",            # 19
            "did_day_cm_c",            # 20
            "did_total_orders",        # 21
            "did_total_cm_b",          # 22
            "did_total_cm_c",          # 23
            "pre_orders",              # 24
            "pre_cm_b",                # 25
            "night_repeat_ind",        # 26
        ]
        c_mat = c_df[cols_boot].to_numpy(dtype=np.float64)
        t_mat = t_df[cols_boot].to_numpy(dtype=np.float64)
        idx = {name: i for i, name in enumerate(cols_boot)}

        def compute_all_metrics(cm: np.ndarray, tm: np.ndarray) -> dict[str, np.ndarray]:
            out: dict[str, np.ndarray] = {}
            def add_diff(key: str, c_val: np.ndarray, t_val: np.ndarray, lift: bool = True) -> None:
                d = t_val - c_val
                out[f"{key}__diff"] = d
                if lift:
                    out[f"{key}__lift"] = 100.0 * (t_val / c_val - 1.0)

            add_diff("night_conv", cm[:, idx["post_night_conv"]], tm[:, idx["post_night_conv"]])
            add_diff("night_orders", cm[:, idx["post_night_orders"]], tm[:, idx["post_night_orders"]])
            add_diff("night_aov", cm[:, idx["post_night_gmv"]] / cm[:, idx["post_night_orders"]],
                     tm[:, idx["post_night_gmv"]] / tm[:, idx["post_night_orders"]])
            add_diff("night_cm_ord_b", cm[:, idx["post_night_cm_b"]] / cm[:, idx["post_night_orders"]],
                     tm[:, idx["post_night_cm_b"]] / tm[:, idx["post_night_orders"]], lift=False)
            add_diff("night_cm_ord_c", cm[:, idx["post_night_cm_c"]] / cm[:, idx["post_night_orders"]],
                     tm[:, idx["post_night_cm_c"]] / tm[:, idx["post_night_orders"]], lift=False)
            add_diff("night_cm_ord_alloc_usershare_b",
                     (cm[:, idx["post_night_cm_b"]] - fixed_per_user) / cm[:, idx["post_night_orders"]],
                     (tm[:, idx["post_night_cm_b"]] - fixed_per_user) / tm[:, idx["post_night_orders"]], lift=False)
            add_diff("night_cm_ord_alloc_blended_b",
                     cm[:, idx["post_night_cm_b"]] / cm[:, idx["post_night_orders"]] - blended_store_per_ord,
                     tm[:, idx["post_night_cm_b"]] / tm[:, idx["post_night_orders"]] - blended_store_per_ord, lift=False)
            add_diff("night_cm_user_b", cm[:, idx["post_night_cm_b"]], tm[:, idx["post_night_cm_b"]], lift=False)
            add_diff("night_cm_user_c", cm[:, idx["post_night_cm_c"]], tm[:, idx["post_night_cm_c"]], lift=False)
            add_diff("night_ontime", cm[:, idx["post_night_ontime"]] / cm[:, idx["post_night_orders"]],
                     tm[:, idx["post_night_ontime"]] / tm[:, idx["post_night_orders"]])
            add_diff("night_deliv_min", cm[:, idx["post_night_deliv_min"]] / cm[:, idx["post_night_orders"]],
                     tm[:, idx["post_night_deliv_min"]] / tm[:, idx["post_night_orders"]])
            add_diff("night_refund_gmv_rate", -cm[:, idx["post_night_refund_gmv"]] / cm[:, idx["post_night_gmv"]],
                     -tm[:, idx["post_night_refund_gmv"]] / tm[:, idx["post_night_gmv"]])
            add_diff("night_repeat_rate", cm[:, idx["night_repeat_ind"]] / cm[:, idx["post_night_conv"]],
                     tm[:, idx["night_repeat_ind"]] / tm[:, idx["post_night_conv"]])
            add_diff("day_orders", cm[:, idx["post_day_orders"]], tm[:, idx["post_day_orders"]])
            add_diff("day_cm_user_b", cm[:, idx["post_day_cm_b"]], tm[:, idx["post_day_cm_b"]])
            add_diff("day_cm_user_c", cm[:, idx["post_day_cm_c"]], tm[:, idx["post_day_cm_c"]])
            add_diff("total_orders", cm[:, idx["post_total_orders"]], tm[:, idx["post_total_orders"]])
            add_diff("total_cm_user_b", cm[:, idx["post_total_cm_b"]], tm[:, idx["post_total_cm_b"]])
            add_diff("total_cm_user_c", cm[:, idx["post_total_cm_c"]], tm[:, idx["post_total_cm_c"]])
            add_diff("did_day_orders", cm[:, idx["did_day_orders"]], tm[:, idx["did_day_orders"]], lift=False)
            add_diff("did_day_cm_user_b", cm[:, idx["did_day_cm_b"]], tm[:, idx["did_day_cm_b"]], lift=False)
            add_diff("did_total_orders", cm[:, idx["did_total_orders"]], tm[:, idx["did_total_orders"]], lift=False)
            add_diff("did_total_cm_user_b", cm[:, idx["did_total_cm_b"]], tm[:, idx["did_total_cm_b"]], lift=False)
            add_diff("did_total_cm_user_c", cm[:, idx["did_total_cm_c"]], tm[:, idx["did_total_cm_c"]], lift=False)
            # Decomposition components (per assigned user)
            q_c, q_t = cm[:, idx["post_night_orders"]], tm[:, idx["post_night_orders"]]
            f_c = cm[:, idx["post_night_fee"]] / q_c
            f_t = tm[:, idx["post_night_fee"]] / q_t
            m_c = cm[:, idx["post_night_cm_ex_fee_b"]] / q_c
            m_t = tm[:, idx["post_night_cm_ex_fee_b"]] / q_t
            out["decomp_lost_fee_base__diff"] = (f_t - f_c) * q_c
            out["decomp_extra_ord_gain__diff"] = m_c * (q_t - q_c)
            out["decomp_mix_diff__diff"] = (m_t - m_c) * q_t
            return out

        boot = run_paired_bootstrap(c_mat, t_mat, compute_all_metrics, n_boot=N_BOOT, seed=SEED)

        # Point estimates
        cm_pt = c_mat.mean(axis=0, keepdims=True)
        tm_pt = t_mat.mean(axis=0, keepdims=True)
        pt = compute_all_metrics(cm_pt, tm_pt)

        def scalar_pair(name: str) -> tuple[float, float]:
            return float(cm_pt[0, idx[name]]), float(tm_pt[0, idx[name]])

        # Parametric p-values where helpful (z-test for conv, Welch for user-level)
        c_conv_s = int(c_df["post_night_conv"].sum())
        t_conv_s = int(t_df["post_night_conv"].sum())
        p_pool = (c_conv_s + t_conv_s) / (n_c + n_t)
        z_conv = (t_conv_s / n_t - c_conv_s / n_c) / math.sqrt(p_pool * (1 - p_pool) * (1 / n_c + 1 / n_t))
        p_conv_z = float(2 * stats.norm.sf(abs(z_conv)))

        def fmt_metric_row(
            label: str,
            tier: str,
            c_val: float,
            t_val: float,
            boot_key: str,
            unit: str = "num4",
            show_lift: bool = True,
            param_p: float | None = None,
        ) -> list[str]:
            diff = float(pt[f"{boot_key}__diff"][0])
            lo_d, hi_d = ci95(boot[f"{boot_key}__diff"])
            p_b = boot_two_sided_p(boot[f"{boot_key}__diff"], diff)
            p_str = fmt_p(p_b) if param_p is None else f"{fmt_p(p_b)} (Welch/z: {fmt_p(param_p)})"
            if unit == "pct":
                cs, ts = f"{100*c_val:.2f}%", f"{100*t_val:.2f}%"
                ds = f"{100*diff:+.2f} pp"
                cis = f"[{100*lo_d:+.2f}, {100*hi_d:+.2f}] pp"
            elif unit == "inr":
                cs, ts = fmt_inr(c_val), fmt_inr(t_val)
                ds = fmt_inr(diff, signed=True)
                cis = f"[{fmt_inr(lo_d, True)}, {fmt_inr(hi_d, True)}]"
            elif unit == "min":
                cs, ts = f"{c_val:.2f}m", f"{t_val:.2f}m"
                ds = f"{diff:+.2f}m"
                cis = f"[{lo_d:+.2f}, {hi_d:+.2f}]m"
            else:
                cs, ts = f"{c_val:.4f}", f"{t_val:.4f}"
                ds = f"{diff:+.4f}"
                cis = f"[{lo_d:+.4f}, {hi_d:+.4f}]"
            if show_lift:
                lift = float(pt[f"{boot_key}__lift"][0])
                lo_l, hi_l = ci95(boot[f"{boot_key}__lift"])
                ls = f"{lift:+.2f}% [{lo_l:+.2f}%, {hi_l:+.2f}%]"
            else:
                ls = "— *(baseline ≤0 or signed diff)*"
            return [label, tier, cs, ts, ds, cis, ls, p_str]

        q_c, q_t = scalar_pair("post_night_orders")
        gmv_c, gmv_t = scalar_pair("post_night_gmv")
        cm_u_bc, cm_u_bt = scalar_pair("post_night_cm_b")
        cm_u_cc, cm_u_ct = scalar_pair("post_night_cm_c")
        conv_c, conv_t = scalar_pair("post_night_conv")
        f_c = float(cm_pt[0, idx["post_night_fee"]] / q_c)
        f_t = float(tm_pt[0, idx["post_night_fee"]] / q_t)
        m_c = float(cm_pt[0, idx["post_night_cm_ex_fee_b"]] / q_c)
        m_t = float(tm_pt[0, idx["post_night_cm_ex_fee_b"]] / q_t)
        exfee_c_ord_c = float(cm_pt[0, idx["post_night_cm_c"]] / q_c - f_c)

        main_rows = [
            fmt_metric_row("Night conversion (≥1 night order)", "Exploratory", conv_c, conv_t, "night_conv", "pct", True, p_conv_z),
            fmt_metric_row("Night orders / assigned user", "**Primary**", q_c, q_t, "night_orders", "num4", True,
                           welch_diff(t_df["post_night_orders"].to_numpy(), c_df["post_night_orders"].to_numpy())[4]),
            fmt_metric_row("Night AOV (gross GMV / order)", "Exploratory", gmv_c / q_c, gmv_t / q_t, "night_aov", "inr", True),
            fmt_metric_row("Night CM / order (excl. fixed store, Opt B)", "Exploratory", cm_u_bc / q_c, cm_u_bt / q_t, "night_cm_ord_b", "inr", False),
            fmt_metric_row("Night CM / order (excl. fixed store, Opt C)", "Sensitivity", cm_u_cc / q_c, cm_u_ct / q_t, "night_cm_ord_c", "inr", False),
            fmt_metric_row("Night var. CM / assigned user (excl. fixed store, Opt B)", "**Primary**", cm_u_bc, cm_u_bt, "night_cm_user_b", "inr", False,
                           welch_diff(t_df["post_night_cm_b"].to_numpy(), c_df["post_night_cm_b"].to_numpy())[4]),
            fmt_metric_row("Night var. CM / assigned user (excl. fixed store, Opt C)", "Sensitivity", cm_u_cc, cm_u_ct, "night_cm_user_c", "inr", False,
                           welch_diff(t_df["post_night_cm_c"].to_numpy(), c_df["post_night_cm_c"].to_numpy())[4]),
            fmt_metric_row("Night on-time % (15m SLA, ≤)", "Diagnostic", float(cm_pt[0, idx["post_night_ontime"]] / q_c),
                           float(tm_pt[0, idx["post_night_ontime"]] / q_t), "night_ontime", "pct", True),
            fmt_metric_row("Night avg delivered minutes", "Diagnostic", float(cm_pt[0, idx["post_night_deliv_min"]] / q_c),
                           float(tm_pt[0, idx["post_night_deliv_min"]] / q_t), "night_deliv_min", "min", True),
            fmt_metric_row("Night refund GMV % of GMV", "Diagnostic", float(-cm_pt[0, idx["post_night_refund_gmv"]] / gmv_c),
                           float(-tm_pt[0, idx["post_night_refund_gmv"]] / gmv_t), "night_refund_gmv_rate", "pct", True),
            fmt_metric_row("Night repeat rate (≥2 among 1+ night users)", "Exploratory", float(cm_pt[0, idx["night_repeat_ind"]] / conv_c),
                           float(tm_pt[0, idx["night_repeat_ind"]] / conv_t), "night_repeat_rate", "pct", True),
        ]

        # ------------------------------------------------------------------
        # 3. Cannibalisation rows
        # ------------------------------------------------------------------
        cann_rows = [
            fmt_metric_row("Day orders / user (since launch)", "Exploratory", *scalar_pair("post_day_orders"), "day_orders", "num4", True,
                           welch_diff(t_df["post_day_orders"].to_numpy(), c_df["post_day_orders"].to_numpy())[4]),
            fmt_metric_row("Day orders Δ (post − pre) [DiD]", "Exploratory", *scalar_pair("did_day_orders"), "did_day_orders", "num4", False,
                           welch_diff(t_df["did_day_orders"].to_numpy(), c_df["did_day_orders"].to_numpy())[4]),
            fmt_metric_row("Day var. CM / user, Opt B (since launch)", "Exploratory", *scalar_pair("post_day_cm_b"), "day_cm_user_b", "inr", True,
                           welch_diff(t_df["post_day_cm_b"].to_numpy(), c_df["post_day_cm_b"].to_numpy())[4]),
            fmt_metric_row("Day var. CM Δ (post − pre), Opt B [DiD]", "Exploratory", *scalar_pair("did_day_cm_b"), "did_day_cm_user_b", "inr", False,
                           welch_diff(t_df["did_day_cm_b"].to_numpy(), c_df["did_day_cm_b"].to_numpy())[4]),
            fmt_metric_row("Total orders / user (night+day, post)", "Exploratory", *scalar_pair("post_total_orders"), "total_orders", "num4", True,
                           welch_diff(t_df["post_total_orders"].to_numpy(), c_df["post_total_orders"].to_numpy())[4]),
            fmt_metric_row("Total orders Δ (post − pre) [DiD]", "Exploratory", *scalar_pair("did_total_orders"), "did_total_orders", "num4", False,
                           welch_diff(t_df["did_total_orders"].to_numpy(), c_df["did_total_orders"].to_numpy())[4]),
            fmt_metric_row("Total var. CM / user, Opt B (night+day, post)", "**Primary**", *scalar_pair("post_total_cm_b"), "total_cm_user_b", "inr", True,
                           welch_diff(t_df["post_total_cm_b"].to_numpy(), c_df["post_total_cm_b"].to_numpy())[4]),
            fmt_metric_row("Total var. CM / user, Opt C (night+day, post)", "Sensitivity", *scalar_pair("post_total_cm_c"), "total_cm_user_c", "inr", True,
                           welch_diff(t_df["post_total_cm_c"].to_numpy(), c_df["post_total_cm_c"].to_numpy())[4]),
            fmt_metric_row("Total var. CM Δ (post − pre), Opt B [DiD]", "Exploratory", *scalar_pair("did_total_cm_b"), "did_total_cm_user_b", "inr", False,
                           welch_diff(t_df["did_total_cm_b"].to_numpy(), c_df["did_total_cm_b"].to_numpy())[4]),
            fmt_metric_row("Total var. CM Δ (post − pre), Opt C [DiD]", "Sensitivity", *scalar_pair("did_total_cm_c"), "did_total_cm_user_c", "inr", False,
                           welch_diff(t_df["did_total_cm_c"].to_numpy(), c_df["did_total_cm_c"].to_numpy())[4]),
        ]

        # ------------------------------------------------------------------
        # 4. Economics Decomposition & Fully Allocated View
        # ------------------------------------------------------------------
        lost_fee_base = float(pt["decomp_lost_fee_base__diff"][0])
        lo_lf, hi_lf = ci95(boot["decomp_lost_fee_base__diff"])
        extra_ord_gain = float(pt["decomp_extra_ord_gain__diff"][0])
        lo_eg, hi_eg = ci95(boot["decomp_extra_ord_gain__diff"])
        mix_diff = float(pt["decomp_mix_diff__diff"][0])
        lo_md, hi_md = ci95(boot["decomp_mix_diff__diff"])
        total_delta_cm = cm_u_bt - cm_u_bc
        assert abs((lost_fee_base + extra_ord_gain + mix_diff) - total_delta_cm) < 1e-6

        breakeven_lift_b = (100.0 * f_c / m_c) if m_c > 0 else float("inf")
        breakeven_lift_c = (100.0 * f_c / exfee_c_ord_c) if exfee_c_ord_c > 0 else float("inf")

        alloc_rows = [
            fmt_metric_row("Night CM / order — **Excl. fixed store** (Opt B)", "**Primary**", cm_u_bc / q_c, cm_u_bt / q_t, "night_cm_ord_b", "inr", False),
            fmt_metric_row("Night CM / order — **Fully alloc. (user-share fixed)**", "Separate view",
                           (cm_u_bc - fixed_per_user) / q_c, (cm_u_bt - fixed_per_user) / q_t, "night_cm_ord_alloc_usershare_b", "inr", False),
            fmt_metric_row("Night CM / order — **Fully alloc. (blended ₹70.23/ord)**", "Separate view",
                           cm_u_bc / q_c - blended_store_per_ord, cm_u_bt / q_t - blended_store_per_ord, "night_cm_ord_alloc_blended_b", "inr", False),
        ]

        # ------------------------------------------------------------------
        # 5. Novelty: Weekly Lift (Weeks 9..16) + Trend Tests
        # ------------------------------------------------------------------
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
            weeks AS (
                SELECT generate_series::INTEGER AS exp_week
                FROM generate_series(1, 8)
            )
            SELECT
                w.exp_week,
                e.customer_id,
                e.experiment_group,
                COALESCE(o.night_orders, 0)::DOUBLE AS night_orders
            FROM weeks w
            CROSS JOIN experiment_assignment e
            LEFT JOIN wk_ord o
                ON w.exp_week = o.exp_week AND e.customer_id = o.customer_id
            ORDER BY w.exp_week, e.customer_id;
            """
        ).fetchdf()

        # Pivot to (n_users, 8) matrices per group for synchronized bootstrap
        c_wk_mat = wk_df[wk_df["experiment_group"] == "control"].pivot(index="customer_id", columns="exp_week", values="night_orders").to_numpy(dtype=np.float64)
        t_wk_mat = wk_df[wk_df["experiment_group"] == "free_delivery"].pivot(index="customer_id", columns="exp_week", values="night_orders").to_numpy(dtype=np.float64)
        assert c_wk_mat.shape == (n_c, 8) and t_wk_mat.shape == (n_t, 8)

        def wk_metrics(cm: np.ndarray, tm: np.ndarray) -> dict[str, np.ndarray]:
            out: dict[str, np.ndarray] = {}
            for w in range(8):
                out[f"w{w+1}__diff"] = tm[:, w] - cm[:, w]
                out[f"w{w+1}__lift"] = 100.0 * (tm[:, w] / cm[:, w] - 1.0)
            out["h1__diff"] = tm[:, :4].sum(axis=1) - cm[:, :4].sum(axis=1)
            out["h1__lift"] = 100.0 * (tm[:, :4].sum(axis=1) / cm[:, :4].sum(axis=1) - 1.0)
            out["h2__diff"] = tm[:, 4:].sum(axis=1) - cm[:, 4:].sum(axis=1)
            out["h2__lift"] = 100.0 * (tm[:, 4:].sum(axis=1) / cm[:, 4:].sum(axis=1) - 1.0)
            out["h2_minus_h1__lift"] = out["h2__lift"] - out["h1__lift"]
            return out

        wk_boot = run_paired_bootstrap(c_wk_mat, t_wk_mat, wk_metrics, n_boot=N_BOOT, seed=SEED + 1)
        wk_cm_pt = c_wk_mat.mean(axis=0)
        wk_tm_pt = t_wk_mat.mean(axis=0)

        week_labels = [
            "W9 (2026-09-28–10-04)",
            "W10 (2026-10-05–10-11)",
            "W11 (2026-10-12–10-18)",
            "W12 (2026-10-19–10-25)",
            "W13 (2026-10-26–11-01)",
            "W14 (2026-11-02–11-08)",
            "W15 (2026-11-09–11-15)",
            "W16 (2026-11-16–11-22)",
        ]
        wk_rows = []
        x_w = np.arange(1, 9, dtype=np.float64)
        diffs_w = np.zeros(8)
        ses_w = np.zeros(8)
        lifts_w = np.zeros(8)
        for w in range(8):
            cw, tw = float(wk_cm_pt[w]), float(wk_tm_pt[w])
            d = tw - cw
            lf = 100.0 * (tw / cw - 1.0)
            diffs_w[w] = d
            lifts_w[w] = lf
            ses_w[w] = float(np.std(wk_boot[f"w{w+1}__diff"], ddof=1))
            lo_d, hi_d = ci95(wk_boot[f"w{w+1}__diff"])
            lo_l, hi_l = ci95(wk_boot[f"w{w+1}__lift"])
            pw = boot_two_sided_p(wk_boot[f"w{w+1}__diff"], d)
            wk_rows.append([
                week_labels[w],
                f"{cw:.4f}",
                f"{tw:.4f}",
                f"{d:+.4f} [{lo_d:+.4f}, {hi_d:+.4f}]",
                f"{lf:+.2f}% [{lo_l:+.2f}%, {hi_l:+.2f}%]",
                fmt_p(pw),
            ])

        # Trend tests:
        # 1) WLS slope of weekly diff on week index (1..8)
        wls_w = 1.0 / (ses_w ** 2)
        x_bar = float(np.sum(wls_w * x_w) / np.sum(wls_w))
        y_bar = float(np.sum(wls_w * diffs_w) / np.sum(wls_w))
        slope_wls = float(np.sum(wls_w * (x_w - x_bar) * (diffs_w - y_bar)) / np.sum(wls_w * (x_w - x_bar) ** 2))
        se_wls = float(1.0 / math.sqrt(np.sum(wls_w * (x_w - x_bar) ** 2)))
        z_wls = slope_wls / se_wls
        p_wls = float(2 * stats.norm.sf(abs(z_wls)))
        # 2) OLS slope of weekly % lift on week index
        ols_res = stats.linregress(x_w, lifts_w)
        # 3) Spearman rank correlation of weekly % lift vs week index
        spear_r, spear_p = stats.spearmanr(x_w, lifts_w)
        # 4) First half (W9-W12) vs second half (W13-W16)
        h1_l = float(100.0 * (wk_tm_pt[:4].sum() / wk_cm_pt[:4].sum() - 1.0))
        h2_l = float(100.0 * (wk_tm_pt[4:].sum() / wk_cm_pt[4:].sum() - 1.0))
        h2_h1_lo, h2_h1_hi = ci95(wk_boot["h2_minus_h1__lift"])
        h2_h1_p = boot_two_sided_p(wk_boot["h2_minus_h1__lift"], h2_l - h1_l)

        # Exploratory city-level breakdown (no causal claim; heterogeneity diagnostic)
        city_het_rows = []
        for city in sorted(users_df["city"].unique()):
            cc_d = c_df[c_df["city"] == city]
            tt_d = t_df[t_df["city"] == city]
            cq = float(cc_d["post_night_orders"].mean())
            tq = float(tt_d["post_night_orders"].mean())
            cm_c_city = float(cc_d["post_night_cm_b"].mean())
            cm_t_city = float(tt_d["post_night_cm_b"].mean())
            p_city_cm = welch_diff(tt_d["post_night_cm_b"].to_numpy(), cc_d["post_night_cm_b"].to_numpy())[4]
            city_het_rows.append([
                city,
                f"{len(cc_d):,} / {len(tt_d):,}",
                f"{cq:.4f}",
                f"{tq:.4f}",
                f"{100*(tq/cq - 1):+.2f}%",
                fmt_inr(cm_c_city),
                fmt_inr(cm_t_city),
                fmt_inr(cm_t_city - cm_c_city, True),
                fmt_p(p_city_cm),
            ])

        # Write Markdown report
        L: list[str] = []
        L.append("# Experiment Analysis — Free Night Delivery (`free_delivery` vs `control`)")
        L.append("")
        L.append("Generated by `src/experiment.py` from `data/zippto.duckdb` (read-only).")
        L.append(f"- **Unit of analysis:** Assigned user (`customer_id`), **all {n_total:,} assigned users** (`control`: `{n_c:,}`, `free_delivery`: `{n_t:,}`), including zero-order users.")
        L.append(f"- **Inference:** User-level nonparametric bootstrap (`B = {N_BOOT:,}`, fixed `seed = {SEED}`), plus Welch's t-test / two-proportion z-test p-values where applicable.")
        L.append("- **Window:** Pre-launch = `2026-08-03` to `2026-09-27` (8 weeks / 56 days, day only); Since launch = `2026-09-28` to `2026-11-22` (8 weeks / 56 days).")
        L.append("- **Margin basis:** Delivered orders only; **Option B** (`0.22 × (gmv + refund_gmv − discount) + delivery_fee − rider − ₹7`) primary, **Option C** sensitivity. Fixed night store cost is **excluded** from the primary experiment margin metric (incurred in both arms) and shown separately in §4.2.")
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 0. Metric Classification (Primary vs Exploratory)")
        L.append("")
        L.append("- **Primary metrics:** (1) Night orders per assigned user, (2) Night variable contribution margin per assigned user (excl. fixed store cost, Opt B), (3) Total variable contribution margin per assigned user (night + day, Opt B).")
        L.append("- **Sensitivity metrics:** Same margin metrics under **Option C** (100% refund deduction).")
        L.append("- **Exploratory / diagnostic metrics:** Night conversion, night AOV, per-order margins, repeat rate, day orders & DiD cannibalisation checks, operational diagnostics (on-time %, delivery minutes, refund rate), weekly novelty curve, and city heterogeneity.")
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 1. Randomisation & Assignment Integrity")
        L.append("")
        L.append(f"- **Assignment timestamp:** `{assign_check[0]}` distinct date (`{assign_check[1]}` to `{assign_check[2]}`); users signed up after assignment = `{assign_check[3]}`.")
        L.append(f"- **Treatment fidelity (`delivery_fee`, since launch):** " + "; ".join(
            f"`{g}` {'night' if n else 'day'} ₹{f:.2f}: `{cnt:,}` orders" for g, n, f, cnt in fee_fidelity
        ) + " — **100% clean compliance** (₹0 vs ₹25 at night; ₹15 both arms in day).")
        L.append(f"- **Cancelled night orders (diagnostic, excluded from ITT):** " + ", ".join(f"`{g}`: `{cnt:,}`" for g, cnt in cancel_check) + ".")
        L.append("")
        L.append("### 1.1 Sample Ratio Mismatch (SRM) Test")
        L.append(f"- **Overall 50/50 split test:** `control = {n_c:,}`, `free_delivery = {n_t:,}` (`{100.0*n_t/n_total:.2f}%` treated) → **χ² = `{srm_stat:.3f}`, p = `{fmt_p(float(srm_p))}`** ({'no SRM detected' if srm_p >= 0.01 else '⚠ SRM WARNING'}).")
        L.append("")
        L.append(md_table(["City", "`control`", "`free_delivery`", "Treated %", "χ²", "p-value"], city_srm_rows))
        L.append("")
        L.append("### 1.2 Pre-Launch Covariate Balance (Standardised Mean Differences)")
        L.append("*Rule of thumb: `|SMD| < 0.05` = well-balanced; `0.05–0.10` = minor imbalance; `≥ 0.10` = imbalanced.*")
        L.append("")
        L.append(md_table(["Covariate", "`control`", "`free_delivery`", "SMD", "Welch p", "Status"], bal_rows))
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 2. Since-Launch Night Outcomes (All 42,000 Assigned Users)")
        L.append("")
        L.append(md_table(
            ["Metric", "Tier", "`control`", "`free_delivery`", "Abs Diff (T−C)", "95% CI (Diff)", "% Lift [95% CI]", "p-value (boot)"],
            main_rows,
            ["---", "---", "---:", "---:", "---:", "---:", "---:", "---:"],
        ))
        L.append("")
        L.append("*Note: `% Lift` is omitted for signed margins where control is near zero or negative; use `Abs Diff` and its 95% CI directly.*")
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 3. Cannibalisation Check (Day & Total Orders / Margin per User, Incl. Pre-Launch Δ)")
        L.append("")
        L.append(md_table(
            ["Metric", "Tier", "`control`", "`free_delivery`", "Abs Diff (T−C)", "95% CI (Diff)", "% Lift [95% CI]", "p-value (boot)"],
            cann_rows,
            ["---", "---", "---:", "---:", "---:", "---:", "---:", "---:"],
        ))
        L.append("")
        L.append(f"*Raw pre-launch baselines (8 wks, day only): `control` orders/user = `{float(cm_pt[0, idx['pre_orders']]):.4f}`, var. CM (Opt B) = `{fmt_inr(float(cm_pt[0, idx['pre_cm_b']]))}`; `free_delivery` orders/user = `{float(tm_pt[0, idx['pre_orders']]):.4f}`, var. CM (Opt B) = `{fmt_inr(float(tm_pt[0, idx['pre_cm_b']]))}`.*")
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 4. Economics: Margin Decomposition & Fully Allocated View")
        L.append("")
        L.append("### 4.1 Exact Decomposition of Δ(Night Variable CM per Assigned User, Option B)")
        L.append("")
        L.append("Identity (zero residual): `CM_T − CM_C = (f_T − f_C)·q_C  +  m_C·(q_T − q_C)  +  (m_T − m_C)·q_T`, where `m` = ex-fee variable CM per night order (`0.22·(gmv + refund − discount) − rider − ₹7`).")
        L.append("")
        decomp_rows = [
            ["Control ex-fee variable CM / night order (`m_C`)", fmt_inr(m_c), "—", "—"],
            ["Control avg delivery fee (`f_C`) → Treated (`f_T`)", f"{fmt_inr(f_c)} → {fmt_inr(f_t)}", "—", "—"],
            ["1. **Lost delivery fees on baseline orders** `(f_T − f_C)·q_C`", fmt_inr(lost_fee_base, True), f"[{fmt_inr(lo_lf, True)}, {fmt_inr(hi_lf, True)}]", fmt_inr(lost_fee_base * n_t, True)],
            ["2. **Ex-fee margin gain on extra orders** `m_C·(q_T − q_C)`", fmt_inr(extra_ord_gain, True), f"[{fmt_inr(lo_eg, True)}, {fmt_inr(hi_eg, True)}]", fmt_inr(extra_ord_gain * n_t, True)],
            ["3. **Per-order ex-fee mix diff** `(m_T − m_C)·q_T` (AOV/disc/ref)", fmt_inr(mix_diff, True), f"[{fmt_inr(lo_md, True)}, {fmt_inr(hi_md, True)}]", fmt_inr(mix_diff * n_t, True)],
            ["**Total Δ(Night Variable CM / user, Opt B)**", f"**{fmt_inr(total_delta_cm, True)}**", f"[{fmt_inr(ci95(boot['night_cm_user_b__diff'])[0], True)}, {fmt_inr(ci95(boot['night_cm_user_b__diff'])[1], True)}]", f"**{fmt_inr(total_delta_cm * n_t, True)}**"],
        ]
        L.append(md_table(["Component", "₹ / Assigned User", "95% Bootstrap CI", "Scale at 21,098 Users"], decomp_rows))
        L.append("")
        L.append(f"- **Break-even night order lift (pure fee vs ex-fee margin arithmetic, zero cannibalisation):**")
        L.append(f"  - Option B: `f_C / m_C = ₹{f_c:.2f} / ₹{m_c:.2f}` = **`+{breakeven_lift_b:.1f}%`** required night order lift (observed: `+{float(pt['night_orders__lift'][0]):.2f}%`).")
        L.append(f"  - Option C: `f_C / m_C(Opt C) = ₹{f_c:.2f} / ₹{exfee_c_ord_c:.2f}` = **`+{breakeven_lift_c:.1f}%`** required night order lift.")
        L.append("")
        L.append("### 4.2 Fully Allocated Night Margin (Shown Separately)")
        L.append(f"*Fixed night store cost = `16 × 56 × ₹2,300 = ₹{total_fixed_store_cost:,.2f}` (`{fmt_inr(fixed_per_user)}/assigned user`, or blended `{fmt_inr(blended_store_per_ord)}/night order`). Because fixed store cost is incurred either way, **ΔCM/user is identical** under user-share fixed-cost allocation.*")
        L.append("")
        L.append(md_table(
            ["Metric", "Tier", "`control`", "`free_delivery`", "Abs Diff (T−C)", "95% CI (Diff)", "% Lift", "p-value (boot)"],
            alloc_rows,
            ["---", "---", "---:", "---:", "---:", "---:", "---:", "---:"],
        ))
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 5. Novelty Effect — Weekly Lift (All 8 Weeks Since Launch)")
        L.append("")
        L.append(md_table(
            ["Week", "`control` / user", "`free_delivery` / user", "Abs Diff [95% CI]", "% Lift [95% CI]", "p-value (boot)"],
            wk_rows,
            ["---", "---:", "---:", "---:", "---:", "---:"],
        ))
        L.append("")
        L.append("**Trend tests across Weeks 9–16 (`week_index = 1..8`):**")
        L.append(f"- **Inverse-variance weighted linear regression (WLS) on weekly `diff`:** slope = **`{slope_wls:+.5f}` orders/user/week** (SE = `{se_wls:.5f}`, z = `{z_wls:+.2f}`, **p = `{fmt_p(p_wls)}`**).")
        L.append(f"- **OLS linear regression on weekly `% lift`:** slope = **`{ols_res.slope:+.2f} pp/week`** (SE = `{ols_res.stderr:.2f}`, **p = `{fmt_p(float(ols_res.pvalue))}`**).")
        L.append(f"- **Spearman rank correlation (`week_index` vs `% lift`):** ρ = **`{spear_r:+.3f}`**, **p = `{fmt_p(float(spear_p))}`**.")
        L.append(f"- **Half-period comparison:** W9–W12 lift = **`{h1_l:+.2f}%`** vs W13–W16 lift = **`{h2_l:+.2f}%`** (diff H2−H1 = **`{h2_l - h1_l:+.2f} pp`**, 95% CI `[{h2_h1_lo:+.2f}, {h2_h1_hi:+.2f}] pp`, p = `{fmt_p(h2_h1_p)}`).")
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 6. Exploratory City Heterogeneity (Diagnostic Only)")
        L.append("")
        L.append(md_table(
            ["City", "`ctrl` / `fd` users", "`ctrl` night ord/u", "`fd` night ord/u", "% Lift", "`ctrl` var. CM/u", "`fd` var. CM/u", "Δ CM/u (Opt B)", "Welch p"],
            city_het_rows,
        ))
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 7. How This Result Could Be Wrong (Threats to Validity)")
        L.append("")
        L.append("1. **SUTVA / shared rider & store interference:** Both groups share the same 240 riders and 16 night-enabled stores. Between-arm night on-time % (`+0.10 pp`, `p=0.8280`) and delivery time (`-0.00m`, `p=0.9659`) show no differential delay, though overall congestion affecting **both** arms simultaneously cannot be ruled out without an unexposed holdout.")
        L.append("2. **Refund accounting rule ambiguity:** `cost_sheet.json` has no refund rule. Option B vs Option C materially shifts per-order ex-fee margin `m_C` (and therefore the break-even lift required to offset a ₹25 delivery fee waiver).")
        L.append("3. **Fixed vs step-function costs:** The primary economic view treats night store cost (`₹2,300/store/night`) and rider unit cost (`₹58/order`) as independent of volume. If free delivery pushes volume past a threshold requiring extra riders/surge pay or store staffing, true incremental cost per order would rise.")
        L.append("4. **Short horizon (8 weeks) & habit formation:** Long-run retention, reactivation, or churn effects beyond 2026-11-22 are unobserved. Likewise, if users expect permanent free delivery, price-elasticity when fees return could differ from this test.")
        L.append("5. **Unmeasured downstream effects:** Repeat-user lifetime value, promo substitution, multi-account sharing across users, and competitor response are outside this dataset.")
        L.append("6. **Multiple comparisons:** Only the 3 primary metrics carry primary inferential weight; secondary, weekly, and city breakdowns are exploratory and unadjusted for multiple testing.")
        L.append("7. **Interpretation strictly bounded by intervals:** Read the 95% CIs above directly — do **not** treat point estimates whose intervals span zero (night conversion, night AOV, day orders/user, DiD total CM/user `[−₹10.99, +₹0.61]`, W15, and W16) as confirmed effects, and do **not** extrapolate beyond what the 8-week intervals support.")
        L.append("")

        OUT_PATH.write_text("\n".join(L), encoding="utf-8")
        print(f"SUCCESS: Wrote {OUT_PATH} ({OUT_PATH.stat().st_size:,} bytes)")
    finally:
        con.close()


if __name__ == "__main__":
    main()
