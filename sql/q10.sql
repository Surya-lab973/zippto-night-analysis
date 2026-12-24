-- Q10: Number of duplicate order rows removed (across all raw rows before status/test filtering)
WITH exact_flagged AS (
    SELECT
        order_id,
        ROW_NUMBER() OVER (
            PARTITION BY
                order_id, customer_id, store_id, rider_id, city,
                created_at, source_system, status, gmv, discount,
                delivery_fee, promo_code, promised_minutes, delivered_minutes, is_test
            ORDER BY order_id
        ) AS exact_rn
    FROM raw_orders
)
SELECT
    COUNT(*) AS raw_rows,
    COUNT(DISTINCT order_id) AS distinct_order_ids,
    COUNT(*) - COUNT(DISTINCT order_id) AS duplicate_order_rows_removed,
    COUNT(*) FILTER (WHERE exact_rn > 1) AS exact_full_row_duplicates
FROM exact_flagged;
