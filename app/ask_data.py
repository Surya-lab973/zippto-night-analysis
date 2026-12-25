"""Safe Gemini-powered 'Ask the Data' NL-to-DuckDB-SQL engine.

Security architecture (defense in depth):
  1. Never prints, logs, or returns the GEMINI_API_KEY.
  2. Strict static SQL validator: single SELECT/WITH only, no comments,
     no DDL/DML/PRAGMA/SET/ATTACH/COPY, no file/URL/system functions,
     explicit table allowlist restricted to the 8 app/data parquet tables.
  3. Sandboxed in-memory DuckDB instance populated ONLY from app/data/*.parquet,
     then locked with:
       SET enable_external_access = false;
       SET allow_unsigned_extensions = false;
       SET lock_configuration = true;
  4. Hard row limit (MAX_ROWS = 200) and query timeout (QUERY_TIMEOUT_SEC = 5.0)
     via con.interrupt() timer.
  5. Session question cap enforced in dashboard UI (MAX_QUESTIONS_PER_SESSION = 15).
"""

from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

DATA_DIR = Path(__file__).resolve().parent / "data"

DEFAULT_MODEL = "gemini-3.5-flash-lite"
PLACEHOLDER_KEY = "YOUR_GEMINI_API_KEY_HERE"
MAX_ROWS = 200
QUERY_TIMEOUT_SEC = 5.0
MAX_QUESTIONS_PER_SESSION = 15

ALLOWED_TABLES: tuple[str, ...] = (
    "order_cube",
    "store_nights",
    "anon_user_orders",
    "experiment_weekly",
    "bonus_weekly_did",
    "bonus_history_daily",
    "bonus_forecast_daily",
    "bonus_holdout_metrics",
)
ALLOWED_TABLE_SET = set(ALLOWED_TABLES)

FORBIDDEN_KEYWORDS = {
    "insert", "update", "delete", "drop", "create", "alter", "truncate",
    "replace", "merge", "attach", "detach", "copy", "export", "import",
    "load", "install", "pragma", "set", "reset", "call", "execute",
    "prepare", "deallocate", "checkpoint", "vacuum", "describe", "show",
    "summarize", "use", "begin", "commit", "rollback", "grant", "revoke",
    "force", "comment", "pivot_table",
}

FORBIDDEN_PREFIXES_OR_FUNCS = (
    "read_csv", "read_csv_auto", "read_parquet", "read_json", "read_json_auto",
    "read_blob", "read_text", "read_ndjson", "glob", "http_get", "httpfs",
    "sniff_csv", "parquet_scan", "parquet_metadata", "parquet_schema",
    "csv_scan", "json_scan", "duckdb_", "pragma_", "sqlite_", "getenv",
    "current_setting", "information_schema", "pg_catalog", "system.",
    "main.", "temp.", "memory.", "which", "shell",
)

FORBIDDEN_LITERAL_PATTERNS = (
    r"https?://",
    r"file://",
    r"s3://",
    r"gs://",
    r"az://",
    r"\.\./",
    r"\.\.\\",
    r"[a-zA-Z]:\\",
    r"\.(csv|parquet|duckdb|toml|env|json)\b",
)

SQL_CLAUSE_END = {
    "where", "group", "order", "having", "limit", "offset", "union",
    "intersect", "except", "join", "inner", "left", "right", "full",
    "cross", "natural", "on", "using", "window", "qualify", "values",
}

SCHEMA_AND_DEFINITIONS = """
You are a senior data analyst writing ONE read-only DuckDB SELECT query against ONLY the 8 tables below.

=== ALLOWED TABLES (EXACT COLUMNS & TYPES) ===
1. order_cube (17,099 rows — aggregated delivered, deduplicated, non-test orders; 16 weeks: W1..W16, 2026-08-03..2026-11-22)
   - week_num (INT, 1..16; W9..W16 are since_launch=TRUE)
   - week_label (VARCHAR: 'W1'..'W16')
   - city (VARCHAR: 'Bengaluru', 'Gurugram', 'Hyderabad', 'Mumbai')
   - store_id (VARCHAR: e.g. 'SBEN00'..'SHYD06'; 28 stores total, 7/city, 4 night_enabled=TRUE per city)
   - night_enabled (BOOL)
   - order_hour_ist (INT, 0..23)
   - hour_band (VARCHAR: '00:00-03:59 (Night)', '06:00-21:59 (Core Day)', '22:00-23:59 (Late Eve)')
   - is_night (BOOL: TRUE iff order_hour_ist IN (0,1,2,3))
   - since_launch (BOOL: TRUE iff created_at_ist >= '2026-09-28 00:00:00 IST', i.e. W9..W16)
   - experiment_group (VARCHAR: 'control', 'free_delivery')
   - orders (INT: delivered order count)
   - gross_gmv (DOUBLE: gross GMV before discounts & refunds)
   - discounts (DOUBLE: promo discounts >= 0)
   - refund_gmv (DOUBLE: NEGATIVE or 0; already attributed to parent order's IST date & night/day bucket)
   - delivery_fee (DOUBLE: night control=25, night free_delivery=0, day both=15)
   - net_rev_b (DOUBLE: Option B primary = 0.22 * (gross_gmv + refund_gmv - discounts) + delivery_fee)
   - net_rev_c (DOUBLE: Option C sensitivity = 0.22 * (gross_gmv - discounts) + delivery_fee + refund_gmv)
   - rider_cost (DOUBLE: 58/ord for hours 0-3, 42 for 4-5 & 22-23, 34 for 6-21)
   - packaging_cost (DOUBLE: 7.0 per order)
   - on_time_orders (INT: count where delivered_minutes <= promised_minutes)
   - delivered_minutes_sum (DOUBLE)
   - promised_minutes_sum (DOUBLE)
   - refunded_orders (INT)

2. store_nights (896 rows — all 16 night-enabled stores x 56 nights since launch, 2026-09-28..2026-11-22)
   - week_num (INT, 9..16), week_label (VARCHAR), city (VARCHAR), store_id (VARCHAR)
   - store_nights (INT, always 1)
   - night_store_cost (DOUBLE, always 2300.0 per store-night; total = 2,060,800 INR, 515,200/city)

3. anon_user_orders (anonymised user-level order counts for EXACT repeat-rate calculations; 0 raw IDs)
   - anon_user_key (INT, shuffled 0..41999)
   - week_num (INT, 1..16), city (VARCHAR), hour_band (VARCHAR)
   - is_night (BOOL), since_launch (BOOL), experiment_group (VARCHAR), orders (INT)

4. experiment_weekly (8 rows — precomputed ITT weekly lift W9..W16 across all 42,000 assigned users)
   - week_num (INT, 9..16), week_label (VARCHAR), week_range (VARCHAR)
   - control_per_user, free_delivery_per_user, abs_diff, diff_ci_lo, diff_ci_hi
   - pct_lift, lift_ci_lo, lift_ci_hi, p_boot

5. bonus_weekly_did (32 rows — weekly day orders/user for night vs non-night cohorts, W1..W16)
   - week_num, week_label, cohort, is_night_user, day_orders_per_user

6. bonus_history_daily (224 rows — daily night orders by city, 2026-09-28..2026-11-22)
   - city, night_date, night_orders, orders_per_store_night

7. bonus_forecast_daily (112 rows — 28-day daily forecast by city, 2026-11-23..2026-12-20)
   - city, night_date, model_selected, forecast_orders, lo80, hi80, lo95, hi95,
     ols_orders, naive_orders, forecast_orders_per_store_night, be_opt_b_per_store_night,
     paid_fee_factor, paid_fee_forecast_orders, paid_fee_lo95, paid_fee_hi95,
     paid_fee_orders_per_store_night

8. bonus_holdout_metrics (8 rows — 14-day holdout W15..W16 metrics per city & model)
   - city, model, mae, rmse, mape_pct, cov95_pct, bias

=== METRIC DEFINITIONS ===
- Night = is_night = TRUE (00:00–03:59 IST, 04:00 excluded). Day = is_night = FALSE.
- Since launch = since_launch = TRUE (2026-09-28..2026-11-22, 56 nights, W9..W16).
- Net GMV = SUM(gross_gmv + refund_gmv). (refund_gmv is negative!)
- AOV (gross) = SUM(gross_gmv) / SUM(orders).
- On-time % = 100.0 * SUM(on_time_orders) / SUM(orders). Note: night SLA = 15 min, day SLA = 10 min.
- Refund GMV rate % = 100.0 * ABS(SUM(refund_gmv)) / SUM(gross_gmv).
- Contribution margin BEFORE night store cost (Option B primary) = SUM(net_rev_b - rider_cost - packaging_cost).
- Contribution margin AFTER night store cost = (margin before store cost) - (SUM(store_nights.night_store_cost) for matching city/week when night is included; 0 for day).
  IMPORTANT: Do NOT join store_nights directly to order_cube (causes fan-out)! Aggregate each table separately in CTEs, then join or subtract!
- WORST / BEST / HIGHEST / LOWEST MARGIN DEFAULT: Unless the user explicitly asks for "total" margin (e.g., total INR loss/profit), ALWAYS rank and answer using **margin PER ORDER after night store cost** (Option B primary). For worst/best city (or store) margin questions, do **NOT** use `LIMIT 1` — return **ALL cities** (all rows) with **both** `cm_per_order_b` AND `cm_total_b` ordered by `cm_per_order_b` so the explanation can compare rankings and state if a different city ranks worst/best by total (for example, Hyderabad is worst per night order at -54.67, while Gurugram is worst by total night loss at -280,221.90).
- NEVER label a total metric as "per order". Cast order/user/store-night counts to BIGINT/INTEGER (whole numbers, no trailing `.0`).
- Option C uses net_rev_c instead of net_rev_b.
- Repeat rate = % of distinct anon_user_key with SUM(orders) >= 2 in the filtered slice of anon_user_orders.
  IMPORTANT: Always aggregate anon_user_orders by anon_user_key first in a CTE, then compute COUNT(*) FILTER (WHERE total_orders >= 2) * 100.0 / COUNT(*).
- Experiment ITT note: Zero-order assigned users are NOT in anon_user_orders or order_cube. Total assigned users = 42,000 (control = 20,902; free_delivery = 21,098). Use experiment_weekly for weekly ITT night orders/user or hardcode 20902/21098 when dividing order_cube sums if asked for overall ITT.

=== WHAT THIS EXTRACT CANNOT ANSWER ===
Mark answerable=false for questions about: raw customer_id/order_id/PII, cancelled orders, raw duplicate row count (3,702), raw UTC row count (102,224), exact order-level timestamps, rider names/IDs, item-level SKUs, customer addresses, or anything not present in these 8 tables.

=== RESPONSE FORMAT (STRICT JSON ONLY) ===
Return ONLY valid JSON (no markdown fences):
{"answerable": true, "sql": "SELECT ...", "reason": ""}
or if the extract cannot answer it:
{"answerable": false, "sql": "", "reason": "Brief plain-English explanation of why the extract cannot answer it."}
""".strip()


class SQLValidationError(ValueError):
    """Raised when a generated or submitted SQL query fails safety checks."""


class QueryTimeoutError(TimeoutError):
    """Raised when a DuckDB query exceeds QUERY_TIMEOUT_SEC."""


class AskDataError(RuntimeError):
    """User-friendly error wrapper (missing key, rate limit, API error)."""


@dataclass
class AskResult:
    answerable: bool
    sql: str
    explanation: str
    df: pd.DataFrame | None
    truncated: bool = False
    reason: str = ""


def sanitize_markdown_text(text: str) -> str:
    """Prevent Streamlit from treating literal '$' characters as LaTeX math delimiters."""
    return re.sub(r"(?<!\\)\$", r"\\$", text)


def _strip_string_literals(sql: str) -> str:
    """Replace single-quoted string literals with '' for safe keyword scanning."""
    return re.sub(r"'(?:''|[^'])*'", "''", sql)


def _extract_cte_names(sql_no_str: str) -> set[str]:
    """Collect CTE names declared inside WITH ... AS (...)."""
    ctes: set[str] = set()
    # Match WITH [RECURSIVE] name AS ( and , name AS (
    for m in re.finditer(r"(?:\bwith\b(?:\s+recursive\b)?|,)\s*([a-zA-Z_][a-zA-Z0-9_]*)\s+(?:not\s+materialized\s+|materialized\s+)?as\s*\(", sql_no_str, re.I):
        ctes.add(m.group(1).lower())
    return ctes


def _extract_referenced_tables(sql_no_str: str) -> set[str]:
    """Extract table identifiers referenced in FROM and JOIN clauses."""
    refs: set[str] = set()
    # JOIN <table>
    for m in re.finditer(r"\bjoin\s+([a-zA-Z_][a-zA-Z0-9_\.]*)", sql_no_str, re.I):
        refs.add(m.group(1).lower())

    # FROM <tbl> [alias], <tbl2> [alias] ...
    # Note: skip EXTRACT(... FROM x) and TRIM(... FROM x) and SUBSTRING(... FROM x)
    # by tracking simple non-function FROM tokens (preceded by whitespace/newline/) not inside EXTRACT/TRIM/SUBSTRING)
    for m in re.finditer(r"\bfrom\s+", sql_no_str, re.I):
        prefix = sql_no_str[max(0, m.start() - 35):m.start()].lower()
        if re.search(r"\b(?:extract|trim|ltrim|rtrim|substring|overlay|position)\s*\([^)]*$", prefix):
            continue
        tail = sql_no_str[m.end():]
        # Walk comma-separated items after FROM
        depth = 0
        tok_start = 0
        i = 0
        while i <= len(tail):
            ch = tail[i] if i < len(tail) else ";"
            if ch == "(":
                depth += 1
            elif ch == ")":
                if depth == 0:
                    segment = tail[tok_start:i].strip()
                    if segment and not segment.startswith("("):
                        ident = re.match(r"([a-zA-Z_][a-zA-Z0-9_\.]*)", segment)
                        if ident and ident.group(1).lower() not in SQL_CLAUSE_END:
                            refs.add(ident.group(1).lower())
                    break
                depth -= 1
            elif depth == 0 and ch in (",", ";"):
                segment = tail[tok_start:i].strip()
                if segment and not segment.startswith("("):
                    ident = re.match(r"([a-zA-Z_][a-zA-Z0-9_\.]*)", segment)
                    if ident and ident.group(1).lower() not in SQL_CLAUSE_END:
                        refs.add(ident.group(1).lower())
                if ch == ";":
                    break
                tok_start = i + 1
            elif depth == 0 and ch.isspace():
                # Stop if next word is a SQL clause keyword (not AS / alias)
                after = tail[i:].lstrip()
                w = re.match(r"([a-zA-Z_]+)", after)
                if w and w.group(1).lower() in SQL_CLAUSE_END:
                    segment = tail[tok_start:i].strip()
                    if segment and not segment.startswith("("):
                        ident = re.match(r"([a-zA-Z_][a-zA-Z0-9_\.]*)", segment)
                        if ident and ident.group(1).lower() not in SQL_CLAUSE_END:
                            refs.add(ident.group(1).lower())
                    break
            i += 1
    return refs


def validate_sql(raw_sql: str) -> str:
    """Strictly validate that raw_sql is ONE read-only SELECT against ALLOWED_TABLES."""
    if not raw_sql or not raw_sql.strip():
        raise SQLValidationError("Empty SQL query.")

    sql = raw_sql.strip()
    # Strip optional markdown code fences if an LLM accidentally adds them
    sql = re.sub(r"^```(?:sql)?\s*", "", sql, flags=re.I)
    sql = re.sub(r"\s*```$", "", sql).strip()

    # Reject SQL comments (prevents obfuscation/smuggling)
    if "--" in sql or "/*" in sql or "*/" in sql:
        raise SQLValidationError("SQL comments are not allowed.")

    # Reject multiple statements (only one optional trailing semicolon permitted)
    if sql.endswith(";"):
        sql = sql[:-1].strip()
    if ";" in sql:
        raise SQLValidationError("Only a single SELECT statement is allowed (no semicolons inside query).")

    # Must start with SELECT or WITH
    if not re.match(r"^\s*(?:select|with)\b", sql, flags=re.I):
        raise SQLValidationError("Only read-only SELECT (or WITH ... SELECT) queries are allowed.")

    # Check string literals for file paths or URLs
    lower_sql = sql.lower()
    for pat in FORBIDDEN_LITERAL_PATTERNS:
        if re.search(pat, lower_sql, flags=re.I):
            raise SQLValidationError(f"Blocked file path or URL pattern detected.")

    sql_no_str = _strip_string_literals(sql)
    lower_no_str = sql_no_str.lower()

    # Block forbidden keywords
    words = set(re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", lower_no_str))
    bad_kw = words & FORBIDDEN_KEYWORDS
    if bad_kw:
        raise SQLValidationError(f"Blocked SQL keyword(s): {sorted(bad_kw)}")

    # Block forbidden file/URL/system functions & schemas
    for bad in FORBIDDEN_PREFIXES_OR_FUNCS:
        if bad in lower_no_str:
            raise SQLValidationError(f"Blocked function or schema reference: '{bad}'")

    # Allowlist check on all referenced tables
    cte_names = _extract_cte_names(sql_no_str)
    referenced = _extract_referenced_tables(sql_no_str)
    # Remove CTE names and DuckDB table-less expressions like generate_series if used
    disallowed = {t for t in referenced if t not in cte_names and t not in ALLOWED_TABLE_SET}
    if disallowed:
        raise SQLValidationError(f"Query references disallowed table(s): {sorted(disallowed)}")

    return sql


def _build_sandbox_connection() -> duckdb.DuckDBPyConnection:
    """Create a locked-down in-memory DuckDB containing ONLY app/data parquet tables."""
    con = duckdb.connect(":memory:")
    for tbl in ALLOWED_TABLES:
        p = (DATA_DIR / f"{tbl}.parquet").resolve().as_posix().replace("'", "''")
        con.execute(f"CREATE TABLE {tbl} AS SELECT * FROM read_parquet('{p}');")
    # Lock down external access & configuration AFTER loading allowed extracts
    con.execute("SET enable_external_access = false;")
    con.execute("SET allow_unsigned_extensions = false;")
    con.execute("SET lock_configuration = true;")
    return con


def execute_safe_sql(
    raw_sql: str,
    *,
    max_rows: int = MAX_ROWS,
    timeout_sec: float = QUERY_TIMEOUT_SEC,
) -> tuple[str, pd.DataFrame, bool]:
    """Validate and execute one read-only SQL query in a locked in-memory DuckDB."""
    clean_sql = validate_sql(raw_sql)
    wrapped_sql = f"SELECT * FROM ({clean_sql}) AS _safe_result LIMIT {max_rows + 1}"

    con = _build_sandbox_connection()
    timed_out = threading.Event()
    result_holder: dict[str, Any] = {}

    def _on_timeout() -> None:
        timed_out.set()
        try:
            con.interrupt()
        except Exception:
            pass

    def _run() -> None:
        try:
            result_holder["df"] = con.execute(wrapped_sql).fetchdf()
        except Exception as exc:
            result_holder["err"] = exc

    timer = threading.Timer(timeout_sec, _on_timeout)
    worker = threading.Thread(target=_run, daemon=True)
    try:
        timer.start()
        worker.start()
        worker.join(timeout=timeout_sec + 1.0)
        if timed_out.is_set() or worker.is_alive():
            try:
                con.interrupt()
            except Exception:
                pass
            raise QueryTimeoutError(f"Query exceeded {timeout_sec:.1f}s timeout and was cancelled.")
        if "err" in result_holder:
            raise result_holder["err"]
        df: pd.DataFrame = result_holder["df"]
        truncated = len(df) > max_rows
        if truncated:
            df = df.iloc[:max_rows].reset_index(drop=True)
        return clean_sql, df, truncated
    finally:
        timer.cancel()
        con.close()


def get_gemini_config(secrets: dict[str, Any] | None = None) -> tuple[str | None, str]:
    """Read (api_key, model_name) without ever printing or logging the key."""
    key = None
    model = None
    if secrets:
        key = secrets.get("GEMINI_API_KEY")
        model = secrets.get("GEMINI_MODEL")
    if not key:
        key = os.getenv("GEMINI_API_KEY")
    if not model:
        model = os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
    if key:
        key = str(key).strip()
        if not key or key == PLACEHOLDER_KEY:
            key = None
    return key, str(model).strip() or DEFAULT_MODEL


def _call_gemini(api_key: str, model: str, prompt: str) -> str:
    """Invoke the official google-genai SDK with friendly error mapping."""
    try:
        from google import genai
    except ImportError as exc:
        raise AskDataError("The `google-genai` package is not installed. Run `pip install google-genai`.") from exc

    try:
        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(model=model, contents=prompt)
        return (resp.text or "").strip()
    except Exception as exc:
        msg = str(exc)
        low = msg.lower()
        if "429" in low or "resource_exhausted" in low or "rate limit" in low or "quota" in low:
            raise AskDataError(
                "Gemini API rate limit or free-tier quota reached. Please wait a minute and try again."
            ) from exc
        if "api key" in low or "401" in low or "403" in low or "unauthenticated" in low:
            raise AskDataError(
                "Gemini API rejected the key. Check GEMINI_API_KEY in .streamlit/secrets.toml (never commit it)."
            ) from exc
        if "404" in low or "not found" in low:
            raise AskDataError(
                f"Model `{model}` was not found or is unavailable for your key. Try changing the model name."
            ) from exc
        # Sanitize any accidental echo of key
        safe_msg = msg.replace(api_key, "[REDACTED]") if api_key else msg
        raise AskDataError(f"Gemini API error: {safe_msg}") from exc


def _parse_json_response(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*", "", text.strip(), flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    try:
        obj = json.loads(cleaned)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", cleaned, flags=re.S)
        if not m:
            raise AskDataError("Model did not return valid JSON SQL output. Please rephrase your question.")
        obj = json.loads(m.group(0))
    if not isinstance(obj, dict):
        raise AskDataError("Unexpected response format from model.")
    return obj


def ask_the_data(
    question: str,
    *,
    api_key: str | None,
    model: str = DEFAULT_MODEL,
) -> AskResult:
    """Full pipeline: question -> LLM SQL -> validate -> sandbox DuckDB -> LLM explanation."""
    if not api_key:
        raise AskDataError(
            "No Gemini API key configured. Add your real key to `.streamlit/secrets.toml` "
            "(`GEMINI_API_KEY = \"...\"`) or Streamlit Community Cloud Secrets."
        )
    q = question.strip()
    if not q:
        raise AskDataError("Please enter a question.")

    sql_prompt = f"{SCHEMA_AND_DEFINITIONS}\n\nUser question:\n{q}"
    raw_json_text = _call_gemini(api_key, model, sql_prompt)
    payload = _parse_json_response(raw_json_text)

    if not payload.get("answerable", False):
        reason = str(payload.get("reason") or "The anonymised dashboard extract does not contain the required data.")
        return AskResult(
            answerable=False,
            sql="",
            explanation=f"This extract cannot answer that question: {reason}",
            df=None,
            reason=reason,
        )

    candidate_sql = str(payload.get("sql") or "")
    clean_sql, df, truncated = execute_safe_sql(candidate_sql)

    preview_rows = df.head(50).to_dict(orient="records")
    explain_prompt = (
        "You are a concise, careful data analyst. Answer the user's question in 2-4 plain-English sentences "
        "using ONLY the SQL query and returned rows below. NEVER invent or extrapolate numbers not present "
        "in the result rows. If the rows are empty, say no matching data was found.\n"
        "Formatting & relevance rules:\n"
        "- Always use the Rupee symbol '₹' for money. NEVER use '$'. Do NOT write LaTeX math.\n"
        "- Show counts (orders, users, customers, store-nights) as whole numbers with commas (e.g. 29,343 — never 29,343.0).\n"
        "- NEVER label a total (e.g., total margin, total GMV, total cost) as 'per order'. Only write 'per order' for metrics divided by order count.\n"
        "- Answer ONLY what the user asked. Do NOT add unrelated remarks (for example, do NOT mention SLA "
        "or 10m vs 15m promise times unless the user asked about on-time % or delivery speed, and do NOT "
        "mention forecasts unless asked).\n"
        "- For margin questions, explicitly state which basis was used (per order after night store cost, "
        "Option B vs total vs before store cost). When all cities/stores are returned with both per-order "
        "and total margin, check both rankings and explicitly note if a different city/store ranks worst or best by total.\n\n"
        f"Question: {q}\n"
        f"SQL executed:\n{clean_sql}\n"
        f"Row count returned: {len(df)} (truncated={truncated})\n"
        f"Rows (JSON, max 50 shown):\n{json.dumps(preview_rows, default=str)}"
    )
    explanation = sanitize_markdown_text(_call_gemini(api_key, model, explain_prompt))

    return AskResult(
        answerable=True,
        sql=clean_sql,
        explanation=explanation,
        df=df,
        truncated=truncated,
    )
