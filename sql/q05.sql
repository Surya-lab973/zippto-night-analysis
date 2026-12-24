-- Q5: On-time % (delivered_minutes <= promised_minutes) for night and day orders since launch
-- Note: Night orders have promised_minutes = 15; day orders have promised_minutes = 10.
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS day_night,
    COUNT(*) AS delivered_orders,
    MIN(promised_minutes) AS min_promised_min,
    MAX(promised_minutes) AS max_promised_min,
    COUNT(*) FILTER (WHERE delivered_minutes <= promised_minutes) AS on_time_orders_lte,
    ROUND(100.0 * COUNT(*) FILTER (WHERE delivered_minutes <= promised_minutes) / COUNT(*), 2) AS on_time_pct_lte,
    COUNT(*) FILTER (WHERE delivered_minutes = promised_minutes) AS exact_boundary_orders,
    ROUND(100.0 * COUNT(*) FILTER (WHERE delivered_minutes < promised_minutes) / COUNT(*), 2) AS on_time_pct_strict_lt,
    ROUND(AVG(delivered_minutes), 2) AS avg_delivered_minutes
FROM delivered_orders
WHERE since_launch = TRUE
GROUP BY is_night
ORDER BY is_night DESC;
