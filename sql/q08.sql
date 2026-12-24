-- Q8: Night repeat rate (customer-level)
-- % of customers with >= 1 delivered night order since launch who placed >= 2.
WITH customer_night_orders AS (
    SELECT
        customer_id,
        COUNT(*) AS night_order_count
    FROM delivered_orders
    WHERE since_launch = TRUE
      AND is_night = TRUE
    GROUP BY customer_id
)
SELECT
    COUNT(*) AS night_customers_1plus,
    COUNT(*) FILTER (WHERE night_order_count >= 2) AS night_customers_2plus,
    ROUND(100.0 * COUNT(*) FILTER (WHERE night_order_count >= 2) / COUNT(*), 2) AS night_repeat_rate_pct,
    ROUND(AVG(night_order_count), 2) AS avg_night_orders_per_night_customer
FROM customer_night_orders;
