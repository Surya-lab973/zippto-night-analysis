/*
 * Margin Analysis SQL (since launch: >= 2026-09-28 00:00:00 IST, delivered orders only)
 *
 * Verbatim cost_sheet.json:
 *   "gross_margin_on_goods": 0.22
 *   "packaging_cost_per_order": 7.0
 *   "night_store_cost_per_store_per_night_inr": 2300.0
 *   "notes": "Net revenue = 22% of (GMV - discount) + delivery fee. Night store cost
 *             applies to night-enabled stores for every night (00:00-04:00 IST) since
 *             launch, spread over that store-night's orders."
 *
 * Margin formulas (refund_gmv <= 0 on delivered_orders, attributed to parent IST time):
 *   Primary (Option B):     net_revenue_b = 0.22 * (gmv + refund_gmv - discount) + delivery_fee
 *   Sensitivity (Option C): net_revenue_c = 0.22 * (gmv - discount) + delivery_fee + refund_gmv
 *   Contribution margin  = net_revenue - rider_cost - packaging_cost - night_store_cost
 *
 * Hour-band store-cost allocation rule:
 *   Night hours (0, 1, 2, 3) form one single hour band ('00:00-03:59 (Night, ₹58 rider)'),
 *   matching cost_rider_by_hour.csv. Therefore 100% of each city's night store cost
 *   (4 night-enabled stores x 56 nights x ₹2,300 = ₹515,200/city) is allocated to that
 *   band, and ₹0.00 to all day bands ('04:00-05:59', '06:00-21:59', '22:00-23:59').
 */

-- [PART: night_vs_day]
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
total_store_cost AS (
    SELECT COUNT(*) * (SELECT store_night_rate FROM params) AS night_store_cost
    FROM stores s CROSS JOIN nights n
    WHERE s.night_enabled = TRUE
),
base AS (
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
    INNER JOIN cost_rider_by_hour r ON d.order_hour_ist = r.hour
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
        SUM(net_rev_b) AS net_rev_b,
        SUM(net_rev_c) AS net_rev_c,
        SUM(rider_cost) AS rider_cost,
        SUM(packaging_cost) AS packaging_cost,
        CASE WHEN is_night THEN (SELECT night_store_cost FROM total_store_cost) ELSE 0.0 END AS store_cost
    FROM base
    GROUP BY is_night
)
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS day_night,
    delivered_orders,
    ROUND(gross_gmv / delivered_orders, 2) AS gmv_per_ord,
    ROUND(discounts / delivered_orders, 2) AS disc_per_ord,
    ROUND(refund_gmv / delivered_orders, 2) AS refund_per_ord,
    ROUND(delivery_fee / delivered_orders, 2) AS fee_per_ord,
    ROUND(net_rev_b / delivered_orders, 2) AS rev_b_per_ord,
    ROUND(rider_cost / delivered_orders, 2) AS rider_per_ord,
    ROUND(packaging_cost / delivered_orders, 2) AS pkg_per_ord,
    ROUND(store_cost / delivered_orders, 2) AS store_per_ord,
    ROUND((net_rev_b - rider_cost - packaging_cost - store_cost) / delivered_orders, 2) AS cm_b_per_ord,
    ROUND(net_rev_c / delivered_orders, 2) AS rev_c_per_ord,
    ROUND((net_rev_c - rider_cost - packaging_cost - store_cost) / delivered_orders, 2) AS cm_c_per_ord,
    ROUND(net_rev_b - rider_cost - packaging_cost - store_cost, 2) AS cm_b_total,
    ROUND(net_rev_c - rider_cost - packaging_cost - store_cost, 2) AS cm_c_total
FROM agg
ORDER BY is_night DESC;

-- [PART: by_city]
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
        COUNT(*) * (SELECT store_night_rate FROM params) AS night_store_cost
    FROM stores s CROSS JOIN nights n
    WHERE s.night_enabled = TRUE
    GROUP BY s.city
),
base AS (
    SELECT
        d.city,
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
    INNER JOIN cost_rider_by_hour r ON d.order_hour_ist = r.hour
    WHERE d.since_launch = TRUE
),
agg AS (
    SELECT
        b.city,
        b.is_night,
        COUNT(*) AS delivered_orders,
        SUM(b.gmv) AS gross_gmv,
        SUM(b.discount) AS discounts,
        SUM(b.refund_gmv) AS refund_gmv,
        SUM(b.delivery_fee) AS delivery_fee,
        SUM(b.net_rev_b) AS net_rev_b,
        SUM(b.net_rev_c) AS net_rev_c,
        SUM(b.rider_cost) AS rider_cost,
        SUM(b.packaging_cost) AS packaging_cost,
        CASE WHEN b.is_night THEN c.night_store_cost ELSE 0.0 END AS store_cost
    FROM base b
    INNER JOIN city_store_cost c ON b.city = c.city
    GROUP BY b.city, b.is_night, c.night_store_cost
)
SELECT
    city,
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS day_night,
    delivered_orders,
    ROUND(gross_gmv / delivered_orders, 2) AS gmv_per_ord,
    ROUND(discounts / delivered_orders, 2) AS disc_per_ord,
    ROUND(refund_gmv / delivered_orders, 2) AS refund_per_ord,
    ROUND(delivery_fee / delivered_orders, 2) AS fee_per_ord,
    ROUND(net_rev_b / delivered_orders, 2) AS rev_b_per_ord,
    ROUND(rider_cost / delivered_orders, 2) AS rider_per_ord,
    ROUND(packaging_cost / delivered_orders, 2) AS pkg_per_ord,
    ROUND(store_cost / delivered_orders, 2) AS store_per_ord,
    ROUND((net_rev_b - rider_cost - packaging_cost - store_cost) / delivered_orders, 2) AS cm_b_per_ord,
    ROUND(net_rev_c / delivered_orders, 2) AS rev_c_per_ord,
    ROUND((net_rev_c - rider_cost - packaging_cost - store_cost) / delivered_orders, 2) AS cm_c_per_ord,
    ROUND(net_rev_b - rider_cost - packaging_cost - store_cost, 2) AS cm_b_total,
    ROUND(net_rev_c - rider_cost - packaging_cost - store_cost, 2) AS cm_c_total
FROM agg
ORDER BY is_night DESC, city;

-- [PART: by_hour_band_x_city]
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
        COUNT(*) * (SELECT store_night_rate FROM params) AS night_store_cost
    FROM stores s CROSS JOIN nights n
    WHERE s.night_enabled = TRUE
    GROUP BY s.city
),
base AS (
    SELECT
        d.city,
        CASE
            WHEN d.order_hour_ist BETWEEN 0 AND 3 THEN '00:00-03:59 (Night)'
            WHEN d.order_hour_ist BETWEEN 4 AND 5 THEN '04:00-05:59 (Early AM)'
            WHEN d.order_hour_ist BETWEEN 6 AND 21 THEN '06:00-21:59 (Core Day)'
            ELSE '22:00-23:59 (Late Eve)'
        END AS hour_band,
        CASE
            WHEN d.order_hour_ist BETWEEN 0 AND 3 THEN 1
            WHEN d.order_hour_ist BETWEEN 4 AND 5 THEN 2
            WHEN d.order_hour_ist BETWEEN 6 AND 21 THEN 3
            ELSE 4
        END AS band_sort,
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
    INNER JOIN cost_rider_by_hour r ON d.order_hour_ist = r.hour
    WHERE d.since_launch = TRUE
),
agg AS (
    SELECT
        b.city,
        b.hour_band,
        b.band_sort,
        b.is_night,
        COUNT(*) AS delivered_orders,
        SUM(b.gmv) AS gross_gmv,
        SUM(b.discount) AS discounts,
        SUM(b.refund_gmv) AS refund_gmv,
        SUM(b.delivery_fee) AS delivery_fee,
        SUM(b.net_rev_b) AS net_rev_b,
        SUM(b.net_rev_c) AS net_rev_c,
        SUM(b.rider_cost) AS rider_cost,
        SUM(b.packaging_cost) AS packaging_cost,
        CASE WHEN b.is_night THEN c.night_store_cost ELSE 0.0 END AS store_cost
    FROM base b
    INNER JOIN city_store_cost c ON b.city = c.city
    GROUP BY b.city, b.hour_band, b.band_sort, b.is_night, c.night_store_cost
)
SELECT
    city,
    hour_band,
    delivered_orders,
    ROUND(gross_gmv / delivered_orders, 2) AS gmv_per_ord,
    ROUND(discounts / delivered_orders, 2) AS disc_per_ord,
    ROUND(refund_gmv / delivered_orders, 2) AS refund_per_ord,
    ROUND(delivery_fee / delivered_orders, 2) AS fee_per_ord,
    ROUND(net_rev_b / delivered_orders, 2) AS rev_b_per_ord,
    ROUND(rider_cost / delivered_orders, 2) AS rider_per_ord,
    ROUND(packaging_cost / delivered_orders, 2) AS pkg_per_ord,
    ROUND(store_cost / delivered_orders, 2) AS store_per_ord,
    ROUND((net_rev_b - rider_cost - packaging_cost - store_cost) / delivered_orders, 2) AS cm_b_per_ord,
    ROUND(net_rev_c / delivered_orders, 2) AS rev_c_per_ord,
    ROUND((net_rev_c - rider_cost - packaging_cost - store_cost) / delivered_orders, 2) AS cm_c_per_ord
FROM agg
ORDER BY city, band_sort;
