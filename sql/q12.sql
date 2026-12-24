-- Q12: Experiment — night orders per assigned user (free_delivery vs control) since launch, and % lift
-- ITT denominator: ALL 42,000 assigned users (including zero-order users).
-- Numerator: cleaned DELIVERED non-test night orders placed >= 2026-09-28 00:00:00 IST.
WITH user_night_orders AS (
    SELECT
        customer_id,
        COUNT(*) AS night_orders
    FROM delivered_orders
    WHERE since_launch = TRUE
      AND is_night = TRUE
    GROUP BY customer_id
),
group_stats AS (
    SELECT
        e.experiment_group,
        COUNT(*) AS assigned_users,
        COALESCE(SUM(u.night_orders), 0) AS total_night_orders,
        COALESCE(SUM(u.night_orders), 0)::DOUBLE / COUNT(*) AS night_orders_per_user
    FROM experiment_assignment e
    LEFT JOIN user_night_orders u
        ON e.customer_id = u.customer_id
    GROUP BY e.experiment_group
)
SELECT
    experiment_group,
    assigned_users,
    total_night_orders,
    ROUND(night_orders_per_user, 6) AS night_orders_per_user,
    ROUND(
        100.0 * (
            night_orders_per_user
            / (SELECT night_orders_per_user FROM group_stats WHERE experiment_group = 'control')
            - 1.0
        ),
        2
    ) AS pct_lift_vs_control
FROM group_stats
ORDER BY experiment_group;
