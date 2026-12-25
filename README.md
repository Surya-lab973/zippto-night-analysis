# Zippto Night Owl — Night-Delivery Analysis

End-to-end data audit, DuckDB cleaning pipeline, SQL business answers, unit economics, user-level experiment analysis, and interactive Streamlit dashboard for **Zippto Night Owl** (India AI Open, Round 2, Data Analyst — dataset v1.1).

## Live Dashboard

**[Open the Streamlit Dashboard](https://zippto-night-analysis-project.streamlit.app/)**

*(Reads small anonymised, aggregated extracts from `app/data/` — 1.58 MB total, zero raw customer or order IDs.)*

## Key Deliverables

- **[Full Analysis Report (PDF)](reports/report.pdf)** · **[Markdown](reports/report.md)** — data quality, unit economics, 12-question answer table with exact SQL, experiment analysis, assumptions/sensitivities, and AI judgment log.
- **[1-Page CFO Memo (PDF)](reports/cfo_memo.pdf)** · **[Markdown](reports/cfo_memo.md)** — executive decision brief.
- Supporting reports: [Data Audit](reports/data_audit.md) · [Cleaning Log](reports/cleaning_log.md) · [Q1–Q12 & Margin Build-Up](reports/answers.md) · [Experiment Analysis](reports/experiment.md) · [Scenario Memo](reports/scenarios.md) · [Bonus: Day Lift & Forecast](reports/bonus.md) · [Business Rules](AGENTS.md) · [AI Work Log](AI_LOG.md)

## Decision *(Recommendation)*

- **End free night delivery** and charge the **₹25 night delivery fee** to all users. This alone does not make all-city nights profitable (estimated **−₹446,229** over 8 weeks vs **−₹714,893** actual, Option B; **−₹722,644** Option C).
- **Close night service in Hyderabad and Gurugram**, subject to confirming the ₹2,300/store/night cost is avoidable.
- **Run an 8-week paid-fee trial (1 January – 25 February 2027) in Bengaluru and Mumbai only**, reviewed on **25 February 2027** against each city's Option B break-even (**Bengaluru: 39.1**, **Mumbai: 39.0** delivered orders/store-night). Close night service in either city if missed.

## Repository Structure

```text
├── app/
│   ├── dashboard.py          # Interactive Streamlit + Altair dashboard (6 tabs)
│   ├── metrics.py            # Shared exact KPI, repeat-rate, and store-cost logic
│   ├── ask_data.py           # Safe Gemini NL-to-DuckDB-SQL engine (Bonus C)
│   └── data/                 # Tracked anonymised/aggregated Parquet & JSON extracts (1.57 MB)
├── data/                     # Gitignored (/data/): raw CSVs + local DuckDB database
├── reports/
│   ├── cfo_memo.md / .pdf    # 1-page A4 CFO decision memo
│   ├── report.md / .pdf      # Full analysis report
│   ├── answers.md            # Q1–Q12 answers, exact SQL queries, margin build-ups
│   ├── cleaning_log.md       # Step-by-step row reconciliation & QA assertions
│   ├── data_audit.md         # Raw data audit (sample IDs masked; C_TEST_QA retained)
│   ├── experiment.md         # User-level bootstrap experiment analysis (B = 10,000)
│   ├── scenarios.md          # Estimated counterfactual night P&L memo
│   └── bonus.md              # Bonus A (day-order DiD) & Bonus B (4-wk night forecast)
├── sql/
│   ├── q01.sql – q12.sql     # Standalone DuckDB SQL query per business question
│   └── margin.sql            # Margin build-up (night/day, city, hour band × city)
├── src/
│   ├── audit.py              # Read-only raw table profiler (masks sample IDs)
│   ├── clean.py              # Rerunnable DuckDB ETL pipeline
│   ├── run_answers.py        # Executes SQL suite and builds reports/answers.md
│   ├── experiment.py         # Randomisation, bootstrap CIs, DiD, novelty analysis
│   ├── scenarios.py          # Counterfactual night P&L estimate generator
│   ├── build_extract.py      # Builds anonymised app/data/ extracts
│   ├── build_cfo_pdf.py      # Renders 1-page A4 reports/cfo_memo.pdf
│   ├── build_report.py       # Assembles reports/report.md and reports/report.pdf
│   └── bonus.py              # Bonus A (DiD) and Bonus B (4-wk forecast) generator
├── tests/
│   ├── test_dashboard.py     # 15 unittest + Streamlit AppTest checks
│   └── test_ask_data.py      # Bonus C SQL security, verified Q&A & error-handling tests
├── AGENTS.md                 # Confirmed schema, business rules & decisions
├── AI_LOG.md                 # Chronological log of AI steps, checks & fixes
└── requirements.txt          # Python dependencies
```

## Steps to Reproduce

```powershell
# 1. Install dependencies
pip install -r requirements.txt

# 2. Place unmodified raw dataset files in data/raw/ (never committed; ignored via /data/)

# 3. Audit raw files (read-only) and build cleaned DuckDB database
python src/audit.py
python src/clean.py

# 4. Run business-question SQL queries, experiment analysis & scenario estimates
python src/run_answers.py
python src/experiment.py
python src/scenarios.py

# 5. Run bonus analyses, build anonymised dashboard extract & run automated tests
python src/bonus.py
python src/build_extract.py
python -m unittest discover -s tests -v

# 6. Rebuild PDF deliverables (Windows Segoe UI / Consolas fonts)
python src/build_cfo_pdf.py
python src/build_report.py

# 7. Launch the Streamlit dashboard locally
streamlit run app/dashboard.py
```

*Dashboard-only runs require only `app/data/` (already committed) and `streamlit run app/dashboard.py`.*

### Optional: Enabling the "Ask the Data" Tab (Gemini API)

The **Ask the Data** tab uses the official `google-genai` SDK with a configurable free-tier model (default: `gemini-3.5-flash-lite`) and runs strictly validated, read-only DuckDB `SELECT` queries against `app/data/` only (external access disabled, 200-row cap, 5s timeout, 15 questions/session).

- **Local:** add your key to `.streamlit/secrets.toml` (already in `.gitignore`; never commit it):
  ```toml
  GEMINI_API_KEY = "your-gemini-api-key"
  GEMINI_MODEL = "gemini-3.5-flash-lite"
  ```
- **Streamlit Community Cloud:** paste the same two lines into **App Settings → Secrets**.
