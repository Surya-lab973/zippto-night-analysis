-- Q7: City with the most negative contribution margin per night order (since launch)
-- Primary (Option B); Sensitivity (Option C).
-- Night store cost = each city's night-enabled stores x 56 nights x 2,300 INR (incl. zero-order nights).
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
city_store_cost AS (
    SELECT
        s.city,
        COUNT(*) AS store_nights,
        COUNT(*) * (SELECT store_night_rate FROM params) AS night_store_cost
    FROM stores s
    CROSS JOIN nights n
    WHERE s.night_enabled = TRUE
    GROUP BY s.city
),
orders_enriched AS (
    SELECT
        d.city,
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
      AND d.is_night = TRUE
),
agg AS (
    SELECT
        o.city,
        COUNT(*) AS delivered_orders,
        SUM(o.gmv) AS gross_gmv,
        SUM(o.discount) AS discounts,
        SUM(o.refund_gmv) AS refund_gmv,
        SUM(o.delivery_fee) AS delivery_fee,
        SUM(o.net_rev_b) AS net_revenue_b,
        SUM(o.net_rev_c) AS net_revenue_c,
        SUM(o.rider_cost) AS rider_cost,
        SUM(o.packaging_cost) AS packaging_cost,
        c.store_nights,
        c.night_store_cost
    FROM orders_enriched o
    INNER JOIN city_store_cost c
        ON o.city = c.city
    GROUP BY o.city, c.store_nights, c.night_store_cost
)
SELECT
    RANK() OVER (ORDER BY (net_revenue_b - rider_cost - packaging_cost - night_store_cost) / delivered_orders ASC) AS worst_margin_rank_b,
    city,
    delivered_orders,
    store_nights,
    ROUND(night_store_cost / delivered_orders, 2) AS store_cost_per_order,
    ROUND(net_revenue_b - rider_cost - packaging_cost - night_store_cost, 2) AS cm_total_b,
    ROUND((net_revenue_b - rider_cost - packaging_cost - night_store_cost) / delivered_orders, 2) AS cm_per_order_b,
    ROUND(net_revenue_c - rider_cost - packaging_cost - night_store_cost, 2) AS cm_total_c,
    ROUND((net_revenue_c - rider_cost - packaging_cost - night_store_cost) / delivered_orders, 2) AS cm_per_order_c
FROM agg
ORDER BY worst_margin_rank_b;
