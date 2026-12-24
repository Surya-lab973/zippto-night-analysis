-- Q6: Contribution margin per order for night and day orders since launch
-- Primary (Option B): net_revenue_b = gross_margin_on_goods * (gmv + refund_gmv - discount) + delivery_fee
-- Sensitivity (Option C): net_revenue_c = gross_margin_on_goods * (gmv - discount) + delivery_fee + refund_gmv
-- Note: refund_gmv <= 0 on delivered_orders (attributed to parent order IST time & bucket).
-- Night store cost = all night-enabled stores x all nights since launch (incl. zero-order store-nights).
WITH params AS (
    SELECT
        gross_margin_on_goods AS gm_rate,
        packaging_cost_per_order AS pkg_cost,
        night_store_cost_per_store_per_night_inr AS store_night_rate
    FROM cost_sheet
),
nights AS (
    SELECT CAST(d AS DATE) AS night_date
    FROM generate_series(DATE '2026-09-28', DATE '2026-11-22', INTERVAL 1 DAY) t(d)
),
night_store_cost_total AS (
    SELECT
        COUNT(*) AS store_nights,
        COUNT(*) * (SELECT store_night_rate FROM params) AS total_night_store_cost
    FROM stores s
    CROSS JOIN nights n
    WHERE s.night_enabled = TRUE
),
orders_enriched AS (
    SELECT
        d.is_night,
        d.gmv,
        d.discount,
        d.refund_gmv,
        d.delivery_fee,
        p.gm_rate * (d.gmv + d.refund_gmv - d.discount) + d.delivery_fee AS net_rev_b,
        p.gm_rate * (d.gmv - d.discount) + d.delivery_fee + d.refund_gmv AS net_rev_c,
        r.rider_cost_per_order AS rider_cost,
        p.pkg_cost AS packaging_cost
    FROM delivered_orders d
    CROSS JOIN params p
    INNER JOIN cost_rider_by_hour r
        ON d.order_hour_ist = r.hour
    WHERE d.since_launch = TRUE
),
agg AS (
    SELECT
        is_night,
        COUNT(*) AS delivered_orders,
        SUM(gmv) AS gross_gmv,
        SUM(discount) AS discounts,
        SUM(refund_gmv) AS refund_gmv,
        SUM(delivery_fee) AS delivery_fee,
        SUM(net_rev_b) AS net_revenue_b,
        SUM(net_rev_c) AS net_revenue_c,
        SUM(rider_cost) AS rider_cost,
        SUM(packaging_cost) AS packaging_cost,
        CASE WHEN is_night THEN (SELECT total_night_store_cost FROM night_store_cost_total) ELSE 0.0 END AS night_store_cost
    FROM orders_enriched
    GROUP BY is_night
)
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS day_night,
    delivered_orders,
    ROUND(gross_gmv, 2) AS gross_gmv,
    ROUND(discounts, 2) AS discounts,
    ROUND(refund_gmv, 2) AS refund_gmv,
    ROUND(delivery_fee, 2) AS delivery_fee,
    ROUND(net_revenue_b, 2) AS net_revenue_b,
    ROUND(net_revenue_c, 2) AS net_revenue_c,
    ROUND(rider_cost, 2) AS rider_cost,
    ROUND(packaging_cost, 2) AS packaging_cost,
    ROUND(night_store_cost, 2) AS night_store_cost,
    ROUND(net_revenue_b - rider_cost - packaging_cost - night_store_cost, 2) AS cm_total_b,
    ROUND((net_revenue_b - rider_cost - packaging_cost - night_store_cost) / delivered_orders, 2) AS cm_per_order_b,
    ROUND(net_revenue_c - rider_cost - packaging_cost - night_store_cost, 2) AS cm_total_c,
    ROUND((net_revenue_c - rider_cost - packaging_cost - night_store_cost) / delivered_orders, 2) AS cm_per_order_c
FROM agg
ORDER BY is_night DESC;
