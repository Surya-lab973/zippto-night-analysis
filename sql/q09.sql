-- Q9: Refund rate (refunded GMV as % of GMV) for night and day orders since launch
-- Refunds are negative rows attributed to the parent order's IST timestamp & day/night bucket.
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS day_night,
    COUNT(*) AS delivered_orders,
    COUNT(*) FILTER (WHERE has_refund) AS refunded_orders,
    ROUND(100.0 * COUNT(*) FILTER (WHERE has_refund) / COUNT(*), 2) AS refund_order_rate_pct,
    ROUND(SUM(gmv), 2) AS gross_gmv,
    ROUND(ABS(SUM(refund_gmv)), 2) AS refunded_gmv_abs,
    ROUND(100.0 * ABS(SUM(refund_gmv)) / SUM(gmv), 2) AS refund_gmv_rate_pct
FROM delivered_orders
WHERE since_launch = TRUE
GROUP BY is_night
ORDER BY is_night DESC;
