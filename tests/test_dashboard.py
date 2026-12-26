"""Automated verification tests for app/data/, app/metrics.py, and app/dashboard.py.

Verifies:
  1. No raw customer_id, order_id, or exact timestamp columns/values leak into app/data/.
  2. Unfiltered KPIs computed via app/metrics.py match reports/answers.md exactly
     (Q1, Q2, Q3, Q4, Q5, Q6 Opt B & Opt C, Q7, Q8, Q9, Q12).
  3. Dedicated checks:
     - Night only, since launch: margin/order = -24.36, Hyderabad = -54.67,
       on-time = 80.31%, AOV = 475.08.
     - Day only, since launch: margin/order = 94.88.
  4. Single-group filter hides night store cost & triggers warning when combined
     with pre-launch weeks (W1-W8).
  5. Empty filter selections and pre-launch night-only views produce zero errors/NaNs
     and display "No data" in Streamlit AppTest.
  6. Dynamic repeat rate on a filtered subset matches live DuckDB.
"""

from __future__ import annotations

import io
import json
import math
import re
import sys
import unittest
from pathlib import Path

import duckdb
import pandas as pd
import pyarrow as pa
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"
DATA_DIR = APP_DIR / "data"
DB_PATH = ROOT / "data" / "zippto.duckdb"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from metrics import NIGHT_BAND, apply_filters, compute_kpis


class TestDashboardExtractAndKPIs(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.oc = pd.read_parquet(DATA_DIR / "order_cube.parquet")
        cls.sn = pd.read_parquet(DATA_DIR / "store_nights.parquet")
        cls.au = pd.read_parquet(DATA_DIR / "anon_user_orders.parquet")
        cls.ew = pd.read_parquet(DATA_DIR / "experiment_weekly.parquet")
        cls.es = json.loads((DATA_DIR / "experiment_summary.json").read_text(encoding="utf-8"))

    def _assert_no_nan(self, kpis) -> None:
        for field_name, val in vars(kpis).items():
            if isinstance(val, float):
                self.assertFalse(math.isnan(val), f"Field {field_name} is NaN!")
                self.assertFalse(math.isinf(val), f"Field {field_name} is Inf!")

    def test_no_raw_ids_in_app_data(self) -> None:
        forbidden_cols = {"customer_id", "order_id", "parent_order_id", "refund_order_id", "created_at", "created_at_ist"}
        id_pat = re.compile(r"^(C\d{6}|O\d{7}|T\d{7})")
        for p in sorted(DATA_DIR.glob("*.parquet")):
            df = pd.read_parquet(p)
            overlap = forbidden_cols & set(df.columns)
            self.assertEqual(overlap, set(), f"{p.name} contains forbidden columns: {overlap}")
            for col in df.select_dtypes(include=["object", "string"]).columns:
                hits = df[col].astype(str).str.match(id_pat).any()
                self.assertFalse(hits, f"{p.name}.{col} appears to contain raw customer/order IDs!")

    def test_bonus_files_and_tab_render_cleanly(self) -> None:
        bonus_did = json.loads((DATA_DIR / "bonus_did.json").read_text(encoding="utf-8"))
        self.assertEqual(bonus_did["total_users"], 42_000)
        self.assertEqual(bonus_did["night_users"], 8_968)
        self.assertEqual(bonus_did["non_night_users"], 33_032)
        fc = pd.read_parquet(DATA_DIR / "bonus_forecast_daily.parquet")
        self.assertEqual(len(fc), 28 * 4)
        self.assertTrue((fc["lo95"] >= 0).all())
        self.assertIn("paid_fee_orders_per_store_night", fc.columns)
        fsum = json.loads((DATA_DIR / "bonus_forecast_summary.json").read_text(encoding="utf-8"))
        for c in fsum["cities"]:
            expected_paid = c["forecast_avg_osn"] * (c["ctrl_paid_est_osn"] / c["hist_avg_osn"])
            self.assertAlmostEqual(c["paid_fee_avg_osn"], expected_paid, places=5)
            self.assertAlmostEqual(c["gap_vs_be_osn"], c["paid_fee_avg_osn"] - c["be_opt_b_osn"], places=5)
        at = AppTest.from_file(str(APP_DIR / "dashboard.py"), default_timeout=30)
        at.run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.tabs), 6)

    def test_q1_total_delivered_orders_all_16_weeks(self) -> None:
        oc, sn, au = apply_filters(self.oc, self.sn, self.au, since_launch_only=False)
        k = compute_kpis(oc, sn, au)
        self.assertEqual(k.orders, 316_981)

    def test_q2_net_gmv_by_city_since_launch(self) -> None:
        expected = {
            "Bengaluru": 32_123_771.74,
            "Mumbai": 29_164_027.49,
            "Gurugram": 17_017_372.66,
            "Hyderabad": 16_815_852.52,
        }
        for city, exp_val in expected.items():
            oc, sn, au = apply_filters(self.oc, self.sn, self.au, since_launch_only=True, cities=[city])
            k = compute_kpis(oc, sn, au)
            self.assertAlmostEqual(k.net_gmv, exp_val, places=2)

    def test_q3_night_share_since_launch(self) -> None:
        oc_all, _, _ = apply_filters(self.oc, self.sn, self.au, since_launch_only=True)
        oc_n, _, _ = apply_filters(self.oc, self.sn, self.au, since_launch_only=True, hour_bands=[NIGHT_BAND])
        self.assertEqual(int(oc_all["orders"].sum()), 173_726)
        self.assertEqual(int(oc_n["orders"].sum()), 29_343)
        self.assertAlmostEqual(100.0 * oc_n["orders"].sum() / oc_all["orders"].sum(), 16.8904, places=4)

    def test_night_only_since_launch_exact_targets(self) -> None:
        oc_n, sn_n, au_n = apply_filters(self.oc, self.sn, self.au, since_launch_only=True, hour_bands=[NIGHT_BAND])
        kn = compute_kpis(oc_n, sn_n, au_n, margin_option="B", selected_hour_bands=[NIGHT_BAND])
        self.assertTrue(kn.store_cost_applicable)
        self.assertAlmostEqual(kn.display_margin_per_order, -24.36, places=2)
        self.assertAlmostEqual(kn.on_time_pct, 80.31, places=2)
        self.assertAlmostEqual(kn.aov_gross, 475.08, places=2)

        oc_h, sn_h, au_h = apply_filters(
            self.oc, self.sn, self.au, since_launch_only=True, cities=["Hyderabad"], hour_bands=[NIGHT_BAND]
        )
        kh = compute_kpis(oc_h, sn_h, au_h, margin_option="B", selected_hour_bands=[NIGHT_BAND])
        self.assertAlmostEqual(kh.display_margin_per_order, -54.67, places=2)

    def test_day_only_since_launch_exact_target(self) -> None:
        day_bands = [b for b in self.oc["hour_band"].unique() if b != NIGHT_BAND]
        oc_d, sn_d, au_d = apply_filters(self.oc, self.sn, self.au, since_launch_only=True, hour_bands=day_bands)
        kd = compute_kpis(oc_d, sn_d, au_d, margin_option="B", selected_hour_bands=day_bands)
        self.assertFalse(kd.store_cost_applicable)
        self.assertAlmostEqual(kd.display_margin_per_order, 94.88, places=2)

    def test_q4_q5_q6_q8_q9_night_and_day_since_launch(self) -> None:
        day_bands = [b for b in self.oc["hour_band"].unique() if b != NIGHT_BAND]
        oc_n, sn_n, au_n = apply_filters(self.oc, self.sn, self.au, since_launch_only=True, hour_bands=[NIGHT_BAND])
        oc_d, sn_d, au_d = apply_filters(self.oc, self.sn, self.au, since_launch_only=True, hour_bands=day_bands)

        kn_b = compute_kpis(oc_n, sn_n, au_n, margin_option="B", selected_hour_bands=[NIGHT_BAND])
        kn_c = compute_kpis(oc_n, sn_n, au_n, margin_option="C", selected_hour_bands=[NIGHT_BAND])
        kd_b = compute_kpis(oc_d, sn_d, au_d, margin_option="B", selected_hour_bands=day_bands)
        kd_c = compute_kpis(oc_d, sn_d, au_d, margin_option="C", selected_hour_bands=day_bands)

        self.assertAlmostEqual(kd_b.aov_gross, 575.30, places=2)
        self.assertAlmostEqual(kd_b.on_time_pct, 66.58, places=2)
        self.assertAlmostEqual(kn_c.display_margin_per_order, -34.44, places=2)
        self.assertAlmostEqual(kd_c.display_margin_per_order, 86.76, places=2)
        self.assertEqual(kn_b.active_users, 8_968)
        self.assertEqual(kn_b.repeat_users, 7_687)
        self.assertAlmostEqual(kn_b.repeat_rate_pct, 85.72, places=2)
        self.assertAlmostEqual(kn_b.refund_gmv_rate_pct, 2.72, places=2)
        self.assertAlmostEqual(kd_b.refund_gmv_rate_pct, 1.81, places=2)

    def test_q7_all_cities_night_margin(self) -> None:
        expected_b = {"Hyderabad": -54.67, "Gurugram": -53.49, "Mumbai": -12.34, "Bengaluru": -4.69}
        for city, val in expected_b.items():
            oc, sn, au = apply_filters(self.oc, self.sn, self.au, since_launch_only=True, cities=[city], hour_bands=[NIGHT_BAND])
            k = compute_kpis(oc, sn, au, selected_hour_bands=[NIGHT_BAND], margin_option="B")
            self.assertAlmostEqual(k.display_margin_per_order, val, places=2)

    def test_q12_experiment_summary_matches(self) -> None:
        self.assertEqual(self.es["assigned_users_total"], 42_000)
        self.assertAlmostEqual(self.es["control_night_orders_per_user"], 0.650129, places=5)
        self.assertAlmostEqual(self.es["free_delivery_night_orders_per_user"], 0.746706, places=5)
        self.assertAlmostEqual(self.es["overall_pct_lift"], 14.85, places=1)

    def test_single_group_filter_hides_night_store_cost(self) -> None:
        for grp in ("control", "free_delivery"):
            oc, sn, au = apply_filters(
                self.oc, self.sn, self.au, since_launch_only=True, hour_bands=[NIGHT_BAND], experiment_groups=[grp]
            )
            k = compute_kpis(oc, sn, au, selected_groups=[grp], selected_hour_bands=[NIGHT_BAND])
            self.assertFalse(k.store_cost_applicable)
            self.assertEqual(k.night_store_cost, 0.0)
            self.assertIn("Before Night Store Cost", k.margin_label)

    def test_pre_launch_night_only_and_empty_metrics_no_nan(self) -> None:
        # Pre-launch (W1-W8) night-only view has 0 orders
        oc_pn, sn_pn, au_pn = apply_filters(
            self.oc, self.sn, self.au, since_launch_only=False, hour_bands=[NIGHT_BAND], weeks=list(range(1, 9))
        )
        k_pn = compute_kpis(oc_pn, sn_pn, au_pn, selected_hour_bands=[NIGHT_BAND])
        self.assertEqual(k_pn.orders, 0)
        self._assert_no_nan(k_pn)

        # Completely empty filter selection
        oc_e, sn_e, au_e = apply_filters(self.oc, self.sn, self.au, cities=[])
        k_e = compute_kpis(oc_e, sn_e, au_e, selected_hour_bands=[])
        self.assertEqual(k_e.orders, 0)
        self._assert_no_nan(k_e)

    def test_apptest_empty_filters_mean_all_and_prelaunch_night_shows_no_data(self) -> None:
        at = AppTest.from_file(str(APP_DIR / "dashboard.py"), default_timeout=30)
        at.run()
        self.assertFalse(at.exception)

        # Default multiselects are empty ([]) and mean "All" -> loads all 173,726 since-launch orders
        for i in range(4):
            self.assertEqual(at.sidebar.multiselect[i].value, [])
        all_md = " ".join(el.value for el in at.markdown)
        self.assertIn("173,726", all_md)

        # Explicitly filter All 16 weeks, Night only, W1-W8 -> shows "No data"
        at.sidebar.radio[0].set_value("All 16 weeks (W1–W16)").run()
        self.assertFalse(at.exception)
        at.sidebar.multiselect[1].set_value([NIGHT_BAND])
        at.sidebar.multiselect[2].set_value([1, 2, 3, 4, 5, 6, 7, 8]).run()
        self.assertFalse(at.exception)
        info_texts = " ".join(el.value for el in at.info)
        self.assertIn("No data", info_texts)

        # Clicking Reset returns all 4 multiselects to empty ([]) and restores full since-launch view
        at.sidebar.button[0].click().run()
        self.assertFalse(at.exception)
        for i in range(4):
            self.assertEqual(at.sidebar.multiselect[i].value, [])
        reset_md = " ".join(el.value for el in at.markdown)
        self.assertIn("173,726", reset_md)

    def test_apptest_single_group_with_prelaunch_weeks_warns(self) -> None:
        at = AppTest.from_file(str(APP_DIR / "dashboard.py"), default_timeout=30)
        at.run()
        self.assertFalse(at.exception)
        at.sidebar.radio[0].set_value("All 16 weeks (W1–W16)").run()
        at.sidebar.multiselect[2].set_value([1, 2, 9])
        at.sidebar.multiselect[3].set_value(["free_delivery"]).run()
        self.assertFalse(at.exception)
        warn_texts = " ".join(el.value for el in at.warning)
        self.assertIn("Pre-experiment weeks included", warn_texts)

    def test_filtered_repeat_rate_matches_duckdb_exactly(self) -> None:
        if not DB_PATH.exists():
            self.skipTest("data/zippto.duckdb not present")
        oc, sn, au = apply_filters(
            self.oc,
            self.sn,
            self.au,
            since_launch_only=True,
            cities=["Bengaluru", "Mumbai"],
            hour_bands=[NIGHT_BAND],
            weeks=[10, 11, 12],
            experiment_groups=["free_delivery"],
        )
        k = compute_kpis(oc, sn, au, selected_groups=["free_delivery"], selected_hour_bands=[NIGHT_BAND])
        con = duckdb.connect(str(DB_PATH), read_only=True)
        try:
            active, repeat = con.execute(
                """
                WITH u AS (
                    SELECT d.customer_id, COUNT(*) AS n
                    FROM delivered_orders d
                    JOIN experiment_assignment e ON d.customer_id = e.customer_id
                    WHERE d.since_launch = TRUE
                      AND d.is_night = TRUE
                      AND d.city IN ('Bengaluru', 'Mumbai')
                      AND (1 + FLOOR(DATE_DIFF('day', DATE '2026-08-03', d.order_date_ist) / 7.0))::INTEGER IN (10, 11, 12)
                      AND e.experiment_group = 'free_delivery'
                    GROUP BY d.customer_id
                )
                SELECT COUNT(*), COUNT(*) FILTER (WHERE n >= 2) FROM u;
                """
            ).fetchone()
        finally:
            con.close()
        self.assertEqual(k.active_users, active)
        self.assertEqual(k.repeat_users, repeat)
        self.assertAlmostEqual(k.repeat_rate_pct, 100.0 * repeat / active, places=6)

    def test_week_labels_and_launch_line_sorted_numerically(self) -> None:
        from dashboard import ordered_week_labels

        # Helper sorts numerically, deduplicates, and never sorts alphabetically (W10 after W9, not W1)
        self.assertEqual(
            ordered_week_labels([10, 2, 1, 16, 9, 2]),
            ["W1", "W2", "W9", "W10", "W16"],
        )

        # Verify source parquet week label orders
        expected_all = [f"W{w}" for w in range(1, 17)]
        expected_launch = [f"W{w}" for w in range(9, 17)]
        bw = pd.read_parquet(DATA_DIR / "bonus_weekly_did.parquet")
        self.assertEqual(ordered_week_labels(bw["week_num"]), expected_all)
        self.assertEqual(ordered_week_labels(bw["week_num"]).index("W9"), 8)
        self.assertEqual(ordered_week_labels(self.ew["week_num"]), expected_launch)

        # Verify live rendered dashboard: dropdown options + every week_label Vega-Lite chart spec
        at = AppTest.from_file(str(APP_DIR / "dashboard.py"), default_timeout=30).run()
        self.assertFalse(at.exception)
        self.assertEqual(at.sidebar.multiselect[2].options, expected_launch)

        at.sidebar.radio[0].set_value("All 16 weeks (W1–W16)").run()
        self.assertFalse(at.exception)
        self.assertEqual(at.sidebar.multiselect[2].options, expected_all)

        expected_titles = {
            "Weekly Delivered Orders": expected_all,
            "Weekly On-Time %": expected_all,
            "Weekly AOV": expected_all,
            "Weekly Margin / Order": expected_all,
            "Weekly Night Order Lift (%)": expected_launch,
            "Weekly Day Orders per User": expected_all,
        }
        seen_titles: set[str] = set()
        for chart in at.get("vega_lite_chart"):
            spec = json.loads(chart.proto.spec)
            title = spec.get("title", "")
            if isinstance(title, dict):
                title = title.get("text", "")
            datasets = spec.get("datasets", {})
            layers = spec.get("layer", [spec])
            week_layers = [
                lyr for lyr in layers if lyr.get("encoding", {}).get("x", {}).get("field") == "week_label"
            ]
            if not week_layers:
                continue
            self.assertIn(title, expected_titles, f"Unexpected week_label chart: {title!r}")
            exp_order = expected_titles[title]
            seen_titles.add(title)
            for lyr in week_layers:
                x_enc = lyr["encoding"]["x"]
                self.assertEqual(
                    x_enc.get("sort"),
                    exp_order,
                    f"{title!r} layer {lyr.get('mark')} has wrong week sort: {x_enc}",
                )
            if title == "Weekly Day Orders per User":
                self.assertEqual(len(week_layers), 2)
                rule_layers = [
                    lyr
                    for lyr in week_layers
                    if (lyr.get("mark") == "rule" or (isinstance(lyr.get("mark"), dict) and lyr["mark"].get("type") == "rule"))
                ]
                self.assertEqual(len(rule_layers), 1)
                ds_name = rule_layers[0]["data"]["name"]
                if ds_name in datasets:
                    rule_rows = datasets[ds_name]
                else:
                    proto_ds = {ds.name: ds for ds in chart.proto.datasets}
                    self.assertIn(ds_name, proto_ds)
                    tbl = pa.ipc.open_stream(io.BytesIO(proto_ds[ds_name].data.data)).read_all().to_pandas()
                    rule_rows = tbl.to_dict(orient="records")
                self.assertEqual(rule_rows, [{"week_label": "W9"}])

                # Legend labelLimit=0 prevents truncating "Non-night users (0 night orders)"
                line_layers = [lyr for lyr in week_layers if lyr not in rule_layers]
                self.assertEqual(len(line_layers), 1)
                self.assertEqual(line_layers[0]["encoding"]["color"]["legend"]["labelLimit"], 0)

        self.assertEqual(seen_titles, set(expected_titles.keys()))


if __name__ == "__main__":
    unittest.main()
