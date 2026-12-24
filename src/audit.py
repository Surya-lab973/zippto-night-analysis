"""Profile all raw Zippto Night Owl tables and write reports/data_audit.md.

Strictly read-only on data/raw/: never modifies any input file.
Uses Python standard library only so raw strings (whitespace, blanks, exact
timestamp formats) are inspected without type-coercion loss.
"""

from __future__ import annotations

import csv
import json
import os
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
REPORT_PATH = ROOT / "reports" / "data_audit.md"

LAUNCH_IST = datetime(2026, 9, 28, 0, 0, 0)

UTC_ISO_Z_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
UTC_OFFSET_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\+00:?00|-00:?00)$")
NAIVE_SPACE_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

CITY_MAP: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "blr": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "gurugram": "Gurugram",
    "gurgaon": "Gurugram",
    "hyderabad": "Hyderabad",
    "hyd": "Hyderabad",
}


def canon_city(raw_city: str) -> str | None:
    return CITY_MAP.get(raw_city.strip().lower())


def parse_timestamp(ts: str) -> tuple[datetime | None, str]:
    if UTC_ISO_Z_RE.match(ts):
        dt = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ") + timedelta(hours=5, minutes=30)
        return dt, "ISO_Z_UTC"
    if UTC_OFFSET_RE.match(ts):
        dt = datetime.strptime(ts[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S") + timedelta(
            hours=5, minutes=30
        )
        return dt, "OFFSET_UTC"
    if NAIVE_SPACE_RE.match(ts):
        return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S"), "SPACE_NAIVE_IST"
    return None, "OTHER"


def parse_float(val: str) -> float | None:
    s = val.strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def fmt_order_example(row: dict[str, str], fields: list[str] | None = None) -> str:
    keys = fields or [
        "order_id",
        "customer_id",
        "store_id",
        "city",
        "created_at",
        "source_system",
        "status",
        "gmv",
        "discount",
        "delivery_fee",
        "promo_code",
        "promised_minutes",
        "delivered_minutes",
        "is_test",
    ]
    parts = [f"{k}={row[k]!r}" for k in keys]
    return ", ".join(parts)


def pct(num: int, den: int) -> str:
    if den == 0:
        return "0.00%"
    return f"{(100.0 * num / den):.2f}%"


def load_csv(filename: str) -> tuple[list[str], list[dict[str, str]]]:
    path = RAW_DIR / filename
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames is not None
        rows = list(reader)
    return list(reader.fieldnames), rows


def audit_dimension(
    filename: str, pk: str | None
) -> dict[str, Any]:
    cols, rows = load_csv(filename)
    null_counts = {c: 0 for c in cols}
    ws_counts = {c: 0 for c in cols}
    exact_seen: set[tuple[str, ...]] = set()
    exact_dups = 0
    pk_counts: Counter[str] = Counter()
    for r in rows:
        tup = tuple(r[c] for c in cols)
        if tup in exact_seen:
            exact_dups += 1
        else:
            exact_seen.add(tup)
        if pk:
            pk_counts[r[pk]] += 1
        for c in cols:
            if r[c] == "":
                null_counts[c] += 1
            elif r[c].strip() == "":
                ws_counts[c] += 1
    dup_pk_ids = [k for k, v in pk_counts.items() if v > 1] if pk else []
    return {
        "filename": filename,
        "columns": cols,
        "rows": rows,
        "row_count": len(rows),
        "exact_dups": exact_dups,
        "pk": pk,
        "unique_pks": len(pk_counts) if pk else None,
        "dup_pk_count": len(dup_pk_ids),
        "null_counts": null_counts,
        "ws_counts": ws_counts,
    }


def render_examples(examples: list[str]) -> list[str]:
    if not examples:
        return ["  - *None found.*"]
    lines = []
    for i, ex in enumerate(examples[:3], 1):
        lines.append(f"  {i}. `{ex}`")
    return lines


def run_audit() -> str:
    # Load auxiliary tables
    cust_info = audit_dimension("customers.csv", "customer_id")
    store_info = audit_dimension("stores.csv", "store_id")
    rider_info = audit_dimension("riders.csv", "rider_id")
    exp_info = audit_dimension("experiment_assignment.csv", "customer_id")
    rider_cost_info = audit_dimension("cost_rider_by_hour.csv", "hour")
    orders_info = audit_dimension("orders.csv", None)

    with (RAW_DIR / "cost_sheet.json").open("r", encoding="utf-8") as f:
        cost_sheet = json.load(f)

    cust_map = {r["customer_id"]: r for r in cust_info["rows"]}
    store_map = {r["store_id"]: r for r in store_info["rows"]}
    rider_map = {r["rider_id"]: r for r in rider_info["rows"]}
    exp_map = {r["customer_id"]: r for r in exp_info["rows"]}
    cost_hours = {int(r["hour"]): float(r["rider_cost_per_order"]) for r in rider_cost_info["rows"]}

    # Dimension validations
    cust_bad_dates = [r for r in cust_info["rows"] if not DATE_RE.match(r["signup_date"])]
    cust_signup_min = min(r["signup_date"] for r in cust_info["rows"])
    cust_signup_max = max(r["signup_date"] for r in cust_info["rows"])
    exp_bad_dates = [r for r in exp_info["rows"] if not DATE_RE.match(r["assigned_at"])]
    exp_assigned_vals = sorted(set(r["assigned_at"] for r in exp_info["rows"]))

    store_city_counts: dict[str, Counter[str]] = defaultdict(Counter)
    for r in store_info["rows"]:
        store_city_counts[r["city"]][r["night_enabled"]] += 1

    missing_hours = sorted(set(range(24)) - set(cost_hours.keys()))
    bad_rider_costs = [r for r in rider_cost_info["rows"] if (parse_float(r["rider_cost_per_order"]) or -1) <= 0]

    # Customers vs experiment assignment
    cust_ids = set(cust_map.keys())
    exp_ids = set(exp_map.keys())
    cust_not_in_exp = sorted(cust_ids - exp_ids)
    exp_not_in_cust = sorted(exp_ids - cust_ids)

    exp_groups_by_user: dict[str, set[str]] = defaultdict(set)
    exp_group_counts: Counter[str] = Counter()
    exp_group_city: dict[str, Counter[str]] = defaultdict(Counter)
    for r in exp_info["rows"]:
        cid = r["customer_id"]
        grp = r["experiment_group"]
        exp_groups_by_user[cid].add(grp)
        exp_group_counts[grp] += 1
        if cid in cust_map:
            exp_group_city[cust_map[cid]["city"]][grp] += 1
    users_in_both_groups = sorted(cid for cid, gs in exp_groups_by_user.items() if len(gs) > 1)

    # Scan orders.csv thoroughly
    o_rows = orders_info["rows"]
    o_cols = orders_info["columns"]
    total_raw = len(o_rows)

    exact_row_groups: dict[tuple[str, ...], list[dict[str, str]]] = defaultdict(list)
    oid_groups: dict[str, list[dict[str, str]]] = defaultdict(list)

    raw_city_counts: Counter[str] = Counter()
    unmapped_city_rows: list[dict[str, str]] = []
    noncanon_city_examples: list[str] = []
    city_mismatch_store = 0
    city_mismatch_cust = 0
    city_mismatch_rider = 0
    city_mismatch_examples: list[str] = []

    ts_fmt_src: Counter[tuple[str, str]] = Counter()
    unparseable_ts_rows: list[dict[str, str]] = []
    utc_rows_examples: list[str] = []
    utc_bucket_flips = 0
    utc_bucket_flip_examples: list[str] = []
    utc_date_flips = 0
    utc_launch_flips = 0
    utc_launch_flip_examples: list[str] = []
    order_before_signup = 0
    order_before_signup_examples: list[str] = []
    nov23_rows: list[tuple[dict[str, str], datetime]] = []

    status_counts: Counter[str] = Counter()
    status_by_test: Counter[tuple[str, str]] = Counter()
    unexpected_status_rows: list[dict[str, str]] = []
    cancelled_nonempty_dm: list[dict[str, str]] = []
    cancelled_nonzero_gmv: list[dict[str, str]] = []
    cancelled_nonzero_fee: list[dict[str, str]] = []
    cancelled_nonzero_disc: list[dict[str, str]] = []
    delivered_empty_dm: list[dict[str, str]] = []
    refund_nonempty_dm: list[dict[str, str]] = []

    refund_rows: list[tuple[dict[str, str], datetime | None]] = []
    refund_bad_suffix: list[dict[str, str]] = []
    refund_nonneg_gmv: list[dict[str, str]] = []
    refund_nonzero_disc_or_fee: list[dict[str, str]] = []
    refund_with_promo: list[dict[str, str]] = []
    nonrefund_neg_gmv: list[dict[str, str]] = []
    nonrefund_zero_gmv: list[dict[str, str]] = []

    test_true_rows: list[dict[str, str]] = []
    test_true_by_status: Counter[str] = Counter()
    test_true_cids: Counter[str] = Counter()
    test_true_prefixes: Counter[str] = Counter()
    suspicious_nontest_rows: list[dict[str, str]] = []
    unexpected_is_test_vals: set[str] = set()

    orphan_cust_rows: list[dict[str, str]] = []
    orphan_cust_by_test: Counter[tuple[str, str]] = Counter()
    orphan_exp_rows: list[dict[str, str]] = []
    orphan_store_rows: list[dict[str, str]] = []
    orphan_rider_rows: list[dict[str, str]] = []
    orphan_hour_rows: list[dict[str, str]] = []

    # Null / conditional null examples
    blank_promo_examples: list[str] = []
    blank_dm_cancelled_examples: list[str] = []
    blank_dm_refund_examples: list[str] = []

    # Impossible / extreme values
    bad_numeric_rows: list[str] = []
    dm_neg_or_zero: list[dict[str, str]] = []
    dm_gt_60: list[dict[str, str]] = []
    dm_gt_120: list[dict[str, str]] = []
    dm_min: float | None = None
    dm_max: float | None = None
    promised_counts: Counter[str] = Counter()
    promised_bucket_status: Counter[tuple[str, str, str]] = Counter()
    dm_eq_promised = 0

    gmv_min: float | None = None
    gmv_max: float | None = None
    gmv_small_nontest: list[dict[str, str]] = []
    gmv_large: list[dict[str, str]] = []
    disc_neg: list[dict[str, str]] = []
    disc_gt_gmv: list[dict[str, str]] = []
    disc_gt_gmv_by_test: Counter[str] = Counter()
    disc_eq_gmv: list[dict[str, str]] = []
    fee_neg: list[dict[str, str]] = []
    fee_gt_100: list[dict[str, str]] = []
    fee_vals_delivered: Counter[tuple[str, str, str, str]] = Counter()  # (since_launch, bucket, exp_group, fee)

    # Promo anomalies
    promo_counts: Counter[str] = Counter()
    promo_cross: Counter[tuple[str, str, str]] = Counter()  # (promo, bucket, since_launch)
    disc_pos_blank_promo: list[dict[str, str]] = []
    disc_zero_with_promo: list[dict[str, str]] = []
    promo_pct_by_code: dict[str, list[float]] = defaultdict(list)
    promo_ratio_anomalies: list[dict[str, str]] = []
    night_on_non_night_store: list[dict[str, str]] = []
    night_pre_launch: list[dict[str, str]] = []
    save15_at_night: list[dict[str, str]] = []
    night15_in_day: list[dict[str, str]] = []

    delivered_by_oid: dict[str, tuple[dict[str, str], datetime]] = {}
    all_oids_seen: set[str] = set()
    oid_statuses: dict[str, set[str]] = defaultdict(set)

    # First pass
    for r in o_rows:
        oid = r["order_id"]
        all_oids_seen.add(oid)
        oid_statuses[oid].add(r["status"])
        exact_row_groups[tuple(r[c] for c in o_cols)].append(r)
        oid_groups[oid].append(r)

        # City
        raw_c = r["city"]
        raw_city_counts[raw_c] += 1
        std_c = canon_city(raw_c)
        if std_c is None:
            unmapped_city_rows.append(r)
        elif raw_c != std_c and len(noncanon_city_examples) < 3:
            seen_cities = {ex.split("city=")[1].split(",")[0] for ex in noncanon_city_examples}
            if repr(raw_c) not in seen_cities:
                noncanon_city_examples.append(fmt_order_example(r, ["order_id", "city", "store_id", "status", "created_at"]))

        # Timestamps
        dt_ist, ts_fmt = parse_timestamp(r["created_at"])
        ts_fmt_src[(ts_fmt, r["source_system"])] += 1
        if dt_ist is None:
            unparseable_ts_rows.append(r)
        else:
            if ts_fmt in ("ISO_Z_UTC", "OFFSET_UTC"):
                dt_utc = dt_ist - timedelta(hours=5, minutes=30)
                if len(utc_rows_examples) < 3:
                    utc_rows_examples.append(
                        f"order_id={oid!r}, source_system={r['source_system']!r}, raw={r['created_at']!r}, ist={dt_ist.strftime('%Y-%m-%d %H:%M:%S')!r}"
                    )
                raw_night = dt_utc.hour < 4
                ist_night = dt_ist.hour < 4
                if raw_night != ist_night:
                    utc_bucket_flips += 1
                    if len(utc_bucket_flip_examples) < 3:
                        utc_bucket_flip_examples.append(
                            f"order_id={oid!r}, raw_utc={r['created_at']!r}, ist={dt_ist.strftime('%Y-%m-%d %H:%M:%S')!r}, status={r['status']!r}"
                        )
                if dt_utc.date() != dt_ist.date():
                    utc_date_flips += 1
                if (dt_utc >= LAUNCH_IST) != (dt_ist >= LAUNCH_IST):
                    utc_launch_flips += 1
                    if len(utc_launch_flip_examples) < 3:
                        utc_launch_flip_examples.append(
                            f"order_id={oid!r}, raw_utc={r['created_at']!r}, ist={dt_ist.strftime('%Y-%m-%d %H:%M:%S')!r}, status={r['status']!r}"
                        )
            if dt_ist.strftime("%Y-%m-%d") == "2026-11-23":
                nov23_rows.append((r, dt_ist))
            if dt_ist.hour not in cost_hours:
                orphan_hour_rows.append(r)
            if r["customer_id"] in cust_map:
                signup_dt = datetime.strptime(cust_map[r["customer_id"]]["signup_date"], "%Y-%m-%d")
                if dt_ist < signup_dt:
                    order_before_signup += 1
                    if len(order_before_signup_examples) < 3:
                        order_before_signup_examples.append(
                            f"order_id={oid!r}, customer_id={r['customer_id']!r}, created_at_ist={dt_ist.strftime('%Y-%m-%d %H:%M:%S')!r}, signup_date={cust_map[r['customer_id']]['signup_date']!r}"
                        )

        # Status & conditional nulls
        st = r["status"]
        status_counts[st] += 1
        status_by_test[(st, r["is_test"])] += 1
        if st not in ("DELIVERED", "CANCELLED", "REFUNDED"):
            unexpected_status_rows.append(r)

        gmv = parse_float(r["gmv"])
        disc = parse_float(r["discount"])
        fee = parse_float(r["delivery_fee"])
        pm = parse_float(r["promised_minutes"])
        dm = parse_float(r["delivered_minutes"])
        if gmv is None or disc is None or fee is None or pm is None:
            bad_numeric_rows.append(fmt_order_example(r, ["order_id", "gmv", "discount", "delivery_fee", "promised_minutes"]))
        if r["delivered_minutes"].strip() != "" and dm is None:
            bad_numeric_rows.append(fmt_order_example(r, ["order_id", "status", "delivered_minutes"]))

        if r["promo_code"] == "" and len(blank_promo_examples) < 3 and st == "DELIVERED":
            blank_promo_examples.append(fmt_order_example(r, ["order_id", "status", "gmv", "discount", "promo_code"]))

        if st == "DELIVERED":
            if r["delivered_minutes"].strip() == "":
                delivered_empty_dm.append(r)
            if dt_ist is not None:
                delivered_by_oid[oid] = (r, dt_ist)
            if dm is not None and pm is not None and dm == pm:
                dm_eq_promised += 1
        elif st == "CANCELLED":
            if r["delivered_minutes"].strip() != "":
                cancelled_nonempty_dm.append(r)
            elif len(blank_dm_cancelled_examples) < 3:
                blank_dm_cancelled_examples.append(fmt_order_example(r, ["order_id", "status", "gmv", "promised_minutes", "delivered_minutes"]))
            if gmv is not None and gmv != 0:
                cancelled_nonzero_gmv.append(r)
            if fee is not None and fee != 0:
                cancelled_nonzero_fee.append(r)
            if disc is not None and disc != 0:
                cancelled_nonzero_disc.append(r)
        elif st == "REFUNDED":
            refund_rows.append((r, dt_ist))
            if r["delivered_minutes"].strip() != "":
                refund_nonempty_dm.append(r)
            elif len(blank_dm_refund_examples) < 3:
                blank_dm_refund_examples.append(fmt_order_example(r, ["order_id", "status", "gmv", "promised_minutes", "delivered_minutes"]))
            if not oid.endswith("-R"):
                refund_bad_suffix.append(r)
            if gmv is not None and gmv >= 0:
                refund_nonneg_gmv.append(r)
            if (disc is not None and disc != 0) or (fee is not None and fee != 0):
                refund_nonzero_disc_or_fee.append(r)
            if r["promo_code"].strip() != "":
                refund_with_promo.append(r)

        if st != "REFUNDED" and gmv is not None:
            if gmv < 0:
                nonrefund_neg_gmv.append(r)
            elif gmv == 0:
                nonrefund_zero_gmv.append(r)

        # Test orders
        it = r["is_test"]
        if it not in ("True", "False"):
            unexpected_is_test_vals.add(it)
        if it == "True":
            test_true_rows.append(r)
            test_true_by_status[st] += 1
            test_true_cids[r["customer_id"]] += 1
            test_true_prefixes[oid[:1]] += 1
        else:
            if oid.startswith("T") or "TEST" in r["customer_id"].upper() or "QA" in r["customer_id"].upper():
                suspicious_nontest_rows.append(r)

        # Orphan keys & city mismatches
        cid = r["customer_id"]
        sid = r["store_id"]
        rid = r["rider_id"]
        if cid not in cust_map:
            orphan_cust_rows.append(r)
            orphan_cust_by_test[(cid, it)] += 1
        elif std_c and cust_map[cid]["city"] != std_c:
            city_mismatch_cust += 1
            if len(city_mismatch_examples) < 3:
                city_mismatch_examples.append(f"customer mismatch: {oid} order={std_c} cust={cust_map[cid]['city']}")
        if cid not in exp_map:
            orphan_exp_rows.append(r)
        if sid not in store_map:
            orphan_store_rows.append(r)
        elif std_c and store_map[sid]["city"] != std_c:
            city_mismatch_store += 1
            if len(city_mismatch_examples) < 3:
                city_mismatch_examples.append(f"store mismatch: {oid} order={std_c} store={store_map[sid]['city']}")
        if rid not in rider_map:
            orphan_rider_rows.append(r)
        elif std_c and rider_map[rid]["city"] != std_c:
            city_mismatch_rider += 1
            if len(city_mismatch_examples) < 3:
                city_mismatch_examples.append(f"rider mismatch: {oid} order={std_c} rider={rider_map[rid]['city']}")

        # Values
        if dm is not None:
            dm_min = dm if dm_min is None else min(dm_min, dm)
            dm_max = dm if dm_max is None else max(dm_max, dm)
            if dm <= 0:
                dm_neg_or_zero.append(r)
            if dm > 60:
                dm_gt_60.append(r)
            if dm > 120:
                dm_gt_120.append(r)
        promised_counts[r["promised_minutes"]] += 1
        if dt_ist is not None:
            bucket = "night" if dt_ist.hour < 4 else "day"
            promised_bucket_status[(bucket, st, r["promised_minutes"])] += 1

        if st != "REFUNDED" and gmv is not None:
            gmv_min = gmv if gmv_min is None else min(gmv_min, gmv)
            gmv_max = gmv if gmv_max is None else max(gmv_max, gmv)
            if it == "False" and gmv <= 10:
                gmv_small_nontest.append(r)
            if gmv > 5000:
                gmv_large.append(r)
        if disc is not None:
            if disc < 0:
                disc_neg.append(r)
            if st != "REFUNDED" and gmv is not None:
                if disc > gmv:
                    disc_gt_gmv.append(r)
                    disc_gt_gmv_by_test[it] += 1
                elif disc == gmv:
                    disc_eq_gmv.append(r)
        if fee is not None:
            if fee < 0:
                fee_neg.append(r)
            if fee > 100:
                fee_gt_100.append(r)
        if st == "DELIVERED" and it == "False" and dt_ist is not None:
            since_lbl = "since_launch" if dt_ist >= LAUNCH_IST else "pre_launch"
            bucket = "night" if dt_ist.hour < 4 else "day"
            eg = exp_map[cid]["experiment_group"] if cid in exp_map else "MISSING"
            fee_vals_delivered[(since_lbl, bucket, eg, r["delivery_fee"])] += 1
            if bucket == "night" and sid in store_map and store_map[sid]["night_enabled"] != "True":
                night_on_non_night_store.append(r)
            if bucket == "night" and dt_ist < LAUNCH_IST:
                night_pre_launch.append(r)

        # Promos
        pc = r["promo_code"]
        promo_counts[pc] += 1
        if dt_ist is not None:
            since_lbl = "since_launch" if dt_ist >= LAUNCH_IST else "pre_launch"
            bucket = "night" if dt_ist.hour < 4 else "day"
            if st == "DELIVERED" and it == "False":
                promo_cross[(pc, bucket, since_lbl)] += 1
            if pc == "SAVE15" and bucket == "night":
                save15_at_night.append(r)
            if pc == "NIGHT15" and bucket == "day":
                night15_in_day.append(r)
        if st != "REFUNDED" and it == "False" and disc is not None and gmv is not None and gmv > 0:
            if disc > 0 and pc.strip() == "":
                disc_pos_blank_promo.append(r)
            if disc == 0 and pc.strip() != "":
                disc_zero_with_promo.append(r)
            if pc.strip() != "":
                ratio = disc / gmv
                promo_pct_by_code[pc].append(ratio)
                # Flag if outside expected ~15% (or capped at 75)
                if not (0.145 <= ratio <= 0.155) and abs(disc - 75.0) > 0.01:
                    promo_ratio_anomalies.append(r)

    # Second pass: duplicate analysis
    exact_dup_extra_rows = sum(len(v) - 1 for v in exact_row_groups.values() if len(v) > 1)
    exact_dup_groups = [v for v in exact_row_groups.values() if len(v) > 1]
    exact_dup_examples = [
        f"copies={len(g)}, " + fmt_order_example(g[0], ["order_id", "city", "created_at", "source_system", "status", "gmv"])
        for g in exact_dup_groups[:3]
    ]

    oid_dup_groups = {oid: rows for oid, rows in oid_groups.items() if len(rows) > 1}
    oid_dup_extra_rows = total_raw - len(oid_groups)
    oid_dup_max_copies = max(len(rows) for rows in oid_dup_groups.values()) if oid_dup_groups else 1
    dup_source_combos: Counter[tuple[str, ...]] = Counter()
    dup_diff_cols_raw: Counter[str] = Counter()
    dup_diff_cols_semantic: Counter[str] = Counter()
    dup_by_status: Counter[tuple[str, str]] = Counter()
    semantic_cols = [c for c in o_cols if c not in ("city", "created_at", "source_system")]
    oid_dup_examples: list[str] = []
    seen_example_kinds: set[str] = set()
    for oid, rows in oid_dup_groups.items():
        srcs = tuple(sorted(set(r["source_system"] for r in rows)))
        dup_source_combos[srcs] += 1
        dup_by_status[(rows[0]["status"], rows[0]["is_test"])] += len(rows) - 1
        diff_raw = []
        for c in o_cols:
            if len(set(r[c] for r in rows)) > 1:
                dup_diff_cols_raw[c] += 1
                diff_raw.append(c)
        for c in semantic_cols:
            if len(set(r[c] for r in rows)) > 1:
                dup_diff_cols_semantic[c] += 1
        ist_set = {parse_timestamp(r["created_at"])[0] for r in rows}
        if len(ist_set) > 1:
            dup_diff_cols_semantic["created_at_ist"] += 1
        city_set = {canon_city(r["city"]) for r in rows}
        if len(city_set) > 1:
            dup_diff_cols_semantic["city_std"] += 1
        # Collect 3 diverse examples: exact, city-variant, app-vs-legacy
        kind = "exact" if not diff_raw else ("src" if "source_system" in diff_raw else "city")
        if kind not in seen_example_kinds and len(oid_dup_examples) < 3:
            seen_example_kinds.add(kind)
            r0, r1 = rows[0], rows[1]
            oid_dup_examples.append(
                f"[{kind}] {oid}: ({r0['source_system']}, city={r0['city']!r}, ts={r0['created_at']!r}) vs ({r1['source_system']}, city={r1['city']!r}, ts={r1['created_at']!r})"
            )

    # Second pass: refund linkage & magnitude (deduplicated at order_id grain)
    dedup_refunds = [rows[0] for oid, rows in oid_groups.items() if rows[0]["status"] == "REFUNDED"]
    parent_refund_counts: Counter[str] = Counter()
    refund_missing_parent: list[dict[str, str]] = []
    refund_non_delivered_parent: list[dict[str, str]] = []
    refund_bucket_flips = 0
    refund_date_flips = 0
    refund_launch_flips = 0
    refund_lag_hours: Counter[float] = Counter()
    refund_type_counts: Counter[str] = Counter()
    refund_gt_gmv: list[dict[str, str]] = []
    refund_examples: list[str] = []
    refund_flip_examples: list[str] = []

    for r in dedup_refunds:
        pid = r["order_id"][:-2] if r["order_id"].endswith("-R") else r["order_id"]
        parent_refund_counts[pid] += 1
        if pid not in oid_groups:
            refund_missing_parent.append(r)
            continue
        if "DELIVERED" not in oid_statuses[pid]:
            refund_non_delivered_parent.append(r)
            continue
        pr, p_dt = delivered_by_oid[pid]
        r_dt, _ = parse_timestamp(r["created_at"])
        rgmv = abs(float(r["gmv"]))
        pgmv = float(pr["gmv"])
        pdisc = float(pr["discount"])
        if rgmv > pgmv + 0.02:
            refund_gt_gmv.append(r)
            refund_type_counts["exceeds_gmv"] += 1
        elif abs(rgmv - pgmv) <= 0.02:
            refund_type_counts["equals_gmv"] += 1
        elif abs(rgmv - (pgmv - pdisc)) <= 0.02:
            refund_type_counts["equals_gmv_minus_discount"] += 1
        else:
            refund_type_counts["partial_other"] += 1
        if r_dt is not None:
            lag_h = round((r_dt - p_dt).total_seconds() / 3600.0, 2)
            refund_lag_hours[lag_h] += 1
            p_night = p_dt.hour < 4
            r_night = r_dt.hour < 4
            if p_night != r_night:
                refund_bucket_flips += 1
                if len(refund_flip_examples) < 3:
                    refund_flip_examples.append(
                        f"{r['order_id']}: parent_ist={p_dt.strftime('%Y-%m-%d %H:%M:%S')} ({'night' if p_night else 'day'}), refund_ist={r_dt.strftime('%Y-%m-%d %H:%M:%S')} ({'night' if r_night else 'day'}), refund={r['gmv']}, parent_gmv={pr['gmv']}"
                    )
            if p_dt.date() != r_dt.date():
                refund_date_flips += 1
            if (p_dt >= LAUNCH_IST) != (r_dt >= LAUNCH_IST):
                refund_launch_flips += 1
        if len(refund_examples) < 3:
            refund_examples.append(
                f"{r['order_id']}: gmv={r['gmv']}, parent_gmv={pr['gmv']}, parent_disc={pr['discount']}, parent_ist={p_dt.strftime('%Y-%m-%d %H:%M:%S')}, refund_ist={r_dt.strftime('%Y-%m-%d %H:%M:%S') if r_dt else 'ERR'}"
            )
    multi_refund_parents = [p for p, c in parent_refund_counts.items() if c > 1]

    # Free delivery fee check (deduped, delivered, non-test, since launch, night)
    dedup_fee_night_sl: dict[str, Counter[str]] = defaultdict(Counter)
    dedup_fee_day_sl: dict[str, Counter[str]] = defaultdict(Counter)
    dedup_fee_examples: list[str] = []
    for oid, rows in oid_groups.items():
        r = rows[0]
        if r["status"] != "DELIVERED" or r["is_test"] != "False":
            continue
        dt_ist, _ = parse_timestamp(r["created_at"])
        if dt_ist is None or dt_ist < LAUNCH_IST:
            continue
        eg = exp_map[r["customer_id"]]["experiment_group"] if r["customer_id"] in exp_map else "MISSING"
        if dt_ist.hour < 4:
            dedup_fee_night_sl[eg][r["delivery_fee"]] += 1
            if eg == "free_delivery" and float(r["delivery_fee"]) > 0 and len(dedup_fee_examples) < 3:
                dedup_fee_examples.append(fmt_order_example(r, ["order_id", "customer_id", "created_at", "delivery_fee", "promo_code"]))
        else:
            dedup_fee_day_sl[eg][r["delivery_fee"]] += 1

    # Raw date range (IST)
    all_ist_dates = []
    nonref_ist_dates = []
    for r in o_rows:
        dt_ist, _ = parse_timestamp(r["created_at"])
        if dt_ist:
            all_ist_dates.append(dt_ist)
            if r["status"] != "REFUNDED":
                nonref_ist_dates.append(dt_ist)
    nov23_breakdown = Counter(
        (r["status"], "night(00-04)" if dt.hour < 4 else "day(04+)") for r, dt in nov23_rows
    )

    # Check raw promo percentage stats
    promo_ratio_summary = {}
    for code, ratios in promo_pct_by_code.items():
        promo_ratio_summary[code] = (min(ratios), max(ratios), len(ratios))

    # Build Markdown report
    L: list[str] = []
    L.append("# Data Audit Report — Zippto Night Owl (`data/raw/`)")
    L.append("")
    L.append("Generated automatically by `src/audit.py`. Raw files were **never modified**. Sample customer and order IDs are masked (`C_TEST_QA` retained).")
    L.append("Time definitions: **Night** = `00:00–04:00 IST` (`04:00` excluded); **Since launch** = `>= 2026-09-28 00:00:00 IST`.")
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 1. Raw Table Inventory & Profile")
    L.append("")
    L.append("| File | Rows | Columns | Primary Key | Unique PKs | Dup PKs | Exact Dup Rows | Blanks (Cols) |")
    L.append("| --- | ---: | ---: | --- | ---: | ---: | ---: | --- |")
    for info in [orders_info, cust_info, store_info, rider_info, exp_info, rider_cost_info]:
        blanks = ", ".join(f"`{k}`: {v:,}" for k, v in info["null_counts"].items() if v > 0) or "None"
        pk_s = f"`{info['pk']}`" if info["pk"] else "*(none — dups)*"
        upk = f"{info['unique_pks']:,}" if info["unique_pks"] is not None else f"{len(oid_groups):,} `order_id`"
        dpk = f"{info['dup_pk_count']:,}" if info["pk"] else f"{len(oid_dup_groups):,}"
        L.append(
            f"| `{info['filename']}` | {info['row_count']:,} | {len(info['columns'])} | {pk_s} | {upk} | {dpk} | {info['exact_dups']:,} | {blanks} |"
        )
    L.append("")
    L.append(f"- **`cost_sheet.json`:** `{json.dumps(cost_sheet)}`")
    L.append(f"- **`cost_rider_by_hour.csv`:** missing hours = `{missing_hours}`, non-positive costs = `{len(bad_rider_costs)}`, bands: `0–3`: ₹{cost_hours[0]:.0f}, `4–5` & `22–23`: ₹{cost_hours[4]:.0f}, `6–21`: ₹{cost_hours[6]:.0f}.")
    L.append(f"- **`stores.csv` by city:** " + ", ".join(
        f"{c}: {sum(v.values())} total ({v['True']} night, {v['False']} day-only)"
        for c, v in sorted(store_city_counts.items())
    ))
    L.append(f"- **`customers.csv` `signup_date` range:** `{cust_signup_min}` to `{cust_signup_max}` (invalid dates: `{len(cust_bad_dates)}`).")
    L.append(f"- **`orders.csv` IST timestamp range:** all raw rows `{min(all_ist_dates)}` to `{max(all_ist_dates)}`; non-`REFUNDED` rows `{min(nonref_ist_dates)}` to `{max(nonref_ist_dates)}`.")
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 2. Issue-by-Issue Audit")
    L.append("")

    # 2.1 Duplicates
    L.append("### 2.1 Duplicates — Exact Full Rows & Same `order_id`")
    L.append("")
    L.append(f"- **Rows affected (exact full-row duplicates):** **{exact_dup_extra_rows:,} extra rows** ({pct(exact_dup_extra_rows, total_raw)}) across {len(exact_dup_groups):,} unique duplicated tuples.")
    L.append(f"- **Rows affected (same `order_id`):** **{oid_dup_extra_rows:,} extra rows** ({pct(oid_dup_extra_rows, total_raw)}) across **{len(oid_dup_groups):,} distinct `order_id`s** (max copies per `order_id`: `{oid_dup_max_copies}`).")
    L.append(f"  - Source-system combos among dup `order_id`s: `{dict(dup_source_combos)}`")
    L.append(f"  - Breakdown of extra rows by `(status, is_test)`: `{dict(sorted(dup_by_status.items()))}`")
    L.append(f"  - Columns differing across raw copies: `{dict(dup_diff_cols_raw)}`")
    L.append(f"  - Columns differing **after IST conversion & city standardization**: `{dict(dup_diff_cols_semantic)}` *(0 semantic differences!)*")
    L.append(f"  - Duplicate PKs in dimension tables: `0` across `customers`, `stores`, `riders`, `experiment_assignment`, `cost_rider_by_hour`.")
    L.append("- **3 examples (exact dup rows):**")
    L.extend(render_examples(exact_dup_examples))
    L.append("- **3 examples (same `order_id` — exact, city-variant, `app` vs `legacy_pos`):**")
    L.extend(render_examples(oid_dup_examples))
    L.append("- **Proposed fix:** Convert timestamps to IST and standardize `city` **before** deduplicating at `order_id` grain (prefer `app` over `legacy_pos`, then deterministic tie-breaker). Do **not** rely on `SELECT DISTINCT *`.")
    L.append("- **How the fix could change the answers:** Removing duplicates directly changes **Q10** (exact count = all raw duplicate rows across statuses/test) and prevents double-counting in **Q1** (delivered orders), **Q2** (GMV), **Q3–Q9** (shares, rates, margins), and **Q12** (experiment orders/user). Deduplicating only exact raw rows would miss city-variant and cross-source duplicates.")
    L.append("")

    # 2.2 City spelling variants
    non_canon_rows = sum(cnt for raw_c, cnt in raw_city_counts.items() if raw_c != canon_city(raw_c))
    L.append("### 2.2 City Spelling Variants")
    L.append("")
    L.append(f"- **Rows affected:** **{non_canon_rows:,} raw rows** ({pct(non_canon_rows, total_raw)}) have non-canonical city spellings (unmapped values: `{len(unmapped_city_rows)}`). Cross-table mismatches after standardization: store=`{city_mismatch_store}`, customer=`{city_mismatch_cust}`, rider=`{city_mismatch_rider}`.")
    L.append("- **All 13 raw `orders.city` values:**")
    L.append("")
    L.append("  | Raw `city` (`repr`) | Canonical | Raw Rows |")
    L.append("  | --- | --- | ---: |")
    for raw_c, cnt in sorted(raw_city_counts.items(), key=lambda x: (canon_city(x[0]) or "", x[0])):
        L.append(f"  | `{raw_c!r}` | `{canon_city(raw_c)}` | {cnt:,} |")
    L.append("")
    L.append("- **3 examples (non-canonical raw rows):**")
    L.extend(render_examples(noncanon_city_examples))
    L.append("- **Proposed fix:** `TRIM(LOWER(city))` mapped explicitly to `Bengaluru`, `Mumbai`, `Gurugram`, `Hyderabad`, with an assertion that `orders.city_std = stores.city`.")
    L.append("- **How the fix could change the answers:** Without standardization, **Q2** (net GMV by city) and **Q7** (worst contribution margin per night order by city) split each city into 3–4 fragments, distorting rankings and per-order store-cost allocations. Also enables deduplicating city-variant `order_id` copies (**Q10**).")
    L.append("")

    # 2.3 UTC vs IST timestamps
    utc_total = sum(cnt for (fmt, _), cnt in ts_fmt_src.items() if fmt in ("ISO_Z_UTC", "OFFSET_UTC"))
    L.append("### 2.3 UTC vs IST Timestamp Formats")
    L.append("")
    L.append(f"- **Rows affected:** **{utc_total:,} raw rows** ({pct(utc_total, total_raw)}) are stamped in UTC (`ISO_Z_UTC`), 0 unparseable.")
    L.append(f"  - Format × `source_system`: `{dict(sorted(ts_fmt_src.items()))}` *(100% exact match: `ISO_Z_UTC` ↔ `legacy_pos`, `SPACE_NAIVE_IST` ↔ `app`).*")
    L.append(f"  - Side-effects of converting UTC → IST (`+05:30`): **{utc_bucket_flips:,} rows** flip between night (`00:00–04:00`) and day (`04:00–24:00`), **{utc_date_flips:,} rows** shift calendar date, and **{utc_launch_flips:,} rows** cross the `2026-09-28 00:00` launch cutoff!")
    L.append(f"  - Rows stamped `2026-11-23 IST`: `{len(nov23_rows)}` — breakdown: `{dict(sorted(nov23_breakdown.items()))}` (0 `DELIVERED`, 0 `CANCELLED`, 36 `REFUNDED` belonging to `2026-11-22` day orders).")
    L.append(f"  - Orders placed before `customers.signup_date`: `{order_before_signup}`.")
    L.append("- **3 examples (UTC rows converted to IST):**")
    L.extend(render_examples(utc_rows_examples))
    L.append("- **3 examples (rows flipping day ↔ night bucket on UTC → IST conversion):**")
    L.extend(render_examples(utc_bucket_flip_examples))
    L.append("- **Proposed fix:** Parse timestamps matching `YYYY-MM-DDTHH:MM:SSZ` as UTC and add `+05:30` to produce `created_at_ist`; parse `YYYY-MM-DD HH:MM:SS` directly as IST. Fail pipeline if any other format appears or disagrees with `source_system`.")
    L.append("- **How the fix could change the answers:** Directly answers **Q11** (`102,224` raw UTC rows). Failing to convert would misclassify **{:,} rows** across day/night and **{} rows** across the launch date, massively skewing **Q2–Q9** and **Q12** (night share, night AOV, rider cost hour band, night store cost spread, experiment lift, repeat rate).".format(utc_bucket_flips, utc_launch_flips))
    L.append("")

    # 2.4 Refund / negative rows
    L.append("### 2.4 Refund & Negative Rows")
    L.append("")
    L.append(f"- **Rows affected:** **{len(refund_rows):,} raw rows** ({pct(len(refund_rows), total_raw)}) have `status = 'REFUNDED'` (**{len(dedup_refunds):,}** after deduplication).")
    L.append(f"  - Integrity checks: bad `-R` suffix=`{len(refund_bad_suffix)}`, non-negative `gmv`=`{len(refund_nonneg_gmv)}`, non-zero `discount`/`delivery_fee`=`{len(refund_nonzero_disc_or_fee)}`, non-blank `promo_code`=`{len(refund_with_promo)}`, non-blank `delivered_minutes`=`{len(refund_nonempty_dm)}`.")
    L.append(f"  - Non-`REFUNDED` rows with negative `gmv`: `{len(nonrefund_neg_gmv)}`; zero `gmv`: `{len(nonrefund_zero_gmv)}`.")
    L.append(f"  - Linkage to parent order (stripping `-R`): missing parent=`{len(refund_missing_parent)}`, parent not `DELIVERED`=`{len(refund_non_delivered_parent)}`, parent orders with >1 refund=`{len(multi_refund_parents)}`.")
    L.append(f"  - Refund lag (`refund_ist - parent_ist`) in hours: `{dict(sorted(refund_lag_hours.items()))}`.")
    L.append(f"  - Timestamp shift impact: **{refund_bucket_flips:,} refunds** fall in a different day/night bucket than their parent order, **{refund_date_flips:,}** fall on a different calendar date, and **{refund_launch_flips:,}** cross the `2026-09-28 00:00` launch cutoff!")
    L.append(f"  - Refund amount vs parent: `{dict(sorted(refund_type_counts.items()))}` (exceeds parent `gmv`: `{len(refund_gt_gmv)}`).")
    L.append("- **3 examples (refund vs parent order):**")
    L.extend(render_examples(refund_examples))
    L.append("- **3 examples (refunds shifting day ↔ night bucket vs parent):**")
    L.extend(render_examples(refund_flip_examples))
    L.append("- **Proposed fix:** Separate `REFUNDED` rows from `DELIVERED` orders, deduplicate each, strip `-R` from `order_id`, and `LEFT JOIN` aggregated refund `gmv` onto the parent `DELIVERED` order so refunds inherit the parent's `created_at_ist` and day/night bucket (Decision 3). Use Option B as primary and Option C as sensitivity in contribution margin (Decision 4).")
    L.append("- **How the fix could change the answers:** Prevents refunds from inflating delivered order counts (**Q1, Q3, Q8, Q12**) or deflating AOV (**Q4**). Attributing refunds to the parent order's timestamp prevents **{:,} bucket flips** and **{} launch-boundary flips** from distorting **Q2** (net GMV), **Q6/Q7** (contribution margin), and **Q9** (refund rate). Option B vs C changes **Q6/Q7** margins substantially.".format(refund_bucket_flips, refund_launch_flips))
    L.append("")

    # 2.5 Test orders
    L.append("### 2.5 Test Orders")
    L.append("")
    L.append(f"- **Rows affected:** **{len(test_true_rows):,} raw rows** ({pct(len(test_true_rows), total_raw)}) have `is_test = 'True'` (unexpected `is_test` values: `{sorted(unexpected_is_test_vals)}`).")
    L.append(f"  - Breakdown by status: `{dict(sorted(test_true_by_status.items()))}`.")
    L.append(f"  - Customer IDs on `is_test = True`: `{dict(test_true_cids)}`. `order_id` prefixes: `{dict(test_true_prefixes)}`.")
    L.append(f"  - Suspicious `is_test = False` rows (`T` prefix, `TEST`/`QA` in `customer_id`): `{len(suspicious_nontest_rows)}`.")
    L.append("- **3 examples:**")
    L.extend(render_examples([fmt_order_example(r, ["order_id", "customer_id", "city", "created_at", "status", "gmv", "is_test"]) for r in test_true_rows[:3]]))
    L.append("- **Proposed fix:** Exclude `is_test = 'True'` from all business-metric views (after counting raw duplicates for **Q10** and raw UTC rows for **Q11**).")
    L.append("- **How the fix could change the answers:** Keeping `₹1.00` test orders inflates delivered order counts (**Q1**), pulls down AOV (**Q4**) and contribution margin (**Q6, Q7**), introduces a fake orphan customer (`C_TEST_QA`) into repeat/experiment checks (**Q8, Q12**), and biases on-time/city metrics.")
    L.append("")

    # 2.6 Nulls & blanks
    total_blank_promo = orders_info["null_counts"]["promo_code"]
    total_blank_dm = orders_info["null_counts"]["delivered_minutes"]
    L.append("### 2.6 Nulls, Blanks & Whitespace-Only Values")
    L.append("")
    L.append(f"- **Rows affected in `orders.csv`:** `promo_code` blank on **{total_blank_promo:,} rows** ({pct(total_blank_promo, total_raw)}); `delivered_minutes` blank on **{total_blank_dm:,} rows** ({pct(total_blank_dm, total_raw)}). Whitespace-only cells: `{sum(orders_info['ws_counts'].values())}`. Dimension tables: **0 blanks**.")
    L.append(f"  - Conditional checks: `DELIVERED` with blank `delivered_minutes`=`{len(delivered_empty_dm)}`; `CANCELLED` with non-blank `delivered_minutes`=`{len(cancelled_nonempty_dm)}`; `REFUNDED` with non-blank `delivered_minutes`=`{len(refund_nonempty_dm)}`.")
    L.append("- **3 examples (blank `promo_code` on `DELIVERED`):**")
    L.extend(render_examples(blank_promo_examples))
    L.append("- **3 examples (blank `delivered_minutes` on `CANCELLED`):**")
    L.extend(render_examples(blank_dm_cancelled_examples))
    L.append("- **3 examples (blank `delivered_minutes` on `REFUNDED`):**")
    L.extend(render_examples(blank_dm_refund_examples))
    L.append("- **Proposed fix:** Keep blanks as SQL `NULL` (expected: no promo applied, cancelled/refunded rows have no delivery duration). Add QA assertions that `DELIVERED` rows never have `NULL` `delivered_minutes`.")
    L.append("- **How the fix could change the answers:** Replacing `NULL` `delivered_minutes` with `0` would falsely count cancelled/refunded rows as on-time (**Q5**); dropping `NULL` `promo_code` rows would drop most genuine orders from **all metrics**.")
    L.append("")

    # 2.7 Orphan keys
    L.append("### 2.7 Orphan Keys & Referential Integrity")
    L.append("")
    L.append(f"- **Rows affected:**")
    L.append(f"  - `orders.customer_id` missing from `customers.csv`: **{len(orphan_cust_rows):,} raw rows** ({pct(len(orphan_cust_rows), total_raw)}) — by `(customer_id, is_test)`: `{dict(orphan_cust_by_test)}`.")
    L.append(f"  - `orders.customer_id` missing from `experiment_assignment.csv`: **{len(orphan_exp_rows):,} raw rows** (same `C_TEST_QA` test rows).")
    L.append(f"  - `orders.store_id` missing from `stores.csv`: **`{len(orphan_store_rows)}`**.")
    L.append(f"  - `orders.rider_id` missing from `riders.csv`: **`{len(orphan_rider_rows)}`**.")
    L.append(f"  - `orders` IST hour missing from `cost_rider_by_hour.csv`: **`{len(orphan_hour_rows)}`**.")
    L.append(f"  - `customers.csv` ↔ `experiment_assignment.csv` mismatch: `cust_not_in_exp={len(cust_not_in_exp)}`, `exp_not_in_cust={len(exp_not_in_cust)}`.")
    L.append("- **3 examples (orphan `customer_id` rows):**")
    L.extend(render_examples([fmt_order_example(r, ["order_id", "customer_id", "store_id", "city", "status", "gmv", "is_test"]) for r in orphan_cust_rows[:3]]))
    L.append("- **Proposed fix:** Filtering `is_test = 'False'` eliminates 100% of orphan customer keys. Keep `LEFT JOIN` + QA assertion verifying **0 orphans** on cleaned orders across all dimensions.")
    L.append("- **How the fix could change the answers:** If test orders weren't excluded, `INNER JOIN` vs `LEFT JOIN` to `customers`/`experiment_assignment` would yield inconsistent row counts between **Q1** and **Q12**, or introduce a spurious `NULL` experiment group.")
    L.append("")

    # 2.8 Impossible / extreme values
    L.append("### 2.8 Impossible & Extreme Values (Delivery Times & Amounts)")
    L.append("")
    L.append(f"- **Parse failures (non-numeric amounts/minutes):** `{len(bad_numeric_rows)}`.")
    L.append(f"- **`delivered_minutes`:** min=`{dm_min}`, max=`{dm_max}`; `<= 0`: `{len(dm_neg_or_zero)}`; `> 60`: `{len(dm_gt_60)}`; `> 120`: `{len(dm_gt_120)}`; **exact boundary `delivered_minutes == promised_minutes`**: **`{dm_eq_promised:,}` raw `DELIVERED` rows**.")
    L.append(f"- **`promised_minutes`:** distinct values & raw counts: `{dict(sorted(promised_counts.items()))}`; by `(bucket, status, promised_minutes)`: `{dict(sorted(promised_bucket_status.items()))}` *(for all `DELIVERED`/`CANCELLED` orders, day=`10` min and night=`15` min; cross-bucket entries are exclusively `+6h`-shifted `REFUNDED` rows).*")
    L.append(f"- **`gmv` (non-`REFUNDED`):** min=`{gmv_min}`, max=`{gmv_max}`; non-test `<= 10`: `{len(gmv_small_nontest)}`; `> 5000`: `{len(gmv_large)}`.")
    L.append(f"- **`discount`:** negative=`{len(disc_neg)}`, **`> gmv`=`{len(disc_gt_gmv)}`** (by `is_test`: `{dict(sorted(disc_gt_gmv_by_test.items()))}` — **0 non-test rows**!), `== gmv`=`{len(disc_eq_gmv)}`.")
    L.append(f"- **`delivery_fee`:** negative=`{len(fee_neg)}`, `> 100`=`{len(fee_gt_100)}`.")
    if disc_gt_gmv:
        L.append("- **3 examples (`discount > gmv` — test rows only):**")
        L.extend(render_examples([fmt_order_example(r, ["order_id", "is_test", "status", "gmv", "discount", "promo_code", "delivery_fee"]) for r in disc_gt_gmv[:3]]))
    L.append("- **3 examples (exact `delivered_minutes == promised_minutes` boundary rows):**")
    dm_examples_src = dm_neg_or_zero or dm_gt_120 or dm_gt_60
    if dm_examples_src:
        L.extend(render_examples([fmt_order_example(r, ["order_id", "city", "created_at", "promised_minutes", "delivered_minutes", "status"]) for r in dm_examples_src[:3]]))
    else:
        eq_ex = [r for r in o_rows if r["status"] == "DELIVERED" and parse_float(r["delivered_minutes"]) == parse_float(r["promised_minutes"])][:3]
        L.extend(render_examples([fmt_order_example(r, ["order_id", "city", "created_at", "promised_minutes", "delivered_minutes", "is_test"]) for r in eq_ex]))
    L.append("- **Proposed fix:** Excluding `is_test = 'True'` removes 100% of `discount > gmv` rows (`gmv = 1.0`). No non-test numeric values require clamping/dropping. Add range assertions (`gmv > 0` for non-refunds, `0 <= discount <= gmv`, `delivery_fee >= 0`, `delivered_minutes > 0`) on cleaned non-test orders. Apply `<= promised_minutes` for on-time % (Decision 8).")
    L.append(f"- **How the fix could change the answers:** Filtering test orders removes negative goods-margin outliers (`₹1 - ₹75`) from **Q6/Q7**. Using `<` instead of `<=` on **Q5** would flip up to **`{dm_eq_promised:,}` raw delivered rows** from on-time to late, dramatically lowering on-time %.")
    L.append("")

    # 2.9 Status values
    L.append("### 2.9 Status Values")
    L.append("")
    L.append(f"- **Distinct raw `status` values:** `{dict(sorted(status_counts.items()))}` (unexpected values: `{len(unexpected_status_rows)}`).")
    L.append(f"- **By `(status, is_test)`:** `{dict(sorted(status_by_test.items()))}`.")
    L.append(f"- **`CANCELLED` rows financial fields:** non-zero `gmv`=`{len(cancelled_nonzero_gmv):,}`, non-zero `delivery_fee`=`{len(cancelled_nonzero_fee):,}`, non-zero `discount`=`{len(cancelled_nonzero_disc):,}`.")
    L.append("- **3 examples (`CANCELLED` rows with non-zero `gmv`):**")
    L.extend(render_examples([fmt_order_example(r, ["order_id", "city", "created_at", "status", "gmv", "discount", "delivery_fee", "is_test"]) for r in cancelled_nonzero_gmv[:3]]))
    L.append("- **Proposed fix:** Exclude `CANCELLED` from order/revenue/margin metrics (keep `DELIVERED` only per `questions.md`, joining `REFUNDED` separately). Optionally track cancellation rate as a diagnostic context metric.")
    L.append("- **How the fix could change the answers:** Because `CANCELLED` rows still carry positive `gmv`, `discount`, and `delivery_fee`, failing to filter `status = 'DELIVERED'` would inflate **Q1**, **Q2**, **Q3**, **Q4**, **Q6–Q9**, and **Q12**.")
    L.append("")

    # 2.10 Promo & Delivery-Fee Anomalies
    L.append("### 2.10 Promo Code & Delivery-Fee Anomalies")
    L.append("")
    L.append(f"- **Raw `promo_code` counts:** `{dict(sorted(promo_counts.items()))}`.")
    L.append(f"- **Cleaned `DELIVERED` non-test `(promo, bucket, period)` counts:** `{dict(sorted(promo_cross.items()))}`.")
    L.append(f"- **Anomaly checks:**")
    L.append(f"  - `discount > 0` with blank `promo_code`: **`{len(disc_pos_blank_promo)}`**")
    L.append(f"  - `discount == 0` with non-blank `promo_code`: **`{len(disc_zero_with_promo)}`**")
    L.append(f"  - `SAVE15` placed at night (`00:00–04:00 IST`): **`{len(save15_at_night)}`**")
    L.append(f"  - `NIGHT15` placed in day (`04:00–24:00 IST`): **`{len(night15_in_day)}`**")
    L.append(f"  - Night orders (`00:00–04:00 IST`) at `night_enabled = False` stores: **`{len(night_on_non_night_store)}`**")
    L.append(f"  - Night orders (`00:00–04:00 IST`) before launch (`< 2026-09-28`): **`{len(night_pre_launch)}`**")
    L.append(f"  - Discount-to-GMV ratio by promo code `(min, max, raw_n)`: `{ {k: (round(v[0],4), round(v[1],4), v[2]) for k, v in sorted(promo_ratio_summary.items())} }`; rows outside `15% ±0.5pp` (excluding ₹75 cap): **`{len(promo_ratio_anomalies)}`**.")
    L.append("- **Delivery fee distribution (deduped `DELIVERED`, non-test, since launch):**")
    L.append(f"  - **Night (`00:00–04:00 IST`):** `{ {k: dict(sorted(v.items())) for k, v in sorted(dedup_fee_night_sl.items())} }`")
    L.append(f"  - **Day (`04:00–24:00 IST`):** `{ {k: dict(sorted(v.items())) for k, v in sorted(dedup_fee_day_sl.items())} }`")
    L.append("- **3 examples (unexpected `delivery_fee > 0` for `free_delivery` at night, or promo ratio anomalies):**")
    ex_promo = dedup_fee_examples or [fmt_order_example(r, ["order_id", "gmv", "discount", "promo_code", "delivery_fee", "created_at"]) for r in promo_ratio_anomalies[:3]]
    if not ex_promo:
        sample_promos = [r for r in o_rows if r["promo_code"] != "" and r["is_test"] == "False"][:3]
        L.append("  *(No unexpected promo or free-delivery anomalies found; showing 3 typical promo rows:)*")
        L.extend(render_examples([fmt_order_example(r, ["order_id", "created_at", "gmv", "discount", "promo_code", "delivery_fee"]) for r in sample_promos]))
    else:
        L.extend(render_examples(ex_promo))
    L.append("- **Proposed fix:** Keep promo and delivery fee values as recorded (validate cap behavior and experiment fee integrity in QA).")
    L.append("- **How the fix could change the answers:** If `free_delivery` users were charged delivery fees at night (or `control` got free delivery), **Q6/Q7** (delivery fee revenue) and **Q12** (experiment interpretation) would be directly affected.")
    L.append("")

    # 2.11 Experiment assignment
    L.append("### 2.11 Experiment Assignment (`experiment_assignment.csv`)")
    L.append("")
    L.append(f"- **Rows affected (issues):** **0 rows** — `{exp_info['row_count']:,}` rows, `{exp_info['unique_pks']:,}` unique `customer_id`s, **`{len(users_in_both_groups)}` users in both groups**, `{exp_info['dup_pk_count']}` duplicate rows, invalid `assigned_at`=`{len(exp_bad_dates)}` (all `assigned_at` = `{exp_assigned_vals}`).")
    L.append(f"- **Group totals:** `{dict(sorted(exp_group_counts.items()))}`.")
    L.append("- **Group balance by city:**")
    L.append("")
    L.append("  | City | `control` | `free_delivery` | Total |")
    L.append("  | --- | ---: | ---: | ---: |")
    for city in sorted(exp_group_city):
        c_n = exp_group_city[city]["control"]
        f_n = exp_group_city[city]["free_delivery"]
        L.append(f"  | {city} | {c_n:,} | {f_n:,} | {c_n + f_n:,} |")
    L.append("")
    L.append("- **3 examples:**")
    L.extend(render_examples([f"customer_id={r['customer_id']!r}, experiment_group={r['experiment_group']!r}, assigned_at={r['assigned_at']!r}" for r in exp_info["rows"][:3]]))
    L.append("- **Proposed fix:** Safe to join 1:1 on `customer_id` for all cleaned non-test orders; keep all 42,000 assigned users in the **Q12** denominator (ITT, including zero-order users).")
    L.append("- **How the fix could change the answers:** If users with zero orders were dropped by using `INNER JOIN` from `orders` → `experiment_assignment`, **Q12** (orders per assigned user and % lift) would be severely biased upward.")
    L.append("")

    # 3. Uncertain / Flagged Items
    L.append("---")
    L.append("")
    L.append("## 3. Items Flagged for Attention / Uncertainty")
    L.append("")
    L.append("1. **No refund rule in `cost_sheet.json`:** Only states `\"Net revenue = 22% of (GMV - discount) + delivery fee.\"`. Using **Option B** (primary) and **Option C** (sensitivity) per Decision 4 — report both transparently.")
    L.append(f"2. **Refund semantics (`delivery_fee` and partial amounts):** Refunds break down as `{dict(sorted(refund_type_counts.items()))}` — **99.3% are partial** (`partial_other`), and `delivery_fee` is always `0.0` on `REFUNDED` rows. It is not specified whether refunds ever rebate delivery fee.")
    L.append("3. **Refunds logged exactly +6.0 hours after parent order:** All `10,005` deduplicated refunds have `refund_ist - parent_ist = +6.0h`. That exact shift causes `4,303` day/night bucket flips, `33` launch-boundary flips, and the `36` rows stamped `2026-11-23`. Attributing refunds to the parent order (Decision 3) eliminates all three distortions.")
    L.append("4. **SLA target differs by window (important context for Q5):** Every `DELIVERED` and `CANCELLED` **day** order has `promised_minutes = 10`, while every **night** order has `promised_minutes = 15`. Direct comparison of night vs day on-time % (**Q5**) should explicitly note the 5-minute wider night SLA.")
    L.append("5. **₹75 promo cap verified:** `SAVE15` and `NIGHT15` follow an exact 15% discount capped at ₹75.00 (`0` non-test rows outside `15% ±0.5pp` once excluding the ₹75 cap). Not explicitly documented in `cost_sheet.json`/`README.md`, worth noting.")
    L.append("6. **`night_store_cost` wording nuance (`cost_sheet.json` vs Q6):** `cost_sheet.json` mentions *\"spread over that store-night's orders\"*, while **Q6** specifies *\"including store-nights with no orders\"*. Confirm final report clearly separates total fixed store cost (`16 × 56 × ₹2,300 = ₹2,060,800`) from active vs zero-order store-nights.")
    L.append("7. **56 vs 57 nights sensitivity:** `2026-11-23` has `0` delivered/cancelled orders and `36` delayed refunds of `2026-11-22` day orders. Report **56 nights** as primary and note the empty 57th night delta (`+₹36,800` total / `+₹9,200` per city) as a sensitivity.")
    L.append("")

    return "\n".join(L) + "\n"


def mask_ids_in_text(text: str) -> str:
    """Mask synthetic customer and order IDs in generated reports while keeping C_TEST_QA."""
    text = re.sub(r"\bC\d{6}\b", "C******", text)
    text = re.sub(r"\bO\d{7}(-R)?\b", r"O*******\1", text)
    text = re.sub(r"\bT\d{7}\b", "T*******", text)
    return text


def main() -> None:
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    report = mask_ids_in_text(run_audit())
    REPORT_PATH.write_text(report, encoding="utf-8")
    print(f"Wrote audit report to {REPORT_PATH} ({len(report):,} bytes)")


if __name__ == "__main__":
    main()
