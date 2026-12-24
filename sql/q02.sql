-- Q2: Net GMV (GMV minus refunds) by city since launch, ranked
-- Note: refund_gmv is stored as negative (<= 0) and attributed to the parent order's IST timestamp.
SELECT
    RANK() OVER (ORDER BY SUM(gmv + refund_gmv) DESC) AS gmv_rank,
    city,
    COUNT(*) AS delivered_orders,
    ROUND(SUM(gmv), 2) AS gross_gmv,
    ROUND(SUM(refund_gmv), 2) AS refund_gmv,
    ROUND(SUM(gmv + refund_gmv), 2) AS net_gmv
FROM delivered_orders
WHERE since_launch = TRUE
GROUP BY city
ORDER BY gmv_rank;
