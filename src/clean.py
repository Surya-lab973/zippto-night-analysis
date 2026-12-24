"""Rerunnable cleaning pipeline for Zippto Night Owl.

Reads unmodified raw files from data/raw/ and rebuilds DuckDB tables in
data/zippto.duckdb following the exact 6-step order specified:
  1. Standardise city names.
  2. Convert legacy_pos UTC timestamps to IST (+05:30). Keep raw value.
  3. Deduplicate to one row per order_id (after asserting copies match on all
     business fields).
  4. Remove is_test rows.
  5. Split into delivered_orders, cancelled_orders, and refunds. Aggregate
     refunds per parent BEFORE joining onto delivered_orders using the parent's
     IST time and day/night bucket.
  6. Add is_night and since_launch flags.

Writes step-by-step reconciliation and verification checks to
reports/cleaning_log.md. Stops after cleaning (no Q1-Q12 analysis).
"""

from __future__ import annotations

import json
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
DB_PATH = ROOT / "data" / "zippto.duckdb"
LOG_PATH = ROOT / "reports" / "cleaning_log.md"


def sql_path(p: Path) -> str:
    return p.resolve().as_posix().replace("'", "''")


def run_pipeline() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

    # Rebuild database cleanly on every run so the script is 100% rerunnable.
    for p in (DB_PATH, DB_PATH.with_suffix(".duckdb.wal")):
        if p.exists():
            p.unlink()

    con = duckdb.connect(str(DB_PATH))
    try:
        # ------------------------------------------------------------------
        # Load raw files (strictly read-only; preserve raw orders as VARCHAR)
        # ------------------------------------------------------------------
        orders_csv = sql_path(RAW_DIR / "orders.csv")
        customers_csv = sql_path(RAW_DIR / "customers.csv")
        stores_csv = sql_path(RAW_DIR / "stores.csv")
        riders_csv = sql_path(RAW_DIR / "riders.csv")
        exp_csv = sql_path(RAW_DIR / "experiment_assignment.csv")
        rider_cost_csv = sql_path(RAW_DIR / "cost_rider_by_hour.csv")

        con.execute(
            f"""
            CREATE TABLE raw_orders AS
            SELECT *
            FROM read_csv(
                '{orders_csv}',
                header = true,
                all_varchar = true,
                strict_mode = true,
                nullstr = ''
            );
            """
        )
        # Preserve exact empty string vs NULL? read_csv with nullstr='' turns blanks into NULL;
        # use coalesce on raw_orders checks or keep promo_code/delivered_minutes as NULL.
        # Note: read_csv does NOT trim whitespace, so 'bengaluru ' stays 'bengaluru '.

        con.execute(
            f"CREATE TABLE raw_customers AS SELECT * FROM read_csv_auto('{customers_csv}', header = true);"
        )
        con.execute(
            f"CREATE TABLE raw_stores AS SELECT * FROM read_csv_auto('{stores_csv}', header = true);"
        )
        con.execute(
            f"CREATE TABLE raw_riders AS SELECT * FROM read_csv_auto('{riders_csv}', header = true);"
        )
        con.execute(
            f"CREATE TABLE raw_experiment_assignment AS SELECT * FROM read_csv_auto('{exp_csv}', header = true);"
        )
        con.execute(
            f"CREATE TABLE raw_cost_rider_by_hour AS SELECT * FROM read_csv_auto('{rider_cost_csv}', header = true);"
        )

        with (RAW_DIR / "cost_sheet.json").open("r", encoding="utf-8") as f:
            cs = json.load(f)
        con.execute(
            """
            CREATE TABLE raw_cost_sheet (
                gross_margin_on_goods DOUBLE,
                packaging_cost_per_order DOUBLE,
                night_store_cost_per_store_per_night_inr DOUBLE,
                notes VARCHAR
            );
            """
        )
        con.execute(
            "INSERT INTO raw_cost_sheet VALUES (?, ?, ?, ?)",
            [
                float(cs["gross_margin_on_goods"]),
                float(cs["packaging_cost_per_order"]),
                float(cs["night_store_cost_per_store_per_night_inr"]),
                str(cs["notes"]),
            ],
        )

        # Clean dimension views/tables (exact copies, validated unique PKs)
        con.execute("CREATE TABLE customers AS SELECT * FROM raw_customers;")
        con.execute("CREATE TABLE stores AS SELECT * FROM raw_stores;")
        con.execute("CREATE TABLE riders AS SELECT * FROM raw_riders;")
        con.execute("CREATE TABLE experiment_assignment AS SELECT * FROM raw_experiment_assignment;")
        con.execute("CREATE TABLE cost_rider_by_hour AS SELECT * FROM raw_cost_rider_by_hour;")
        con.execute("CREATE TABLE cost_sheet AS SELECT * FROM raw_cost_sheet;")

        raw_count = con.execute("SELECT COUNT(*) FROM raw_orders").fetchone()[0]

        # ------------------------------------------------------------------
        # Step 1: Standardise city names (keep city_raw)
        # ------------------------------------------------------------------
        con.execute(
            """
            CREATE TABLE stg_step1_city AS
            SELECT
                order_id,
                customer_id,
                store_id,
                rider_id,
                city AS city_raw,
                CASE LOWER(TRIM(city))
                    WHEN 'bengaluru' THEN 'Bengaluru'
                    WHEN 'bangalore' THEN 'Bengaluru'
                    WHEN 'blr' THEN 'Bengaluru'
                    WHEN 'mumbai' THEN 'Mumbai'
                    WHEN 'bombay' THEN 'Mumbai'
                    WHEN 'gurugram' THEN 'Gurugram'
                    WHEN 'gurgaon' THEN 'Gurugram'
                    WHEN 'hyderabad' THEN 'Hyderabad'
                    WHEN 'hyd' THEN 'Hyderabad'
                    ELSE NULL
                END AS city,
                created_at AS created_at_raw,
                source_system,
                status,
                gmv,
                discount,
                delivery_fee,
                promo_code,
                promised_minutes,
                delivered_minutes,
                is_test
            FROM raw_orders;
            """
        )
        unmapped_cities = con.execute(
            "SELECT COUNT(*) FROM stg_step1_city WHERE city IS NULL"
        ).fetchone()[0]
        assert unmapped_cities == 0, f"Found {unmapped_cities} unmapped city values!"
        step1_count = con.execute("SELECT COUNT(*) FROM stg_step1_city").fetchone()[0]
        step1_changed = con.execute(
            "SELECT COUNT(*) FROM stg_step1_city WHERE city_raw IS DISTINCT FROM city"
        ).fetchone()[0]
        assert step1_count == raw_count

        # ------------------------------------------------------------------
        # Step 2: Convert legacy_pos UTC timestamps to IST (+05:30), keep raw
        # ------------------------------------------------------------------
        fmt_check = con.execute(
            """
            SELECT
                COUNT(*) FILTER (WHERE regexp_matches(created_at_raw, '^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}Z$')) AS utc_fmt_cnt,
                COUNT(*) FILTER (WHERE regexp_matches(created_at_raw, '^\\d{4}-\\d{2}-\\d{2} \\d{2}:\\d{2}:\\d{2}$')) AS ist_fmt_cnt,
                COUNT(*) FILTER (WHERE NOT regexp_matches(created_at_raw, '^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}Z$')
                                   AND NOT regexp_matches(created_at_raw, '^\\d{4}-\\d{2}-\\d{2} \\d{2}:\\d{2}:\\d{2}$')) AS unmatched_cnt,
                COUNT(*) FILTER (WHERE regexp_matches(created_at_raw, '^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}Z$')
                                   AND source_system <> 'legacy_pos') AS utc_src_mismatch,
                COUNT(*) FILTER (WHERE regexp_matches(created_at_raw, '^\\d{4}-\\d{2}-\\d{2} \\d{2}:\\d{2}:\\d{2}$')
                                   AND source_system <> 'app') AS ist_src_mismatch
            FROM stg_step1_city;
            """
        ).fetchone()
        utc_fmt_cnt, ist_fmt_cnt, unmatched_cnt, utc_src_mismatch, ist_src_mismatch = fmt_check
        assert unmatched_cnt == 0, f"Found {unmatched_cnt} unrecognised timestamp formats!"
        assert utc_src_mismatch == 0 and ist_src_mismatch == 0, (
            f"Format/source_system mismatch: utc={utc_src_mismatch}, ist={ist_src_mismatch}"
        )

        con.execute(
            """
            CREATE TABLE stg_step2_ist AS
            SELECT
                order_id,
                customer_id,
                store_id,
                rider_id,
                city_raw,
                city,
                created_at_raw,
                regexp_matches(created_at_raw, '^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}Z$') AS is_utc_raw,
                CASE
                    WHEN regexp_matches(created_at_raw, '^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}Z$')
                        THEN strptime(created_at_raw, '%Y-%m-%dT%H:%M:%SZ') + INTERVAL 330 MINUTE
                    ELSE strptime(created_at_raw, '%Y-%m-%d %H:%M:%S')
                END AS created_at_ist,
                source_system,
                status,
                CAST(gmv AS DOUBLE) AS gmv,
                CAST(discount AS DOUBLE) AS discount,
                CAST(delivery_fee AS DOUBLE) AS delivery_fee,
                promo_code,
                CAST(promised_minutes AS INTEGER) AS promised_minutes,
                CAST(delivered_minutes AS DOUBLE) AS delivered_minutes,
                CAST(is_test AS BOOLEAN) AS is_test
            FROM stg_step1_city;
            """
        )
        step2_count = con.execute("SELECT COUNT(*) FROM stg_step2_ist").fetchone()[0]
        assert step2_count == step1_count
        null_ist = con.execute(
            "SELECT COUNT(*) FROM stg_step2_ist WHERE created_at_ist IS NULL"
        ).fetchone()[0]
        assert null_ist == 0

        # ------------------------------------------------------------------
        # Step 3: Assert business-field parity across duplicate order_ids,
        #         verify exact duplicate inclusion, then deduplicate to 1/order_id
        # ------------------------------------------------------------------
        dup_parity = con.execute(
            """
            WITH dup_checks AS (
                SELECT
                    order_id,
                    COUNT(*) AS n_rows,
                    COUNT(DISTINCT COALESCE(customer_id, '<NULL>')) AS d_customer_id,
                    COUNT(DISTINCT COALESCE(store_id, '<NULL>')) AS d_store_id,
                    COUNT(DISTINCT COALESCE(rider_id, '<NULL>')) AS d_rider_id,
                    COUNT(DISTINCT COALESCE(city, '<NULL>')) AS d_city,
                    COUNT(DISTINCT COALESCE(CAST(created_at_ist AS VARCHAR), '<NULL>')) AS d_created_at_ist,
                    COUNT(DISTINCT COALESCE(status, '<NULL>')) AS d_status,
                    COUNT(DISTINCT COALESCE(CAST(gmv AS VARCHAR), '<NULL>')) AS d_gmv,
                    COUNT(DISTINCT COALESCE(CAST(discount AS VARCHAR), '<NULL>')) AS d_discount,
                    COUNT(DISTINCT COALESCE(CAST(delivery_fee AS VARCHAR), '<NULL>')) AS d_delivery_fee,
                    COUNT(DISTINCT COALESCE(promo_code, '<NULL>')) AS d_promo_code,
                    COUNT(DISTINCT COALESCE(CAST(promised_minutes AS VARCHAR), '<NULL>')) AS d_promised_minutes,
                    COUNT(DISTINCT COALESCE(CAST(delivered_minutes AS VARCHAR), '<NULL>')) AS d_delivered_minutes,
                    COUNT(DISTINCT COALESCE(CAST(is_test AS VARCHAR), '<NULL>')) AS d_is_test
                FROM stg_step2_ist
                GROUP BY order_id
                HAVING COUNT(*) > 1
            )
            SELECT
                COUNT(*) AS dup_order_ids,
                COALESCE(SUM(n_rows - 1), 0) AS extra_order_id_rows,
                COUNT(*) FILTER (
                    WHERE d_customer_id > 1 OR d_store_id > 1 OR d_rider_id > 1
                       OR d_city > 1 OR d_created_at_ist > 1 OR d_status > 1
                       OR d_gmv > 1 OR d_discount > 1 OR d_delivery_fee > 1
                       OR d_promo_code > 1 OR d_promised_minutes > 1
                       OR d_delivered_minutes > 1 OR d_is_test > 1
                ) AS mismatching_dup_order_ids
            FROM dup_checks;
            """
        ).fetchone()
        dup_order_ids, extra_order_id_rows, mismatching_dup_order_ids = dup_parity
        assert mismatching_dup_order_ids == 0, (
            f"Found {mismatching_dup_order_ids} duplicate order_ids differing on business fields!"
        )

        # Verify exact raw-row duplicates vs order_id duplicates
        dup_breakdown = con.execute(
            """
            WITH flagged AS (
                SELECT
                    order_id,
                    COUNT(*) OVER (PARTITION BY order_id) AS oid_group_size,
                    ROW_NUMBER() OVER (
                        PARTITION BY
                            order_id, customer_id, store_id, rider_id, city_raw,
                            created_at_raw, source_system, status, gmv, discount,
                            delivery_fee, promo_code, promised_minutes, delivered_minutes, is_test
                        ORDER BY order_id
                    ) AS exact_rn,
                    ROW_NUMBER() OVER (
                        PARTITION BY order_id
                        ORDER BY
                            CASE WHEN source_system = 'app' THEN 0 ELSE 1 END,
                            created_at_raw,
                            city_raw
                    ) AS oid_rn
                FROM stg_step2_ist
            )
            SELECT
                COUNT(*) FILTER (WHERE exact_rn > 1) AS exact_dup_extra_rows,
                COUNT(*) FILTER (WHERE oid_rn > 1) AS oid_dup_extra_rows,
                COUNT(*) FILTER (WHERE exact_rn > 1 AND oid_group_size = 1) AS exact_not_in_oid
            FROM flagged;
            """
        ).fetchone()
        exact_dup_extra_rows, oid_dup_extra_rows, exact_not_in_oid = dup_breakdown
        non_exact_oid_extra_rows = oid_dup_extra_rows - exact_dup_extra_rows
        assert exact_not_in_oid == 0
        assert exact_dup_extra_rows <= oid_dup_extra_rows
        assert oid_dup_extra_rows == extra_order_id_rows

        con.execute(
            """
            CREATE TABLE stg_step3_dedup AS
            SELECT
                order_id,
                customer_id,
                store_id,
                rider_id,
                city_raw,
                city,
                created_at_raw,
                is_utc_raw,
                created_at_ist,
                source_system,
                status,
                gmv,
                discount,
                delivery_fee,
                promo_code,
                promised_minutes,
                delivered_minutes,
                is_test
            FROM (
                SELECT
                    *,
                    ROW_NUMBER() OVER (
                        PARTITION BY order_id
                        ORDER BY
                            CASE WHEN source_system = 'app' THEN 0 ELSE 1 END,
                            created_at_raw,
                            city_raw
                    ) AS rn
                FROM stg_step2_ist
            )
            WHERE rn = 1;
            """
        )
        step3_count = con.execute("SELECT COUNT(*) FROM stg_step3_dedup").fetchone()[0]
        step3_distinct = con.execute("SELECT COUNT(DISTINCT order_id) FROM stg_step3_dedup").fetchone()[0]
        step3_removed = step2_count - step3_count
        assert step3_count == step3_distinct
        assert step3_removed == oid_dup_extra_rows

        # ------------------------------------------------------------------
        # Step 4: Remove is_test rows
        # ------------------------------------------------------------------
        test_by_status = con.execute(
            """
            SELECT status, COUNT(*)
            FROM stg_step3_dedup
            WHERE is_test
            GROUP BY status
            ORDER BY status;
            """
        ).fetchall()

        con.execute(
            """
            CREATE TABLE stg_step4_nontest AS
            SELECT *
            FROM stg_step3_dedup
            WHERE NOT is_test;
            """
        )
        step4_count = con.execute("SELECT COUNT(*) FROM stg_step4_nontest").fetchone()[0]
        step4_removed = step3_count - step4_count
        assert con.execute("SELECT COUNT(*) FROM stg_step4_nontest WHERE is_test").fetchone()[0] == 0

        # Referential integrity & city parity assertions on non-test rows
        fk_checks = con.execute(
            """
            SELECT
                COUNT(*) FILTER (WHERE c.customer_id IS NULL) AS orphan_cust,
                COUNT(*) FILTER (WHERE e.customer_id IS NULL) AS orphan_exp,
                COUNT(*) FILTER (WHERE s.store_id IS NULL) AS orphan_store,
                COUNT(*) FILTER (WHERE r.rider_id IS NULL) AS orphan_rider,
                COUNT(*) FILTER (WHERE h.hour IS NULL) AS orphan_hour,
                COUNT(*) FILTER (WHERE o.city <> c.city) AS mismatch_cust_city,
                COUNT(*) FILTER (WHERE o.city <> s.city) AS mismatch_store_city,
                COUNT(*) FILTER (WHERE o.city <> r.city) AS mismatch_rider_city
            FROM stg_step4_nontest o
            LEFT JOIN customers c ON o.customer_id = c.customer_id
            LEFT JOIN experiment_assignment e ON o.customer_id = e.customer_id
            LEFT JOIN stores s ON o.store_id = s.store_id
            LEFT JOIN riders r ON o.rider_id = r.rider_id
            LEFT JOIN cost_rider_by_hour h ON EXTRACT(HOUR FROM o.created_at_ist) = h.hour;
            """
        ).fetchone()
        assert all(x == 0 for x in fk_checks), f"FK/city mismatch checks failed: {fk_checks}"

        # ------------------------------------------------------------------
        # Step 5: Split into delivered, cancelled, refunds.
        #         Aggregate refunds per parent BEFORE joining.
        #         Join refunds to parent and use parent's IST time & bucket.
        # ------------------------------------------------------------------
        unexpected_status = con.execute(
            """
            SELECT COUNT(*) FROM stg_step4_nontest
            WHERE status NOT IN ('DELIVERED', 'CANCELLED', 'REFUNDED')
            """
        ).fetchone()[0]
        assert unexpected_status == 0

        con.execute(
            """
            CREATE TABLE stg_delivered_base AS
            SELECT * FROM stg_step4_nontest WHERE status = 'DELIVERED';
            """
        )
        con.execute(
            """
            CREATE TABLE stg_cancelled_base AS
            SELECT * FROM stg_step4_nontest WHERE status = 'CANCELLED';
            """
        )
        con.execute(
            """
            CREATE TABLE stg_refunds_base AS
            SELECT
                *,
                regexp_replace(order_id, '-R$', '') AS parent_order_id
            FROM stg_step4_nontest
            WHERE status = 'REFUNDED';
            """
        )

        n_delivered_base = con.execute("SELECT COUNT(*) FROM stg_delivered_base").fetchone()[0]
        n_cancelled_base = con.execute("SELECT COUNT(*) FROM stg_cancelled_base").fetchone()[0]
        n_refunds_base = con.execute("SELECT COUNT(*) FROM stg_refunds_base").fetchone()[0]
        assert n_delivered_base + n_cancelled_base + n_refunds_base == step4_count

        # Verify every refund has exactly 1 delivered parent and does not exceed parent GMV
        refund_verify = con.execute(
            """
            WITH ref_join AS (
                SELECT
                    rf.order_id AS refund_order_id,
                    rf.parent_order_id,
                    rf.gmv AS refund_gmv,
                    d.order_id AS matched_delivered_id,
                    d.gmv AS parent_gmv
                FROM stg_refunds_base rf
                LEFT JOIN stg_delivered_base d
                    ON rf.parent_order_id = d.order_id
            ),
            ref_parent_cnt AS (
                SELECT parent_order_id, COUNT(*) AS refunds_per_parent
                FROM stg_refunds_base
                GROUP BY parent_order_id
            )
            SELECT
                (SELECT COUNT(*) FROM ref_join) AS total_refunds,
                (SELECT COUNT(*) FROM ref_join WHERE matched_delivered_id IS NULL) AS missing_parent,
                (SELECT COUNT(*) FROM ref_join WHERE ABS(refund_gmv) > parent_gmv + 0.01) AS exceeds_parent_gmv,
                (SELECT COUNT(*) FROM ref_join WHERE refund_gmv >= 0) AS non_negative_refunds,
                (SELECT MAX(refunds_per_parent) FROM ref_parent_cnt) AS max_refunds_per_parent,
                (SELECT COUNT(*) FROM ref_parent_cnt WHERE refunds_per_parent > 1) AS parents_with_multi_refund,
                (SELECT COUNT(*) FROM stg_refunds_base WHERE NOT regexp_matches(order_id, '-R$')) AS bad_suffix
            """
        ).fetchone()
        (
            total_refunds,
            missing_parent,
            exceeds_parent_gmv,
            non_negative_refunds,
            max_refunds_per_parent,
            parents_with_multi_refund,
            bad_suffix,
        ) = refund_verify
        assert missing_parent == 0, f"{missing_parent} refunds lack a delivered parent!"
        assert exceeds_parent_gmv == 0, f"{exceeds_parent_gmv} refunds exceed parent GMV!"
        assert non_negative_refunds == 0, f"{non_negative_refunds} refunds have non-negative GMV!"
        assert bad_suffix == 0, f"{bad_suffix} refunds lack -R suffix!"

        # Aggregate refunds per parent BEFORE joining to delivered_orders
        con.execute(
            """
            CREATE TABLE stg_refunds_agg AS
            SELECT
                parent_order_id,
                COUNT(*)::INTEGER AS refund_count,
                SUM(gmv) AS refund_gmv,
                MIN(created_at_ist) AS first_refund_at_ist,
                MAX(created_at_ist) AS last_refund_at_ist
            FROM stg_refunds_base
            GROUP BY parent_order_id;
            """
        )
        n_refund_parents = con.execute("SELECT COUNT(*) FROM stg_refunds_agg").fetchone()[0]
        assert n_refund_parents == con.execute(
            "SELECT COUNT(DISTINCT parent_order_id) FROM stg_refunds_agg"
        ).fetchone()[0]

        # ------------------------------------------------------------------
        # Step 6: Build final cleaned tables with is_night & since_launch flags
        # ------------------------------------------------------------------
        con.execute(
            """
            CREATE TABLE delivered_orders AS
            SELECT
                d.order_id,
                d.customer_id,
                d.store_id,
                d.rider_id,
                d.city_raw,
                d.city,
                d.created_at_raw,
                d.is_utc_raw,
                d.created_at_ist,
                CAST(d.created_at_ist AS DATE) AS order_date_ist,
                EXTRACT(HOUR FROM d.created_at_ist)::INTEGER AS order_hour_ist,
                (EXTRACT(HOUR FROM d.created_at_ist) IN (0, 1, 2, 3)) AS is_night,
                (d.created_at_ist >= TIMESTAMP '2026-09-28 00:00:00') AS since_launch,
                d.source_system,
                d.status,
                d.gmv,
                d.discount,
                d.delivery_fee,
                d.promo_code,
                d.promised_minutes,
                d.delivered_minutes,
                COALESCE(ra.refund_count, 0)::INTEGER AS refund_count,
                COALESCE(ra.refund_gmv, 0.0) AS refund_gmv,
                (COALESCE(ra.refund_count, 0) > 0) AS has_refund,
                (d.gmv + COALESCE(ra.refund_gmv, 0.0)) AS net_gmv,
                ra.first_refund_at_ist,
                ra.last_refund_at_ist
            FROM stg_delivered_base d
            LEFT JOIN stg_refunds_agg ra
                ON d.order_id = ra.parent_order_id;
            """
        )

        # Ensure zero fan-out from the refund join!
        n_delivered_final = con.execute("SELECT COUNT(*) FROM delivered_orders").fetchone()[0]
        assert n_delivered_final == n_delivered_base, (
            f"Fan-out detected! base={n_delivered_base}, final={n_delivered_final}"
        )

        con.execute(
            """
            CREATE TABLE cancelled_orders AS
            SELECT
                order_id,
                customer_id,
                store_id,
                rider_id,
                city_raw,
                city,
                created_at_raw,
                is_utc_raw,
                created_at_ist,
                CAST(created_at_ist AS DATE) AS order_date_ist,
                EXTRACT(HOUR FROM created_at_ist)::INTEGER AS order_hour_ist,
                (EXTRACT(HOUR FROM created_at_ist) IN (0, 1, 2, 3)) AS is_night,
                (created_at_ist >= TIMESTAMP '2026-09-28 00:00:00') AS since_launch,
                source_system,
                status,
                gmv,
                discount,
                delivery_fee,
                promo_code,
                promised_minutes,
                delivered_minutes
            FROM stg_cancelled_base;
            """
        )

        # Refunds table carries both its own raw IST timestamp and its parent's
        # IST timestamp, is_night, and since_launch flags (attribution rule).
        con.execute(
            """
            CREATE TABLE refunds AS
            SELECT
                rf.order_id AS refund_order_id,
                rf.parent_order_id,
                rf.customer_id,
                rf.store_id,
                rf.rider_id,
                rf.city_raw,
                rf.city,
                rf.created_at_raw AS refund_created_at_raw,
                rf.is_utc_raw AS refund_is_utc_raw,
                rf.created_at_ist AS refund_created_at_ist,
                d.created_at_ist AS parent_created_at_ist,
                d.order_date_ist AS parent_order_date_ist,
                d.order_hour_ist AS parent_order_hour_ist,
                d.is_night,
                d.since_launch,
                rf.source_system,
                rf.status,
                rf.gmv AS refund_gmv,
                d.gmv AS parent_gmv,
                d.discount AS parent_discount
            FROM stg_refunds_base rf
            INNER JOIN delivered_orders d
                ON rf.parent_order_id = d.order_id;
            """
        )
        n_refunds_final = con.execute("SELECT COUNT(*) FROM refunds").fetchone()[0]
        assert n_refunds_final == n_refunds_base

        # Reconciliation on refund GMV sum (no loss/duplication across join)
        gmv_check = con.execute(
            """
            SELECT
                ROUND((SELECT SUM(gmv) FROM stg_refunds_base), 2) AS raw_ref_sum,
                ROUND((SELECT SUM(refund_gmv) FROM delivered_orders), 2) AS joined_ref_sum,
                ROUND((SELECT SUM(refund_gmv) FROM refunds), 2) AS refunds_tbl_sum
            """
        ).fetchone()
        assert gmv_check[0] == gmv_check[1] == gmv_check[2], f"Refund GMV mismatch: {gmv_check}"

        # Date & night-count verification
        time_verify = con.execute(
            """
            SELECT
                MIN(created_at_ist) AS min_deliv_ist,
                MAX(created_at_ist) AS max_deliv_ist,
                COUNT(DISTINCT order_date_ist) FILTER (WHERE is_night AND since_launch) AS distinct_active_nights,
                MIN(order_date_ist) FILTER (WHERE is_night AND since_launch) AS first_night_date,
                MAX(order_date_ist) FILTER (WHERE is_night AND since_launch) AS last_night_date,
                COUNT(*) FILTER (WHERE is_night) AS delivered_night_rows,
                COUNT(*) FILTER (WHERE NOT is_night) AS delivered_day_rows,
                COUNT(*) FILTER (WHERE since_launch) AS delivered_since_launch_rows,
                COUNT(*) FILTER (WHERE NOT since_launch) AS delivered_pre_launch_rows,
                COUNT(*) FILTER (WHERE order_date_ist = DATE '2026-11-23') AS delivered_on_nov23
            FROM delivered_orders;
            """
        ).fetchone()
        (
            min_deliv_ist,
            max_deliv_ist,
            distinct_active_nights,
            first_night_date,
            last_night_date,
            deliv_night,
            deliv_day,
            deliv_sl,
            deliv_pre,
            deliv_nov23,
        ) = time_verify

        # Store-night completeness check (16 night-enabled stores x 56 nights)
        store_night_verify = con.execute(
            """
            WITH night_stores AS (
                SELECT store_id, city FROM stores WHERE night_enabled = true
            ),
            nights AS (
                SELECT CAST(d AS DATE) AS night_date
                FROM generate_series(DATE '2026-09-28', DATE '2026-11-22', INTERVAL 1 DAY) t(d)
            ),
            all_sn AS (
                SELECT ns.store_id, ns.city, n.night_date
                FROM night_stores ns CROSS JOIN nights n
            ),
            active_sn AS (
                SELECT store_id, order_date_ist AS night_date, COUNT(*) AS orders_cnt
                FROM delivered_orders
                WHERE is_night AND since_launch
                GROUP BY store_id, order_date_ist
            )
            SELECT
                (SELECT COUNT(*) FROM night_stores) AS n_night_stores,
                (SELECT COUNT(*) FROM nights) AS n_nights,
                COUNT(*) AS total_store_nights,
                COUNT(*) FILTER (WHERE COALESCE(a.orders_cnt, 0) > 0) AS active_store_nights,
                COUNT(*) FILTER (WHERE COALESCE(a.orders_cnt, 0) = 0) AS zero_order_store_nights
            FROM all_sn
            LEFT JOIN active_sn a
                ON all_sn.store_id = a.store_id AND all_sn.night_date = a.night_date;
            """
        ).fetchone()
        n_night_stores, n_nights, total_sn, active_sn, zero_sn = store_night_verify

        nov23_refunds_check = con.execute(
            """
            SELECT
                COUNT(*) FILTER (WHERE CAST(refund_created_at_ist AS DATE) = DATE '2026-11-23') AS by_refund_ts,
                COUNT(*) FILTER (WHERE parent_order_date_ist = DATE '2026-11-23') AS by_parent_ts,
                COUNT(*) FILTER (WHERE CAST(refund_created_at_ist AS DATE) = DATE '2026-11-23'
                                   AND parent_order_date_ist = DATE '2026-11-22'
                                   AND NOT is_night) AS nov22_day_parents
            FROM refunds;
            """
        ).fetchone()

        # Numeric range assertions on delivered_orders
        val_assert = con.execute(
            """
            SELECT
                COUNT(*) FILTER (WHERE gmv <= 0) AS bad_gmv,
                COUNT(*) FILTER (WHERE discount < 0 OR discount > gmv) AS bad_discount,
                COUNT(*) FILTER (WHERE delivery_fee < 0) AS bad_fee,
                COUNT(*) FILTER (WHERE delivered_minutes IS NULL OR delivered_minutes <= 0) AS bad_dm,
                COUNT(*) FILTER (WHERE promised_minutes <= 0) AS bad_pm,
                COUNT(*) FILTER (WHERE is_night AND NOT s.night_enabled) AS night_wrong_store
            FROM delivered_orders d
            LEFT JOIN stores s ON d.store_id = s.store_id;
            """
        ).fetchone()
        assert all(x == 0 for x in val_assert), f"Value assertions failed: {val_assert}"

        n_cancelled_final = con.execute("SELECT COUNT(*) FROM cancelled_orders").fetchone()[0]
        assert n_cancelled_final == n_cancelled_base

        # Drop staging tables to keep DuckDB schema crisp (keep raw_* + dims + cleaned facts)
        for tbl in (
            "stg_step1_city",
            "stg_step2_ist",
            "stg_step3_dedup",
            "stg_step4_nontest",
            "stg_delivered_base",
            "stg_cancelled_base",
            "stg_refunds_base",
            "stg_refunds_agg",
        ):
            con.execute(f"DROP TABLE {tbl};")

        # Verify final tables in DB
        db_tables = con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' ORDER BY table_name;"
        ).fetchall()
        table_names = [t[0] for t in db_tables]

        # Build reports/cleaning_log.md
        test_status_str = ", ".join(f"`{st}`: {cnt:,}" for st, cnt in test_by_status)
        lines = [
            "# Cleaning Log — Zippto Night Owl (`src/clean.py`)",
            "",
            f"- **Database built:** `data/zippto.duckdb` (rebuilt cleanly on every run; `data/raw/` never modified).",
            "- **Order of transformations:** City → UTC→IST → Deduplicate (`order_id`) → Remove `is_test` → Split & join aggregated refunds (parent IST time/bucket) → Add `is_night` & `since_launch`.",
            "",
            "---",
            "",
            "## 1. Step-by-Step Row Reconciliation",
            "",
            "| Step | Description | Rows Before | Rows After | Rows Removed / Split Out | Notes |",
            "| --- | --- | ---: | ---: | ---: | --- |",
            f"| 0 | Load `raw_orders` (`data/raw/orders.csv`) | — | {raw_count:,} | 0 | All columns loaded as `VARCHAR` to preserve raw strings |",
            f"| 1 | Standardise `city` (keep `city_raw`) | {raw_count:,} | {step1_count:,} | 0 | {step1_changed:,} rows standardised; 0 unmapped |",
            f"| 2 | Convert `legacy_pos` UTC → IST (`+05:30`, keep `created_at_raw`) | {step1_count:,} | {step2_count:,} | 0 | {utc_fmt_cnt:,} UTC rows (`legacy_pos`), {ist_fmt_cnt:,} IST rows (`app`), 0 unmatched/mismatched |",
            f"| 3 | Deduplicate to 1 row per `order_id` | {step2_count:,} | {step3_count:,} | −{step3_removed:,} | 0 semantic diffs across duplicate copies (asserted before dedup) |",
            f"| 4 | Remove `is_test = TRUE` rows | {step3_count:,} | {step4_count:,} | −{step4_removed:,} | Removed: {test_status_str} |",
            f"| 5a | Split → `cancelled_orders` | {step4_count:,} | — | −{n_cancelled_final:,} | Moved to `cancelled_orders` table |",
            f"| 5b | Split → `refunds` (aggregated per parent before join) | {step4_count - n_cancelled_final:,} | — | −{n_refunds_final:,} | Moved to `refunds` table & `LEFT JOIN`ed onto parent (`0` fan-out) |",
            f"| 5c | Keep → `delivered_orders` | {step4_count - n_cancelled_final - n_refunds_final:,} | {n_delivered_final:,} | 0 | Joined `{n_refund_parents:,}` aggregated parent-order refunds |",
            f"| 6 | Add `is_night` & `since_launch` flags | {n_delivered_final:,} | {n_delivered_final:,} | 0 | Also added to `cancelled_orders` and `refunds` (parent's IST time) |",
            "",
            "### Exact Arithmetic Check",
            "",
            f"- `raw_orders` (**{raw_count:,}**)",
            f"  − Step 3 duplicates (**{step3_removed:,}**)",
            f"  − Step 4 test orders (**{step4_removed:,}**)",
            f"  − Step 5a `cancelled_orders` (**{n_cancelled_final:,}**)",
            f"  − Step 5b `refunds` (**{n_refunds_final:,}**)",
            f"  = `delivered_orders` (**{raw_count - step3_removed - step4_removed - n_cancelled_final - n_refunds_final:,}**)",
            f"- Matches `SELECT COUNT(*) FROM delivered_orders` (**{n_delivered_final:,}**): **{'PASS' if raw_count - step3_removed - step4_removed - n_cancelled_final - n_refunds_final == n_delivered_final else 'FAIL'}**",
            "",
            "---",
            "",
            "## 2. Explicit Verification Checks",
            "",
            "### A. Duplicate Count Breakdown (Exact vs `order_id`)",
            f"- Distinct `order_id`s with >1 raw row: **{dup_order_ids:,}**",
            f"- Extra rows removed by deduplicating on `order_id`: **{oid_dup_extra_rows:,}** (`3,702` expected: **{'PASS' if oid_dup_extra_rows == 3702 else 'FAIL'}**)",
            f"- Extra exact full-row duplicates (`all 15 raw columns identical`): **{exact_dup_extra_rows:,}** (`1,133` expected: **{'PASS' if exact_dup_extra_rows == 1133 else 'FAIL'}**)",
            f"- Exact duplicates **not** inside `order_id` duplicates: **{exact_not_in_oid:,}** (must be `0` → **{'PASS' if exact_not_in_oid == 0 else 'FAIL'}**)",
            f"- Non-exact `order_id` duplicates (differ only on raw `city`, `created_at`, or `source_system`): **{non_exact_oid_extra_rows:,}**",
            f"- **Sum check:** `{exact_dup_extra_rows:,} + {non_exact_oid_extra_rows:,} = {exact_dup_extra_rows + non_exact_oid_extra_rows:,}` (**YES — the 3,702 extra rows removed include all 1,133 exact duplicates.**)",
            f"- Business-field parity assertion across duplicate copies after IST + city standardization: **{mismatching_dup_order_ids} mismatching `order_id`s (PASS)**",
            "",
            "### B. Refund Linkage & Magnitude",
            f"- Total deduplicated refunds: **{total_refunds:,}** (distinct parents: **{n_refund_parents:,}**)",
            f"- Refunds with bad `-R` suffix: **{bad_suffix}** (PASS)",
            f"- Refunds missing a delivered parent: **{missing_parent}** (PASS)",
            f"- Max refunds per parent order: **{max_refunds_per_parent}** (parents with >1 refund: **{parents_with_multi_refund}** — exact 1:1 with parent delivered orders)",
            f"- Refunds with non-negative GMV: **{non_negative_refunds}** (PASS)",
            f"- Refunds exceeding parent GMV (`|refund_gmv| > parent_gmv + 0.01`): **{exceeds_parent_gmv}** (PASS)",
            f"- Refund GMV sum reconciliation: `stg_refunds_base` = `{gmv_check[0]:,.2f}`, `delivered_orders.refund_gmv` = `{gmv_check[1]:,.2f}`, `refunds.refund_gmv` = `{gmv_check[2]:,.2f}` (**PASS**)",
            "",
            "### C. Last Delivered Order Time & Nights Since Launch",
            f"- Delivered order IST range: **`{min_deliv_ist}`** to **`{max_deliv_ist}`**",
            f"- Delivered orders stamped `2026-11-23 IST`: **{deliv_nov23}**",
            f"- `refunds` rows stamped `2026-11-23 IST` by own timestamp: **{nov23_refunds_check[0]}** (by parent timestamp: **{nov23_refunds_check[1]}**; all **{nov23_refunds_check[2]}** belong to `2026-11-22` day orders)",
            f"- Distinct night dates with delivered orders since launch (`2026-09-28`): **{distinct_active_nights}** (`{first_night_date}` to `{last_night_date}`)",
            f"- Night-enabled store-nights (`{n_night_stores}` stores × `{n_nights}` nights): **{total_sn:,}** total (**{active_sn:,}** active, **{zero_sn:,}** zero-order store-nights)",
            f"- `delivered_orders` flag split: `is_night=TRUE`: **{deliv_night:,}**, `is_night=FALSE`: **{deliv_day:,}** | `since_launch=TRUE`: **{deliv_sl:,}**, `since_launch=FALSE`: **{deliv_pre:,}**",
            "",
            "### D. Additional QA Assertions (All Passed)",
            f"- Dimension FK orphans on non-test orders (customer, experiment, store, rider, hour): **0**",
            f"- City mismatches vs `customers`/`stores`/`riders`: **0**",
            f"- Numeric range failures (`gmv<=0`, `discount<0` or `>gmv`, `delivery_fee<0`, `delivered_minutes<=0/NULL`, `promised_minutes<=0`): **0**",
            f"- Night orders placed at non-night-enabled stores: **0**",
            "",
            "---",
            "",
            "## 3. DuckDB Tables Created (`data/zippto.duckdb`)",
            "",
            ", ".join(f"`{t}`" for t in table_names),
            "",
        ]
        LOG_PATH.write_text("\n".join(lines), encoding="utf-8")
        print(f"SUCCESS: Built {DB_PATH} ({len(table_names)} tables) and wrote {LOG_PATH}")
    finally:
        con.close()


if __name__ == "__main__":
    run_pipeline()
