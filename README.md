# Justicelabs — NCRB Atrocity & Justice Delivery Tracker ("Justice Pipeline" Engine)

Week 1 vertical slice implementing ingestion, LGD mapping scaffold, PostgreSQL-compatible dbt Core models, and automated checksum validation for NCRB's 2020 District-wise Crimes against Scheduled Castes (SCs) dataset.

> **Methodological Caveat (Registered FIRs Only):**
> NCRB publishes counts of **registered FIRs**, not actual atrocity prevalence. Higher counts in a state or district can reflect greater violence **or** better FIR registration, legal awareness, and victim reporting; lower counts can reflect under-reporting. Any dashboard, API response, CSV export, or bot reply built from this dataset **must** display this caveat clearly alongside source provenance.

## Structure
- `docs/day1_ncrb_data_audit.md` — Verified column audit (District vs. State/UT vs. Metro City), corrected NCRB rate formulas, LGD notes, and recommended two-track architecture.
- `data/raw/` — Official 2020 NCRB Excel workbook (`1653890589_Districtwise Crime against SCs_2020.xlsx`, all 36 States/UTs / 899 police-unit rows / 50,291 cases), plus verified benchmark CSV and 15-State/UT offline extract CSV.
- `data/lookups/lgd_district_mapping.csv` — Merge-safe LGD crosswalk scaffold mapping NCRB police units to official LGD codes (`is_pseudo_district` flags preserved; re-runs never overwrite manual edits).
- `src/ingestion/ingest_ncrb_sc_2020.py` — Parses either the native 52-column NCRB `.xlsx` (using `openpyxl` if installed, or a stdlib XML fallback) or the offline CSV extract into normalized CSVs + local SQLite DB (`data/processed/justicelabs.db`).
- `dbt_project/` — PostgreSQL-compatible dbt Core project (`dbt_project.yml`, `profiles.yml.example`, staging & mart SQL models, `schema.yml`, singular 7-column checksum test using `FULL OUTER JOIN`).
- `tests/run_slice_tests.py` — End-to-end validator running unit tests (Metro regex precedence + LGD merge preservation) and executing the exact dbt SQL logic against SQLite.

## Corrected NCRB Formulas (Track A — State/UT & Metro City)
- **Chargesheeting Rate** = `(cases_chargesheeted / total_cases_in_which_investigation_was_completed_by_police) * 100`
  *(Excludes cases pending investigation. Do **not** divide by `cases_registered`.)*
- **Conviction Rate** = `(cases_convicted / total_cases_in_which_trials_were_completed) * 100`
  *(Completed trials only; excludes pending trials.)*

## Free PostgreSQL Setup Options
PostgreSQL is open-source and free to use while building and validating this civic project:
- **Local:** Homebrew (`postgresql@16`), Postgres.app, or Docker (`postgres:16`).
- **Cloud free tiers:** Neon (1 GB Postgres/project, scales to zero after 5 min idle) or Supabase (500 MB Postgres/project, pauses after 7 days idle).

## Quickstart (PostgreSQL + dbt Core)
Local PostgreSQL 16 (`justicelabs` database, `ncrb` schema) is installed via Homebrew (`postgresql@16`).
```bash
# 1. Extract & normalize NCRB 2020 SC District Excel (+ local SQLite copy)
python3 src/ingestion/ingest_ncrb_sc_2020.py

# 2. Load raw tables + reporting caveat metadata into PostgreSQL
python3 src/database/load_postgres.py

# 3. Seed LGD crosswalk, build staging/mart models, and run all 38 dbt tests
cd dbt_project
~/Library/Python/3.9/bin/dbt seed --profiles-dir .
~/Library/Python/3.9/bin/dbt run --profiles-dir .
~/Library/Python/3.9/bin/dbt test --profiles-dir .
```

To inspect tables and views directly:
```bash
/opt/homebrew/opt/postgresql@16/bin/psql -d justicelabs -c "\dt ncrb.*" -c "\dv ncrb.*"
```
*(Or connect any GUI client like TablePlus, DBeaver, or VS Code PostgreSQL to `localhost:5432`, database `justicelabs`, user `jayborkar`, schema `ncrb`, empty password.)*

To run the offline SQLite parity & Python unit tests:
```bash
python3 tests/run_slice_tests.py
```
