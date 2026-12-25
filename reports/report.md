# Zippto Night Owl — Final Analysis Report

**Date:** 24 December 2026 | **Dataset:** Zippto Night Owl v1.1 (`2026-08-03` to `2026-11-22`, 16 weeks; night launch `2026-09-28`, 56 nights, 42,000 customers, 28 stores incl. 16 night-enabled, 240 riders)
**Definitions:** Night = `00:00–03:59 IST` (`04:00` excluded); Day = `04:00–23:59 IST`; Since launch = `>= 2026-09-28 00:00:00 IST`.
**Companion deliverables:** [CFO Memo (MD)](cfo_memo.md) · [CFO Memo (PDF)](cfo_memo.pdf) · [Live Dashboard](https://zippto-night-analysis-project.streamlit.app/)

---

## 1. Summary & Decision

**Recommendation:**
- **End free night delivery** and charge the **₹25 night delivery fee** to all users. Ending free delivery alone does not make all-city nights profitable (estimated **−₹446,229** over 8 weeks vs **−₹714,893** actual, Option B).
- **Close night service in Hyderabad and Gurugram**, subject to confirming the ₹2,300/store/night cost is avoidable.
- **Run an 8-week paid-fee trial (1 January – 25 February 2027) in Bengaluru and Mumbai only**, reviewed on **25 February 2027** using trailing 4-week delivered orders/store-night against each city's Option B break-even (**Bengaluru: 39.1**, **Mumbai: 39.0**). Close night service in either city if missed.

**Core evidence:**
- Night margin is **−₹24.36/order** after store cost (**+₹45.87/order** before store cost), vs **+₹94.88/order** in day (Option B).
- Free delivery changed night variable margin before store cost by **−₹12.73/assigned user** (95% CI: **−₹14.35 to −₹11.14**, *p* < 0.0001). Break-even lift needed **+73.2%** (Option B) vs **+14.85%** observed.
- Weekly night order lift faded from **+36.57%** in Week 1 (W9) to **−0.03%** in Week 8 (W16, *p* = 0.9951; WLS trend *p* < 0.0001).
- *(Estimate, control-group behaviour)* Only **Bengaluru** is already expected to clear Option B break-even at the ₹25 night delivery fee (**42.6** vs **39.1**, est. **+₹46,640**); **Mumbai** is close (**36.7** vs **39.0**, est. **−₹30,530**). Under Option C, **no city** breaks even.

---

## 2. Data Quality & Cleaning Pipeline

### 2.1 Issues Found, Rows Affected & Fixes (`src/audit.py`, `src/clean.py`)

| Issue | Raw Rows Affected | Fix Applied | Result / Verification |
| --- | ---: | --- | --- |
| Exact full-row duplicates | 1,133 (0.33%) | Dedup on `order_id` after city & IST normalisation | Subset of 3,702 `order_id` dups (`0` outside) |
| Same `order_id` duplicates | 3,702 (1.09%) | Deterministic `ROW_NUMBER()` (prefer `app`) | `0` semantic diffs after IST & city std; `1,133 + 2,569 = 3,702` |
| City spelling variants | 102,359 (30.08%) | `TRIM(LOWER(city))` mapped to 4 canonical names | 13 raw variants → 4 cities; `0` cross-table mismatches |
| UTC timestamps (`legacy_pos`) | 102,224 (30.04%) | Regex detect `...T...Z` → add `+05:30`; keep raw | 100% match w/ `legacy_pos`; flips 17,710 day/night, 201 launch |
| Refunds (`<order_id>-R`, −GMV) | 10,128 raw (10,005 dedup) | Split, aggregate per parent, `LEFT JOIN` to parent | 1:1 w/ delivered parents; logged +6.0h later (`4,303` bucket flips) |
| Test orders (`is_test=True`) | 917 raw (900 dedup) | Exclude after raw Q10/Q11 counts | `870` `DELIVERED`, `30` `CANCELLED`; 100% of orphans & `discount>gmv` |
| Orphan `customer_id` (`C_TEST_QA`) | 917 raw | Resolved by removing `is_test=True` | `0` orphans across all dimensions after cleaning |
| `discount > gmv` | 171 raw | Resolved by removing `is_test=True` (`gmv=1.0`) | `0` non-test rows have `discount > gmv` |
| Cancelled orders | 8,793 raw (8,661 dedup) | Split to `cancelled_orders` (excluded from KPIs) | Excluded so positive `gmv`/`fee` don't inflate delivered metrics |
| Blanks (`promo_code`, `delivered_minutes`) | 280,899 / 18,921 | Keep as SQL `NULL` | `0` `DELIVERED` rows lack `delivered_minutes` |
| SLA difference (day vs night) | All non-refund rows | Flagged in reports & dashboard | Day SLA = `10` min; Night SLA = `15` min (`34,251` exact boundary) |
| Promos & fee fidelity | 0 anomalies | Validated in QA | `SAVE15`/`NIGHT15` = 15% capped at ₹75; night fees ₹25/₹0 |
| Experiment assignment | 0 issues | Joined 1:1 (`customer_id`) | 42,000 users, `0` users in both groups, `0` dup rows |

### 2.2 Step-by-Step Row Reconciliation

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

### 2.3 Key Cleaning Verifications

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

---

## 3. Unit Economics & Margin Build-Up (Since Launch)

### 3.1 Cost Sheet Rules (Verbatim) & Margin Formulas

```json
{
 "gross_margin_on_goods": 0.22,
 "packaging_cost_per_order": 7.0,
 "night_store_cost_per_store_per_night_inr": 2300.0,
 "notes": "Net revenue = 22% of (GMV - discount) + delivery fee. Night store cost applies to night-enabled stores for every night (00:00-04:00 IST) since launch, spread over that store-night's orders."
}
```

- **No refund rule is specified in `cost_sheet.json`.** Primary (**Option B**): `0.22 × (GMV + refund_gmv − discount) + delivery_fee − rider − ₹7 − night_store_cost`. Sensitivity (**Option C**): `0.22 × (GMV − discount) + delivery_fee + refund_gmv − rider − ₹7 − night_store_cost` (where `refund_gmv <= 0`).
- **Rider cost (`cost_rider_by_hour.csv`, IST hour placed):** `00–03`: ₹58 | `04–05` & `22–23`: ₹42 | `06–21`: ₹34.
- **Night store cost:** `16` night-enabled stores (`4/city`) × `56` nights × `₹2,300` = **₹2,060,800.00** (**₹515,200/city**). All `896` store-nights are active (`0` zero-order store-nights; min `10` orders). Day bands carry `₹0.00`. Because `00:00–03:59` is a single rider-cost band, **100%** of each city's night store cost allocates to `00:00-03:59 (Night)`.

### 3.2 Are Night Orders Margin-Positive? (Before vs After Night Store Cost)

| Segment | Orders | Var. CM / Ord Before Store *(Opt B)* | CM / Ord After Store *(Opt B)* | Var. CM / Ord Before Store *(Opt C)* | CM / Ord After Store *(Opt C)* | Margin-Positive? |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| **Night (overall)** | 29,343 | **+₹45.87** | **−₹24.36** | +₹35.79 | −₹34.44 | **Yes before / No after** |
| **Day (overall)** | 144,383 | +₹94.88 | +₹94.88 | +₹86.76 | +₹86.76 | Yes (no store cost) |
| Night — Bengaluru | 10,070 | +₹46.47 | −₹4.69 | +₹36.11 | −₹15.06 | Yes before / No after |
| Night — Gurugram | 5,239 | +₹44.85 | −₹53.49 | +₹34.81 | −₹63.53 | Yes before / No after |
| Night — Hyderabad | 5,061 | +₹47.12 | −₹54.67 | +₹38.16 | −₹63.64 | Yes before / No after |
| Night — Mumbai | 8,973 | +₹45.08 | −₹12.34 | +₹34.69 | −₹22.73 | Yes before / No after |

*Hyderabad has the **highest** variable margin per night order (+₹47.12 Opt B) yet the **worst** post-store-cost margin (−₹54.67) because its lower volume spreads ₹515,200 over only 5,061 orders (₹101.80/order vs Bengaluru's ₹51.16/order).*

### 3.3 Night vs Day Build-Up

| day_night | delivered_orders | gmv_per_ord | disc_per_ord | refund_per_ord | fee_per_ord | rev_b_per_ord | rider_per_ord | pkg_per_ord | store_per_ord | cm_b_per_ord | rev_c_per_ord | cm_c_per_ord | cm_b_total | cm_c_total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| night | 29,343 | 475.08 | 10.84 | -12.92 | 11.58 | 110.87 | 58.00 | 7.00 | 70.23 | -24.36 | 100.79 | -34.44 | -714,893.05 | -1,010,511.71 |
| day | 144,383 | 575.30 | 11.73 | -10.42 | 15.00 | 136.69 | 34.81 | 7.00 | 0.00 | 94.88 | 128.57 | 86.76 | 13,699,481.55 | 12,526,531.01 |

### 3.4 By City (Night vs Day)

| city | day_night | delivered_orders | gmv_per_ord | disc_per_ord | refund_per_ord | fee_per_ord | rev_b_per_ord | rider_per_ord | pkg_per_ord | store_per_ord | cm_b_per_ord | rev_c_per_ord | cm_c_per_ord | cm_b_total | cm_c_total |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Bengaluru | night | 10,070 | 477.32 | 10.74 | -13.29 | 11.75 | 111.47 | 58.00 | 7.00 | 51.16 | -4.69 | 101.11 | -15.06 | -47,252.86 | -151,620.88 |
| Gurugram | night | 5,239 | 471.39 | 10.92 | -12.88 | 11.38 | 109.85 | 58.00 | 7.00 | 98.34 | -53.49 | 99.81 | -63.53 | -280,221.90 | -332,843.36 |
| Hyderabad | night | 5,061 | 478.21 | 11.08 | -11.50 | 11.89 | 112.12 | 58.00 | 7.00 | 101.80 | -54.67 | 103.16 | -63.64 | -276,700.42 | -322,097.27 |
| Mumbai | night | 8,973 | 472.94 | 10.77 | -13.32 | 11.33 | 110.08 | 58.00 | 7.00 | 57.42 | -12.34 | 99.69 | -22.73 | -110,717.87 | -203,950.19 |
| Bengaluru | day | 48,679 | 574.42 | 11.70 | -10.50 | 15.00 | 136.49 | 34.81 | 7.00 | 0.00 | 94.67 | 128.29 | 86.48 | 4,608,597.97 | 4,209,743.56 |
| Gurugram | day | 25,770 | 577.50 | 11.88 | -10.35 | 15.00 | 137.16 | 34.81 | 7.00 | 0.00 | 95.35 | 129.08 | 87.27 | 2,457,099.34 | 2,248,971.27 |
| Hyderabad | day | 25,581 | 575.15 | 11.80 | -10.12 | 15.00 | 136.71 | 34.80 | 7.00 | 0.00 | 94.91 | 128.81 | 87.01 | 2,427,876.44 | 2,225,882.81 |
| Mumbai | day | 44,353 | 575.08 | 11.62 | -10.52 | 15.00 | 136.65 | 34.82 | 7.00 | 0.00 | 94.83 | 128.44 | 86.62 | 4,205,907.81 | 3,841,933.36 |

### 3.5 By Hour Band × City

*Store-cost allocation rule: 100% of each city's night store cost (`₹515,200.00/city`) is allocated to `00:00-03:59 (Night)` because it is the single night rider-cost hour band; day bands receive `₹0.00`.*

| city | hour_band | delivered_orders | gmv_per_ord | disc_per_ord | refund_per_ord | fee_per_ord | rev_b_per_ord | rider_per_ord | pkg_per_ord | store_per_ord | cm_b_per_ord | rev_c_per_ord | cm_c_per_ord |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Bengaluru | 00:00-03:59 (Night) | 10,070 | 477.32 | 10.74 | -13.29 | 11.75 | 111.47 | 58.00 | 7.00 | 51.16 | -4.69 | 101.11 | -15.06 |
| Bengaluru | 06:00-21:59 (Core Day) | 43,722 | 574.87 | 11.66 | -10.47 | 15.00 | 136.60 | 34.00 | 7.00 | 0.00 | 95.60 | 128.43 | 87.43 |
| Bengaluru | 22:00-23:59 (Late Eve) | 4,957 | 570.44 | 12.02 | -10.78 | 15.00 | 135.48 | 42.00 | 7.00 | 0.00 | 86.48 | 127.07 | 78.07 |
| Gurugram | 00:00-03:59 (Night) | 5,239 | 471.39 | 10.92 | -12.88 | 11.38 | 109.85 | 58.00 | 7.00 | 98.34 | -53.49 | 99.81 | -63.53 |
| Gurugram | 06:00-21:59 (Core Day) | 23,159 | 577.67 | 11.97 | -10.49 | 15.00 | 137.15 | 34.00 | 7.00 | 0.00 | 96.15 | 128.97 | 87.97 |
| Gurugram | 22:00-23:59 (Late Eve) | 2,611 | 575.90 | 11.07 | -9.19 | 15.00 | 137.24 | 42.00 | 7.00 | 0.00 | 88.24 | 130.07 | 81.07 |
| Hyderabad | 00:00-03:59 (Night) | 5,061 | 478.21 | 11.08 | -11.50 | 11.89 | 112.12 | 58.00 | 7.00 | 101.80 | -54.67 | 103.16 | -63.64 |
| Hyderabad | 06:00-21:59 (Core Day) | 23,025 | 574.43 | 11.81 | -10.14 | 15.00 | 136.55 | 34.00 | 7.00 | 0.00 | 95.55 | 128.64 | 87.64 |
| Hyderabad | 22:00-23:59 (Late Eve) | 2,556 | 581.59 | 11.73 | -10.01 | 15.00 | 138.17 | 42.00 | 7.00 | 0.00 | 89.17 | 130.36 | 81.36 |
| Mumbai | 00:00-03:59 (Night) | 8,973 | 472.94 | 10.77 | -13.32 | 11.33 | 110.08 | 58.00 | 7.00 | 57.42 | -12.34 | 99.69 | -22.73 |
| Mumbai | 06:00-21:59 (Core Day) | 39,821 | 574.83 | 11.60 | -10.39 | 15.00 | 136.62 | 34.00 | 7.00 | 0.00 | 95.62 | 128.52 | 87.52 |
| Mumbai | 22:00-23:59 (Late Eve) | 4,532 | 577.30 | 11.82 | -11.64 | 15.00 | 136.84 | 42.00 | 7.00 | 0.00 | 87.84 | 127.77 | 78.77 |

### 3.6 Counterfactual Night P&L Scenarios *(ESTIMATES ONLY)*

| Scenario | Est. Orders | Gross GMV | Delivery Fees | Net Rev (Opt B) | Rider + Pkg | Var. CM (Opt B) | Fixed Store Cost | **Night P&L (Opt B)** | **Night P&L (Opt C)** | **Night P&L (57n, Opt B)** |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Estimate: All users pay ₹25** (`control` × 42k) | 27,305 | ₹12,957,590.86 | ₹682,635.63 | ₹3,389,423.89 | ₹1,774,852.65 | ₹1,614,571.25 | ₹2,060,800.00 | **−₹446,228.75** | −₹722,643.83 | −₹483,028.75 |
| Actual blended (50/50 experiment) | 29,343 | ₹13,940,154.26 | ₹339,725.00 | ₹3,253,201.95 | ₹1,907,295.00 | ₹1,345,906.95 | ₹2,060,800.00 | **−₹714,893.05** | −₹1,010,511.71 | −₹751,693.05 |
| **Estimate: All users free delivery** (`free_delivery` × 42k) | 31,362 | ₹14,913,589.67 | ₹0.00 | ₹3,118,245.50 | ₹2,038,506.97 | ₹1,079,738.54 | ₹2,060,800.00 | **−₹981,061.46** | −₹1,295,705.30 | −₹1,017,861.46 |

### Key Takeaways (Estimated)
- **Even if every user paid the ₹25 night fee**, estimated night P&L remains negative at **`−₹446,228.75`** (Opt B; **`−₹722,643.83`** Opt C) over 8 weeks — though it reduces the loss by **`+₹268,664.30`** vs the actual 50/50 test (`−₹714,893.05`) and **`+₹534,832.71`** vs an estimated all-free-delivery rollout (`−₹981,061.46`).
- **Estimated per-order economics (all-paid):** Var. CM = **`₹59.13/order`** (Opt B) / **`₹49.01/order`** (Opt C). Fixed store cost (`₹2,060,800`) averages **`₹75.47/order`** → net **`−₹16.34/order`** (Opt B).
- **Break-even volume threshold (estimated):** At `control`'s variable margin, a night-enabled store needs **`38.9` delivered orders/store/night** (Opt B; **`46.9`** Opt C) just to cover `₹2,300/store/night`. Estimated all-paid average is **`30.5` orders/store/night** (`78.3%` of Opt B break-even).

---

| City | Total Users | Est. Night Orders | Est. Ord / Store-Night | Var. CM / Ord (Opt B) | Var. CM Total (Opt B) | Fixed Store Cost | **Est. P&L (Opt B)** | **Est. P&L (Opt C)** | BE Ord / Store-Night (B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Bengaluru | 14,374 | 9,552 | 42.6 | ₹58.82 | ₹561,840.40 | ₹515,200.00 | **+₹46,640.40** | −₹55,432.54 | 39.1 |
| Gurugram | 7,527 | 4,727 | 21.1 | ₹58.06 | ₹274,415.70 | ₹515,200.00 | **−₹240,784.30** | −₹291,420.55 | 39.6 |
| Hyderabad | 7,458 | 4,809 | 21.5 | ₹61.10 | ₹293,852.79 | ₹515,200.00 | **−₹221,347.21** | −₹258,489.78 | 37.6 |
| Mumbai | 12,641 | 8,220 | 36.7 | ₹58.96 | ₹484,669.75 | ₹515,200.00 | **−₹30,530.25** | −₹117,197.14 | 39.0 |

*Note: Sum of city-level estimates may differ slightly from §1's pooled scaling by <₹2k due to tiny random city-share differences (`|SMD| <= 0.013`) between `control` and total users.*

---

*Note: Sum of the four city-level estimates = **−₹446,021** vs **−₹446,229** pooled (**₹207** gap, 0.05%). City rows scale each city's own control behaviour to its user base; pooled scales overall control totals by 42,000 / 20,902 (not forced to match).*

---

## 4. The 12 Business Questions & Exact SQL Queries

### 4.1 Answer Table

| Q | Question | Answer |
| --- | --- | --- |
| Q1 | Delivered orders (cleaned, all 16 weeks) | 316,981 |
| Q2 | Net GMV by city since launch (ranked) | #1 Bengaluru: ₹32,123,771.74 / #2 Mumbai: ₹29,164,027.49 / #3 Gurugram: ₹17,017,372.66 / #4 Hyderabad: ₹16,815,852.52 |
| Q3 | Night share of orders since launch | **16.8904%** (29,343 / 173,726) |
| Q4 | AOV (gross GMV), night vs day | Night: **₹475.08** · Day: **₹575.30** |
| Q5 | On-time % (≤ promised min), night vs day | Night: **80.31%** (15m SLA) · Day: **66.58%** (10m SLA) |
| Q6 | Contribution margin / order (Opt B; Opt C sens.) | Night: **₹-24.36** (Opt C: ₹-34.44) · Day: **₹94.88** (Opt C: ₹86.76) |
| Q7 | City with most negative night CM / order | **Hyderabad**: **₹-54.67** (Opt C: ₹-63.64) |
| Q8 | Night repeat rate (customer-level, ≥2 orders) | **85.72%** (7,687 / 8,968) |
| Q9 | Refund rate (refunded GMV % of GMV) | Night: **2.72%** · Day: **1.81%** |
| Q10 | Duplicate order rows removed (all raw rows) | **3,702** (incl. 1,133 exact full-row dups) |
| Q11 | Raw rows stamped in UTC | **102,224** (100% match w/ `legacy_pos`) |
| Q12 | Experiment ITT: night orders / assigned user | `free_delivery`: **0.746706** · `control`: **0.650129** · Lift: **+14.85%** |

---

### 4.2 Exact SQL Queries (`sql/q01.sql`–`sql/q12.sql`)

#### Q1: Delivered orders after cleaning (all 16 weeks)

```sql
-- Q1: Total delivered orders after cleaning (all 16 weeks)
SELECT
    COUNT(*) AS delivered_orders,
    MIN(created_at_ist) AS min_created_at_ist,
    MAX(created_at_ist) AS max_created_at_ist
FROM delivered_orders;
```

#### Q2: Net GMV by city since launch (ranked)

```sql
-- Q2: Net GMV (GMV minus refunds) by city since launch, ranked
-- Note: refund_gmv is stored as negative (<= 0) and attributed to the parent order's IST timestamp.
SELECT
    RANK() OVER (ORDER BY SUM(gmv + refund_gmv) DESC) AS gmv_rank,
    city,
    COUNT(*) AS delivered_orders,
    ROUND(SUM(gmv), 2) AS gross_gmv,
    ROUND(SUM(refund_gmv), 2) AS refund_gmv,
    ROUND(SUM(gmv + refund_gmv), 2) AS net_gmv
FROM delivered_orders
WHERE since_launch = TRUE
GROUP BY city
ORDER BY gmv_rank;
```

#### Q3: Night share of orders since launch (%)

```sql
-- Q3: Share of orders since launch that are night orders (%)
-- Night = 00:00-04:00 IST (04:00 excluded, i.e., order_hour_ist IN (0, 1, 2, 3))
SELECT
    COUNT(*) FILTER (WHERE is_night) AS night_orders,
    COUNT(*) FILTER (WHERE NOT is_night) AS day_orders,
    COUNT(*) AS total_orders_since_launch,
    ROUND(100.0 * COUNT(*) FILTER (WHERE is_night) / COUNT(*), 4) AS night_order_share_pct
FROM delivered_orders
WHERE since_launch = TRUE;
```

#### Q4: Average order value (gross GMV), night vs day

```sql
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
```

#### Q5: On-time % (≤ promised minutes), night vs day

```sql
-- Q5: On-time % (delivered_minutes <= promised_minutes) for night and day orders since launch
-- Note: Night orders have promised_minutes = 15; day orders have promised_minutes = 10.
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS day_night,
    COUNT(*) AS delivered_orders,
    MIN(promised_minutes) AS min_promised_min,
    MAX(promised_minutes) AS max_promised_min,
    COUNT(*) FILTER (WHERE delivered_minutes <= promised_minutes) AS on_time_orders_lte,
    ROUND(100.0 * COUNT(*) FILTER (WHERE delivered_minutes <= promised_minutes) / COUNT(*), 2) AS on_time_pct_lte,
    COUNT(*) FILTER (WHERE delivered_minutes = promised_minutes) AS exact_boundary_orders,
    ROUND(100.0 * COUNT(*) FILTER (WHERE delivered_minutes < promised_minutes) / COUNT(*), 2) AS on_time_pct_strict_lt,
    ROUND(AVG(delivered_minutes), 2) AS avg_delivered_minutes
FROM delivered_orders
WHERE since_launch = TRUE
GROUP BY is_night
ORDER BY is_night DESC;
```

#### Q6: Contribution margin per order, night vs day

```sql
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
```

#### Q7: City with most negative night CM per order

```sql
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
```

#### Q8: Night repeat rate (customer-level, ≥ 2 orders)

```sql
-- Q8: Night repeat rate (customer-level)
-- % of customers with >= 1 delivered night order since launch who placed >= 2.
WITH customer_night_orders AS (
    SELECT
        customer_id,
        COUNT(*) AS night_order_count
    FROM delivered_orders
    WHERE since_launch = TRUE
      AND is_night = TRUE
    GROUP BY customer_id
)
SELECT
    COUNT(*) AS night_customers_1plus,
    COUNT(*) FILTER (WHERE night_order_count >= 2) AS night_customers_2plus,
    ROUND(100.0 * COUNT(*) FILTER (WHERE night_order_count >= 2) / COUNT(*), 2) AS night_repeat_rate_pct,
    ROUND(AVG(night_order_count), 2) AS avg_night_orders_per_night_customer
FROM customer_night_orders;
```

#### Q9: Refund rate (refunded GMV % of GMV), night vs day

```sql
-- Q9: Refund rate (refunded GMV as % of GMV) for night and day orders since launch
-- Refunds are negative rows attributed to the parent order's IST timestamp & day/night bucket.
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS day_night,
    COUNT(*) AS delivered_orders,
    COUNT(*) FILTER (WHERE has_refund) AS refunded_orders,
    ROUND(100.0 * COUNT(*) FILTER (WHERE has_refund) / COUNT(*), 2) AS refund_order_rate_pct,
    ROUND(SUM(gmv), 2) AS gross_gmv,
    ROUND(ABS(SUM(refund_gmv)), 2) AS refunded_gmv_abs,
    ROUND(100.0 * ABS(SUM(refund_gmv)) / SUM(gmv), 2) AS refund_gmv_rate_pct
FROM delivered_orders
WHERE since_launch = TRUE
GROUP BY is_night
ORDER BY is_night DESC;
```

#### Q10: Duplicate order rows removed (all raw rows)

```sql
-- Q10: Number of duplicate order rows removed (across all raw rows before status/test filtering)
WITH exact_flagged AS (
    SELECT
        order_id,
        ROW_NUMBER() OVER (
            PARTITION BY
                order_id, customer_id, store_id, rider_id, city,
                created_at, source_system, status, gmv, discount,
                delivery_fee, promo_code, promised_minutes, delivered_minutes, is_test
            ORDER BY order_id
        ) AS exact_rn
    FROM raw_orders
)
SELECT
    COUNT(*) AS raw_rows,
    COUNT(DISTINCT order_id) AS distinct_order_ids,
    COUNT(*) - COUNT(DISTINCT order_id) AS duplicate_order_rows_removed,
    COUNT(*) FILTER (WHERE exact_rn > 1) AS exact_full_row_duplicates
FROM exact_flagged;
```

#### Q11: Raw rows stamped in UTC

```sql
-- Q11: Number of raw rows with timestamps stamped in UTC
-- Detected by ISO-8601 UTC format (YYYY-MM-DDTHH:MM:SSZ) and cross-checked vs source_system.
SELECT
    COUNT(*) AS raw_rows,
    COUNT(*) FILTER (WHERE regexp_matches(created_at, '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')) AS utc_rows_by_format,
    COUNT(*) FILTER (WHERE source_system = 'legacy_pos') AS legacy_pos_rows,
    COUNT(*) FILTER (WHERE regexp_matches(created_at, '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$') <> (source_system = 'legacy_pos')) AS format_vs_source_mismatches
FROM raw_orders;
```

#### Q12: Experiment ITT: night orders per assigned user & % lift

```sql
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
```

---

## 5. Free Night Delivery Experiment (`free_delivery` vs `control`)

Unit of analysis: assigned user (**all 42,000 assigned users**, including zero-order users; `B = 10,000` user-level bootstrap, fixed `seed = 42`). Pre-launch = `2026-08-03`–`2026-09-27` (56 days); Since launch = `2026-09-28`–`2026-11-22` (56 days).

### 5.1 Randomisation & Assignment Integrity

- **Assignment timestamp:** `1` distinct date (`2026-09-28` to `2026-09-28`); users signed up after assignment = `0`.
- **Treatment fidelity (`delivery_fee`, since launch):** `control` night ₹25.00: `13,589` orders; `free_delivery` night ₹0.00: `15,754` orders; `control` day ₹15.00: `71,512` orders; `free_delivery` day ₹15.00: `72,871` orders — **100% clean compliance** (₹0 vs ₹25 at night; ₹15 both arms in day).
- **Cancelled night orders (diagnostic, excluded from ITT):** `control`: `556`, `free_delivery`: `697`.

### 1.1 Sample Ratio Mismatch (SRM) Test
- **Overall 50/50 split test:** `control = 20,902`, `free_delivery = 21,098` (`50.23%` treated) → **χ² = `0.915`, p = `0.3389`** (no SRM detected).

| City | `control` | `free_delivery` | Treated % | χ² | p-value |
| --- | ---: | ---: | ---: | ---: | ---: |
| Bengaluru | 7,119 | 7,255 | 50.47% | 1.287 | 0.2566 |
| Gurugram | 3,798 | 3,729 | 49.54% | 0.633 | 0.4264 |
| Hyderabad | 3,731 | 3,727 | 49.97% | 0.002 | 0.9631 |
| Mumbai | 6,254 | 6,387 | 50.53% | 1.399 | 0.2368 |

### 1.2 Pre-Launch Covariate Balance (Standardised Mean Differences)
*Rule of thumb: `|SMD| < 0.05` = well-balanced; `0.05–0.10` = minor imbalance; `≥ 0.10` = imbalanced.*

| Covariate | `control` | `free_delivery` | SMD | Welch p | Status |
| --- | ---: | ---: | ---: | ---: | ---: |
| City: Bengaluru (%) | 34.06% | 34.39% | +0.0069 | 0.4784 | OK |
| City: Gurugram (%) | 18.17% | 17.67% | -0.0129 | 0.1853 | OK |
| City: Hyderabad (%) | 17.85% | 17.67% | -0.0048 | 0.6203 | OK |
| City: Mumbai (%) | 29.92% | 30.27% | +0.0077 | 0.4311 | OK |
| Days since signup (at 2026-09-28) | 256.57 | 253.62 | -0.0255 | 0.0088 | OK |
| Pre-launch active (% ≥1 order) | 85.77% | 86.82% | +0.0306 | 0.0017 | OK |
| Pre-launch orders / user | 3.4141 | 3.4076 | -0.0021 | 0.8257 | OK |
| Pre-launch GMV / user (₹) | ₹1972.91 | ₹1961.78 | -0.0061 | 0.5337 | OK |
| Pre-launch var. CM (Opt B) / user (₹) | ₹325.97 | ₹323.37 | -0.0083 | 0.3934 | OK |
| Pre-launch refund GMV / user (₹) | ₹-34.54 | ₹-36.49 | -0.0145 | 0.1363 | OK |
| Pre-launch AOV (order-weighted; SMD on active users) | ₹577.87 | ₹575.71 | -0.0158 | 0.1335 | OK |

---

### 5.2 Since-Launch Night Outcomes (Conversion, Frequency, AOV, Margin)

| Metric | Tier | `control` | `free_delivery` | Abs Diff (T−C) | 95% CI (Diff) | % Lift [95% CI] | p-value (boot) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Night conversion (≥1 night order) | Exploratory | 21.18% | 21.53% | +0.35 pp | [-0.44, +1.12] pp | +1.67% [-2.04%, +5.39%] | 0.3746 (Welch/z: 0.3773) |
| Night orders / assigned user | **Primary** | 0.6501 | 0.7467 | +0.0966 | [+0.0671, +0.1259] | +14.85% [+10.11%, +19.78%] | <0.0001 (Welch/z: <0.0001) |
| Night AOV (gross GMV / order) | Exploratory | ₹474.54 | ₹475.54 | +₹0.99 | [−₹4.02, +₹6.16] | +0.21% [-0.84%, +1.31%] | 0.7101 |
| Night CM / order (excl. fixed store, Opt B) | Exploratory | ₹59.13 | ₹34.43 | −₹24.70 | [−₹25.84, −₹23.54] | — *(baseline ≤0 or signed diff)* | <0.0001 |
| Night CM / order (excl. fixed store, Opt C) | Sensitivity | ₹49.01 | ₹24.40 | −₹24.61 | [−₹26.60, −₹22.68] | — *(baseline ≤0 or signed diff)* | <0.0001 |
| Night var. CM / assigned user (excl. fixed store, Opt B) | **Primary** | ₹38.44 | ₹25.71 | −₹12.73 | [−₹14.35, −₹11.14] | — *(baseline ≤0 or signed diff)* | <0.0001 (Welch/z: <0.0001) |
| Night var. CM / assigned user (excl. fixed store, Opt C) | Sensitivity | ₹31.86 | ₹18.22 | −₹13.64 | [−₹15.41, −₹11.94] | — *(baseline ≤0 or signed diff)* | <0.0001 (Welch/z: <0.0001) |
| Night on-time % (15m SLA, ≤) | Diagnostic | 80.26% | 80.36% | +0.10 pp | [-0.82, +1.02] pp | +0.13% [-1.02%, +1.28%] | 0.8280 |
| Night avg delivered minutes | Diagnostic | 12.52m | 12.51m | -0.00m | [-0.08, +0.08]m | -0.01% [-0.66%, +0.62%] | 0.9659 |
| Night refund GMV % of GMV | Diagnostic | 2.73% | 2.70% | -0.03 pp | [-0.39, +0.33] pp | -1.10% [-13.09%, +13.20%] | 0.8688 |
| Night repeat rate (≥2 among 1+ night users) | Exploratory | 83.26% | 88.11% | +4.85 pp | [+3.40, +6.27] pp | +5.83% [+4.04%, +7.60%] | <0.0001 |

*Note: `% Lift` is omitted for signed margins where control is near zero or negative; use `Abs Diff` and its 95% CI directly.*

---

### 5.3 Cannibalisation Check (Day & Total Orders / Margin, Incl. Pre-Launch Δ)

| Metric | Tier | `control` | `free_delivery` | Abs Diff (T−C) | 95% CI (Diff) | % Lift [95% CI] | p-value (boot) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Day orders / user (since launch) | Exploratory | 3.4213 | 3.4539 | +0.0326 | [-0.0268, +0.0906] | +0.95% [-0.78%, +2.67%] | 0.2695 (Welch/z: 0.2752) |
| Day orders Δ (post − pre) [DiD] | Exploratory | 0.0072 | 0.0464 | +0.0392 | [-0.0113, +0.0888] | — *(baseline ≤0 or signed diff)* | 0.1223 (Welch/z: 0.1252) |
| Day var. CM / user, Opt B (since launch) | Exploratory | ₹323.68 | ₹328.66 | +₹4.98 | [−₹1.03, +₹10.92] | +1.54% [-0.31%, +3.40%] | 0.1013 (Welch/z: 0.1019) |
| Day var. CM Δ (post − pre), Opt B [DiD] | Exploratory | −₹2.30 | ₹5.29 | +₹7.58 | [+₹1.85, +₹13.18] | — *(baseline ≤0 or signed diff)* | 0.0071 (Welch/z: 0.0089) |
| Total orders / user (night+day, post) | Exploratory | 4.0714 | 4.2006 | +0.1292 | [+0.0626, +0.1936] | +3.17% [+1.53%, +4.79%] | 0.0003 (Welch/z: 0.0001) |
| Total orders Δ (post − pre) [DiD] | Exploratory | 0.6573 | 0.7931 | +0.1358 | [+0.0774, +0.1918] | — *(baseline ≤0 or signed diff)* | <0.0001 (Welch/z: <0.0001) |
| Total var. CM / user, Opt B (night+day, post) | **Primary** | ₹362.12 | ₹354.37 | −₹7.75 | [−₹13.99, −₹1.63] | -2.14% [-3.83%, -0.45%] | 0.0132 (Welch/z: 0.0140) |
| Total var. CM / user, Opt C (night+day, post) | Sensitivity | ₹327.66 | ₹318.89 | −₹8.77 | [−₹15.19, −₹2.50] | -2.68% [-4.59%, -0.77%] | 0.0052 (Welch/z: 0.0059) |
| Total var. CM Δ (post − pre), Opt B [DiD] | Exploratory | ₹36.15 | ₹30.99 | −₹5.15 | [−₹10.99, +₹0.61] | — *(baseline ≤0 or signed diff)* | 0.0847 (Welch/z: 0.0866) |
| Total var. CM Δ (post − pre), Opt C [DiD] | Sensitivity | ₹28.63 | ₹23.98 | −₹4.65 | [−₹11.16, +₹1.70] | — *(baseline ≤0 or signed diff)* | 0.1589 (Welch/z: 0.1610) |

*Raw pre-launch baselines (8 wks, day only): `control` orders/user = `3.4141`, var. CM (Opt B) = `₹325.97`; `free_delivery` orders/user = `3.4076`, var. CM (Opt B) = `₹323.37`.*

---

### 5.4 Economics: Margin Decomposition & Fully Allocated View

### 4.1 Exact Decomposition of Δ(Night Variable CM per Assigned User, Option B)

Identity (zero residual): `CM_T − CM_C = (f_T − f_C)·q_C  +  m_C·(q_T − q_C)  +  (m_T − m_C)·q_T`, where `m` = ex-fee variable CM per night order (`0.22·(gmv + refund − discount) − rider − ₹7`).

| Component | ₹ / Assigned User | 95% Bootstrap CI | Scale at 21,098 Users |
| --- | ---: | ---: | ---: |
| Control ex-fee variable CM / night order (`m_C`) | ₹34.13 | — | — |
| Control avg delivery fee (`f_C`) → Treated (`f_T`) | ₹25.00 → ₹0.00 | — | — |
| 1. **Lost delivery fees on baseline orders** `(f_T − f_C)·q_C` | −₹16.25 | [−₹16.75, −₹15.77] | −₹342,910.63 |
| 2. **Ex-fee margin gain on extra orders** `m_C·(q_T − q_C)` | +₹3.30 | [+₹2.28, +₹4.31] | +₹69,542.53 |
| 3. **Per-order ex-fee mix diff** `(m_T − m_C)·q_T` (AOV/disc/ref) | +₹0.22 | [−₹0.63, +₹1.09] | +₹4,703.80 |
| **Total Δ(Night Variable CM / user, Opt B)** | **−₹12.73** | [−₹14.35, −₹11.14] | **−₹268,664.30** |

- **Break-even night order lift (pure fee vs ex-fee margin arithmetic, zero cannibalisation):**
  - Option B: `f_C / m_C = ₹25.00 / ₹34.13` = **`+73.2%`** required night order lift (observed: `+14.85%`).
  - Option C: `f_C / m_C(Opt C) = ₹25.00 / ₹24.01` = **`+104.1%`** required night order lift.

### 4.2 Fully Allocated Night Margin (Shown Separately)
*Fixed night store cost = `16 × 56 × ₹2,300 = ₹2,060,800.00` (`₹49.07/assigned user`, or blended `₹70.23/night order`). Because fixed store cost is incurred either way, **ΔCM/user is identical** under user-share fixed-cost allocation.*

| Metric | Tier | `control` | `free_delivery` | Abs Diff (T−C) | 95% CI (Diff) | % Lift | p-value (boot) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Night CM / order — **Excl. fixed store** (Opt B) | **Primary** | ₹59.13 | ₹34.43 | −₹24.70 | [−₹25.84, −₹23.54] | — *(baseline ≤0 or signed diff)* | <0.0001 |
| Night CM / order — **Fully alloc. (user-share fixed)** | Separate view | −₹16.34 | −₹31.28 | −₹14.94 | [−₹18.17, −₹11.68] | — *(baseline ≤0 or signed diff)* | <0.0001 |
| Night CM / order — **Fully alloc. (blended ₹70.23/ord)** | Separate view | −₹11.10 | −₹35.80 | −₹24.70 | [−₹25.84, −₹23.54] | — *(baseline ≤0 or signed diff)* | <0.0001 |

---

### 5.5 Novelty Effect — Weekly Lift (Weeks 9–16)

| Week | `control` / user | `free_delivery` / user | Abs Diff [95% CI] | % Lift [95% CI] | p-value (boot) |
| --- | ---: | ---: | ---: | ---: | ---: |
| W9 (2026-09-28–10-04) | 0.0794 | 0.1084 | +0.0290 [+0.0220, +0.0357] | +36.57% [+26.80%, +46.81%] | <0.0001 |
| W10 (2026-10-05–10-11) | 0.0789 | 0.1003 | +0.0214 [+0.0148, +0.0282] | +27.19% [+18.03%, +37.17%] | <0.0001 |
| W11 (2026-10-12–10-18) | 0.0851 | 0.0954 | +0.0103 [+0.0036, +0.0169] | +12.05% [+4.06%, +20.62%] | 0.0018 |
| W12 (2026-10-19–10-25) | 0.0790 | 0.0904 | +0.0114 [+0.0051, +0.0176] | +14.42% [+6.20%, +23.00%] | 0.0005 |
| W13 (2026-10-26–11-01) | 0.0801 | 0.0883 | +0.0082 [+0.0019, +0.0146] | +10.19% [+2.27%, +18.92%] | 0.0125 |
| W14 (2026-11-02–11-08) | 0.0815 | 0.0917 | +0.0102 [+0.0037, +0.0166] | +12.51% [+4.40%, +21.17%] | 0.0017 |
| W15 (2026-11-09–11-15) | 0.0819 | 0.0880 | +0.0061 [-0.0003, +0.0126] | +7.47% [-0.31%, +15.93%] | 0.0610 |
| W16 (2026-11-16–11-22) | 0.0843 | 0.0842 | -0.0000 [-0.0064, +0.0062] | -0.03% [-7.29%, +7.63%] | 0.9951 |

**Trend tests across Weeks 9–16 (`week_index = 1..8`):**
- **Inverse-variance weighted linear regression (WLS) on weekly `diff`:** slope = **`-0.00333` orders/user/week** (SE = `0.00052`, z = `-6.46`, **p = `<0.0001`**).
- **OLS linear regression on weekly `% lift`:** slope = **`-4.26 pp/week`** (SE = `0.83`, **p = `0.0022`**).
- **Spearman rank correlation (`week_index` vs `% lift`):** ρ = **`-0.881`**, **p = `0.0039`**.
- **Half-period comparison:** W9–W12 lift = **`+22.37%`** vs W13–W16 lift = **`+7.46%`** (diff H2−H1 = **`-14.91 pp`**, 95% CI `[-20.19, -9.49] pp`, p = `<0.0001`).

---

### 5.6 Exploratory City Heterogeneity

| City | `ctrl` / `fd` users | `ctrl` night ord/u | `fd` night ord/u | % Lift | `ctrl` var. CM/u | `fd` var. CM/u | Δ CM/u (Opt B) | Welch p |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Bengaluru | 7,119 / 7,255 | 0.6646 | 0.7359 | +10.74% | ₹39.09 | ₹26.15 | −₹12.94 | <0.0001 |
| Gurugram | 3,798 / 3,729 | 0.6280 | 0.7654 | +21.88% | ₹36.46 | ₹25.88 | −₹10.58 | <0.0001 |
| Hyderabad | 3,731 / 3,727 | 0.6449 | 0.7124 | +10.47% | ₹39.40 | ₹24.55 | −₹14.85 | <0.0001 |
| Mumbai | 6,254 / 6,387 | 0.6503 | 0.7681 | +18.12% | ₹38.34 | ₹25.79 | −₹12.55 | <0.0001 |

---

### 5.7 Ways This Result Could Be Wrong

1. **SUTVA / shared rider & store interference:** Both groups share the same 240 riders and 16 night-enabled stores. Between-arm night on-time % (`+0.10 pp`, `p=0.8280`) and delivery time (`-0.00m`, `p=0.9659`) show no differential delay, though overall congestion affecting **both** arms simultaneously cannot be ruled out without an unexposed holdout.
2. **Refund accounting rule ambiguity:** `cost_sheet.json` has no refund rule. Option B vs Option C materially shifts per-order ex-fee margin `m_C` (and therefore the break-even lift required to offset a ₹25 delivery fee waiver).
3. **Fixed vs step-function costs:** The primary economic view treats night store cost (`₹2,300/store/night`) and rider unit cost (`₹58/order`) as independent of volume. If free delivery pushes volume past a threshold requiring extra riders/surge pay or store staffing, true incremental cost per order would rise.
4. **Short horizon (8 weeks) & habit formation:** Long-run retention, reactivation, or churn effects beyond 2026-11-22 are unobserved. Likewise, if users expect permanent free delivery, price-elasticity when fees return could differ from this test.
5. **Unmeasured downstream effects:** Repeat-user lifetime value, promo substitution, multi-account sharing across users, and competitor response are outside this dataset.
6. **Multiple comparisons:** Only the 3 primary metrics carry primary inferential weight; secondary, weekly, and city breakdowns are exploratory and unadjusted for multiple testing.
7. **Interpretation strictly bounded by intervals:** Read the 95% CIs above directly — do **not** treat point estimates whose intervals span zero (night conversion, night AOV, day orders/user, DiD total CM/user `[−₹10.99, +₹0.61]`, W15, and W16) as confirmed effects, and do **not** extrapolate beyond what the 8-week intervals support.

---

## 6. Assumptions & Sensitivities

| Assumption / Choice | Primary Rule | Alternative / Sensitivity Tested | Impact |
| --- | --- | --- | --- |
| Refund rule in CM (no rule in `cost_sheet.json`) | Option B (`22%` of refund) | Option C (`100%` of refund) / Option A (ignored) | Night CM/ord: `−₹24.36` (B) vs `−₹34.44` (C) vs `−₹21.52` (A); Bengaluru all-paid est.: `+₹46,640` (B) vs `−₹55,433` (C) |
| Nights since launch (`2026-11-23` has 0 orders, 36 delayed refunds) | 56 nights (`2026-09-28`–`11-22`) | 57 nights (incl. empty `2026-11-23`) | `+₹36,800` total (`+₹9,200`/city); Night CM/ord Opt B: `−₹25.62` |
| Refund timestamp attribution | Parent order IST time & bucket | Refund row own timestamp (+6.0h lag) | Refund rate: Night `2.72%` (parent) vs `3.71%` (own TS); Day `1.81%` vs `1.66%` |
| On-time % boundary (Q5) | `delivered_minutes <= promised_minutes` | Strict `< promised_minutes` | Night drops `80.31% → 71.66%`; Day drops `66.58% → 55.62%` (night has 15m vs 10m SLA) |
| AOV definition (Q4) | Gross `gmv` | Net of discount / refunds | Night `₹475.08` gross vs `₹451.32` net both; Day `₹575.30` vs `₹553.16` |
| Duplicate scope (Q10) | All raw `order_id` dups (`3,702`) | Exact full-row (`1,133`) / delivered non-test (`3,461`) | Counting exact dups only misses `2,569` city/source copies |
| UTC row scope (Q11) | All raw UTC rows (`102,224`) | Unique `order_id`s w/ UTC copy (`101,914`) | 100% match between regex format and `source_system = 'legacy_pos'` |
| Experiment denominator (Q12) | ITT: all `42,000` assigned users | Active users only (`18,698`/`18,882` any; `4,426`/`4,542` night) | Non-ITT inflates orders/user sharply (`3.07`/`3.47` among night buyers) |
| City sum vs pooled P&L (`scenarios.md`) | Reported transparently side by side | City-scaled vs `42,000/20,902` pooled | `−₹446,021` vs `−₹446,229` (`₹207` gap, 0.05%) — not forced to match |
| Scenario estimates | Control behaviour at ₹25 fee | Actual offer removal untested | Removing free delivery may push demand below control baseline |

---

## 7. AI Judgment — Where AI Helped, Verification & Logged Mistakes

### Where AI Helped
- Fast schema/domain profiling across 340,249 raw rows (`src/audit.py`), uncovering the exact +6.0h refund lag, city-variant/cross-source duplicates, and `10m` vs `15m` SLA difference before modelling.
- Writing rerunnable DuckDB SQL transformations (`src/clean.py`, `sql/q01.sql`–`sql/q12.sql`, `sql/margin.sql`), vectorized user-level bootstrap analysis (`src/experiment.py`, `B = 10,000`), and the interactive Streamlit + Altair dashboard (`app/dashboard.py`) with anonymised `app/data/` extracts.
- Automating end-to-end checks (`tests/test_dashboard.py`, 14 tests incl. Streamlit `AppTest` and live DuckDB parity).

### How AI Output Was Checked
- Every business ambiguity was escalated and recorded in `AGENTS.md` before coding; `cost_sheet.json` was quoted verbatim rather than paraphrased.
- Raw files were SHA-256 verified after copying into `data/raw/` and never modified; `src/clean.py` ran twice consecutively with exact arithmetic reconciliation (`340,249 − 3,702 − 900 − 8,661 − 10,005 = 316,981`).
- Cross-query assertions verified Q2/Q3/Q6/Q7/Q12 totals match, Q10 (`3,702`) and Q11 (`102,224`) reproduce directly from `raw_orders`, and `app/data/` contains `0` raw customer/order IDs.
- All 14 tests in `tests/test_dashboard.py` passed (`python -m unittest discover -s tests -v`), including exact target checks and empty/pre-launch edge cases.

### Specific Mistakes Caught & Fixed (from `AI_LOG.md` & review)
1. **`.gitignore` rule `data/` would have excluded `app/data/`:** Fixed by anchoring `/data/` (and ignoring `/1797833337810-zippto_night_owl_v1.1/`) so `app/data/` stays tracked while raw data and DuckDB remain ignored.
2. **Early break-even estimate of ~50 orders/store-night used the free-delivery mix:** Recomputed using control-group behaviour with the ₹25 night delivery fee charged, giving **~39 orders/store-night** (Option B: `38.9` pooled, `37.6–39.6` by city).
3. **DuckDB 2.0 interval syntax error in `src/clean.py`:** `INTERVAL 5 HOUR 30 MINUTE` failed parsing; fixed to `INTERVAL 330 MINUTE`.
4. **Exact-duplicate subset assertion bug in `src/clean.py`:** Comparing arbitrary `ROW_NUMBER()` outputs across two differently ordered windows failed; fixed to check `oid_group_size = 1`.
5. **Unmasked sample IDs in initial `reports/data_audit.md`:** 35 unique synthetic sample customer/order IDs appeared across 61 example lines; added `mask_ids_in_text()` in `src/audit.py` (retaining `C_TEST_QA`) and regenerated.
6. **Dashboard UI polish issues:** Early drafts used green delta arrows on neutral KPI context lines, truncated the `"Contribution Margin"` label and long Weekly Trends titles, omitted a notice that sidebar filters don't apply to `Night Experiment`, and lacked pre-experiment warnings. Fixed and verified via `AppTest`.
7. **First draft of `reports/cfo_memo.md`:** Called ₹25 the "standard fee" (fixed to **₹25 night delivery fee**), used `26 Feb 2027` instead of exact 56-day **`25 Feb 2027`**, used a pooled stop rule instead of **per-city Option B break-evens**, and omitted the Bengaluru break-even callout and ₹207 city-sum vs pooled gap explanation.
8. **First Bonus B forecast draft:** Computed `Gap vs BE` from the **with-offer** (50% `free_delivery`) forecast rather than a **paid-fee** forecast (making Mumbai look `+0.7` above BE instead of `−2.6` below), omitted the holdout model-selection-bias note, and did not clarify that the 95% PI covers a single day rather than the 4-week average. Fixed in `src/bonus.py`, `reports/bonus.md`, and `app/dashboard.py`.
9. **Ask the Data tab mistakes:** (a) Initial prompt did not default "worst/best margin" to **per order after night store cost** or require returning all cities with both per-order and total margin — risking ranking Gurugram (`−₹280,221.90` total) ahead of Hyderabad (`−₹54.67/order`) or using `LIMIT 1`. (b) Explanations allowed `$` characters that Streamlit rendered as garbled LaTeX math instead of `₹`, and volunteered unrelated SLA context. Fixed with strict prompt rules (always `₹`, never `$`, whole-number counts, never label totals as "per order", return all cities without `LIMIT 1`, no unrelated remarks) plus `sanitize_markdown_text()` escaping bare `$` → `\$` before display.

