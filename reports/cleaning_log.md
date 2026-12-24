# Cleaning Log — Zippto Night Owl (`src/clean.py`)

- **Database built:** `data/zippto.duckdb` (rebuilt cleanly on every run; `data/raw/` never modified).
- **Order of transformations:** City → UTC→IST → Deduplicate (`order_id`) → Remove `is_test` → Split & join aggregated refunds (parent IST time/bucket) → Add `is_night` & `since_launch`.

---

## 1. Step-by-Step Row Reconciliation

| Step | Description | Rows Before | Rows After | Rows Removed / Split Out | Notes |
| --- | --- | ---: | ---: | ---: | --- |
| 0 | Load `raw_orders` (`data/raw/orders.csv`) | — | 340,249 | 0 | All columns loaded as `VARCHAR` to preserve raw strings |
| 1 | Standardise `city` (keep `city_raw`) | 340,249 | 340,249 | 0 | 102,359 rows standardised; 0 unmapped |
| 2 | Convert `legacy_pos` UTC → IST (`+05:30`, keep `created_at_raw`) | 340,249 | 340,249 | 0 | 102,224 UTC rows (`legacy_pos`), 238,025 IST rows (`app`), 0 unmatched/mismatched |
| 3 | Deduplicate to 1 row per `order_id` | 340,249 | 336,547 | −3,702 | 0 semantic diffs across duplicate copies (asserted before dedup) |
| 4 | Remove `is_test = TRUE` rows | 336,547 | 335,647 | −900 | Removed: `CANCELLED`: 30, `DELIVERED`: 870 |
| 5a | Split → `cancelled_orders` | 335,647 | — | −8,661 | Moved to `cancelled_orders` table |
| 5b | Split → `refunds` (aggregated per parent before join) | 326,986 | — | −10,005 | Moved to `refunds` table & `LEFT JOIN`ed onto parent (`0` fan-out) |
| 5c | Keep → `delivered_orders` | 316,981 | 316,981 | 0 | Joined `10,005` aggregated parent-order refunds |
| 6 | Add `is_night` & `since_launch` flags | 316,981 | 316,981 | 0 | Also added to `cancelled_orders` and `refunds` (parent's IST time) |

### Exact Arithmetic Check

- `raw_orders` (**340,249**)
  − Step 3 duplicates (**3,702**)
  − Step 4 test orders (**900**)
  − Step 5a `cancelled_orders` (**8,661**)
  − Step 5b `refunds` (**10,005**)
  = `delivered_orders` (**316,981**)
- Matches `SELECT COUNT(*) FROM delivered_orders` (**316,981**): **PASS**

---

## 2. Explicit Verification Checks

### A. Duplicate Count Breakdown (Exact vs `order_id`)
- Distinct `order_id`s with >1 raw row: **3,702**
- Extra rows removed by deduplicating on `order_id`: **3,702** (`3,702` expected: **PASS**)
- Extra exact full-row duplicates (`all 15 raw columns identical`): **1,133** (`1,133` expected: **PASS**)
- Exact duplicates **not** inside `order_id` duplicates: **0** (must be `0` → **PASS**)
- Non-exact `order_id` duplicates (differ only on raw `city`, `created_at`, or `source_system`): **2,569**
- **Sum check:** `1,133 + 2,569 = 3,702` (**YES — the 3,702 extra rows removed include all 1,133 exact duplicates.**)
- Business-field parity assertion across duplicate copies after IST + city standardization: **0 mismatching `order_id`s (PASS)**

### B. Refund Linkage & Magnitude
- Total deduplicated refunds: **10,005** (distinct parents: **10,005**)
- Refunds with bad `-R` suffix: **0** (PASS)
- Refunds missing a delivered parent: **0** (PASS)
- Max refunds per parent order: **1** (parents with >1 refund: **0** — exact 1:1 with parent delivered orders)
- Refunds with non-negative GMV: **0** (PASS)
- Refunds exceeding parent GMV (`|refund_gmv| > parent_gmv + 0.01`): **0** (PASS)
- Refund GMV sum reconciliation: `stg_refunds_base` = `-3,374,553.45`, `delivered_orders.refund_gmv` = `-3,374,553.45`, `refunds.refund_gmv` = `-3,374,553.45` (**PASS**)

### C. Last Delivered Order Time & Nights Since Launch
- Delivered order IST range: **`2026-08-03 06:00:31`** to **`2026-11-22 23:59:33`**
- Delivered orders stamped `2026-11-23 IST`: **0**
- `refunds` rows stamped `2026-11-23 IST` by own timestamp: **36** (by parent timestamp: **0**; all **36** belong to `2026-11-22` day orders)
- Distinct night dates with delivered orders since launch (`2026-09-28`): **56** (`2026-09-28` to `2026-11-22`)
- Night-enabled store-nights (`16` stores × `56` nights): **896** total (**896** active, **0** zero-order store-nights)
- `delivered_orders` flag split: `is_night=TRUE`: **29,343**, `is_night=FALSE`: **287,638** | `since_launch=TRUE`: **173,726**, `since_launch=FALSE`: **143,255**

### D. Additional QA Assertions (All Passed)
- Dimension FK orphans on non-test orders (customer, experiment, store, rider, hour): **0**
- City mismatches vs `customers`/`stores`/`riders`: **0**
- Numeric range failures (`gmv<=0`, `discount<0` or `>gmv`, `delivery_fee<0`, `delivered_minutes<=0/NULL`, `promised_minutes<=0`): **0**
- Night orders placed at non-night-enabled stores: **0**

---

## 3. DuckDB Tables Created (`data/zippto.duckdb`)

`cancelled_orders`, `cost_rider_by_hour`, `cost_sheet`, `customers`, `delivered_orders`, `experiment_assignment`, `raw_cost_rider_by_hour`, `raw_cost_sheet`, `raw_customers`, `raw_experiment_assignment`, `raw_orders`, `raw_riders`, `raw_stores`, `refunds`, `riders`, `stores`
