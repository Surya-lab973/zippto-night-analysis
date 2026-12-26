# AI_LOG.md — Zippto Night Owl Analysis

Tracks AI-assisted steps, schema discoveries, decisions, and verification checks.

---

## 2026-12-23 — Project Setup & Schema Inspection (No Analysis Yet)

- **Scope requested:** Read all files in `data/raw/`, create project structure (`AGENTS.md`, `sql/`, `src/`, `app/`, `reports/`, `requirements.txt`, `AI_LOG.md`), keep `data/` gitignored, document schema, table joins, and ambiguities without running analysis.
- **Files inspected:** Located dataset in `1797833337810-zippto_night_owl_v1.1/` (`data/raw/` did not yet exist): `README.md`, `questions.md`, `cost_sheet.json`, `cost_rider_by_hour.csv`, `stores.csv`, plus structural/header/domain inspection on `orders.csv`, `customers.csv`, `experiment_assignment.csv`, `riders.csv`.
- **Files created:** `.gitignore`, `requirements.txt`, `AGENTS.md`, `AI_LOG.md`, and empty directories `sql/`, `src/`, `app/`, `reports/`.
- **Environment note:** Python `3.13.5` installed; `duckdb` not yet installed in the active environment.

## 2026-12-23 — Ambiguity Decisions & Raw Data Verification (No Q1–Q12 Analysis Yet)

- **Re-read source specs:** `questions.md`, `README.md` (no separate data dictionary file exists), and `cost_sheet.json`. No contradictions found with user decisions. Quoted `cost_sheet.json` `notes` verbatim: contains **no refund rule**, so Option B is primary and Option C is sensitivity.
- **Raw data copy:** Copied all 9 files from `1797833337810-zippto_night_owl_v1.1/` into `data/raw/` (originals untouched) and verified SHA-256 hashes match 100%.
- **Verification checks performed:**
  - **Stores:** 28 total, 7 per city, **4 `night_enabled = True` per city (16 total)**, 3 day-only per city (12 total).
  - **Experiment assignment:** 42,000 rows, 42,000 unique `customer_id`s, **0 users in both groups**, 0 duplicate rows (`control`: 20,902; `free_delivery`: 21,098).
  - **UTC timestamp detection vs `source_system`:** 100% match — `YYYY-MM-DDTHH:MM:SSZ` ↔ `legacy_pos` (102,224 rows), `YYYY-MM-DD HH:MM:SS` ↔ `app` (238,025 rows), 0 unmatched (total 340,249).
  - **Duplicate field comparison after IST conversion & city standardization:** 3,702 duplicate `order_id`s (3,702 extra rows across all raw rows); source combos `('app', 'legacy_pos')`: 1,547, `('app',)`: 1,845, `('legacy_pos',)`: 310. Differ only on raw `city` (1,794), raw `created_at` (1,547), and `source_system` (1,547). **0 semantic differences** after IST & city standardization.
  - **`2026-11-23` rows (IST):** **0 `DELIVERED`**, **0 `CANCELLED`**, **36 `REFUNDED`** (`30` in `00:00–04:00`, `6` in `04:00–05:03:47`) — all 36 linked to `2026-11-22` day orders. All `DELIVERED`/`CANCELLED` orders span `2026-08-03 06:00:31` to `2026-11-22 23:59:33 IST`. Nights since launch = **56** (`2026-09-28`–`2026-11-22`, store cost **₹2,060,800**); adding a 57th empty night (`2026-11-23`) adds **+₹36,800** total (**+₹9,200/city**) → ₹2,097,600.
- **Updated:** `AGENTS.md` §2, §3, §5 and `AI_LOG.md`. Stopped before running analysis as instructed.

## 2026-12-23 — Raw Data Audit (`src/audit.py` → `reports/data_audit.md`)

- **Created & ran:** `src/audit.py` (Python stdlib, read-only on `data/raw/`) producing `reports/data_audit.md`.
- **Key audit findings:**
  - **Exact vs `order_id` duplicates:** `1,133` exact full-row duplicates vs `3,702` duplicate `order_id` rows (differing only on `city`, `created_at`, `source_system`; `0` semantic diffs after IST & city standardization).
  - **City spelling variants:** `102,359` raw rows (30.08%) non-canonical across 13 raw spellings; `0` cross-table mismatches after standardization.
  - **UTC timestamps:** `102,224` raw rows (30.04%), 100% match with `legacy_pos`. Converting UTC → IST flips `17,710` rows across day/night, `10,423` across dates, and `201` across the `2026-09-28` launch cutoff.
  - **Refunds:** `10,128` raw rows (`10,005` deduped), all `<order_id>-R`, all linked to `DELIVERED` parents, all logged **exactly +6.0 hours** after parent (`4,303` day/night bucket flips, `3,845` date flips, `33` launch-cutoff flips; `9,932` partial, `66` equal to `gmv`, `7` equal to `gmv - discount`).
  - **Test orders & orphans:** `917` raw `is_test = True` rows (`886` `DELIVERED`, `31` `CANCELLED`), all `C_TEST_QA` / `T`-prefixed / `gmv = 1.0`. Accounts for **100%** of orphan keys (`917`) and **100%** of `discount > gmv` rows (`171`).
  - **Nulls, status, values, promos, experiment:** `promo_code` blank (`280,899`), `delivered_minutes` blank (`18,921` — strictly `CANCELLED`/`REFUNDED`). `34,251` raw `DELIVERED` rows hit `delivered_minutes == promised_minutes`. `promised_minutes` is always `10` (day) / `15` (night) for non-refunds. `SAVE15`/`NIGHT15` follow exact 15% capped at ₹75 (`0` anomalies). Night delivery fees since launch: `control` = ₹25.0 (100%), `free_delivery` = ₹0.0 (100%). Experiment assignment: `0` users in both groups.

## 2026-12-23 — Cleaning Pipeline (`src/clean.py` → `data/zippto.duckdb` & `reports/cleaning_log.md`)

- **Environment:** Installed `duckdb 2.0.1`.
- **Created & ran twice (rerunnability verified):** `src/clean.py` reads `data/raw/` strictly read-only and rebuilds `data/zippto.duckdb` (16 tables: `raw_*` + dimensions + `delivered_orders`, `cancelled_orders`, `refunds`).
- **Fixes during build:** Replaced `INTERVAL 5 HOUR 30 MINUTE` with `INTERVAL 330 MINUTE` for DuckDB 2.0 syntax; aligned exact-duplicate subset check using `oid_group_size = 1` instead of comparing arbitrary `ROW_NUMBER()` assignments across two windows.
- **Reconciliation (exact):** `340,249` raw − `3,702` dups − `900` test (`870` `DELIVERED`, `30` `CANCELLED`) − `8,661` `cancelled_orders` − `10,005` `refunds` = **`316,981` `delivered_orders`**.
- **Verifications passed:** `1,133` exact dups + `2,569` non-exact `order_id` dups = `3,702` (all exact dups included); `0` business-field diffs after IST/city standardization; `10,005` refunds matched 1:1 to delivered parents with `0` exceeding parent GMV (`-3,374,553.45` reconciled exactly); last delivered order = `2026-11-22 23:59:33 IST`; `56` nights since launch (`896` store-nights, all active, `0` zero-order).
- **Stopped after cleaning** as requested (no Q1–Q12 analysis yet).

## 2026-12-23 — Q1–Q12 SQL Queries & Margin Build-Up (`sql/*.sql`, `src/run_answers.py` → `reports/answers.md`)

- **Created:** `sql/q01.sql`–`sql/q12.sql`, `sql/margin.sql` (3 parts: `night_vs_day`, `by_city`, `by_hour_band_x_city`), and `src/run_answers.py` (read-only on `data/zippto.duckdb`).
- **Verified cost sheet & zero-order store-nights:** Quoted `cost_sheet.json` verbatim (no refund rule → Option B primary, Option C sensitivity). Verified on `delivered_orders` only: `896` store-nights (`16 × 56`), `896` active, **`0` zero-order store-nights** (min = `10` at `SGUR02` on `2026-11-22`, median = `31`, avg = `32.75`, max = `66`).
- **Headline results:** Q1 = `316,981`; Q2 = Bengaluru ₹32.12M, Mumbai ₹29.16M, Gurugram ₹17.02M, Hyderabad ₹16.82M; Q3 = `16.8904%`; Q4 = Night ₹475.08 vs Day ₹575.30; Q5 = Night `80.31%` (15m SLA) vs Day `66.58%` (10m SLA); Q6 = Night `−₹24.36` (Opt C `−₹34.44`) vs Day `₹94.88` (Opt C `₹86.76`); Q7 = **Hyderabad** (`−₹54.67` Opt B / `−₹63.64` Opt C per order; Gurugram has slightly larger total loss `−₹280,221.90` Opt B); Q8 = `85.72%`; Q9 = Night `2.72%` vs Day `1.81%`; Q10 = `3,702` (reproduced via SQL); Q11 = `102,224` (reproduced via SQL); Q12 ITT = `free_delivery` `0.746706` vs `control` `0.650129` (**+14.85%**).
- **Stopped before experiment analysis** as requested.

## 2026-12-23 — Experiment Analysis (`src/experiment.py` → `reports/experiment.md`)

- **Created & ran:** `src/experiment.py` (user-level analysis on all `42,000` assigned users, `B = 10,000` nonparametric bootstrap, fixed `seed = 42`, read-only on `data/zippto.duckdb`).
- **Randomisation:** SRM χ² = `0.915` (`p = 0.3389`; no SRM overall or by city). All `|SMD| <= 0.0306` (`days_since_signup` `p=0.0088`, `pre_active` `p=0.0017` — small nominal p due to `N=42k`, tiny SMDs). 100% clean fee compliance (`₹0` vs `₹25` night, `₹15` day).
- **Primary outcomes (since launch, excl. fixed store cost):**
  - Night orders/user: `+0.0966` (`[+0.0671, +0.1259]`), **`+14.85%`** (`[+10.11%, +19.78%]`), `p < 0.0001`.
  - Night var. CM/user (Opt B): **`−₹12.73`** (`[−₹14.35, −₹11.14]`), `p < 0.0001` (Opt C: `−₹13.64`).
  - Total var. CM/user (Opt B): **`−₹7.75`** (`[−₹13.99, −₹1.63]`), `p = 0.0132` (Opt C: `−₹8.77`; DiD Opt B: `−₹5.15`, CI `[−₹10.99, +₹0.61]`, `p = 0.0847`).
- **Decomposition & novelty:** Lost fees on baseline orders `−₹16.25/u`, ex-fee gain on extra orders `+₹3.30/u` (break-even lift = **`+73.2%`** Opt B / **`+104.1%`** Opt C), mix `+₹0.22/u`. Weekly lift decayed sharply from **W9 `+36.57%`** to **W16 `−0.03%`** (WLS slope `−0.00333`/u/wk `p < 0.0001`; OLS `−4.26 pp/wk` `p = 0.0022`; Spearman `ρ = −0.881` `p = 0.0039`).
- **Stopped after experiment analysis** without recommending beyond what the intervals support.

## 2026-12-23 — Dashboard Extract, Scenarios Memo, Streamlit App & Tests

- **Created & ran:**
  - `src/build_extract.py` → `app/data/` (`1,575.4 KB` total across 6 files: `anon_user_orders.parquet`, `order_cube.parquet`, `store_nights.parquet`, `experiment_weekly.parquet`, `experiment_summary.json`, `cost_params.json`). **0 raw `customer_id` / `order_id` / exact timestamps**.
  - `src/scenarios.py` → `reports/scenarios.md` (estimated night P&L if all 42,000 users paid ₹25 night fee using `control` behaviour: **−₹446,228.75** Opt B / **−₹722,643.83** Opt C; Bengaluru **+₹46,640.40** Opt B; break-even **38.9** orders/store-night Opt B vs estimated **30.5**).
  - `app/metrics.py` & `app/dashboard.py` — Streamlit + Altair interactive dashboard with sidebar filters (`city`, `hour band`, `week`, `experiment group`, period, Opt B/C), exact recomputed ratios (incl. dynamic repeat rate via anonymised `anon_user_key`), store-cost safety rule (automatically shows margin *before* night store cost with warning when single experiment group or day-only is selected, and at hourly drill-down grain), City → Store → Hour drill-down, Weekly Trends, and Night Experiment tab with weekly lift + 95% bootstrap CIs and margin decomposition.
  - `tests/test_dashboard.py` — 9 `unittest` checks covering no raw IDs, exact match to `reports/answers.md` (Q1–Q9, Q12), single-group store-cost guard, and filtered repeat rate vs live DuckDB. All **9/9 PASS** in `1.67s`.
- **Updated:** `requirements.txt` (aligned with `altair`, `numpy`, `scipy`).

## 2026-12-23 — Dashboard UI Fixes & Expanded Tests (`app/dashboard.py`, `tests/test_dashboard.py`)

- **No calculations changed** (`app/metrics.py` untouched).
- **UI updates in `app/dashboard.py`:**
  - Replaced `st.metric(..., delta)` arrows/green styling with plain `st.caption(...)` lines on all KPI cards (headline and experiment tabs).
  - Set `labelLimit=0, labelPadding=8` on Altair x-axes so `"Contribution Margin"` (and decomposition/weekly labels) display in full without truncation.
  - Added Indian-style currency formatting (`₹ Cr` / `₹ L` / Indian comma grouping) and `%` formatting across City Summary, Store Drill-Down, and Night Experiment tables.
  - Added warning banner when a single experiment group is selected together with pre-launch weeks (W1–W8, before `2026-09-28`).
  - Updated empty-selection and zero-row messages to clearly show `"No data"` with zero errors or `NaN`s.
- **Test results:** Expanded `tests/test_dashboard.py` to 14 tests (including exact Night-only / Hyderabad / Day-only targets, empty filters, pre-launch night-only view, and single-group + pre-launch warning via Streamlit `AppTest`). **`14 / 14 PASS`** in `6.71s`.

## 2026-12-23 — Streamlit Community Cloud Prep (`.gitignore`, ID Scan, UI Polish)

- Updated `.gitignore`: anchored `/data/` (so `app/data/` stays tracked) and ignored `/1797833337810-zippto_night_owl_v1.1/`.
- Verified `app/data/` sizes (`1.58 MB` total across 6 files) and raw ID scan (**0 raw IDs** in `app/data/`). Scanned repo & `reports/`: `reports/data_audit.md` has `61` hits (`35` unique synthetic example IDs from the audit examples); `AGENTS.md`, `AI_LOG.md`, `src/audit.py` mention only `C_TEST_QA`. All other files/reports: `0` hits.
- Updated `app/dashboard.py`: added prominent notice on the `Night Experiment` tab that sidebar filters do not apply; replaced long Weekly Trends chart titles with concise `alt.TitleParams` titles + subtitles to prevent clipping.
- Verified `requirements.txt` covers all dashboard imports (`altair`, `pandas`, `pyarrow`, `streamlit`) plus pipeline deps (`duckdb`, `numpy`, `scipy`).
- Ran `python -m unittest discover -s tests -v`: **`14 / 14 PASS`** in `6.78s`.
- Initialized local repo (`git init -b main`) and verified ignore rules via `git check-ignore`. Waiting on user confirmation regarding `reports/data_audit.md` example IDs and GitHub remote URL before committing & pushing.

## 2026-12-24 — Audit Report ID Masking & GitHub Prep

- Updated `src/audit.py` with `mask_ids_in_text()` to mask sample `C######`, `O#######(-R)`, and `T#######` IDs (preserving `C_TEST_QA` and `-R` suffix) and regenerated `reports/data_audit.md`.
- Verified **0 unmasked customer/order IDs** and **0 secret patterns** across repo files outside gitignored `/data/` and `/1797833337810-zippto_night_owl_v1.1/`.

## 2026-12-24 — CFO Decision Memo (`reports/cfo_memo.md`)

- Wrote 1-page plain-English CFO memo using only verified figures from `reports/answers.md`, `reports/experiment.md`, and `reports/scenarios.md`.
- Recommended ending free night delivery while noting nights remain unprofitable overall even at ₹25 fee (est. `−₹446,229` Opt B / `−₹722,644` Opt C over 56 nights).
- Included city-level break-even comparison, proposed 8-week paid-fee trial (`1 Jan – 26 Feb 2027`) with measurable stop rule (`39` / `47` orders/store-night), and all 5 required risks.

## 2026-12-24 — CFO Memo Corrections (`reports/cfo_memo.md`)

- Changed "standard fee" wording to **"₹25 night delivery fee"** throughout.
- Set exact 8-week trial window to **1 January – 25 February 2027** (56 nights, review date **25 February 2027**).
- Replaced single pooled stop rule with **per-city stop rules** (Opt B / Opt C break-even orders/store-night verified from `data/zippto.duckdb`: Bengaluru `39.1`/`47.8`, Mumbai `39.0`/`47.5`, Hyderabad `37.6`/`43.1`, Gurugram `39.6`/`48.6`), stating that night service closes in any city missing its target on 25 February 2027.
- Reflected in the recommendation that, as an **estimate** using control-group behaviour, **Bengaluru is the only city already expected to break even under Option B** (`42.6` vs `39.1`, est. `+₹46,640`), while **no city** breaks even under Option C.

## 2026-12-24 — Revised CFO Memo & 1-Page A4 PDF (`reports/cfo_memo.md`, `reports/cfo_memo.pdf`, `src/build_cfo_pdf.py`)

- Revised decision to: end free night delivery (₹25 night delivery fee), **close night service in Hyderabad and Gurugram** (subject to avoidable store cost), and run the **8-week trial (1 Jan – 25 Feb 2027) in Bengaluru and Mumbai only**.
- Stop rule uses **Option B break-even per city** (Bengaluru `39.1`, Mumbai `39.0` orders/store-night); **Option C** shown only as a risk (`47.8` / `47.5` — neither city expected to meet it).
- Added one-line note explaining the **₹207 gap** between the sum of city-level estimates (`−₹446,021`) and pooled all-city estimate (`−₹446,229`, 0.05%).
- Moved file references strictly to the footer; formatted cleanly to **1 A4 page at 11pt** (`Segoe UI`, native `₹` glyph) via `src/build_cfo_pdf.py`.
- Verified `reports/cfo_memo.pdf` = **61,883 bytes, exactly 1 page**.

## 2026-12-24 — Final Full Report (`report.md`/`report.pdf`), CFO Memo Label & `README.md`

- Renamed CFO memo column header `"Expected (est.)"` → `"Expected orders/store-night (est.)"` in `reports/cfo_memo.md` and `src/build_cfo_pdf.py`; rebuilt `reports/cfo_memo.pdf` (`61,926` bytes, **1 page**).
- Created `src/build_report.py` assembling `reports/report.md` (`50,999` bytes) and `reports/report.pdf` (`150,423` bytes, **16 pages**) directly from verified repo files (summary & decision, data quality + reconciliation, unit economics incl. before-vs-after store cost check, 12-question answer table with full SQL, experiment analysis, assumptions & sensitivities, and AI judgment log incl. the `.gitignore` `data/` rule and ~50→~39 free-delivery-mix break-even corrections).
- Caught & fixed two report-builder issues during PDF verification: (1) excluded embedded `sql/margin.sql` dump from `m_hb` so it wouldn't overflow a PDF frame, and split tall code blocks across table rows for clean pagination; (2) replaced inner `|` separators inside Q1–Q12 Answer cells with `·` so all **18/18** Markdown/PDF tables have consistent column counts (`0` truncated cells, `max_sql_line = 96`).
- Created root `README.md` with live dashboard link (`https://zippto-night-analysis-project.streamlit.app/`), deliverable links, decision summary, repo tree, and reproduction steps.
- Verified **13/13 relative links valid**, **0 unmasked raw IDs**, **1/1 page CFO memo PDF**, and **18/18 consistent report tables**.

## 2026-12-25 — `requirements.txt` Audit, Bonus A (DiD) & Bonus B (4-Week Forecast)

- **AST import audit:** Found `reportlab` missing from `requirements.txt` (used by `src/build_cfo_pdf.py` and `src/build_report.py`); added `reportlab>=4.0.0`. Every other import in `src/`, `app/`, and `tests/` is covered.
- **Bonus A (`src/bonus.py` → `reports/bonus.md`, `app/data/bonus_did.json`, `bonus_weekly_did.parquet`):** Observational DiD of day orders/user (`8,968` night users vs `33,032` non-night users, pre vs post) = **`−0.0530`** (95% CI `[-0.1147, +0.0073]`, boot *p* = `0.0860`, Welch *p* = `0.0889`); active-pre sensitivity = **`−0.0424`** (*p* = `0.2222`); W1–W8 pre-trend slope = **`+0.00024`/u/wk** (*p* = `0.7949`); pre-launch level gap = **`+0.0548`** (*p* = `0.1302`). Flagged selection bias and contrasted with randomised experiment causal check (**`+0.0326`**, *p* = `0.2752` Welch / `0.2695` boot; DiD **`+0.0392`**, *p* = `0.1252`).
- **Bonus B (`src/bonus.py` → `reports/bonus.md`, `app/data/bonus_history_daily.parquet`, `bonus_forecast_daily.parquet`, `bonus_holdout_metrics.parquet`, `bonus_forecast_summary.json`):** 14-day holdout (`2026-11-09`–`11-22`) comparing Seasonal-Naive (DOW) vs OLS (DOW + linear trend). Winners on holdout RMSE: Bengaluru & Mumbai = Seasonal-Naive (`6.29%` & `9.08%` MAPE); Gurugram & Hyderabad = OLS (`7.11%` & `6.74%` MAPE). 28-day forecast (`2026-11-23`–`12-20`) avg ord/store-night vs Option B BE: Bengaluru `43.7` vs `39.1` (`+4.6`), Mumbai `39.7` vs `39.0` (`+0.7`; paid-fee `control` est. is `36.7`), Gurugram `22.4` vs `39.6` (`−17.2`), Hyderabad `20.1` vs `37.6` (`−17.5`). Caveats noted: 8-week history is limited, and data includes the 50% `free_delivery` offer.
- **Dashboard & README:** Added 5th tab (`Bonus: Day Lift & Forecast`) to `app/dashboard.py` (with explicit notice that sidebar filters don't apply), linked `reports/bonus.md` from `README.md`, and expanded `tests/test_dashboard.py` to 15 tests (including all `*.parquet` files in `app/data/` for raw IDs and 5-tab `AppTest`). Existing verified numbers **unchanged**.

## 2026-12-25 — Bonus B Fixes (Paid-Fee Forecast, Holdout Bias, PI Clarity & README Test Count)

- **Mistake caught & fixed:** Previous Bonus B computed `Gap vs BE` against the **with-offer** (50% `free_delivery`) forecast rather than a **paid-fee** forecast — which made Mumbai appear slightly positive (`+0.7` ord/SN) when it actually sits below break-even under paid fees. Also omitted the holdout model-selection-bias caveat, did not clarify that the 95% PI covers a **single day** (not the 4-week average), and left `README.md` showing `14` instead of `15` tests.
- **Changes applied (`src/bonus.py`, `reports/bonus.md`, `app/dashboard.py`, `README.md`, `tests/test_dashboard.py`):**
  - Added per-city **paid-fee forecast (est.)** = `with_offer_forecast × (control-based paid-fee est. ord/SN ÷ actual blended ord/SN since launch)` and computed `Gap vs BE` strictly from the paid-fee forecast (`with-offer` forecast shown separately).
  - Explicitly stated that selecting each city's model on the same 2-week holdout (`W15–W16`) may make reported holdout error **optimistic**.
  - Explicitly clarified that the 80%/95% PIs cover a **single day**, and summary table ranges are the average of the 28 daily PI bounds (not a 4-week-average PI).
  - Updated `README.md` test count (`14` → `15`) and added paid-fee forecast & gap assertions in `tests/test_dashboard.py`. All **15 / 15 PASS** in `7.093s`. Existing verified numbers **unchanged**.

## 2026-12-25 — Bonus C: "Ask the Data" Tab (`app/ask_data.py`, `app/dashboard.py`, `tests/test_ask_data.py`)

- **Security first:** Added `.streamlit/secrets.toml` to `.gitignore`, verified via `git check-ignore`, and created it locally with a placeholder `GEMINI_API_KEY` (never printed, logged, or committed).
- **SDK & model (checked official docs):** Installed official **`google-genai 3.12.0`** (`from google import genai`). Configurable free-tier default: **`gemini-3.5-flash-lite`** (overridable via `GEMINI_MODEL` in secrets/env or UI input). Added `google-genai>=1.0.0` to `requirements.txt`.
- **Architecture (`app/ask_data.py`):** Two-step Gemini flow (`question -> strict JSON DuckDB SQL -> validate -> execute -> explain returned rows only`) with:
  - Full schema of all 8 `app/data/*.parquet` tables, exact metric definitions (night, launch, AOV, Option B/C margin, refunds, repeat rate, store cost), and explicit list of unanswerable topics (raw IDs, cancelled orders, raw duplicate/UTC counts, exact timestamps).
  - Defense-in-depth safety: single `SELECT`/`WITH` only, no SQL comments, DDL/DML/PRAGMA/file/URL/system functions blocked, explicit 8-table allowlist (incl. comma joins), URL/path literal filter, locked in-memory DuckDB (`enable_external_access = false`, `allow_unsigned_extensions = false`, `lock_configuration = true`), `MAX_ROWS = 200`, `QUERY_TIMEOUT_SEC = 5.0` via `con.interrupt()`, and UI cap `MAX_QUESTIONS_PER_SESSION = 15`.
  - Friendly error handling for missing/placeholder keys, `429`/quota errors, unknown model IDs, and API key redaction in error strings.
- **Test results:** `test_ask_data.py` **`17 / 17 PASS`** (9 verified Q1–Q9 queries, 22 malicious SQL injections, row limit, disabled external access, timeout cancellation, missing key, rate limit, key redaction, unanswerable refusal, mocked pipeline) + `test_dashboard.py` **`15 / 15 PASS`** (6-tab `AppTest`). Initial timeout test used `COUNT(*) FROM order_cube CROSS JOIN order_cube`, which DuckDB optimised away in 2ms; switched to `SUM(hash(...))` on `anon_user_orders` to exercise real mid-query cancellation.
- **Honest gap noted:** Live Gemini LLM SQL-generation calls were **not** exercised because `.streamlit/secrets.toml` holds a placeholder key; add a real free-tier key to validate live phrasing/accuracy in the browser.

## 2026-12-25 — Ask the Data Bug Fixes (`app/ask_data.py`, `app/dashboard.py`, `tests/test_ask_data.py`)

- **Mistake 1 — Ambiguous "worst/best margin" default:** `SCHEMA_AND_DEFINITIONS` did not specify that "worst/best margin" must default to **per order after night store cost** (Option B) unless the user asks for total — causing risk of ranking by total loss (Gurugram `−₹280,221.90`) instead of per-order loss (Hyderabad `−₹54.67/order`). Fixed prompt to default to `cm_per_order_b` while returning both `cm_per_order_b` and `cm_total_b`, explicitly stating the basis used and noting when the total-margin ranking differs.
- **Mistake 2 — LaTeX `$` rendering & unrelated remarks:** Explainer prompt allowed `$` signs and instructed the model to volunteer unrelated context (e.g., 15m/10m SLA reminders). Fixed prompt to require **`₹` only (never `$`, no LaTeX)** and answer **only what was asked**; added `sanitize_markdown_text()` (escapes bare `$` → `\$`, preserving `₹` and `\$`) in both `app/ask_data.py` and `app/dashboard.py`.
- **Regression tests added (`tests/test_ask_data.py`):** `test_sanitize_markdown_escapes_dollar_not_rupee`, `test_worst_night_city_per_order_vs_total_regression` (Hyderabad `−54.67`/order vs Gurugram `−280,221.90` total), and `test_prompts_enforce_margin_default_rupee_and_no_sla_filler`.

## 2026-12-25 — Ask the Data Answer Polish & Full Report Rebuild

- Updated `app/ask_data.py` prompts to: (1) never label totals as "per order", (2) return **all cities** (no `LIMIT 1`) with both `cm_per_order_b` and `cm_total_b` for worst/best margin questions, and (3) show counts as **whole numbers** (no trailing `.0`).
- Updated `src/build_report.py` §7 (AI Judgment) to include the Bonus B and Ask the Data mistakes (ranking by total, garbled `₹`/LaTeX `$` text, unrelated SLA remarks).
- Rebuilt `reports/report.md` and `reports/report.pdf`; verified `18/18` consistent tables, `0` cutoffs (`max_sql_line = 96`), and expanded prompt regression assertions.

## 2026-12-26 — Week Axis Sorting Fix (`ui-polish` branch)

- **Bug found:** In **Weekly Day Orders per User** (`wk_ch + launch_rule`), `wk_ch` used `EncodingSortField("week_num")` (without an explicit `op`) while `launch_rule` encoded `x="week_label:O"` with no `sort` and no `week_num` column, causing Vega-Lite to merge the shared ordinal `x` domain alphabetically (`W1, W10, ..., W16, W2, ..., W9`) and misplace the `W9` launch line.
- **Audit of every week axis & dropdown in `app/dashboard.py`:**
  - Sidebar `Week` multiselect (`avail_weeks`): already sorted by integer `week_num` (`[9..16]` or `[1..16]`) with `format_func=lambda w: f"W{w}"`.
  - **Weekly Trends** (4 charts: Delivered Orders, On-Time %, AOV, Margin / Order): previously used `EncodingSortField("week_num")` without `op` (`z0` in Margin / Order encodes only `y`, not `x`); updated all 4 to explicit `ordered_week_labels()` (`wk_order`).
  - **Night Experiment** (`Weekly Night Order Lift (%)` + table): previously passed `exp_weekly["week_label"].tolist()` without sorting by `week_num`; updated to sort `exp_wk_sorted = exp_weekly.sort_values("week_num")`, pass explicit `exp_wk_order` to all 3 chart layers, and feed `exp_wk_sorted` to the table.
  - **Weekly Day Orders per User** (`wk_ch + launch_rule`): updated **both** `wk_ch` and `launch_rule` to pass explicit `bonus_wk_order` (`['W1', ..., 'W16']`).
- **Verification:** Added `test_week_labels_and_launch_line_sorted_numerically` in `tests/test_dashboard.py` checking `ordered_week_labels()`, the sidebar `Week` dropdown options, and every rendered Vega-Lite spec whose `x` axis uses `week_label`.
