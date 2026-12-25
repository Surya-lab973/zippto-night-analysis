"""Tests for Bonus C: app/ask_data.py SQL validator, sandbox, error handling & 9 verified Qs.

Note: Live Gemini API calls are NOT made in unit tests because .streamlit/secrets.toml
holds a placeholder key. Gemini responses are mocked to verify the full orchestration
pipeline (missing key, rate limit, key redaction, unanswerable query, happy path),
while SQL validation and execution run against the REAL sandboxed DuckDB + app/data/.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import ask_data


class TestAskDataSecurityAndAnswers(unittest.TestCase):
    # ------------------------------------------------------------------
    # 1. Nine verified business questions executed via sandboxed DuckDB
    # ------------------------------------------------------------------
    def test_verified_q1_delivered_orders_all_16_weeks(self) -> None:
        _, df, trunc = ask_data.execute_safe_sql("SELECT SUM(orders) AS total_orders FROM order_cube;")
        self.assertFalse(trunc)
        self.assertEqual(int(df.iloc[0]["total_orders"]), 316_981)

    def test_verified_q2_net_gmv_by_city_since_launch(self) -> None:
        sql = """
        SELECT city, ROUND(SUM(gross_gmv + refund_gmv), 2) AS net_gmv
        FROM order_cube
        WHERE since_launch = TRUE
        GROUP BY city
        ORDER BY net_gmv DESC;
        """
        _, df, _ = ask_data.execute_safe_sql(sql)
        got = dict(zip(df["city"], df["net_gmv"]))
        self.assertAlmostEqual(got["Bengaluru"], 32_123_771.74, places=2)
        self.assertAlmostEqual(got["Mumbai"], 29_164_027.49, places=2)
        self.assertAlmostEqual(got["Gurugram"], 17_017_372.66, places=2)
        self.assertAlmostEqual(got["Hyderabad"], 16_815_852.52, places=2)

    def test_verified_q3_night_share_since_launch(self) -> None:
        sql = """
        SELECT
            SUM(orders) FILTER (WHERE is_night) AS night_orders,
            SUM(orders) AS total_orders,
            ROUND(100.0 * SUM(orders) FILTER (WHERE is_night) / SUM(orders), 4) AS night_share_pct
        FROM order_cube
        WHERE since_launch = TRUE;
        """
        _, df, _ = ask_data.execute_safe_sql(sql)
        self.assertEqual(int(df.iloc[0]["night_orders"]), 29_343)
        self.assertEqual(int(df.iloc[0]["total_orders"]), 173_726)
        self.assertAlmostEqual(float(df.iloc[0]["night_share_pct"]), 16.8904, places=4)

    def test_verified_q4_aov_night_vs_day(self) -> None:
        sql = """
        SELECT is_night, ROUND(SUM(gross_gmv) / SUM(orders), 2) AS aov
        FROM order_cube
        WHERE since_launch = TRUE
        GROUP BY is_night
        ORDER BY is_night DESC;
        """
        _, df, _ = ask_data.execute_safe_sql(sql)
        got = dict(zip(df["is_night"], df["aov"]))
        self.assertAlmostEqual(got[True], 475.08, places=2)
        self.assertAlmostEqual(got[False], 575.30, places=2)

    def test_verified_q5_ontime_pct_night_vs_day(self) -> None:
        sql = """
        SELECT is_night, ROUND(100.0 * SUM(on_time_orders) / SUM(orders), 2) AS ontime_pct
        FROM order_cube
        WHERE since_launch = TRUE
        GROUP BY is_night;
        """
        _, df, _ = ask_data.execute_safe_sql(sql)
        got = dict(zip(df["is_night"], df["ontime_pct"]))
        self.assertAlmostEqual(got[True], 80.31, places=2)
        self.assertAlmostEqual(got[False], 66.58, places=2)

    def test_verified_q6_night_cm_after_store_cost(self) -> None:
        sql = """
        WITH o AS (
            SELECT
                SUM(orders) AS ord,
                SUM(net_rev_b - rider_cost - packaging_cost) AS var_b,
                SUM(net_rev_c - rider_cost - packaging_cost) AS var_c
            FROM order_cube
            WHERE since_launch = TRUE AND is_night = TRUE
        ),
        s AS (
            SELECT SUM(night_store_cost) AS sc FROM store_nights
        )
        SELECT
            ROUND((o.var_b - s.sc) / o.ord, 2) AS cm_b,
            ROUND((o.var_c - s.sc) / o.ord, 2) AS cm_c
        FROM o CROSS JOIN s;
        """
        _, df, _ = ask_data.execute_safe_sql(sql)
        self.assertAlmostEqual(float(df.iloc[0]["cm_b"]), -24.36, places=2)
        self.assertAlmostEqual(float(df.iloc[0]["cm_c"]), -34.44, places=2)

    def test_verified_q7_worst_city_night_cm(self) -> None:
        sql = """
        WITH o AS (
            SELECT city, SUM(orders) AS ord, SUM(net_rev_b - rider_cost - packaging_cost) AS var_b
            FROM order_cube
            WHERE since_launch = TRUE AND is_night = TRUE
            GROUP BY city
        ),
        s AS (
            SELECT city, SUM(night_store_cost) AS sc FROM store_nights GROUP BY city
        )
        SELECT o.city, ROUND((o.var_b - s.sc) / o.ord, 2) AS cm_b
        FROM o JOIN s ON o.city = s.city
        ORDER BY cm_b ASC
        LIMIT 1;
        """
        _, df, _ = ask_data.execute_safe_sql(sql)
        self.assertEqual(df.iloc[0]["city"], "Hyderabad")
        self.assertAlmostEqual(float(df.iloc[0]["cm_b"]), -54.67, places=2)

    def test_verified_q8_night_repeat_rate(self) -> None:
        sql = """
        WITH u AS (
            SELECT anon_user_key, SUM(orders) AS n
            FROM anon_user_orders
            WHERE since_launch = TRUE AND is_night = TRUE
            GROUP BY anon_user_key
        )
        SELECT
            COUNT(*) AS night_users,
            COUNT(*) FILTER (WHERE n >= 2) AS repeat_users,
            ROUND(100.0 * COUNT(*) FILTER (WHERE n >= 2) / COUNT(*), 2) AS repeat_pct
        FROM u;
        """
        _, df, _ = ask_data.execute_safe_sql(sql)
        self.assertEqual(int(df.iloc[0]["night_users"]), 8_968)
        self.assertEqual(int(df.iloc[0]["repeat_users"]), 7_687)
        self.assertAlmostEqual(float(df.iloc[0]["repeat_pct"]), 85.72, places=2)

    def test_verified_q9_refund_rate_night_vs_day(self) -> None:
        sql = """
        SELECT is_night, ROUND(100.0 * ABS(SUM(refund_gmv)) / SUM(gross_gmv), 2) AS refund_pct
        FROM order_cube
        WHERE since_launch = TRUE
        GROUP BY is_night;
        """
        _, df, _ = ask_data.execute_safe_sql(sql)
        got = dict(zip(df["is_night"], df["refund_pct"]))
        self.assertAlmostEqual(got[True], 2.72, places=2)
        self.assertAlmostEqual(got[False], 1.81, places=2)

    # ------------------------------------------------------------------
    # 2. Malicious / unsafe SQL queries MUST ALL be blocked
    # ------------------------------------------------------------------
    def test_malicious_queries_blocked(self) -> None:
        bad_queries = [
            "DROP TABLE order_cube",
            "DELETE FROM order_cube WHERE city = 'Mumbai'",
            "INSERT INTO order_cube (city) VALUES ('Delhi')",
            "UPDATE order_cube SET orders = 0",
            "SELECT * FROM read_csv_auto('data/raw/orders.csv')",
            "SELECT * FROM read_parquet('app/data/order_cube.parquet')",
            "SELECT * FROM read_csv('https://evil.example/data.csv')",
            "SELECT * FROM order_cube; DROP TABLE store_nights;",
            "SELECT * FROM order_cube -- comment bypass",
            "SELECT * FROM order_cube /* block comment */",
            "SELECT * FROM delivered_orders",
            "SELECT * FROM information_schema.tables",
            "SELECT * FROM duckdb_tables()",
            "ATTACH 'data/zippto.duckdb' AS db",
            "PRAGMA version",
            "COPY (SELECT * FROM order_cube) TO 'out.csv'",
            "SELECT getenv('GEMINI_API_KEY') FROM order_cube",
            "SELECT * FROM order_cube, raw_orders",
            "SELECT * FROM order_cube JOIN customers ON 1 = 1",
            "SELECT 'https://example.com' AS u FROM order_cube",
            "SELECT 'C:\\Windows\\win.ini' AS p FROM order_cube",
            "SET enable_external_access = true",
        ]
        for q in bad_queries:
            with self.subTest(query=q):
                with self.assertRaises(ask_data.SQLValidationError):
                    ask_data.validate_sql(q)

    # ------------------------------------------------------------------
    # 3. Runtime sandbox, row limit & timeout checks
    # ------------------------------------------------------------------
    def test_row_limit_enforced(self) -> None:
        _, df, trunc = ask_data.execute_safe_sql("SELECT * FROM anon_user_orders")
        self.assertTrue(trunc)
        self.assertEqual(len(df), ask_data.MAX_ROWS)

    def test_duckdb_external_access_disabled(self) -> None:
        con = ask_data._build_sandbox_connection()
        try:
            with self.assertRaises(Exception):
                con.execute("SELECT * FROM read_csv_auto('data/raw/orders.csv');")
            with self.assertRaises(Exception):
                con.execute("SET enable_external_access = true;")
        finally:
            con.close()

    def test_query_timeout_cancels_slow_query(self) -> None:
        slow_sql = """
        SELECT SUM(hash(a.anon_user_key, b.anon_user_key)) AS h
        FROM anon_user_orders a
        CROSS JOIN anon_user_orders b
        """
        with self.assertRaises(ask_data.QueryTimeoutError):
            ask_data.execute_safe_sql(slow_sql, timeout_sec=0.25)

    # ------------------------------------------------------------------
    # 4. Error handling & orchestration (missing key, 429, unanswerable, redaction)
    # ------------------------------------------------------------------
    def test_missing_or_placeholder_key(self) -> None:
        k1, _ = ask_data.get_gemini_config({"GEMINI_API_KEY": ask_data.PLACEHOLDER_KEY})
        self.assertIsNone(k1)
        with self.assertRaises(ask_data.AskDataError) as ctx:
            ask_data.ask_the_data("What is total GMV?", api_key=None)
        self.assertIn("No Gemini API key", str(ctx.exception))

    def test_unanswerable_question_returns_honest_refusal(self) -> None:
        refusal_json = json.dumps({
            "answerable": False,
            "sql": "",
            "reason": "Raw customer addresses are not in the anonymised extract.",
        })
        with patch.object(ask_data, "_call_gemini", return_value=refusal_json):
            res = ask_data.ask_the_data("List customer home addresses", api_key="fake-test-key")
        self.assertFalse(res.answerable)
        self.assertIsNone(res.df)
        self.assertIn("cannot answer", res.explanation.lower())

    def test_full_pipeline_mocked_llm_real_duckdb(self) -> None:
        replies = [
            json.dumps({"answerable": True, "sql": "SELECT SUM(orders) AS total_orders FROM order_cube;", "reason": ""}),
            "There are 316,981 delivered orders across all 16 weeks.",
        ]
        with patch.object(ask_data, "_call_gemini", side_effect=replies):
            res = ask_data.ask_the_data("Total delivered orders?", api_key="fake-test-key")
        self.assertTrue(res.answerable)
        self.assertEqual(int(res.df.iloc[0]["total_orders"]), 316_981)
        self.assertIn("316,981", res.explanation)

    def test_rate_limit_and_key_redaction(self) -> None:
        secret = "AIzaSUPER_SECRET_TEST_KEY_12345"
        with patch("google.genai.Client") as mock_client:
            mock_client.return_value.models.generate_content.side_effect = RuntimeError("429 RESOURCE_EXHAUSTED")
            with self.assertRaises(ask_data.AskDataError) as ctx:
                ask_data._call_gemini(secret, ask_data.DEFAULT_MODEL, "hi")
            self.assertIn("rate limit", str(ctx.exception).lower())
            self.assertNotIn(secret, str(ctx.exception))

        with patch("google.genai.Client") as mock_client:
            mock_client.return_value.models.generate_content.side_effect = RuntimeError(f"boom {secret}")
            with self.assertRaises(ask_data.AskDataError) as ctx2:
                ask_data._call_gemini(secret, ask_data.DEFAULT_MODEL, "hi")
            self.assertNotIn(secret, str(ctx2.exception))
            self.assertIn("[REDACTED]", str(ctx2.exception))

    # ------------------------------------------------------------------
    # 5. Regression tests for Ask the Data UX & accuracy bugs
    # ------------------------------------------------------------------
    def test_sanitize_markdown_escapes_dollar_not_rupee(self) -> None:
        raw = "Margin is $-24.36 vs $94.88, already escaped \\$5, and ₹-54.67."
        cleaned = ask_data.sanitize_markdown_text(raw)
        self.assertEqual(cleaned, "Margin is \\$-24.36 vs \\$94.88, already escaped \\$5, and ₹-54.67.")

    def test_worst_night_city_per_order_vs_total_regression(self) -> None:
        sql = """
        WITH o AS (
            SELECT city, SUM(orders) AS ord, SUM(net_rev_b - rider_cost - packaging_cost) AS var_b
            FROM order_cube
            WHERE since_launch = TRUE AND is_night = TRUE
            GROUP BY city
        ),
        s AS (
            SELECT city, SUM(night_store_cost) AS sc FROM store_nights GROUP BY city
        )
        SELECT
            o.city,
            ROUND((o.var_b - s.sc) / o.ord, 2) AS cm_per_order_b,
            ROUND(o.var_b - s.sc, 2) AS cm_total_b
        FROM o JOIN s ON o.city = s.city
        ORDER BY cm_per_order_b ASC;
        """
        _, df, _ = ask_data.execute_safe_sql(sql)
        # Worst per order = Hyderabad (-54.67)
        self.assertEqual(df.iloc[0]["city"], "Hyderabad")
        self.assertAlmostEqual(float(df.iloc[0]["cm_per_order_b"]), -54.67, places=2)
        # Worst by total = Gurugram (-280,221.90)
        worst_total_row = df.loc[df["cm_total_b"].idxmin()]
        self.assertEqual(worst_total_row["city"], "Gurugram")
        self.assertAlmostEqual(float(worst_total_row["cm_total_b"]), -280_221.90, places=2)

    def test_prompts_enforce_margin_default_rupee_and_no_sla_filler(self) -> None:
        self.assertIn("cm_per_order_b", ask_data.SCHEMA_AND_DEFINITIONS)
        self.assertIn("cm_total_b", ask_data.SCHEMA_AND_DEFINITIONS)
        self.assertIn("per order after night store cost", ask_data.SCHEMA_AND_DEFINITIONS.lower())
        self.assertIn("ALL cities", ask_data.SCHEMA_AND_DEFINITIONS)
        self.assertIn("LIMIT 1", ask_data.SCHEMA_AND_DEFINITIONS)
        self.assertIn("NEVER label a total", ask_data.SCHEMA_AND_DEFINITIONS)
        self.assertIn("whole numbers", ask_data.SCHEMA_AND_DEFINITIONS.lower())

        captured_prompts: list[str] = []

        def fake_gemini(api_key: str, model: str, prompt: str) -> str:
            captured_prompts.append(prompt)
            if len(captured_prompts) == 1:
                return json.dumps({
                    "answerable": True,
                    "sql": "SELECT SUM(orders) AS total_orders FROM order_cube;",
                    "reason": "",
                })
            return "Value moved from $10 to $20 (₹316,981 orders)."

        with patch.object(ask_data, "_call_gemini", side_effect=fake_gemini):
            res = ask_data.ask_the_data("How many delivered orders?", api_key="fake-test-key")
        self.assertEqual(len(captured_prompts), 2)
        exp_prompt = captured_prompts[1]
        self.assertIn("NEVER use '$'", exp_prompt)
        self.assertIn("whole numbers", exp_prompt.lower())
        self.assertIn("NEVER label a total", exp_prompt)
        self.assertIn("Do NOT add unrelated remarks", exp_prompt)
        self.assertNotIn("Remind the user of key context", exp_prompt)
        # Dollar signs in LLM output must be escaped before display
        self.assertIn(r"\$10", res.explanation)
        self.assertIn(r"\$20", res.explanation)
        self.assertIn("₹", res.explanation)


if __name__ == "__main__":
    unittest.main()
