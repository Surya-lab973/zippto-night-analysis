# Data Audit Report — Zippto Night Owl (`data/raw/`)

Generated automatically by `src/audit.py`. Raw files were **never modified**. Sample customer and order IDs are masked (`C_TEST_QA` retained).
Time definitions: **Night** = `00:00–04:00 IST` (`04:00` excluded); **Since launch** = `>= 2026-09-28 00:00:00 IST`.

---

## 1. Raw Table Inventory & Profile

| File | Rows | Columns | Primary Key | Unique PKs | Dup PKs | Exact Dup Rows | Blanks (Cols) |
| --- | ---: | ---: | --- | ---: | ---: | ---: | --- |
| `orders.csv` | 340,249 | 15 | *(none — dups)* | 336,547 `order_id` | 3,702 | 1,133 | `promo_code`: 280,899, `delivered_minutes`: 18,921 |
| `customers.csv` | 42,000 | 3 | `customer_id` | 42,000 | 0 | 0 | None |
| `stores.csv` | 28 | 3 | `store_id` | 28 | 0 | 0 | None |
| `riders.csv` | 240 | 2 | `rider_id` | 240 | 0 | 0 | None |
| `experiment_assignment.csv` | 42,000 | 3 | `customer_id` | 42,000 | 0 | 0 | None |
| `cost_rider_by_hour.csv` | 24 | 2 | `hour` | 24 | 0 | 0 | None |

- **`cost_sheet.json`:** `{"gross_margin_on_goods": 0.22, "packaging_cost_per_order": 7.0, "night_store_cost_per_store_per_night_inr": 2300.0, "notes": "Net revenue = 22% of (GMV - discount) + delivery fee. Night store cost applies to night-enabled stores for every night (00:00-04:00 IST) since launch, spread over that store-night's orders."}`
- **`cost_rider_by_hour.csv`:** missing hours = `[]`, non-positive costs = `0`, bands: `0–3`: ₹58, `4–5` & `22–23`: ₹42, `6–21`: ₹34.
- **`stores.csv` by city:** Bengaluru: 7 total (4 night, 3 day-only), Gurugram: 7 total (4 night, 3 day-only), Hyderabad: 7 total (4 night, 3 day-only), Mumbai: 7 total (4 night, 3 day-only)
- **`customers.csv` `signup_date` range:** `2025-06-30` to `2026-08-03` (invalid dates: `0`).
- **`orders.csv` IST timestamp range:** all raw rows `2026-08-03 06:00:31` to `2026-11-23 05:03:47`; non-`REFUNDED` rows `2026-08-03 06:00:31` to `2026-11-22 23:59:33`.

---

## 2. Issue-by-Issue Audit

### 2.1 Duplicates — Exact Full Rows & Same `order_id`

- **Rows affected (exact full-row duplicates):** **1,133 extra rows** (0.33%) across 1,133 unique duplicated tuples.
- **Rows affected (same `order_id`):** **3,702 extra rows** (1.09%) across **3,702 distinct `order_id`s** (max copies per `order_id`: `2`).
  - Source-system combos among dup `order_id`s: `{('app', 'legacy_pos'): 1547, ('app',): 1845, ('legacy_pos',): 310}`
  - Breakdown of extra rows by `(status, is_test)`: `{('CANCELLED', 'False'): 101, ('CANCELLED', 'True'): 1, ('DELIVERED', 'False'): 3461, ('DELIVERED', 'True'): 16, ('REFUNDED', 'False'): 123}`
  - Columns differing across raw copies: `{'created_at': 1547, 'source_system': 1547, 'city': 1794}`
  - Columns differing **after IST conversion & city standardization**: `{}` *(0 semantic differences!)*
  - Duplicate PKs in dimension tables: `0` across `customers`, `stores`, `riders`, `experiment_assignment`, `cost_rider_by_hour`.
- **3 examples (exact dup rows):**
  1. `copies=2, order_id='O*******', city='Mumbai', created_at='2026-10-16 15:17:33', source_system='app', status='DELIVERED', gmv='665.42'`
  2. `copies=2, order_id='O*******', city='Bengaluru', created_at='2026-09-18 18:01:51', source_system='app', status='DELIVERED', gmv='670.26'`
  3. `copies=2, order_id='O*******', city='Mumbai', created_at='2026-08-20T12:37:06Z', source_system='legacy_pos', status='DELIVERED', gmv='552.36'`
- **3 examples (same `order_id` — exact, city-variant, `app` vs `legacy_pos`):**
  1. `[src] O*******: (app, city='Gurugram', ts='2026-08-21 16:59:37') vs (legacy_pos, city='Gurugram', ts='2026-08-21T11:29:37Z')`
  2. `[exact] O*******: (app, city='Mumbai', ts='2026-10-16 15:17:33') vs (app, city='Mumbai', ts='2026-10-16 15:17:33')`
  3. `[city] O*******: (app, city='Bangalore', ts='2026-11-15 21:15:47') vs (app, city='Bengaluru', ts='2026-11-15 21:15:47')`
- **Proposed fix:** Convert timestamps to IST and standardize `city` **before** deduplicating at `order_id` grain (prefer `app` over `legacy_pos`, then deterministic tie-breaker). Do **not** rely on `SELECT DISTINCT *`.
- **How the fix could change the answers:** Removing duplicates directly changes **Q10** (exact count = all raw duplicate rows across statuses/test) and prevents double-counting in **Q1** (delivered orders), **Q2** (GMV), **Q3–Q9** (shares, rates, margins), and **Q12** (experiment orders/user). Deduplicating only exact raw rows would miss city-variant and cross-source duplicates.

### 2.2 City Spelling Variants

- **Rows affected:** **102,359 raw rows** (30.08%) have non-canonical city spellings (unmapped values: `0`). Cross-table mismatches after standardization: store=`0`, customer=`0`, rider=`0`.
- **All 13 raw `orders.city` values:**

  | Raw `city` (`repr`) | Canonical | Raw Rows |
  | --- | --- | ---: |
  | `'BLR'` | `Bengaluru` | 11,501 |
  | `'Bangalore'` | `Bengaluru` | 11,578 |
  | `'Bengaluru'` | `Bengaluru` | 80,300 |
  | `'bengaluru '` | `Bengaluru` | 11,624 |
  | `'Gurgaon'` | `Gurugram` | 9,228 |
  | `'Gurugram'` | `Gurugram` | 42,640 |
  | `'gurugram'` | `Gurugram` | 9,088 |
  | `'Hyd'` | `Hyderabad` | 9,035 |
  | `'Hyderabad'` | `Hyderabad` | 42,111 |
  | `'hyderabad '` | `Hyderabad` | 9,041 |
  | `'Bombay'` | `Mumbai` | 15,687 |
  | `'Mumbai'` | `Mumbai` | 72,839 |
  | `'mumbai'` | `Mumbai` | 15,577 |

- **3 examples (non-canonical raw rows):**
  1. `order_id='O*******', city='mumbai', store_id='SMUM04', status='DELIVERED', created_at='2026-11-10 18:02:19'`
  2. `order_id='O*******', city='bengaluru ', store_id='SBEN02', status='DELIVERED', created_at='2026-08-04 12:01:43'`
  3. `order_id='O*******', city='Bangalore', store_id='SBEN03', status='DELIVERED', created_at='2026-10-21T12:39:11Z'`
- **Proposed fix:** `TRIM(LOWER(city))` mapped explicitly to `Bengaluru`, `Mumbai`, `Gurugram`, `Hyderabad`, with an assertion that `orders.city_std = stores.city`.
- **How the fix could change the answers:** Without standardization, **Q2** (net GMV by city) and **Q7** (worst contribution margin per night order by city) split each city into 3–4 fragments, distorting rankings and per-order store-cost allocations. Also enables deduplicating city-variant `order_id` copies (**Q10**).

### 2.3 UTC vs IST Timestamp Formats

- **Rows affected:** **102,224 raw rows** (30.04%) are stamped in UTC (`ISO_Z_UTC`), 0 unparseable.
  - Format × `source_system`: `{('ISO_Z_UTC', 'legacy_pos'): 102224, ('SPACE_NAIVE_IST', 'app'): 238025}` *(100% exact match: `ISO_Z_UTC` ↔ `legacy_pos`, `SPACE_NAIVE_IST` ↔ `app`).*
  - Side-effects of converting UTC → IST (`+05:30`): **17,710 rows** flip between night (`00:00–04:00`) and day (`04:00–24:00`), **10,423 rows** shift calendar date, and **201 rows** cross the `2026-09-28 00:00` launch cutoff!
  - Rows stamped `2026-11-23 IST`: `36` — breakdown: `{('REFUNDED', 'day(04+)'): 6, ('REFUNDED', 'night(00-04)'): 30}` (0 `DELIVERED`, 0 `CANCELLED`, 36 `REFUNDED` belonging to `2026-11-22` day orders).
  - Orders placed before `customers.signup_date`: `0`.
- **3 examples (UTC rows converted to IST):**
  1. `order_id='O*******', source_system='legacy_pos', raw='2026-08-24T13:17:47Z', ist='2026-08-24 18:47:47'`
  2. `order_id='O*******', source_system='legacy_pos', raw='2026-11-18T16:38:54Z', ist='2026-11-18 22:08:54'`
  3. `order_id='O*******', source_system='legacy_pos', raw='2026-10-21T12:39:11Z', ist='2026-10-21 18:09:11'`
- **3 examples (rows flipping day ↔ night bucket on UTC → IST conversion):**
  1. `order_id='O*******', raw_utc='2026-11-19T03:49:39Z', ist='2026-11-19 09:19:39', status='DELIVERED'`
  2. `order_id='O*******', raw_utc='2026-09-27T02:01:14Z', ist='2026-09-27 07:31:14', status='DELIVERED'`
  3. `order_id='O*******', raw_utc='2026-09-17T03:54:06Z', ist='2026-09-17 09:24:06', status='DELIVERED'`
- **Proposed fix:** Parse timestamps matching `YYYY-MM-DDTHH:MM:SSZ` as UTC and add `+05:30` to produce `created_at_ist`; parse `YYYY-MM-DD HH:MM:SS` directly as IST. Fail pipeline if any other format appears or disagrees with `source_system`.
- **How the fix could change the answers:** Directly answers **Q11** (`102,224` raw UTC rows). Failing to convert would misclassify **17,710 rows** across day/night and **201 rows** across the launch date, massively skewing **Q2–Q9** and **Q12** (night share, night AOV, rider cost hour band, night store cost spread, experiment lift, repeat rate).

### 2.4 Refund & Negative Rows

- **Rows affected:** **10,128 raw rows** (2.98%) have `status = 'REFUNDED'` (**10,005** after deduplication).
  - Integrity checks: bad `-R` suffix=`0`, non-negative `gmv`=`0`, non-zero `discount`/`delivery_fee`=`0`, non-blank `promo_code`=`0`, non-blank `delivered_minutes`=`0`.
  - Non-`REFUNDED` rows with negative `gmv`: `0`; zero `gmv`: `0`.
  - Linkage to parent order (stripping `-R`): missing parent=`0`, parent not `DELIVERED`=`0`, parent orders with >1 refund=`0`.
  - Refund lag (`refund_ist - parent_ist`) in hours: `{6.0: 10005}`.
  - Timestamp shift impact: **4,303 refunds** fall in a different day/night bucket than their parent order, **3,845** fall on a different calendar date, and **33** cross the `2026-09-28 00:00` launch cutoff!
  - Refund amount vs parent: `{'equals_gmv': 66, 'equals_gmv_minus_discount': 7, 'partial_other': 9932}` (exceeds parent `gmv`: `0`).
- **3 examples (refund vs parent order):**
  1. `O*******-R: gmv=-369.65, parent_gmv=397.47, parent_disc=59.62, parent_ist=2026-11-19 11:30:18, refund_ist=2026-11-19 17:30:18`
  2. `O*******-R: gmv=-348.86, parent_gmv=459.03, parent_disc=0.0, parent_ist=2026-10-07 02:55:34, refund_ist=2026-10-07 08:55:34`
  3. `O*******-R: gmv=-545.61, parent_gmv=768.46, parent_disc=75.0, parent_ist=2026-10-03 19:51:18, refund_ist=2026-10-04 01:51:18`
- **3 examples (refunds shifting day ↔ night bucket vs parent):**
  1. `O*******-R: parent_ist=2026-10-07 02:55:34 (night), refund_ist=2026-10-07 08:55:34 (day), refund=-348.86, parent_gmv=459.03`
  2. `O*******-R: parent_ist=2026-10-03 19:51:18 (day), refund_ist=2026-10-04 01:51:18 (night), refund=-545.61, parent_gmv=768.46`
  3. `O*******-R: parent_ist=2026-10-26 21:52:17 (day), refund_ist=2026-10-27 03:52:17 (night), refund=-561.78, parent_gmv=561.78`
- **Proposed fix:** Separate `REFUNDED` rows from `DELIVERED` orders, deduplicate each, strip `-R` from `order_id`, and `LEFT JOIN` aggregated refund `gmv` onto the parent `DELIVERED` order so refunds inherit the parent's `created_at_ist` and day/night bucket (Decision 3). Use Option B as primary and Option C as sensitivity in contribution margin (Decision 4).
- **How the fix could change the answers:** Prevents refunds from inflating delivered order counts (**Q1, Q3, Q8, Q12**) or deflating AOV (**Q4**). Attributing refunds to the parent order's timestamp prevents **4,303 bucket flips** and **33 launch-boundary flips** from distorting **Q2** (net GMV), **Q6/Q7** (contribution margin), and **Q9** (refund rate). Option B vs C changes **Q6/Q7** margins substantially.

### 2.5 Test Orders

- **Rows affected:** **917 raw rows** (0.27%) have `is_test = 'True'` (unexpected `is_test` values: `[]`).
  - Breakdown by status: `{'CANCELLED': 31, 'DELIVERED': 886}`.
  - Customer IDs on `is_test = True`: `{'C_TEST_QA': 917}`. `order_id` prefixes: `{'T': 917}`.
  - Suspicious `is_test = False` rows (`T` prefix, `TEST`/`QA` in `customer_id`): `0`.
- **3 examples:**
  1. `order_id='T*******', customer_id='C_TEST_QA', city='Bengaluru', created_at='2026-10-30T21:24:05Z', status='DELIVERED', gmv='1.0', is_test='True'`
  2. `order_id='T*******', customer_id='C_TEST_QA', city='Bombay', created_at='2026-09-12T02:20:10Z', status='DELIVERED', gmv='1.0', is_test='True'`
  3. `order_id='T*******', customer_id='C_TEST_QA', city='Bombay', created_at='2026-11-11 19:48:57', status='DELIVERED', gmv='1.0', is_test='True'`
- **Proposed fix:** Exclude `is_test = 'True'` from all business-metric views (after counting raw duplicates for **Q10** and raw UTC rows for **Q11**).
- **How the fix could change the answers:** Keeping `₹1.00` test orders inflates delivered order counts (**Q1**), pulls down AOV (**Q4**) and contribution margin (**Q6, Q7**), introduces a fake orphan customer (`C_TEST_QA`) into repeat/experiment checks (**Q8, Q12**), and biases on-time/city metrics.

### 2.6 Nulls, Blanks & Whitespace-Only Values

- **Rows affected in `orders.csv`:** `promo_code` blank on **280,899 rows** (82.56%); `delivered_minutes` blank on **18,921 rows** (5.56%). Whitespace-only cells: `0`. Dimension tables: **0 blanks**.
  - Conditional checks: `DELIVERED` with blank `delivered_minutes`=`0`; `CANCELLED` with non-blank `delivered_minutes`=`0`; `REFUNDED` with non-blank `delivered_minutes`=`0`.
- **3 examples (blank `promo_code` on `DELIVERED`):**
  1. `order_id='O*******', status='DELIVERED', gmv='675.72', discount='0.0', promo_code=''`
  2. `order_id='O*******', status='DELIVERED', gmv='491.49', discount='0.0', promo_code=''`
  3. `order_id='O*******', status='DELIVERED', gmv='953.03', discount='0.0', promo_code=''`
- **3 examples (blank `delivered_minutes` on `CANCELLED`):**
  1. `order_id='O*******', status='CANCELLED', gmv='406.38', promised_minutes='10', delivered_minutes=''`
  2. `order_id='O*******', status='CANCELLED', gmv='589.0', promised_minutes='10', delivered_minutes=''`
  3. `order_id='O*******', status='CANCELLED', gmv='424.97', promised_minutes='10', delivered_minutes=''`
- **3 examples (blank `delivered_minutes` on `REFUNDED`):**
  1. `order_id='O*******-R', status='REFUNDED', gmv='-369.65', promised_minutes='10', delivered_minutes=''`
  2. `order_id='O*******-R', status='REFUNDED', gmv='-348.86', promised_minutes='15', delivered_minutes=''`
  3. `order_id='O*******-R', status='REFUNDED', gmv='-545.61', promised_minutes='10', delivered_minutes=''`
- **Proposed fix:** Keep blanks as SQL `NULL` (expected: no promo applied, cancelled/refunded rows have no delivery duration). Add QA assertions that `DELIVERED` rows never have `NULL` `delivered_minutes`.
- **How the fix could change the answers:** Replacing `NULL` `delivered_minutes` with `0` would falsely count cancelled/refunded rows as on-time (**Q5**); dropping `NULL` `promo_code` rows would drop most genuine orders from **all metrics**.

### 2.7 Orphan Keys & Referential Integrity

- **Rows affected:**
  - `orders.customer_id` missing from `customers.csv`: **917 raw rows** (0.27%) — by `(customer_id, is_test)`: `{('C_TEST_QA', 'True'): 917}`.
  - `orders.customer_id` missing from `experiment_assignment.csv`: **917 raw rows** (same `C_TEST_QA` test rows).
  - `orders.store_id` missing from `stores.csv`: **`0`**.
  - `orders.rider_id` missing from `riders.csv`: **`0`**.
  - `orders` IST hour missing from `cost_rider_by_hour.csv`: **`0`**.
  - `customers.csv` ↔ `experiment_assignment.csv` mismatch: `cust_not_in_exp=0`, `exp_not_in_cust=0`.
- **3 examples (orphan `customer_id` rows):**
  1. `order_id='T*******', customer_id='C_TEST_QA', store_id='SBEN01', city='Bengaluru', status='DELIVERED', gmv='1.0', is_test='True'`
  2. `order_id='T*******', customer_id='C_TEST_QA', store_id='SMUM03', city='Bombay', status='DELIVERED', gmv='1.0', is_test='True'`
  3. `order_id='T*******', customer_id='C_TEST_QA', store_id='SMUM00', city='Bombay', status='DELIVERED', gmv='1.0', is_test='True'`
- **Proposed fix:** Filtering `is_test = 'False'` eliminates 100% of orphan customer keys. Keep `LEFT JOIN` + QA assertion verifying **0 orphans** on cleaned orders across all dimensions.
- **How the fix could change the answers:** If test orders weren't excluded, `INNER JOIN` vs `LEFT JOIN` to `customers`/`experiment_assignment` would yield inconsistent row counts between **Q1** and **Q12**, or introduce a spurious `NULL` experiment group.

### 2.8 Impossible & Extreme Values (Delivery Times & Amounts)

- **Parse failures (non-numeric amounts/minutes):** `0`.
- **`delivered_minutes`:** min=`4.0`, max=`27.0`; `<= 0`: `0`; `> 60`: `0`; `> 120`: `0`; **exact boundary `delivered_minutes == promised_minutes`**: **`34,251` raw `DELIVERED` rows**.
- **`promised_minutes`:** distinct values & raw counts: `{'10': 307854, '15': 32395}`; by `(bucket, status, promised_minutes)`: `{('day', 'CANCELLED', '10'): 7526, ('day', 'DELIVERED', '10'): 291576, ('day', 'REFUNDED', '10'): 5771, ('day', 'REFUNDED', '15'): 1376, ('night', 'CANCELLED', '15'): 1267, ('night', 'DELIVERED', '15'): 29752, ('night', 'REFUNDED', '10'): 2981}` *(for all `DELIVERED`/`CANCELLED` orders, day=`10` min and night=`15` min; cross-bucket entries are exclusively `+6h`-shifted `REFUNDED` rows).*
- **`gmv` (non-`REFUNDED`):** min=`1.0`, max=`4088.4`; non-test `<= 10`: `0`; `> 5000`: `0`.
- **`discount`:** negative=`0`, **`> gmv`=`171`** (by `is_test`: `{'True': 171}` — **0 non-test rows**!), `== gmv`=`0`.
- **`delivery_fee`:** negative=`0`, `> 100`=`0`.
- **3 examples (`discount > gmv` — test rows only):**
  1. `order_id='T*******', is_test='True', status='DELIVERED', gmv='1.0', discount='75.0', promo_code='SAVE15', delivery_fee='15.0'`
  2. `order_id='T*******', is_test='True', status='DELIVERED', gmv='1.0', discount='75.0', promo_code='SAVE15', delivery_fee='15.0'`
  3. `order_id='T*******', is_test='True', status='DELIVERED', gmv='1.0', discount='75.0', promo_code='SAVE15', delivery_fee='15.0'`
- **3 examples (exact `delivered_minutes == promised_minutes` boundary rows):**
  1. `order_id='O*******', city='Bengaluru', created_at='2026-09-22 07:25:16', promised_minutes='10', delivered_minutes='10.0', is_test='False'`
  2. `order_id='O*******', city='Mumbai', created_at='2026-10-16 00:02:27', promised_minutes='15', delivered_minutes='15.0', is_test='False'`
  3. `order_id='O*******', city='Bombay', created_at='2026-09-20 12:07:58', promised_minutes='10', delivered_minutes='10.0', is_test='False'`
- **Proposed fix:** Excluding `is_test = 'True'` removes 100% of `discount > gmv` rows (`gmv = 1.0`). No non-test numeric values require clamping/dropping. Add range assertions (`gmv > 0` for non-refunds, `0 <= discount <= gmv`, `delivery_fee >= 0`, `delivered_minutes > 0`) on cleaned non-test orders. Apply `<= promised_minutes` for on-time % (Decision 8).
- **How the fix could change the answers:** Filtering test orders removes negative goods-margin outliers (`₹1 - ₹75`) from **Q6/Q7**. Using `<` instead of `<=` on **Q5** would flip up to **`34,251` raw delivered rows** from on-time to late, dramatically lowering on-time %.

### 2.9 Status Values

- **Distinct raw `status` values:** `{'CANCELLED': 8793, 'DELIVERED': 321328, 'REFUNDED': 10128}` (unexpected values: `0`).
- **By `(status, is_test)`:** `{('CANCELLED', 'False'): 8762, ('CANCELLED', 'True'): 31, ('DELIVERED', 'False'): 320442, ('DELIVERED', 'True'): 886, ('REFUNDED', 'False'): 10128}`.
- **`CANCELLED` rows financial fields:** non-zero `gmv`=`8,793`, non-zero `delivery_fee`=`8,090`, non-zero `discount`=`1,610`.
- **3 examples (`CANCELLED` rows with non-zero `gmv`):**
  1. `order_id='O*******', city='Bengaluru', created_at='2026-11-15T01:36:56Z', status='CANCELLED', gmv='406.38', discount='60.96', delivery_fee='15.0', is_test='False'`
  2. `order_id='O*******', city='Hyderabad', created_at='2026-11-18 20:44:22', status='CANCELLED', gmv='589.0', discount='0.0', delivery_fee='15.0', is_test='False'`
  3. `order_id='O*******', city='Mumbai', created_at='2026-11-10 09:22:31', status='CANCELLED', gmv='424.97', discount='63.75', delivery_fee='15.0', is_test='False'`
- **Proposed fix:** Exclude `CANCELLED` from order/revenue/margin metrics (keep `DELIVERED` only per `questions.md`, joining `REFUNDED` separately). Optionally track cancellation rate as a diagnostic context metric.
- **How the fix could change the answers:** Because `CANCELLED` rows still carry positive `gmv`, `discount`, and `delivery_fee`, failing to filter `status = 'DELIVERED'` would inflate **Q1**, **Q2**, **Q3**, **Q4**, **Q6–Q9**, and **Q12**.

### 2.10 Promo Code & Delivery-Fee Anomalies

- **Raw `promo_code` counts:** `{'': 280899, 'NIGHT15': 5624, 'SAVE15': 53726}`.
- **Cleaned `DELIVERED` non-test `(promo, bucket, period)` counts:** `{('', 'day', 'pre_launch'): 118714, ('', 'day', 'since_launch'): 119840, ('', 'night', 'since_launch'): 24311, ('NIGHT15', 'night', 'since_launch'): 5362, ('SAVE15', 'day', 'pre_launch'): 26100, ('SAVE15', 'day', 'since_launch'): 26115}`.
- **Anomaly checks:**
  - `discount > 0` with blank `promo_code`: **`0`**
  - `discount == 0` with non-blank `promo_code`: **`0`**
  - `SAVE15` placed at night (`00:00–04:00 IST`): **`0`**
  - `NIGHT15` placed in day (`04:00–24:00 IST`): **`0`**
  - Night orders (`00:00–04:00 IST`) at `night_enabled = False` stores: **`0`**
  - Night orders (`00:00–04:00 IST`) before launch (`< 2026-09-28`): **`0`**
  - Discount-to-GMV ratio by promo code `(min, max, raw_n)`: `{'NIGHT15': (0.039, 0.15, 5614), 'SAVE15': (0.0248, 0.15, 53565)}`; rows outside `15% ±0.5pp` (excluding ₹75 cap): **`0`**.
- **Delivery fee distribution (deduped `DELIVERED`, non-test, since launch):**
  - **Night (`00:00–04:00 IST`):** `{'control': {'25.0': 13589}, 'free_delivery': {'0.0': 15754}}`
  - **Day (`04:00–24:00 IST`):** `{'control': {'15.0': 71512}, 'free_delivery': {'15.0': 72871}}`
- **3 examples (unexpected `delivery_fee > 0` for `free_delivery` at night, or promo ratio anomalies):**
  *(No unexpected promo or free-delivery anomalies found; showing 3 typical promo rows:)*
  1. `order_id='O*******', created_at='2026-10-08 15:50:59', gmv='446.53', discount='66.98', promo_code='SAVE15', delivery_fee='15.0'`
  2. `order_id='O*******', created_at='2026-08-06 19:12:46', gmv='251.76', discount='37.76', promo_code='SAVE15', delivery_fee='15.0'`
  3. `order_id='O*******', created_at='2026-11-19T03:49:39Z', gmv='521.04', discount='75.0', promo_code='SAVE15', delivery_fee='15.0'`
- **Proposed fix:** Keep promo and delivery fee values as recorded (validate cap behavior and experiment fee integrity in QA).
- **How the fix could change the answers:** If `free_delivery` users were charged delivery fees at night (or `control` got free delivery), **Q6/Q7** (delivery fee revenue) and **Q12** (experiment interpretation) would be directly affected.

### 2.11 Experiment Assignment (`experiment_assignment.csv`)

- **Rows affected (issues):** **0 rows** — `42,000` rows, `42,000` unique `customer_id`s, **`0` users in both groups**, `0` duplicate rows, invalid `assigned_at`=`0` (all `assigned_at` = `['2026-09-28']`).
- **Group totals:** `{'control': 20902, 'free_delivery': 21098}`.
- **Group balance by city:**

  | City | `control` | `free_delivery` | Total |
  | --- | ---: | ---: | ---: |
  | Bengaluru | 7,119 | 7,255 | 14,374 |
  | Gurugram | 3,798 | 3,729 | 7,527 |
  | Hyderabad | 3,731 | 3,727 | 7,458 |
  | Mumbai | 6,254 | 6,387 | 12,641 |

- **3 examples:**
  1. `customer_id='C******', experiment_group='control', assigned_at='2026-09-28'`
  2. `customer_id='C******', experiment_group='free_delivery', assigned_at='2026-09-28'`
  3. `customer_id='C******', experiment_group='free_delivery', assigned_at='2026-09-28'`
- **Proposed fix:** Safe to join 1:1 on `customer_id` for all cleaned non-test orders; keep all 42,000 assigned users in the **Q12** denominator (ITT, including zero-order users).
- **How the fix could change the answers:** If users with zero orders were dropped by using `INNER JOIN` from `orders` → `experiment_assignment`, **Q12** (orders per assigned user and % lift) would be severely biased upward.

---

## 3. Items Flagged for Attention / Uncertainty

1. **No refund rule in `cost_sheet.json`:** Only states `"Net revenue = 22% of (GMV - discount) + delivery fee."`. Using **Option B** (primary) and **Option C** (sensitivity) per Decision 4 — report both transparently.
2. **Refund semantics (`delivery_fee` and partial amounts):** Refunds break down as `{'equals_gmv': 66, 'equals_gmv_minus_discount': 7, 'partial_other': 9932}` — **99.3% are partial** (`partial_other`), and `delivery_fee` is always `0.0` on `REFUNDED` rows. It is not specified whether refunds ever rebate delivery fee.
3. **Refunds logged exactly +6.0 hours after parent order:** All `10,005` deduplicated refunds have `refund_ist - parent_ist = +6.0h`. That exact shift causes `4,303` day/night bucket flips, `33` launch-boundary flips, and the `36` rows stamped `2026-11-23`. Attributing refunds to the parent order (Decision 3) eliminates all three distortions.
4. **SLA target differs by window (important context for Q5):** Every `DELIVERED` and `CANCELLED` **day** order has `promised_minutes = 10`, while every **night** order has `promised_minutes = 15`. Direct comparison of night vs day on-time % (**Q5**) should explicitly note the 5-minute wider night SLA.
5. **₹75 promo cap verified:** `SAVE15` and `NIGHT15` follow an exact 15% discount capped at ₹75.00 (`0` non-test rows outside `15% ±0.5pp` once excluding the ₹75 cap). Not explicitly documented in `cost_sheet.json`/`README.md`, worth noting.
6. **`night_store_cost` wording nuance (`cost_sheet.json` vs Q6):** `cost_sheet.json` mentions *"spread over that store-night's orders"*, while **Q6** specifies *"including store-nights with no orders"*. Confirm final report clearly separates total fixed store cost (`16 × 56 × ₹2,300 = ₹2,060,800`) from active vs zero-order store-nights.
7. **56 vs 57 nights sensitivity:** `2026-11-23` has `0` delivered/cancelled orders and `36` delayed refunds of `2026-11-22` day orders. Report **56 nights** as primary and note the empty 57th night delta (`+₹36,800` total / `+₹9,200` per city) as a sensitivity.

