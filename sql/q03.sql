-- Q3: Share of orders since launch that are night orders (%)
-- Night = 00:00-04:00 IST (04:00 excluded, i.e., order_hour_ist IN (0, 1, 2, 3))
SELECT
    COUNT(*) FILTER (WHERE is_night) AS night_orders,
    COUNT(*) FILTER (WHERE NOT is_night) AS day_orders,
    COUNT(*) AS total_orders_since_launch,
    ROUND(100.0 * COUNT(*) FILTER (WHERE is_night) / COUNT(*), 4) AS night_order_share_pct
FROM delivered_orders
WHERE since_launch = TRUE;
