-- Q4: Average order value (gross GMV) for night and day orders since launch
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS day_night,
    COUNT(*) AS delivered_orders,
    ROUND(SUM(gmv), 2) AS gross_gmv,
    ROUND(AVG(gmv), 2) AS aov_gross_gmv,
    ROUND(MEDIAN(gmv), 2) AS median_gross_gmv
FROM delivered_orders
WHERE since_launch = TRUE
GROUP BY is_night
ORDER BY is_night DESC;
