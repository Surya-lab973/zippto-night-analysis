# AGENTS.md — Zippto Night Owl Analysis

Project: **Zippto Night Owl** night-delivery analysis using **Python**, **DuckDB**, and **Streamlit**.
Source context: India AI Open, Round 2, Data Analyst (Build), dataset v1.1.

> **Status:** All ambiguity decisions have been confirmed and recorded in §5 below. Ready for pipeline/analysis when the user gives the go-ahead.

---

## 1. Repository Layout

- `data/raw/` — Raw dataset copied unmodified from `1797833337810-zippto_night_owl_v1.1/` (all 9 files SHA-256 verified; gitignored via `data/`). **Never modify files in `data/raw/`.**
- `sql/` — DuckDB SQL transformations, QA checks, and business-question queries.
- `src/` — Python ingestion, cleaning pipeline, and validation scripts.
- `app/` — Streamlit dashboard.
- `reports/` — Final answer table (with SQL queries) and generated report artifacts.
- `requirements.txt` — Python dependencies.
- `AI_LOG.md` — Log of AI-assisted work, schema findings, and decisions.

*(Note: No separate data dictionary file exists in the dataset; `README.md` serves as the dataset overview.)*

---

## 2. Raw Data Files & Schema

| File | Grain / PK | Row count | Columns |
| --- | --- | ---: | --- |
| `orders.csv` | Raw order/refund event (`order_id` has duplicates) | 340,249 | `order_id`, `customer_id`, `store_id`, `rider_id`, `city`, `created_at`, `source_system`, `status`, `gmv`, `discount`, `delivery_fee`, `promo_code`, `promised_minutes`, `delivered_minutes`, `is_test` |
| `customers.csv` | `customer_id` (unique) | 42,000 | `customer_id`, `city`, `signup_date` |
| `stores.csv` | `store_id` (unique) | 28 | `store_id`, `city`, `night_enabled` |
| `riders.csv` | `rider_id` (unique) | 240 | `rider_id`, `city` |
| `experiment_assignment.csv` | `customer_id` (unique) | 42,000 | `customer_id`, `experiment_group`, `assigned_at` (`2026-09-28`) |
| `cost_rider_by_hour.csv` | `hour` (`0`–`23`) | 24 | `hour`, `rider_cost_per_order` |
| `cost_sheet.json` | Key-value config | — | `gross_margin_on_goods`, `packaging_cost_per_order`, `night_store_cost_per_store_per_night_inr`, `notes` |
| `questions.md` | Business spec | — | 12 business questions and definitions |
| `README.md` | Dataset overview | — | Dataset v1.1 notes |

### Key Verified Structural Facts
- **Store counts (`stores.csv`):** 28 total — **7 per city**, with **4 `night_enabled = True`** and **3 day-only (`False`)** in each of Bengaluru, Gurugram, Hyderabad, and Mumbai (**16 night-enabled**, 12 day-only total).
- **Experiment assignment (`experiment_assignment.csv`):** **42,000 rows**, **42,000 distinct `customer_id`s**, **0 users with >1 row**, **0 users in both groups** (`control`: 20,902; `free_delivery`: 21,098).
- **Statuses in `orders.csv`:** `DELIVERED`, `CANCELLED`, `REFUNDED`. Only `promo_code` and `delivered_minutes` have blanks (`DELIVERED` always has `delivered_minutes`; `CANCELLED` never does).
- **Timestamps & `source_system` (exact 100% match across all 340,249 raw rows):**
  - ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ`) ↔ `legacy_pos`: **102,224 rows**
  - Naive space-separated IST (`YYYY-MM-DD HH:MM:SS`) ↔ `app`: **238,025 rows**
  - Unmatched formats: **0**
- **Actual IST date ranges:**
  - All `DELIVERED` and `CANCELLED` orders: `2026-08-03 06:00:31 IST` to `2026-11-22 23:59:33 IST` (exact 16 weeks).
  - Rows stamped `2026-11-23 IST`: **0 `DELIVERED`, 0 `CANCELLED`, 36 `REFUNDED`** (`30` in `00:00–04:00 IST`, `6` in `04:00–05:03:47 IST`). All 36 refunds belong to **day orders placed on `2026-11-22`**.
- **City spelling variants in `orders.csv` (13 raw values → 4 canonical cities):**
  - Bengaluru: `'Bengaluru'`, `'Bangalore'`, `'BLR'`, `'bengaluru '`
  - Mumbai: `'Mumbai'`, `'Bombay'`, `'mumbai'`
  - Gurugram: `'Gurugram'`, `'Gurgaon'`, `'gurugram'`
  - Hyderabad: `'Hyderabad'`, `'Hyd'`, `'hyderabad '`
  - Zero mismatches against `stores.city`, `customers.city`, and `riders.city` after standardization.
- **Test orders:** `is_test` has `True`/`False`; `is_test = True` has `DELIVERED` and `CANCELLED` only (no `REFUNDED`), and includes the single orphan `customer_id = 'C_TEST_QA'`.
- **Refunds:** Every `REFUNDED` row uses `<order_id>-R`, negative `gmv`, `discount = 0.0`, `delivery_fee = 0.0`, blank `promo_code`, blank `delivered_minutes`. Every parent `order_id` (stripping `-R`) exists and has status `DELIVERED`. Refund timestamps can fall in a different hour/date from the parent order, and amounts can be partial, equal to `gmv - discount`, or equal to `gmv`.
- **Duplicates after IST conversion & city standardization:**
  - 3,702 distinct `order_id`s appear more than once (all pairs → **3,702 duplicate rows** across all 340,249 raw rows).
  - Source combos: `('app', 'legacy_pos')`: 1,547; `('app',)`: 1,845; `('legacy_pos',)`: 310.
  - Differences exist only on raw `city` spelling (1,794), raw `created_at` string (1,547), and `source_system` (1,547).
  - **0 duplicate pairs differ on any semantic field** after IST conversion and city standardization (`order_id`, `customer_id`, `store_id`, `rider_id`, `city_std`, `created_at_ist`, `status`, `gmv`, `discount`, `delivery_fee`, `promo_code`, `promised_minutes`, `delivered_minutes`, `is_test`).
- **Joins:**
  - `orders.customer_id` → `customers.customer_id` (N:1; 1 orphan `C_TEST_QA` on test orders)
  - `orders.customer_id` → `experiment_assignment.customer_id` (N:1; 1:1 with `customers.csv`)
  - `orders.store_id` → `stores.store_id` (N:1; 0 orphans)
  - `orders.rider_id` → `riders.rider_id` (N:1; 0 orphans)
  - Refund rows → parent delivered order via `REGEXP_REPLACE(order_id, '-R$', '') = parent.order_id`
  - `orders` → `cost_rider_by_hour` via `EXTRACT(HOUR FROM created_at_ist) = cost_rider_by_hour.hour`

---

## 3. Business Rules (Confirmed from Source Files & User)

1. **Time windows:**
   - **Night** = `00:00` to `04:00` IST, `04:00` excluded (`hour IN (0, 1, 2, 3)`).
   - **Day** = everything else (`04:00` to `23:59` IST, `hour IN (4..23)`).
   - **Since launch** = `created_at_ist >= TIMESTAMP '2026-09-28 00:00:00'` (week 9 launch), **no upper cutoff**.
   - **Timestamps:** Convert all UTC (`YYYY-MM-DDTHH:MM:SSZ` / `legacy_pos`) timestamps to IST (`UTC + 05:30`).
2. **Data cleaning:**
   - Standardize city names to the 4 canonical names (`Bengaluru`, `Mumbai`, `Gurugram`, `Hyderabad`).
   - Deduplicate at `order_id` grain after timestamp (IST) and city normalization.
   - Exclude test orders (`is_test = TRUE`).
   - Use **delivered orders only** (`status = 'DELIVERED'`) for order-level metrics.
   - Link refund rows (`status = 'REFUNDED'`, negative `gmv`) to parent orders via `order_id` (stripping `-R`).
3. **Cost sheet (`cost_sheet.json`):**
   - `gross_margin_on_goods`: `0.22` (22%)
   - `packaging_cost_per_order`: `7.0` INR
   - `night_store_cost_per_store_per_night_inr`: `2300.0` INR
   - Verbatim `notes`: `"Net revenue = 22% of (GMV - discount) + delivery fee. Night store cost applies to night-enabled stores for every night (00:00-04:00 IST) since launch, spread over that store-night's orders."`
   - **Refund rule in `cost_sheet.json`:** **None specified** (see §5, Assumption 4).
4. **Rider cost (`cost_rider_by_hour.csv`):**
   - `00:00–03:59` (hours `0, 1, 2, 3`): **₹58.0 / order**
   - `04:00–05:59` (hours `4, 5`): **₹42.0 / order**
   - `06:00–21:59` (hours `6–21`): **₹34.0 / order**
   - `22:00–23:59` (hours `22, 23`): **₹42.0 / order**
5. **Deliverables (`questions.md`):**
   - Answer all 12 business questions with the exact SQL query that produced each answer in the answer table (`reports/`).

---

## 4. The 12 Business Questions (`questions.md`)

1. Total **delivered orders** after cleaning (all 16 weeks).
2. **Net GMV** (GMV minus refunds) by city since launch, ranked.
3. **Share of orders** since launch that are night orders (%).
4. **Average order value** (GMV) for night and day orders since launch.
5. **On-time %** (delivered within promised minutes) for night and day orders since launch.
6. **Contribution margin per order** for night and day orders since launch (net revenue after discounts, minus rider cost, packaging, and night store cost including store-nights with no orders).
7. **City** with the most negative contribution margin per night order.
8. **Night repeat rate**: % of customers with ≥ 1 night order since launch who placed ≥ 2.
9. **Refund rate** (refunded GMV as % of GMV) for night and day orders since launch.
10. Number of **duplicate order rows** removed.
11. Number of **raw rows** with timestamps stamped in UTC.
12. **Experiment**: night orders per assigned user for `free_delivery` vs `control` since launch, and % lift.

---

## 5. Confirmed Assumptions & Decisions (2026-12-23)

No contradictions exist between the source files (`questions.md`, `README.md`, `cost_sheet.json`) and the decisions below. Nuance noted on Decision 2: `questions.md` / `README.md` describe the order dataset as 16 weeks (`2026-08-03` to `2026-11-22`), and verification confirmed all `DELIVERED` and `CANCELLED` orders fall inside `2026-08-03`–`2026-11-22`, while the 36 rows stamped `2026-11-23` are exclusively `REFUNDED` rows linked to `2026-11-22` day orders.

1. **Raw data location:** Dataset copied into `data/raw/` (gitignored). Original folder left intact; **never modify raw files**.
2. **Date cutoff & nights count:** Q1 uses all dates; "since launch" has no upper cutoff (`created_at_ist >= 2026-09-28 00:00:00`). Because all 36 `2026-11-23` rows are refunds of `2026-11-22` day orders (0 delivered/cancelled orders on `2026-11-23`), **56 nights** (`2026-09-28` through `2026-11-22`, inclusive) have delivered orders:
   - 56 nights × 16 night-enabled stores × ₹2,300 = **₹2,060,800.00** (₹515,200.00 per city).
   - If a 57th empty night (`2026-11-23 00:00–04:00 IST`) were included: +1 night, **+₹36,800.00** total (**+₹9,200.00** per city) → **₹2,097,600.00**.
   - **Assumption used:** **56 nights** (`2026-09-28` to `2026-11-22`, matching the last night of delivered orders), with the 57-night figure noted as a sensitivity reference.
3. **Refund attribution (Q2, Q6, Q9):** Attribute every refund row to its **parent order's** `created_at_ist` timestamp and day/night bucket (joined via `REGEXP_REPLACE(order_id, '-R$', '') = parent.order_id`).
4. **Refunds in Contribution Margin (Q6, Q7):** `cost_sheet.json` contains **no refund rule** (only `"Net revenue = 22% of (GMV - discount) + delivery fee..."`).
   - **Primary (Option B):** `net_revenue = 0.22 * (gmv + refund_gmv - discount) + delivery_fee` (where `refund_gmv <= 0`).
   - **Sensitivity (Option C):** Subtract 100% of `ABS(refund_gmv)` from net revenue (`0.22 * (gmv - discount) + delivery_fee + refund_gmv`).
5. **Night store cost allocation in Q7 (by city):** Each city's verified **4 night-enabled stores** × **56 nights** × ₹2,300 (= **₹515,200.00/city**), including zero-order store-nights, spread over that city's delivered night orders since launch.
6. **Duplicate counting & tie-breaker (Q10):** Count duplicates across **all raw rows** before status or test filtering (`340,249` raw rows − `336,547` distinct `order_id`s = **3,702 duplicate rows**). Confirmed **0 semantic field differences** between duplicate copies after IST conversion and city standardization, so preferring `app` over `legacy_pos` is deterministic and lossless.
7. **UTC row counting (Q11):** Count all raw rows in `orders.csv` with UTC timestamps **detected by timestamp format** (`YYYY-MM-DDTHH:MM:SSZ`). Verified **100% match** with `source_system = 'legacy_pos'` (**102,224 rows**; 0 unmatched).
8. **Remaining definitions:**
   - **Q4 (AOV):** Gross `gmv` of cleaned `DELIVERED` non-test orders (before discounts and refunds).
   - **Q5 (On-time %):** `delivered_minutes <= promised_minutes` (inclusive).
   - **Q6/Q7 (Rider cost hour):** Join `cost_rider_by_hour.csv` on `EXTRACT(HOUR FROM created_at_ist)` (hour placed in IST).
   - **Q12 (Experiment ITT):** Denominator = all **42,000** assigned users (`control`: 20,902; `free_delivery`: 21,098; 0 users in both groups), including zero-order users. Numerator = cleaned `DELIVERED` non-test night orders placed `>= 2026-09-28 00:00:00 IST`.
