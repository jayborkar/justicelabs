# Day 1 NCRB Data Audit — District vs. State/UT vs. Metropolitan City

## 1. Sources Verified
1. **2020 District-wise Excel workbook** (`1653890589_Districtwise Crime against SCs_2020.xlsx`) — downloaded from `ncrb.mha.gov.in` and inspected in full (1,012 rows, columns A–AZ, numbered `[1]`–`[51]` in Row 5, covering **all 36 States/UTs**, **899 police-unit rows**, and **50,291** total registered SC crime cases).
2. **NCRB Crime in India 2022 & 2023 Volume II Table Contents** — note the exact chapter numbering correction:
   - **Chapter 7A**: Crime/Atrocities against Scheduled Castes (**States/UTs**) — Tables `7A.1`–`7A.8`
   - **Chapter 7B**: Crime/Atrocities against Scheduled Castes (**Metropolitan Cities**) — Tables `7B.1`–`7B.8`
   - **Chapter 7C**: Crime/Atrocities against Scheduled Tribes (**States/UTs**) — Tables `7C.1`–`7C.8`
   - **Chapter 7D**: Crime/Atrocities against Scheduled Tribes (**Metropolitan Cities**) — Tables `7D.1`–`7D.8`
   *(In Crime in India Volume II, 7B is SCs Metropolitan Cities — STs are in 7C and 7D.)*
3. **NCRB Additional Tables (2020 & 2022)** — confirmed `District Wise Reports` (including `Districtwise Crime against SCs 2020/2022` and `Districtwise Crime against STs 2022`) and `34 Metropolitan Cities` Additional Tables (including police disposal, court disposal, arrests, convictions, and acquittals).

## 2. Side-by-Side Column & Metric Matrix

| Metric / Stage in Justice Pipeline | District Level (Additional Tables `.xlsx`: 2020, 2022) | State/UT Level (Vol II Ch. 7A SCs / 7C STs) | Metropolitan City Level (Vol II Ch. 7B SCs / 7D STs + 34 Metro Add'l Tables) |
| :--- | :---: | :---: | :---: |
| **Cases registered (total & multi-year trend)** | Yes (single year per `.xlsx`, Col. 51) | Yes (`7A.1` / `7C.1`, 3-year trend + crime rate) | Yes (`7B.1` / `7D.1`, 19 main cities; 34 in Add'l Tables) |
| **Breakdown by crime head (Murder, Rape, Hurt, PoA-only, PCR Act)** | Yes (Cols. 3–50: 48 IPC/PoA/PCR crime-head columns) | Yes (`7A.2` / `7C.2`) | Yes (`7B.2` / `7D.2`) |
| **Crime rate (per lakh SC/ST population)** | **No** (no population denominator in `.xlsx`) | Yes (2011 Census SC/ST population) | **No** (NCRB explicitly notes SC/ST city population unavailable) |
| **Police disposal (chargesheeted, pending investigation, false/final report)** | **No** | Yes (`7A.3` crime-head, `7A.4` state-wise) | Yes (`7B.3` crime-head, `7B.4` city-wise) |
| **Chargesheeting rate (%)** | **No** | Yes (`7A.1`, `7A.4`) | Yes (`7B.1`, `7B.4`) |
| **Court disposal (tried, convicted, acquitted, discharged, pending trial)** | **No** | Yes (`7A.5` crime-head, `7A.6` state-wise) | Yes (`7B.5` crime-head, `7B.6` city-wise) |
| **Disposal of persons arrested (arrested, chargesheeted, convicted, acquitted)** | **No** | Yes (`7A.7` crime-head, `7A.8` state-wise) | Yes (`7B.7` crime-head, `7B.8` city-wise) |

## 3. Structural Edge Cases Found in the 2020 District Excel
- **Multi-row merged headers**: Title in Row 1, top-level act groupings in Row 2, crime sub-heads in Rows 3–4, numeric column indices `[1]`–`[51]` in Row 5. Data begins at Row 6.
- **Section header & footer rows**: Each State/UT starts with `State: <Name>` and ends with `Total Districts`. Bottom row (Row 1012) is `Source: Crime in India`.
- **Non-geographic / pseudo-district rows**:
  - **Railway & Metro-Rail Police**: `Guntakal Railway`, `Vijayawada Railway`, `GRP`, `W.Rly Ahmedabad` (3 cases), `SRP(Cuttack)` (2 cases), `SRP(Rourkela)` (4 cases), `Indore Railway` (4 cases), `GRP Jodhpur` (2 cases), `GRP Ajmer` (1 case), `Nagpur Railway` (1 case), `Pune Railway` (1 case), `Dhanbad Railway` (1 case), `Haryana GRP` (1 case), `UP GRP` (1 case), `K.Railways`, `Delhi / Metro`, `Rajasthan / Jaipur Metro`, etc.
  - **Special Investigation / State Units**: `CID`, `Crime Branch`, `STF`, `Economic Offences Unit`, `Anti Terrorist Squad`, `Cyber` / `Cyber * Range`, `BIEO`, `RPO`, `SOU`, `EOW`, `SPUWAC`, `Vigilance`, `Irrigation & Power`, `Bureau of Investigation`, `Intelligence Wing`, `NRI Wing`, `Special Task Force`, `Other Units`, etc.
  - **Aggregate Row Instead of Districts**: Puducherry reports `All Districts` = 9 (PCR Act) alongside `Karaikal` = 0.
  - **Urban/Rural & Commissionerate Splits**: Many states split a single revenue district into multiple police units (`Guntur` vs. `Guntur Urban`, `Ernakulam Commr.` vs. `Ernakulam Rural`, `CP Amritsar` vs. `Amritsar Rural`, `Cyberabad Commissionerate` = 179 cases), so mapping to LGD requires a many-to-one crosswalk table (`data/lookups/lgd_district_mapping.csv`).

## 4. Recommended Scope Split
**Split the architecture into two linked tracks — do NOT force a single district-level justice pipeline:**
1. **Track A — State/UT + Metropolitan City Justice Drop-Off Funnel** (from Volume II Chapters `7A`/`7C` and `7B`/`7D` + 34 Metro City Additional Tables):
   - Full end-to-end funnel: `Registered → Chargesheeted → Tried → Convicted / Acquitted / Pending Trial`, including both **case-level** and **person-level** disposal tables.
2. **Track B — District-Level Reported-Atrocity Heatmap** (from Additional Tables `Districtwise Crime against SCs/STs`):
   - Strictly **incidence by crime head** (IPC + PoA Act + PCR Act), normalized via an LGD crosswalk with pseudo-districts **flagged and excluded from choropleth polygons** while **retained in state checksum rollups**.

## 5. Methodological Caveats & Corrected Metric Definitions
- **Reporting Caveat (Registered FIRs Only):** NCRB records **registered FIRs only**, not total real-world incidence. Higher counts in a state or district can reflect more violence **or** better FIR registration, legal awareness, and victim reporting; lower counts can reflect under-reporting or reluctance to register cases under the PoA Act. Every UI view, chart, CSV export, API payload, and LLM reply must display this caveat prominently.
- **Chargesheeting Rate (NCRB Definition):**
  $$\text{Chargesheeting Rate} = \frac{\text{Cases Chargesheeted}}{\text{Total Cases in which Investigation was Completed by Police}} \times 100$$
  *(Do **not** divide by `cases_registered` — that ignores prior-year carry-overs and incorrectly includes cases still pending investigation.)*
- **Conviction Rate (NCRB Definition):**
  $$\text{Conviction Rate} = \frac{\text{Cases Convicted}}{\text{Total Cases in which Trials were Completed}} \times 100$$
  *(Evaluated on completed trials only; it does not reflect pending trial backlogs.)*
- **LGD Code Verification Note:** Always pull district codes from the official Local Government Directory (`lgdirectory.gov.in`). Earlier draft planning notes listed placeholder/incorrect codes (`Hathras = 134`, `Bengaluru Rural = 556`); the official LGD codes are **Hathras = `759`** (Uttar Pradesh) and **Bengaluru Rural = `526`** (Karnataka). `data/lookups/lgd_district_mapping.csv` intentionally leaves codes blank until verified.
