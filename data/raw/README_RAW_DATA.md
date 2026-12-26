# Raw Data Directory

Official NCRB Excel workbook placed in this directory:
- `1653890589_Districtwise Crime against SCs_2020.xlsx` — Downloaded from:
  ```bash
  curl -L -o "1653890589_Districtwise Crime against SCs_2020.xlsx" \
    "https://www.ncrb.gov.in/uploads/nationalcrimerecordsbureau/custom/1653890589_Districtwise%20Crime%20against%20SCs_2020.xlsx"
  ```
  Covers all **36 States/UTs**, **899 police-unit rows**, and **50,291** total registered SC crime cases.

## Included Verified Extracts (Offline Fallback)
- `ncrb_sc_2020_state_totals_benchmark.csv` — Exact reported `Total Districts` benchmark totals for **all 36 States/UTs** transcribed from the 2020 NCRB workbook (Columns 3, 4, 31, 43, 49, 50, 51, plus district row count).
- `ncrb_districtwise_sc_2020_audit_extract.csv` — Exact district-level rows for **15 States/UTs** (315 police-district rows), covering major edge cases.

`src/ingestion/ingest_ncrb_sc_2020.py` automatically prefers the full `.xlsx` workbook (using `openpyxl` if installed, or a stdlib XML fallback) and falls back to the CSV extract only when the `.xlsx` is absent.
