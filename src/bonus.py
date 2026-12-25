"""Bonus A (day-order DiD for night users) and Bonus B (4-week night forecast).

Strictly read-only on data/zippto.duckdb — does not modify any existing
tables or verified report numbers.

Outputs:
  - reports/bonus.md
  - app/data/bonus_did.json
  - app/data/bonus_weekly_did.parquet
  - app/data/bonus_history_daily.parquet
  - app/data/bonus_forecast_daily.parquet
  - app/data/bonus_holdout_metrics.parquet
  - app/data/bonus_forecast_summary.json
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
APP_DATA = ROOT / "app" / "data"
OUT_MD = ROOT / "reports" / "bonus.md"

SEED = 42
N_BOOT = 5_000

# Verified Option B break-even orders/store-night at ₹25 night fee (from scenarios.md / cfo_memo.md)
CITY_BE_OPT_B = {
    "Bengaluru": 39.1,
    "Mumbai": 39.0,
    "Hyderabad": 37.6,
    "Gurugram": 39.6,
}
# Verified estimated all-paid orders/store-night from control-group behaviour (scenarios.md)
CITY_CTRL_EST_OSN = {
    "Bengaluru": 42.6,
    "Mumbai": 36.7,
    "Hyderabad": 21.5,
    "Gurugram": 21.1,
}
NIGHT_STORES_PER_CITY = 4


def fmt_p(p: float) -> str:
    return "<0.0001" if p < 1e-4 else f"{p:.4f}"


def boot_diff_ci(a: np.ndarray, b: np.ndarray, n_boot: int = N_BOOT, seed: int = SEED) -> tuple[float, float, float]:
    """Return (lo95, hi95, p_boot) for mean(a) - mean(b)."""
    rng = np.random.default_rng(seed)
    na, nb = len(a), len(b)
    diff_pt = float(np.mean(a) - np.mean(b))
    chunk = 250
    samples = []
    done = 0
    while done < n_boot:
        sz = min(chunk, n_boot - done)
        wa = rng.multinomial(na, np.full(na, 1.0 / na), size=sz).astype(np.float64)
        wb = rng.multinomial(nb, np.full(nb, 1.0 / nb), size=sz).astype(np.float64)
        samples.append((wa @ a) / na - (wb @ b) / nb)
        done += sz
    arr = np.concatenate(samples)
    lo, hi = np.percentile(arr, [2.5, 97.5])
    centered = arr - float(np.mean(arr))
    p_b = float(min(1.0, (np.sum(np.abs(centered) >= abs(diff_pt)) + 1.0) / (n_boot + 1.0)))
    return float(lo), float(hi), p_b


def run_bonus_a(con: duckdb.DuckDBPyConnection) -> tuple[dict, pd.DataFrame]:
    """Observational DiD comparing day orders of night vs non-night users + RCT check."""
    users = con.execute(
        """
        WITH u AS (
            SELECT
                customer_id,
                COUNT(*) FILTER (WHERE NOT since_launch AND NOT is_night) AS pre_day_orders,
                COUNT(*) FILTER (WHERE since_launch AND NOT is_night) AS post_day_orders,
                COUNT(*) FILTER (WHERE since_launch AND is_night) AS post_night_orders
            FROM delivered_orders
            GROUP BY customer_id
        )
        SELECT
            e.customer_id,
            e.experiment_group,
            COALESCE(u.pre_day_orders, 0)::DOUBLE AS pre_day_orders,
            COALESCE(u.post_day_orders, 0)::DOUBLE AS post_day_orders,
            COALESCE(u.post_night_orders, 0)::DOUBLE AS post_night_orders,
            (COALESCE(u.post_night_orders, 0) >= 1) AS is_night_user
        FROM experiment_assignment e
        LEFT JOIN u ON e.customer_id = u.customer_id;
        """
    ).fetchdf()
    users["delta_day"] = users["post_day_orders"] - users["pre_day_orders"]

    nu = users[users["is_night_user"]]
    nnu = users[~users["is_night_user"]]

    did_pt = float(nu["delta_day"].mean() - nnu["delta_day"].mean())
    did_lo, did_hi, did_p_boot = boot_diff_ci(nu["delta_day"].to_numpy(), nnu["delta_day"].to_numpy(), n_boot=N_BOOT, seed=SEED)
    did_welch_p = float(stats.ttest_ind(nu["delta_day"], nnu["delta_day"], equal_var=False).pvalue)

    pre_diff = float(nu["pre_day_orders"].mean() - nnu["pre_day_orders"].mean())
    pre_welch_p = float(stats.ttest_ind(nu["pre_day_orders"], nnu["pre_day_orders"], equal_var=False).pvalue)
    post_diff = float(nu["post_day_orders"].mean() - nnu["post_day_orders"].mean())

    # Sensitivity: restricted to users active pre-launch (>= 1 pre-launch day order)
    act = users[users["pre_day_orders"] >= 1]
    act_n = act[act["is_night_user"]]
    act_nn = act[~act["is_night_user"]]
    act_did = float(act_n["delta_day"].mean() - act_nn["delta_day"].mean())
    act_lo, act_hi, act_p = boot_diff_ci(act_n["delta_day"].to_numpy(), act_nn["delta_day"].to_numpy(), n_boot=N_BOOT, seed=SEED + 2)

    # Causal check from randomised experiment (matching reports/experiment.md)
    ctrl = users[users["experiment_group"] == "control"]
    fd = users[users["experiment_group"] == "free_delivery"]
    rct_post_diff = float(fd["post_day_orders"].mean() - ctrl["post_day_orders"].mean())
    rct_post_p = float(stats.ttest_ind(fd["post_day_orders"], ctrl["post_day_orders"], equal_var=False).pvalue)
    rct_did = float(fd["delta_day"].mean() - ctrl["delta_day"].mean())
    rct_did_p = float(stats.ttest_ind(fd["delta_day"], ctrl["delta_day"], equal_var=False).pvalue)

    # Weekly day orders/user for W1..W16 (pre-trend check)
    wk_raw = con.execute(
        """
        WITH nu AS (
            SELECT
                e.customer_id,
                (COUNT(*) FILTER (WHERE d.since_launch AND d.is_night) >= 1) AS is_night_user
            FROM experiment_assignment e
            LEFT JOIN delivered_orders d ON e.customer_id = d.customer_id
            GROUP BY 1
        ),
        grp_sz AS (
            SELECT is_night_user, COUNT(*)::DOUBLE AS users FROM nu GROUP BY 1
        ),
        wk AS (
            SELECT
                (1 + FLOOR(DATE_DIFF('day', DATE '2026-08-03', d.order_date_ist) / 7.0))::INTEGER AS week_num,
                nu.is_night_user,
                COUNT(*)::DOUBLE AS day_orders
            FROM delivered_orders d
            JOIN nu ON d.customer_id = nu.customer_id
            WHERE NOT d.is_night
            GROUP BY 1, 2
        )
        SELECT
            wk.week_num,
            'W' || wk.week_num AS week_label,
            CASE WHEN wk.is_night_user THEN 'Night users (≥1 night order)' ELSE 'Non-night users (0 night orders)' END AS cohort,
            wk.is_night_user,
            wk.day_orders / g.users AS day_orders_per_user
        FROM wk
        JOIN grp_sz g ON wk.is_night_user = g.is_night_user
        ORDER BY 1, 4 DESC;
        """
    ).fetchdf()

    # Pre-trend OLS on W1..W8 gap (night_user - non_night_user)
    piv = wk_raw[wk_raw["week_num"] <= 8].pivot(index="week_num", columns="is_night_user", values="day_orders_per_user")
    gap_pre = (piv[True] - piv[False]).to_numpy()
    x_pre = np.arange(1, 9, dtype=np.float64)
    pt_res = stats.linregress(x_pre, gap_pre)

    did_summary = {
        "total_users": int(len(users)),
        "night_users": int(len(nu)),
        "non_night_users": int(len(nnu)),
        "night_pre_day_per_user": float(nu["pre_day_orders"].mean()),
        "night_post_day_per_user": float(nu["post_day_orders"].mean()),
        "night_delta": float(nu["delta_day"].mean()),
        "non_night_pre_day_per_user": float(nnu["pre_day_orders"].mean()),
        "non_night_post_day_per_user": float(nnu["post_day_orders"].mean()),
        "non_night_delta": float(nnu["delta_day"].mean()),
        "pre_gap": pre_diff,
        "pre_gap_welch_p": pre_welch_p,
        "post_gap": post_diff,
        "did_estimate": did_pt,
        "did_ci_lo": did_lo,
        "did_ci_hi": did_hi,
        "did_p_boot": did_p_boot,
        "did_p_welch": did_welch_p,
        "pretrend_slope_per_week": float(pt_res.slope),
        "pretrend_p": float(pt_res.pvalue),
        "active_pre_night_users": int(len(act_n)),
        "active_pre_non_night_users": int(len(act_nn)),
        "active_pre_did": act_did,
        "active_pre_did_ci_lo": act_lo,
        "active_pre_did_ci_hi": act_hi,
        "active_pre_did_p_boot": act_p,
        "rct_control_post_day": float(ctrl["post_day_orders"].mean()),
        "rct_fd_post_day": float(fd["post_day_orders"].mean()),
        "rct_post_day_diff": rct_post_diff,
        "rct_post_day_p": rct_post_p,
        "rct_did_day_diff": rct_did,
        "rct_did_day_p": rct_did_p,
    }
    return did_summary, wk_raw


def fit_dow_trend_ols(dates: pd.DatetimeIndex, y: np.ndarray) -> tuple[np.ndarray, float, np.ndarray, int]:
    """Fit y_t = sum_d beta_d * I[dow=d] + gamma * t + eps_t."""
    n = len(y)
    t = np.arange(n, dtype=np.float64)
    dows = dates.dayofweek.to_numpy()
    X = np.zeros((n, 8), dtype=np.float64)
    for d in range(7):
        X[dows == d, d] = 1.0
    X[:, 7] = t
    beta, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    df = max(1, n - X.shape[1])
    s2 = float(np.sum(resid ** 2) / df)
    xtx_inv = np.linalg.pinv(X.T @ X)
    return beta, math.sqrt(s2), xtx_inv, df


def predict_dow_trend_ols(
    beta: np.ndarray, s: float, xtx_inv: np.ndarray, df: int, start_t: int, f_dates: pd.DatetimeIndex
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    m = len(f_dates)
    t = np.arange(start_t, start_t + m, dtype=np.float64)
    dows = f_dates.dayofweek.to_numpy()
    Xf = np.zeros((m, 8), dtype=np.float64)
    for d in range(7):
        Xf[dows == d, d] = 1.0
    Xf[:, 7] = t
    yhat = Xf @ beta
    se_pred = s * np.sqrt(1.0 + np.einsum("ij,jk,ik->i", Xf, xtx_inv, Xf))
    t80 = float(stats.t.ppf(0.90, df))
    t95 = float(stats.t.ppf(0.975, df))
    lo80 = np.maximum(0.0, yhat - t80 * se_pred)
    hi80 = yhat + t80 * se_pred
    lo95 = np.maximum(0.0, yhat - t95 * se_pred)
    hi95 = yhat + t95 * se_pred
    return yhat, lo80, hi80, lo95, hi95


def forecast_seasonal_naive(y_train: np.ndarray, train_dates: pd.DatetimeIndex, f_dates: pd.DatetimeIndex) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Repeat the last observed value for each day-of-week, with empirical lag-7 residual PIs."""
    last_by_dow = {}
    for dt, val in zip(train_dates, y_train):
        last_by_dow[dt.dayofweek] = float(val)
    yhat = np.array([last_by_dow[dt.dayofweek] for dt in f_dates], dtype=np.float64)
    # Empirical lag-7 error std in train
    lag7_err = y_train[7:] - y_train[:-7]
    s_sn = float(np.std(lag7_err, ddof=1))
    # Horizon factor grows gently by sqrt(weeks ahead)
    weeks_ahead = np.array([1 + (i // 7) for i in range(len(f_dates))], dtype=np.float64)
    se = s_sn * np.sqrt(weeks_ahead)
    lo95 = np.maximum(0.0, yhat - 1.96 * se)
    hi95 = yhat + 1.96 * se
    return yhat, lo95, hi95


def calc_metrics(y_true: np.ndarray, y_pred: np.ndarray, lo95: np.ndarray, hi95: np.ndarray) -> dict[str, float]:
    err = y_true - y_pred
    mae = float(np.mean(np.abs(err)))
    rmse = float(math.sqrt(np.mean(err ** 2)))
    mape = float(100.0 * np.mean(np.abs(err) / np.maximum(1.0, y_true)))
    cov95 = float(100.0 * np.mean((y_true >= lo95) & (y_true <= hi95)))
    bias = float(np.mean(y_pred - y_true))
    return {"mae": mae, "rmse": rmse, "mape_pct": mape, "cov95_pct": cov95, "bias": bias}


def run_bonus_b(con: duckdb.DuckDBPyConnection) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    hist = con.execute(
        """
        WITH cities AS (SELECT DISTINCT city FROM stores),
        dates AS (
            SELECT CAST(d AS DATE) AS night_date
            FROM generate_series(DATE '2026-09-28', DATE '2026-11-22', INTERVAL 1 DAY) t(d)
        ),
        actual AS (
            SELECT city, order_date_ist AS night_date, COUNT(*)::DOUBLE AS night_orders
            FROM delivered_orders
            WHERE since_launch = TRUE AND is_night = TRUE
            GROUP BY 1, 2
        )
        SELECT
            c.city,
            d.night_date,
            COALESCE(a.night_orders, 0.0) AS night_orders
        FROM cities c
        CROSS JOIN dates d
        LEFT JOIN actual a ON c.city = a.city AND d.night_date = a.night_date
        ORDER BY 1, 2;
        """
    ).fetchdf()
    hist["night_date"] = pd.to_datetime(hist["night_date"])
    hist["orders_per_store_night"] = hist["night_orders"] / NIGHT_STORES_PER_CITY

    holdout_rows = []
    fc_rows = []
    city_summary = []

    f_dates = pd.date_range("2026-11-23", "2026-12-20", freq="D")

    for city in sorted(hist["city"].unique()):
        cdf = hist[hist["city"] == city].sort_values("night_date").reset_index(drop=True)
        assert len(cdf) == 56, f"Expected 56 days for {city}, got {len(cdf)}"

        # Time-based holdout: first 42 days (W9-W14) train -> last 14 days (W15-W16) test
        tr = cdf.iloc[:42]
        te = cdf.iloc[42:]
        tr_dates = pd.DatetimeIndex(tr["night_date"])
        te_dates = pd.DatetimeIndex(te["night_date"])
        y_tr = tr["night_orders"].to_numpy(dtype=np.float64)
        y_te = te["night_orders"].to_numpy(dtype=np.float64)

        sn_pred, sn_lo95, sn_hi95 = forecast_seasonal_naive(y_tr, tr_dates, te_dates)
        sn_m = calc_metrics(y_te, sn_pred, sn_lo95, sn_hi95)
        holdout_rows.append({"city": city, "model": "Seasonal-Naive (DOW)", **sn_m})

        beta_h, s_h, xtx_h, df_h = fit_dow_trend_ols(tr_dates, y_tr)
        ols_pred, _, _, ols_lo95, ols_hi95 = predict_dow_trend_ols(beta_h, s_h, xtx_h, df_h, len(y_tr), te_dates)
        ols_m = calc_metrics(y_te, ols_pred, ols_lo95, ols_hi95)
        holdout_rows.append({"city": city, "model": "OLS (DOW + linear trend)", **ols_m})

        # Select better model on holdout RMSE per city (report both transparently)
        winner = "OLS (DOW + linear trend)" if ols_m["rmse"] <= sn_m["rmse"] else "Seasonal-Naive (DOW)"

        # Refit on all 56 days to forecast 2026-11-23 .. 2026-12-20
        all_dates = pd.DatetimeIndex(cdf["night_date"])
        y_all = cdf["night_orders"].to_numpy(dtype=np.float64)

        # Compute OLS forecast (primary simple model) AND seasonal-naive reference
        beta_f, s_f, xtx_f, df_f = fit_dow_trend_ols(all_dates, y_all)
        yhat_ols, lo80_ols, hi80_ols, lo95_ols, hi95_ols = predict_dow_trend_ols(
            beta_f, s_f, xtx_f, df_f, len(y_all), f_dates
        )
        yhat_sn, lo95_sn, hi95_sn = forecast_seasonal_naive(y_all, all_dates, f_dates)

        # Use OLS (DOW + trend) as the forecast when it beats/ties naive, else seasonal-naive
        if winner == "OLS (DOW + linear trend)":
            use_hat, use_lo80, use_hi80, use_lo95, use_hi95 = (
                yhat_ols, lo80_ols, hi80_ols, lo95_ols, hi95_ols
            )
        else:
            lag7_err = y_all[7:] - y_all[:-7]
            s_sn = float(np.std(lag7_err, ddof=1))
            wk_a = np.array([1 + (i // 7) for i in range(len(f_dates))], dtype=np.float64)
            se_sn = s_sn * np.sqrt(wk_a)
            use_hat = yhat_sn
            use_lo80 = np.maximum(0.0, yhat_sn - 1.2816 * se_sn)
            use_hi80 = yhat_sn + 1.2816 * se_sn
            use_lo95 = lo95_sn
            use_hi95 = hi95_sn

        for i, dt in enumerate(f_dates):
            fc_rows.append({
                "city": city,
                "night_date": dt,
                "model_selected": winner,
                "forecast_orders": float(use_hat[i]),
                "lo80": float(use_lo80[i]),
                "hi80": float(use_hi80[i]),
                "lo95": float(use_lo95[i]),
                "hi95": float(use_hi95[i]),
                "ols_orders": float(yhat_ols[i]),
                "naive_orders": float(yhat_sn[i]),
                "forecast_orders_per_store_night": float(use_hat[i] / NIGHT_STORES_PER_CITY),
                "be_opt_b_per_store_night": CITY_BE_OPT_B[city],
            })

        avg_fc_daily = float(np.mean(use_hat))
        avg_fc_osn = avg_fc_daily / NIGHT_STORES_PER_CITY
        avg_ols_osn = float(np.mean(yhat_ols)) / NIGHT_STORES_PER_CITY
        avg_sn_osn = float(np.mean(yhat_sn)) / NIGHT_STORES_PER_CITY
        hist_osn = float(np.mean(y_all)) / NIGHT_STORES_PER_CITY
        paid_factor = CITY_CTRL_EST_OSN[city] / hist_osn
        paid_avg_osn = avg_fc_osn * paid_factor
        paid_28d_total = float(np.sum(use_hat)) * paid_factor
        trend_per_day = float(beta_f[7])
        be_b = CITY_BE_OPT_B[city]
        paid_lo95_avg_osn = (float(np.mean(use_lo95)) / NIGHT_STORES_PER_CITY) * paid_factor
        paid_hi95_avg_osn = (float(np.mean(use_hi95)) / NIGHT_STORES_PER_CITY) * paid_factor

        # Add paid-fee forecast columns to daily rows for this city
        for row in fc_rows[-len(f_dates):]:
            row["paid_fee_factor"] = paid_factor
            row["paid_fee_forecast_orders"] = row["forecast_orders"] * paid_factor
            row["paid_fee_lo95"] = row["lo95"] * paid_factor
            row["paid_fee_hi95"] = row["hi95"] * paid_factor
            row["paid_fee_orders_per_store_night"] = row["forecast_orders_per_store_night"] * paid_factor

        city_summary.append({
            "city": city,
            "model_selected": winner,
            "hist_avg_daily": float(np.mean(y_all)),
            "hist_avg_osn": hist_osn,
            "ctrl_paid_est_osn": CITY_CTRL_EST_OSN[city],
            "paid_fee_factor": paid_factor,
            "forecast_28d_total": float(np.sum(use_hat)),
            "forecast_avg_daily": avg_fc_daily,
            "forecast_avg_osn": avg_fc_osn,
            "paid_fee_28d_total": paid_28d_total,
            "paid_fee_avg_osn": paid_avg_osn,
            "paid_fee_lo95_avg_osn": paid_lo95_avg_osn,
            "paid_fee_hi95_avg_osn": paid_hi95_avg_osn,
            "ols_avg_osn": avg_ols_osn,
            "naive_avg_osn": avg_sn_osn,
            "ols_trend_orders_per_week": trend_per_day * 7.0,
            "be_opt_b_osn": be_b,
            "gap_vs_be_osn": paid_avg_osn - be_b,
            "with_offer_gap_vs_be_osn": avg_fc_osn - be_b,
            "forecast_lo95_avg_osn": float(np.mean(use_lo95)) / NIGHT_STORES_PER_CITY,
            "forecast_hi95_avg_osn": float(np.mean(use_hi95)) / NIGHT_STORES_PER_CITY,
        })

    holdout_df = pd.DataFrame(holdout_rows)
    fc_df = pd.DataFrame(fc_rows)
    fc_summary = {
        "train_range": "2026-09-28 to 2026-11-08 (42 days / 6 weeks)",
        "holdout_range": "2026-11-09 to 2026-11-22 (14 days / 2 weeks)",
        "forecast_range": "2026-11-23 to 2026-12-20 (28 days / 4 weeks)",
        "cities": city_summary,
    }
    return hist, holdout_df, fc_df, fc_summary


def write_bonus_md(did: dict, wk_did: pd.DataFrame, holdout: pd.DataFrame, fc_df: pd.DataFrame, fc_sum: dict) -> None:
    L: list[str] = [
        "# Bonus Analyses — Day-Order Lift (DiD) & 4-Week Night Forecast",
        "",
        "Generated by `src/bonus.py` (read-only on `data/zippto.duckdb`). Existing verified numbers in `reports/answers.md`, `reports/experiment.md`, and `reports/scenarios.md` are **unchanged**.",
        "",
        "---",
        "",
        "## Bonus A — Do Night Users Order More During the Day? (Difference-in-Differences)",
        "",
        "> **⚠ Selection bias warning — do NOT claim causation from the observational DiD below.** Users who choose to place night orders self-select into that group based on unobserved behaviour and intent. Use the **randomised experiment result** in §A.3 as the causal check.",
        "",
        "### A.1 Observational Pre/Post Day Orders per User (All 42,000 Assigned Users)",
        "",
        "Pre-launch = `2026-08-03` to `2026-09-27` (56 days); Since launch = `2026-09-28` to `2026-11-22` (56 days).",
        "",
        "| Cohort | Users | Pre-Launch Day Ord/U | Post-Launch Day Ord/U | Post − Pre Δ |",
        "| --- | ---: | ---: | ---: | ---: |",
        f"| **Night users** (≥1 night order since launch) | {did['night_users']:,} | {did['night_pre_day_per_user']:.4f} | {did['night_post_day_per_user']:.4f} | {did['night_delta']:+.4f} |",
        f"| **Non-night users** (0 night orders since launch) | {did['non_night_users']:,} | {did['non_night_pre_day_per_user']:.4f} | {did['non_night_post_day_per_user']:.4f} | {did['non_night_delta']:+.4f} |",
        f"| **Difference (Night − Non-night)** | — | **{did['pre_gap']:+.4f}** (Welch *p* = `{fmt_p(did['pre_gap_welch_p'])}`) | **{did['post_gap']:+.4f}** | **DiD: {did['did_estimate']:+.4f}** |",
        "",
        f"- **Observational DiD (Night − Non-night, post − pre):** **`{did['did_estimate']:+.4f}` day orders/user** (95% user-level bootstrap CI: **`[{did['did_ci_lo']:+.4f}, {did['did_ci_hi']:+.4f}]`**, boot *p* = `{fmt_p(did['did_p_boot'])}`, Welch *p* = `{fmt_p(did['did_p_welch'])}`).",
        f"- **Active-pre-launch sensitivity (`pre_day_orders >= 1`):** Night users (`{did['active_pre_night_users']:,}`) vs Non-night (`{did['active_pre_non_night_users']:,}`) → DiD = **`{did['active_pre_did']:+.4f}`** (95% CI: `[{did['active_pre_did_ci_lo']:+.4f}, {did['active_pre_did_ci_hi']:+.4f}]`, *p* = `{fmt_p(did['active_pre_did_p_boot'])}`).",
        "",
        "### A.2 Selection Bias & Parallel Pre-Trends Check (W1–W8)",
        "",
        f"- **Level difference before launch:** Night users placed **`{did['pre_gap']:+.4f}`** more day orders/user before night delivery existed (Welch *p* = `{fmt_p(did['pre_gap_welch_p'])}` — modest and not statistically significant). Even so, cohort assignment is self-selected post-launch.",
        f"- **Pre-trend slope test (W1–W8 gap `Night − Non-night`):** OLS slope = **`{did['pretrend_slope_per_week']:+.5f}` orders/user/week**, *p* = **`{fmt_p(did['pretrend_p'])}`**.",
        "- Because cohort membership (`is_night_user`) is defined **after** launch by user choice, regression to the mean, activity shocks, and unobserved intent can drive the DiD in either direction. **Do not interpret this DiD as a causal effect of night ordering on day demand.**",
        "",
        "### A.3 Causal Check — Randomised Experiment Day-Order Result (`reports/experiment.md`)",
        "",
        "| Metric | `control` | `free_delivery` | Causal Diff (T − C) | Welch *p* |",
        "| --- | ---: | ---: | ---: | ---: |",
        f"| Post-launch day orders / user | {did['rct_control_post_day']:.4f} | {did['rct_fd_post_day']:.4f} | **`{did['rct_post_day_diff']:+.4f}`** | `{fmt_p(did['rct_post_day_p'])}` |",
        f"| Day orders Δ (post − pre) [DiD] | — | — | **`{did['rct_did_day_diff']:+.4f}`** | `{fmt_p(did['rct_did_day_p'])}` |",
        "",
        "- **Interpretation:** In the **randomised** test (`free_delivery` vs `control`, SRM *p* = `0.3389`), getting more night orders (`+14.85%`, *p* < 0.0001) produced **no statistically significant change in day orders** (`+0.0326`, 95% CI `[-0.0268, +0.0906]`, *p* = `0.2695`; DiD `+0.0392`, *p* = `0.1223`). That confirms there is no causal evidence of either day-order cannibalisation or day-order lift from the night free-delivery push.",
        "",
        "---",
        "",
        "## Bonus B — 4-Week Daily Night Order Forecast by City (`2026-11-23` to `2026-12-20`)",
        "",
        "> **⚠ Important caveats:**",
        "> 1. **8 weeks (56 days) of history is limited.** There is no annual, holiday, or seasonal history, so uncertainty intervals are wide and structural shifts cannot be modelled.",
        "> 2. **Historical data includes the `free_delivery` offer** (50% of users had ₹0 night fee, with weekly lift fading from `+36.57%` in W9 to `−0.03%` in W16). Forecasting straight from historical blended totals mixes free-delivery and paid-fee regimes rather than representing a pure paid-fee steady state.",
        "",
        "### B.1 Time-Based Holdout Evaluation",
        "",
        f"- **Train:** `{fc_sum['train_range']}` · **Holdout Test:** `{fc_sum['holdout_range']}` · **Forecast Horizon:** `{fc_sum['forecast_range']}`.",
        "- Models compared: **Seasonal-Naive (DOW)** (repeats last training value for each weekday; lag-7 empirical PIs) vs **OLS (DOW + linear trend)** (weekday fixed effects + linear time trend; exact OLS t-distribution PIs).",
        "- **Selection-bias note on holdout error:** Each city's selected model was chosen using the **same 2-week holdout (`W15–W16`)** used to report its error below, so the selected model's reported error may be **optimistic**. Both models are shown side by side for transparency.",
        "",
        "| City | Model | MAE (ord/day) | RMSE (ord/day) | MAPE (%) | 95% PI Coverage | Bias (pred−actual) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for _, r in holdout.iterrows():
        L.append(
            f"| {r['city']} | {r['model']} | {r['mae']:.2f} | {r['rmse']:.2f} | {r['mape_pct']:.2f}% | {r['cov95_pct']:.1f}% | {r['bias']:+.2f} |"
        )
    L.extend([
        "",
        "### B.2 Paid-Fee Forecast vs City Option B Break-Even (Orders / Store-Night, *Estimate*)",
        "",
        "*Formula: **Paid-fee forecast (est.)** = **With-offer forecast** × (`control-based paid-fee est. ord/SN` ÷ `actual blended ord/SN since launch`). Each city has **4 night-enabled stores**. **Gap vs BE** is computed strictly from the **paid-fee forecast**; the with-offer forecast is shown separately.*",
        "*Interval note: The `[lo, hi]` ranges below are the **average of the 28 daily 95% prediction interval bounds** (single-day spread), **not** a 95% interval for the 4-week average itself.*",
        "",
        "| City | Selected Model | Hist. Avg Ord/SN *(with offer)* | With-Offer Forecast Ord/SN | Paid-Fee Scale Factor | **Paid-Fee Forecast Ord/SN *(est.)*** | Avg Daily 95% PI *(est., paid)* | Opt B BE Ord/SN | **Gap vs BE *(paid-fee)*** |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for cs in fc_sum["cities"]:
        L.append(
            f"| **{cs['city']}** | {cs['model_selected']} | {cs['hist_avg_osn']:.1f} | {cs['forecast_avg_osn']:.1f} | "
            f"{cs['paid_fee_factor']:.3f}× | **{cs['paid_fee_avg_osn']:.1f}** | "
            f"[{cs['paid_fee_lo95_avg_osn']:.1f}, {cs['paid_fee_hi95_avg_osn']:.1f}] | "
            f"{cs['be_opt_b_osn']:.1f} | **{cs['gap_vs_be_osn']:+.1f}** |"
        )

    L.extend([
        "",
        "### B.3 Daily Forecast Table (28 Days, 2026-11-23 to 2026-12-20, Selected Model)",
        "",
        "*Interval note: Every 80% PI and 95% PI below is a **single-day** prediction interval for that date's city night orders (not a 4-week-average interval).*",
        "",
        "| Date | City | With-Offer Forecast | Daily 80% PI *(with offer)* | Daily 95% PI *(with offer)* | Paid-Fee Forecast *(est.)* | Paid-Fee Ord/SN *(est.)* | Opt B BE |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for _, r in fc_df.sort_values(["night_date", "city"]).iterrows():
        L.append(
            f"| {r['night_date'].strftime('%Y-%m-%d')} | {r['city']} | {r['forecast_orders']:.1f} | "
            f"[{r['lo80']:.1f}, {r['hi80']:.1f}] | [{r['lo95']:.1f}, {r['hi95']:.1f}] | "
            f"{r['paid_fee_forecast_orders']:.1f} | {r['paid_fee_orders_per_store_night']:.1f} | {r['be_opt_b_per_store_night']:.1f} |"
        )
    L.append("")
    OUT_MD.write_text("\n".join(L), encoding="utf-8")


def main() -> None:
    APP_DATA.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        did_sum, wk_did = run_bonus_a(con)
        hist_df, holdout_df, fc_df, fc_sum = run_bonus_b(con)

        # Persist tiny anonymised/aggregated extracts (0 raw IDs!)
        (APP_DATA / "bonus_did.json").write_text(json.dumps(did_sum, indent=2), encoding="utf-8")
        wk_did.to_parquet(APP_DATA / "bonus_weekly_did.parquet", index=False)
        hist_df.to_parquet(APP_DATA / "bonus_history_daily.parquet", index=False)
        fc_df.to_parquet(APP_DATA / "bonus_forecast_daily.parquet", index=False)
        holdout_df.to_parquet(APP_DATA / "bonus_holdout_metrics.parquet", index=False)
        (APP_DATA / "bonus_forecast_summary.json").write_text(json.dumps(fc_sum, indent=2), encoding="utf-8")

        write_bonus_md(did_sum, wk_did, holdout_df, fc_df, fc_sum)
        print(f"SUCCESS: Wrote {OUT_MD} ({OUT_MD.stat().st_size:,} bytes) and app/data/bonus_* files")
    finally:
        con.close()


if __name__ == "__main__":
    main()
