"""Generate memo scenario report: reports/scenarios.md.

Estimates full-base (42,000 users) night P&L if every user paid the ₹25 night
delivery fee, using observed control-group behaviour. Clearly marked as an
estimate with assumptions and sensitivities.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "zippto.duckdb"
OUT_PATH = ROOT / "reports" / "scenarios.md"


def fmt_inr(v: float, signed: bool = False) -> str:
    sign = "+" if signed and v > 0 else ("−" if v < 0 else "")
    return f"{sign}₹{abs(v):,.2f}"


def main() -> None:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        # Overall scenario comparison (56 nights, scaled to 42,000 assigned users)
        grp_stats = con.execute(
            """
            WITH params AS (SELECT * FROM cost_sheet),
            u_night AS (
                SELECT
                    d.customer_id,
                    COUNT(*) AS n_ord,
                    SUM(d.gmv) AS gmv,
                    SUM(d.discount) AS disc,
                    SUM(d.refund_gmv) AS ref,
                    SUM(d.delivery_fee) AS fee,
                    SUM(r.rider_cost_per_order) AS rider,
                    SUM(p.packaging_cost_per_order) AS pkg,
                    SUM(p.gross_margin_on_goods * (d.gmv + d.refund_gmv - d.discount) + d.delivery_fee) AS rev_b,
                    SUM(p.gross_margin_on_goods * (d.gmv - d.discount) + d.delivery_fee + d.refund_gmv) AS rev_c
                FROM delivered_orders d
                CROSS JOIN params p
                JOIN cost_rider_by_hour r ON d.order_hour_ist = r.hour
                WHERE d.since_launch = TRUE AND d.is_night = TRUE
                GROUP BY 1
            )
            SELECT
                e.experiment_group,
                COUNT(*)::DOUBLE AS users,
                COALESCE(SUM(u.n_ord), 0)::DOUBLE AS orders,
                COALESCE(SUM(u.gmv), 0.0) AS gmv,
                COALESCE(SUM(u.disc), 0.0) AS disc,
                COALESCE(SUM(u.ref), 0.0) AS ref,
                COALESCE(SUM(u.fee), 0.0) AS fee,
                COALESCE(SUM(u.rev_b), 0.0) AS rev_b,
                COALESCE(SUM(u.rev_c), 0.0) AS rev_c,
                COALESCE(SUM(u.rider), 0.0) AS rider,
                COALESCE(SUM(u.pkg), 0.0) AS pkg
            FROM experiment_assignment e
            LEFT JOIN u_night u ON e.customer_id = u.customer_id
            GROUP BY 1 ORDER BY 1;
            """
        ).fetchdf().set_index("experiment_group")

        total_users = float(grp_stats["users"].sum())
        fixed_56 = 16 * 56 * 2300.0
        fixed_57 = 16 * 57 * 2300.0

        def scale_row(label: str, scale: float, src: dict) -> dict:
            orders = src["orders"] * scale
            gmv = src["gmv"] * scale
            disc = src["disc"] * scale
            ref = src["ref"] * scale
            fee = src["fee"] * scale
            rev_b = src["rev_b"] * scale
            rev_c = src["rev_c"] * scale
            rider = src["rider"] * scale
            pkg = src["pkg"] * scale
            var_cm_b = rev_b - rider - pkg
            var_cm_c = rev_c - rider - pkg
            return {
                "label": label,
                "orders": orders,
                "gmv": gmv,
                "disc": disc,
                "ref": ref,
                "fee": fee,
                "rev_b": rev_b,
                "rev_c": rev_c,
                "rider": rider,
                "pkg": pkg,
                "var_cm_b": var_cm_b,
                "var_cm_c": var_cm_c,
                "net_cm_b_56": var_cm_b - fixed_56,
                "net_cm_c_56": var_cm_c - fixed_56,
                "net_cm_b_57": var_cm_b - fixed_57,
            }

        actual_blend = grp_stats.sum().to_dict()
        sc_all_paid = scale_row("**Estimate: All users pay ₹25** (`control` × 42k)", total_users / grp_stats.loc["control", "users"], grp_stats.loc["control"].to_dict())
        sc_actual = scale_row("Actual blended (50/50 experiment)", 1.0, actual_blend)
        sc_all_free = scale_row("**Estimate: All users free delivery** (`free_delivery` × 42k)", total_users / grp_stats.loc["free_delivery", "users"], grp_stats.loc["free_delivery"].to_dict())

        # City-level all-paid estimate using city-specific control behaviour & city user base
        city_df = con.execute(
            """
            WITH params AS (SELECT * FROM cost_sheet),
            city_users AS (
                SELECT c.city, e.experiment_group, COUNT(*)::DOUBLE AS users
                FROM experiment_assignment e
                JOIN customers c ON e.customer_id = c.customer_id
                GROUP BY 1, 2
            ),
            total_city_users AS (
                SELECT city, SUM(users) AS total_users FROM city_users GROUP BY 1
            ),
            ctrl_night AS (
                SELECT
                    d.city,
                    COUNT(*)::DOUBLE AS orders,
                    SUM(d.gmv) AS gmv,
                    SUM(d.discount) AS disc,
                    SUM(d.refund_gmv) AS ref,
                    SUM(d.delivery_fee) AS fee,
                    SUM(p.gross_margin_on_goods * (d.gmv + d.refund_gmv - d.discount) + d.delivery_fee) AS rev_b,
                    SUM(p.gross_margin_on_goods * (d.gmv - d.discount) + d.delivery_fee + d.refund_gmv) AS rev_c,
                    SUM(r.rider_cost_per_order) AS rider,
                    SUM(p.packaging_cost_per_order) AS pkg
                FROM delivered_orders d
                CROSS JOIN params p
                JOIN experiment_assignment e ON d.customer_id = e.customer_id
                JOIN cost_rider_by_hour r ON d.order_hour_ist = r.hour
                WHERE d.since_launch = TRUE AND d.is_night = TRUE AND e.experiment_group = 'control'
                GROUP BY 1
            )
            SELECT
                cn.city,
                cu.users AS ctrl_users,
                tcu.total_users,
                cn.orders * (tcu.total_users / cu.users) AS est_orders,
                cn.rev_b * (tcu.total_users / cu.users) AS est_rev_b,
                cn.rev_c * (tcu.total_users / cu.users) AS est_rev_c,
                (cn.rider + cn.pkg) * (tcu.total_users / cu.users) AS est_var_cost,
                (cn.rev_b - cn.rider - cn.pkg) / cn.orders AS cm_b_per_ord,
                (cn.rev_c - cn.rider - cn.pkg) / cn.orders AS cm_c_per_ord
            FROM ctrl_night cn
            JOIN city_users cu ON cn.city = cu.city AND cu.experiment_group = 'control'
            JOIN total_city_users tcu ON cn.city = tcu.city
            ORDER BY 1;
            """
        ).fetchdf()

        # Break-even orders per store-night at control variable CM/order
        ctrl_cm_b_ord = sc_all_paid["var_cm_b"] / sc_all_paid["orders"]
        ctrl_cm_c_ord = sc_all_paid["var_cm_c"] / sc_all_paid["orders"]
        be_ord_store_night_b = 2300.0 / ctrl_cm_b_ord
        be_ord_store_night_c = 2300.0 / ctrl_cm_c_ord
        est_ord_per_sn = sc_all_paid["orders"] / (16 * 56)

        L: list[str] = []
        L.append("# Scenario Memo — Estimated Night P&L (All Users Paying ₹25 Night Fee)")
        L.append("")
        L.append("> **⚠ ESTIMATE ONLY:** The figures below are **counterfactual estimates**, not observed totals. They scale `control`-group night behaviour (`₹25.00` delivery fee) to all **42,000** assigned users across **56 nights** (`2026-09-28` to `2026-11-22`).")
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 1. Headline 8-Week Night P&L Comparison (42,000 Users, 16 Night Stores, 56 Nights)")
        L.append("")
        L.append("| Scenario | Est. Orders | Gross GMV | Delivery Fees | Net Rev (Opt B) | Rider + Pkg | Var. CM (Opt B) | Fixed Store Cost | **Night P&L (Opt B)** | **Night P&L (Opt C)** | **Night P&L (57n, Opt B)** |")
        L.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for sc in (sc_all_paid, sc_actual, sc_all_free):
            L.append(
                f"| {sc['label']} | {sc['orders']:,.0f} | {fmt_inr(sc['gmv'])} | {fmt_inr(sc['fee'])} | "
                f"{fmt_inr(sc['rev_b'])} | {fmt_inr(sc['rider'] + sc['pkg'])} | {fmt_inr(sc['var_cm_b'])} | "
                f"{fmt_inr(fixed_56)} | **{fmt_inr(sc['net_cm_b_56'], True)}** | {fmt_inr(sc['net_cm_c_56'], True)} | {fmt_inr(sc['net_cm_b_57'], True)} |"
            )
        L.append("")
        L.append("### Key Takeaways (Estimated)")
        L.append(f"- **Even if every user paid the ₹25 night fee**, estimated night P&L remains negative at **`{fmt_inr(sc_all_paid['net_cm_b_56'], True)}`** (Opt B; **`{fmt_inr(sc_all_paid['net_cm_c_56'], True)}`** Opt C) over 8 weeks — though it reduces the loss by **`{fmt_inr(sc_all_paid['net_cm_b_56'] - sc_actual['net_cm_b_56'], True)}`** vs the actual 50/50 test (`{fmt_inr(sc_actual['net_cm_b_56'], True)}`) and **`{fmt_inr(sc_all_paid['net_cm_b_56'] - sc_all_free['net_cm_b_56'], True)}`** vs an estimated all-free-delivery rollout (`{fmt_inr(sc_all_free['net_cm_b_56'], True)}`).")
        L.append(f"- **Estimated per-order economics (all-paid):** Var. CM = **`{fmt_inr(ctrl_cm_b_ord)}/order`** (Opt B) / **`{fmt_inr(ctrl_cm_c_ord)}/order`** (Opt C). Fixed store cost (`₹2,060,800`) averages **`{fmt_inr(fixed_56 / sc_all_paid['orders'])}/order`** → net **`{fmt_inr(sc_all_paid['net_cm_b_56'] / sc_all_paid['orders'], True)}/order`** (Opt B).")
        L.append(f"- **Break-even volume threshold (estimated):** At `control`'s variable margin, a night-enabled store needs **`{be_ord_store_night_b:.1f}` delivered orders/store/night** (Opt B; **`{be_ord_store_night_c:.1f}`** Opt C) just to cover `₹2,300/store/night`. Estimated all-paid average is **`{est_ord_per_sn:.1f}` orders/store/night** (`{100.0 * est_ord_per_sn / be_ord_store_night_b:.1f}%` of Opt B break-even).")
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 2. Estimated All-Paid Night P&L by City (4 Night Stores × 56 Nights = ₹515,200/city)")
        L.append("")
        L.append("| City | Total Users | Est. Night Orders | Est. Ord / Store-Night | Var. CM / Ord (Opt B) | Var. CM Total (Opt B) | Fixed Store Cost | **Est. P&L (Opt B)** | **Est. P&L (Opt C)** | BE Ord / Store-Night (B) |")
        L.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for _, r in city_df.iterrows():
            var_b = float(r["est_rev_b"] - r["est_var_cost"])
            var_c = float(r["est_rev_c"] - r["est_var_cost"])
            fixed_c = 4 * 56 * 2300.0
            est_osn = float(r["est_orders"]) / (4 * 56)
            be_c = 2300.0 / float(r["cm_b_per_ord"])
            L.append(
                f"| {r['city']} | {r['total_users']:,.0f} | {r['est_orders']:,.0f} | {est_osn:.1f} | "
                f"{fmt_inr(float(r['cm_b_per_ord']))} | {fmt_inr(var_b)} | {fmt_inr(fixed_c)} | "
                f"**{fmt_inr(var_b - fixed_c, True)}** | {fmt_inr(var_c - fixed_c, True)} | {be_c:.1f} |"
            )
        L.append("")
        L.append("*Note: Sum of city-level estimates may differ slightly from §1's pooled scaling by <₹2k due to tiny random city-share differences (`|SMD| <= 0.013`) between `control` and total users.*")
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 3. Key Assumptions & Why Actual Outcomes Could Differ")
        L.append("")
        L.append("1. **Linear scaling of `control` behaviour:** Assumes `free_delivery` users would order at `control`'s exact frequency (`0.6501` night orders/user over 8 weeks), AOV (`₹474.54`), discount rate, and refund rate if charged `₹25`.")
        L.append("2. **Novelty & post-test retention:** The experiment's weekly lift fell to **`−0.03%`** by W16 (`p = 0.9951`). If permanent free delivery genuinely has zero steady-state lift, the actual all-free-delivery P&L could converge toward `control`'s volume at `₹0` fee — substantially worse than the 8-week average shown above!")
        L.append("3. **No fixed-cost or store-count change:** Keeps all 16 night-enabled stores open 56 nights (`₹2,300/store/night`). Closing unprofitable stores or flexing hours would change fixed costs dramatically.")
        L.append("4. **Refund rule sensitivity:** `cost_sheet.json` specifies no refund rule; Option C reduces every scenario's estimated P&L further.")
        L.append("5. **No rider capacity/surge effects:** Uses flat `₹58/order` rider cost regardless of volume.")
        L.append("6. **Excludes day-time halo or cannibalisation:** Night P&L only (experiment showed no statistically significant day-order cannibalisation; day margins are positive).")
        L.append("")

        OUT_PATH.write_text("\n".join(L), encoding="utf-8")
        print(f"SUCCESS: Wrote {OUT_PATH} ({OUT_PATH.stat().st_size:,} bytes)")
    finally:
        con.close()


if __name__ == "__main__":
    main()
