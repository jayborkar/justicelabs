#!/usr/bin/env python3
"""
Ingest NCRB 2020 District-wise Crimes against Scheduled Castes (SCs).

Supports two input modes:
  1. Native NCRB Excel workbook (.xlsx) — parses all 52 columns (Rows 6+),
     detecting "State: <name>" section headers, "Total Districts" footer rows,
     blank/hyphen cells, and pseudo-district police units. Uses openpyxl when
     available, with a zero-dependency stdlib XML fallback.
  2. Verified CSV extract (.csv) — used for offline validation when the raw
     .xlsx workbook has not yet been placed in data/raw/.

Methodological caveat:
  NCRB records FIRs *registered* by police only. Higher counts can reflect
  greater incidence OR better FIR registration/victim reporting. Do not present
  these counts as a complete measure of actual atrocity prevalence without
  surfacing this caveat.

Outputs normalized CSVs and a local SQLite database (mirroring the target
PostgreSQL staging schema) into data/processed/.
"""

from __future__ import annotations

import argparse
import csv
import re
import sqlite3
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "raw"
LOOKUP_DIR = REPO_ROOT / "data" / "lookups"
PROCESSED_DIR = REPO_ROOT / "data" / "processed"

DEFAULT_XLSX = RAW_DIR / "1653890589_Districtwise Crime against SCs_2020.xlsx"
DEFAULT_EXTRACT_CSV = RAW_DIR / "ncrb_districtwise_sc_2020_audit_extract.csv"
DEFAULT_BENCHMARK_CSV = RAW_DIR / "ncrb_sc_2020_state_totals_benchmark.csv"
DEFAULT_LGD_CSV = LOOKUP_DIR / "lgd_district_mapping.csv"
DEFAULT_SQLITE_DB = PROCESSED_DIR / "justicelabs.db"

REPORTING_CAVEAT = (
    "NCRB records registered FIRs only. Higher counts may reflect higher "
    "incidence or better FIR registration and victim reporting; lower counts "
    "may reflect under-reporting."
)

# Exact (state_slug, district_slug) pairs that NCRB labels using "Metro" for
# Metro Rail Police units (distinct from urban/commissionerate units).
EXPLICIT_METRO_RAIL_UNITS: frozenset[tuple[str, str]] = frozenset(
    {
        ("delhi", "metro"),
        ("rajasthan", "jaipur_metro"),
    }
)

PSEUDO_DISTRICT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("aggregate_row", re.compile(r"^all\s+districts$", re.I)),
    (
        "railway_police",
        re.compile(
            r"\b(grp|railways?|srp|rly|w\.rly|k\.railways|metro\s+rail(?:way)?)\b",
            re.I,
        ),
    ),
    (
        "special_unit",
        re.compile(
            r"\b(cid|crime\s+branch|stf|special\s+task\s+force|eow|economic\s+offences|"
            r"anti\s+terrorist\s+squad|cyber|bieo|rpo|sou|scrb|sog|ssb|spl\s+cell|"
            r"spuwac|vigilance|narcotic|intelligence\s+wing|nri\s+wing|"
            r"bureau\s+of\s+investigation|irrigation\s*&\s*power|igi\s+airport|"
            r"other\s+units|crime\s+jammu|crime\s+srinagar|jaipur\s+crime)\b",
            re.I,
        ),
    ),
]

URBAN_COMMR_PATTERN = re.compile(
    r"\b(commr\.?|commissionerate|cp\s|dcp\s|pc$|city$|urban$|rural$)\b",
    re.I,
)

LGD_FIELDNAMES = [
    "state_ut",
    "state_slug",
    "ncrb_district_name",
    "ncrb_district_slug",
    "unit_type",
    "is_pseudo_district",
    "lgd_state_code",
    "lgd_district_code",
    "lgd_district_name_official",
    "mapping_status",
    "notes",
]

MANUAL_LGD_FIELDS = (
    "lgd_state_code",
    "lgd_district_code",
    "lgd_district_name_official",
)


def clean_int(val: Any) -> int:
    """Coerce NCRB cell values (blank, '-', None, numeric string) to integer."""
    if val is None:
        return 0
    s = str(val).strip()
    if s in ("", "-", "–", "NA", "N/A", "Nil", "nil"):
        return 0
    try:
        return int(float(s.replace(",", "")))
    except ValueError as exc:
        raise ValueError(f"Cannot convert NCRB cell value {val!r} to int") from exc


def normalize_name(name: str) -> str:
    """Produce a deterministic lowercase slug key for joining to LGD lookups."""
    s = name.strip().lower()
    s = re.sub(r"[^a-z0-9]+", "_", s)
    return s.strip("_")


def classify_police_unit(
    district_name: str, state_slug: str | None = None
) -> tuple[bool, str]:
    """Flag pseudo-districts (railway/CID/STF/cyber/aggregate) vs. mapped police units.

    Metro-rail handling avoids a bare ``\\bmetro\\b`` regex collision with urban
    commissionerate names containing "Metro": only explicit rail phrasing
    (e.g. "Metro Rail", "Metro Railway") or verified NCRB metro-rail units
    (``EXPLICIT_METRO_RAIL_UNITS``) are tagged as ``railway_police``.
    """
    name = district_name.strip()
    norm_district = normalize_name(name)
    norm_state = normalize_name(state_slug) if state_slug else ""

    if (norm_state, norm_district) in EXPLICIT_METRO_RAIL_UNITS:
        return True, "railway_police"

    for unit_type, pattern in PSEUDO_DISTRICT_PATTERNS:
        if pattern.search(name):
            return True, unit_type

    if URBAN_COMMR_PATTERN.search(name) or re.search(r"\bmetro\b", name, re.I):
        return False, "urban_rural_or_commissionerate"

    return False, "standard_district"


def _col_ref_to_idx(ref: str) -> int:
    col = "".join(ch for ch in ref if ch.isalpha()).upper()
    idx = 0
    for ch in col:
        idx = idx * 26 + (ord(ch) - 64)
    return idx - 1


def _iter_xlsx_rows_stdlib(xlsx_path: Path, min_row: int = 6) -> list[list[Any]]:
    """Read Sheet1 rows from an .xlsx archive using only the Python stdlib."""
    ns_uri = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ns = {"s": ns_uri}
    t_tag = f"{{{ns_uri}}}t"

    with zipfile.ZipFile(xlsx_path) as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall("s:si", ns):
                shared_strings.append("".join(t.text or "" for t in si.iter(t_tag)))

        sheet_root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        parsed_rows: list[list[Any]] = []
        for row_el in sheet_root.findall(".//s:sheetData/s:row", ns):
            row_num = int(row_el.attrib.get("r", "0"))
            if row_num < min_row:
                continue
            vals: dict[int, Any] = {}
            max_idx = 50
            for cell in row_el.findall("s:c", ns):
                ref = cell.attrib.get("r", "")
                if not ref:
                    continue
                idx = _col_ref_to_idx(ref)
                max_idx = max(max_idx, idx)
                cell_type = cell.attrib.get("t")
                v_el = cell.find("s:v", ns)
                is_el = cell.find("s:is", ns)
                if cell_type == "s" and v_el is not None and v_el.text is not None:
                    vals[idx] = shared_strings[int(v_el.text)]
                elif cell_type == "inlineStr" and is_el is not None:
                    vals[idx] = "".join(t.text or "" for t in is_el.iter(t_tag))
                elif v_el is not None:
                    vals[idx] = v_el.text
            if vals:
                parsed_rows.append([vals.get(i) for i in range(max_idx + 1)])
        return parsed_rows


def _iter_xlsx_rows(xlsx_path: Path, min_row: int = 6) -> list[list[Any]]:
    try:
        import openpyxl  # type: ignore[import-not-found]
    except ImportError:
        return _iter_xlsx_rows_stdlib(xlsx_path, min_row=min_row)

    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    ws = wb.worksheets[0]
    return [list(row) for row in ws.iter_rows(min_row=min_row, values_only=True)]


def parse_xlsx(xlsx_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse native NCRB 2020 52-column Excel workbook (Sheet1)."""
    district_rows: list[dict[str, Any]] = []
    state_totals: list[dict[str, Any]] = []
    current_state: str | None = None

    for row in _iter_xlsx_rows(xlsx_path, min_row=6):
        if not row or all(c is None or str(c).strip() == "" for c in row):
            continue

        col_a = str(row[0]).strip() if row[0] is not None else ""
        col_b = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""

        if col_a.lower().startswith("source:"):
            break

        if col_a.lower().startswith("state:"):
            current_state = col_a.split(":", 1)[1].strip()
            continue

        if current_state is None:
            continue

        state_slug = normalize_name(current_state)

        # NCRB columns are 1-indexed in Row 5:
        # [1]=S.No (idx 0), [2]=District (idx 1), [3]=PoA r/w IPC (idx 2),
        # [4]=Murder (idx 3), [31]=Rape (idx 30), [43]=PoA Only (idx 42),
        # [49]=Total PoA (idx 48), [50]=PCR Act (idx 49), [51]=Total SC Crime (idx 50)
        if col_a.lower() == "total districts" or col_b.lower() == "total districts":
            state_totals.append(
                {
                    "year": 2020,
                    "state_ut": current_state,
                    "state_slug": state_slug,
                    "reported_col3_poa_rw_ipc": clean_int(row[2]),
                    "reported_col4_murder": clean_int(row[3]),
                    "reported_col31_rape": clean_int(row[30]),
                    "reported_col43_poa_only": clean_int(row[42]),
                    "reported_col49_total_poa": clean_int(row[48]),
                    "reported_col50_pcr_act": clean_int(row[49]),
                    "reported_col51_total_sc_crimes": clean_int(row[50]),
                }
            )
            continue

        if not col_b:
            continue

        is_pseudo, unit_type = classify_police_unit(col_b, state_slug=state_slug)
        district_rows.append(
            {
                "year": 2020,
                "state_ut": current_state,
                "state_slug": state_slug,
                "sl_no": clean_int(col_a),
                "district_name": col_b,
                "district_slug": normalize_name(col_b),
                "is_pseudo_district": int(is_pseudo),
                "unit_type": unit_type,
                "col3_poa_rw_ipc": clean_int(row[2]),
                "col4_murder": clean_int(row[3]),
                "col31_rape": clean_int(row[30]),
                "col43_poa_only": clean_int(row[42]),
                "col49_total_poa": clean_int(row[48]),
                "col50_pcr_act": clean_int(row[49]),
                "col51_total_sc_crimes": clean_int(row[50]),
                "source_mode": "xlsx",
            }
        )

    return district_rows, state_totals


def parse_csv_extract(
    extract_csv: Path, benchmark_csv: Path
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse verified CSV extract + 36-state benchmark CSV."""
    district_rows: list[dict[str, Any]] = []
    with extract_csv.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            district_name = r["district_name"].strip()
            state_ut = r["state_ut"].strip()
            state_slug = normalize_name(state_ut)
            is_pseudo, unit_type = classify_police_unit(
                district_name, state_slug=state_slug
            )
            district_rows.append(
                {
                    "year": 2020,
                    "state_ut": state_ut,
                    "state_slug": state_slug,
                    "sl_no": clean_int(r["sl_no"]),
                    "district_name": district_name,
                    "district_slug": normalize_name(district_name),
                    "is_pseudo_district": int(is_pseudo),
                    "unit_type": unit_type,
                    "col3_poa_rw_ipc": clean_int(r["col3_poa_rw_ipc"]),
                    "col4_murder": clean_int(r["col4_murder"]),
                    "col31_rape": clean_int(r["col31_rape"]),
                    "col43_poa_only": clean_int(r["col43_poa_only"]),
                    "col49_total_poa": clean_int(r["col49_total_poa"]),
                    "col50_pcr_act": clean_int(r["col50_pcr_act"]),
                    "col51_total_sc_crimes": clean_int(r["col51_total_sc_crimes"]),
                    "source_mode": "verified_csv_extract",
                }
            )

    state_totals: list[dict[str, Any]] = []
    with benchmark_csv.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            state_ut = r["state_ut"].strip()
            state_totals.append(
                {
                    "year": 2020,
                    "state_ut": state_ut,
                    "state_slug": normalize_name(state_ut),
                    "reported_col3_poa_rw_ipc": clean_int(r["reported_col3_poa_rw_ipc"]),
                    "reported_col4_murder": clean_int(r["reported_col4_murder"]),
                    "reported_col31_rape": clean_int(r["reported_col31_rape"]),
                    "reported_col43_poa_only": clean_int(r["reported_col43_poa_only"]),
                    "reported_col49_total_poa": clean_int(r["reported_col49_total_poa"]),
                    "reported_col50_pcr_act": clean_int(r["reported_col50_pcr_act"]),
                    "reported_col51_total_sc_crimes": clean_int(
                        r["reported_col51_total_sc_crimes"]
                    ),
                }
            )

    return district_rows, state_totals


def write_csv(
    path: Path, rows: list[dict[str, Any]], fieldnames: list[str] | None = None
) -> None:
    if not rows and not fieldnames:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = fieldnames or list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def generate_lgd_scaffold(district_rows: list[dict[str, Any]], lgd_path: Path) -> None:
    """Merge/append LGD district mapping rows while preserving manual edits.

    Keyed by ``(state_slug, ncrb_district_slug)``. Any manually populated
    ``lgd_state_code``, ``lgd_district_code``, ``lgd_district_name_official``,
    custom ``mapping_status``, or custom ``notes`` are preserved across re-runs.
    Existing rows absent from the current input batch are also kept so running
    on a partial CSV extract never deletes curated entries for other states.
    """
    existing: dict[tuple[str, str], dict[str, str]] = {}
    if lgd_path.exists():
        with lgd_path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                key = (
                    (row.get("state_slug") or "").strip(),
                    (row.get("ncrb_district_slug") or "").strip(),
                )
                if key[0] and key[1]:
                    existing[key] = {
                        col: (row.get(col) or "").strip() for col in LGD_FIELDNAMES
                    }

    merged: dict[tuple[str, str], dict[str, Any]] = dict(existing)

    default_pseudo_note = (
        "Exclude from district choropleth; include in state rollup checksum"
    )
    default_std_note = "Populate official LGD code from lgdirectory.gov.in"

    for r in district_rows:
        key = (r["state_slug"], r["district_slug"])
        default_status = (
            "non_geographic_unit" if r["is_pseudo_district"] else "pending_lgd_join"
        )
        default_note = default_pseudo_note if r["is_pseudo_district"] else default_std_note

        prev = existing.get(key)
        if prev is None:
            merged[key] = {
                "state_ut": r["state_ut"],
                "state_slug": r["state_slug"],
                "ncrb_district_name": r["district_name"],
                "ncrb_district_slug": r["district_slug"],
                "unit_type": r["unit_type"],
                "is_pseudo_district": r["is_pseudo_district"],
                "lgd_state_code": "",
                "lgd_district_code": "",
                "lgd_district_name_official": "",
                "mapping_status": default_status,
                "notes": default_note,
            }
            continue

        has_manual_lgd = any(prev.get(col, "") for col in MANUAL_LGD_FIELDS)
        prev_status = prev.get("mapping_status", "")
        prev_note = prev.get("notes", "")

        # Keep custom statuses (e.g. "mapped", "verified", "needs_review"),
        # and promote automatically if a user filled an LGD code but left status default.
        if prev_status in ("", "pending_lgd_join", "non_geographic_unit"):
            new_status = prev_status if has_manual_lgd and prev_status else default_status
        else:
            new_status = prev_status

        if prev_note in ("", default_pseudo_note, default_std_note):
            new_note = default_note
        else:
            new_note = prev_note

        merged[key] = {
            "state_ut": r["state_ut"],
            "state_slug": r["state_slug"],
            "ncrb_district_name": r["district_name"],
            "ncrb_district_slug": r["district_slug"],
            "unit_type": r["unit_type"],
            "is_pseudo_district": r["is_pseudo_district"],
            "lgd_state_code": prev.get("lgd_state_code", ""),
            "lgd_district_code": prev.get("lgd_district_code", ""),
            "lgd_district_name_official": prev.get("lgd_district_name_official", ""),
            "mapping_status": new_status,
            "notes": new_note,
        }

    rows_out = [merged[k] for k in sorted(merged.keys())]
    write_csv(lgd_path, rows_out, fieldnames=LGD_FIELDNAMES)


def load_sqlite(
    db_path: Path,
    district_rows: list[dict[str, Any]],
    state_totals: list[dict[str, Any]],
) -> None:
    """Load raw staging tables into SQLite for local end-to-end dbt-equivalent validation."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    cur.execute(
        """
        CREATE TABLE raw_ncrb_sc_district_2020 (
            year INTEGER NOT NULL,
            state_ut TEXT NOT NULL,
            state_slug TEXT NOT NULL,
            sl_no INTEGER NOT NULL,
            district_name TEXT NOT NULL,
            district_slug TEXT NOT NULL,
            is_pseudo_district INTEGER NOT NULL,
            unit_type TEXT NOT NULL,
            col3_poa_rw_ipc INTEGER NOT NULL,
            col4_murder INTEGER NOT NULL,
            col31_rape INTEGER NOT NULL,
            col43_poa_only INTEGER NOT NULL,
            col49_total_poa INTEGER NOT NULL,
            col50_pcr_act INTEGER NOT NULL,
            col51_total_sc_crimes INTEGER NOT NULL,
            source_mode TEXT NOT NULL,
            PRIMARY KEY (year, state_slug, district_slug)
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE raw_ncrb_sc_state_reported_2020 (
            year INTEGER NOT NULL,
            state_ut TEXT NOT NULL,
            state_slug TEXT NOT NULL,
            reported_col3_poa_rw_ipc INTEGER NOT NULL,
            reported_col4_murder INTEGER NOT NULL,
            reported_col31_rape INTEGER NOT NULL,
            reported_col43_poa_only INTEGER NOT NULL,
            reported_col49_total_poa INTEGER NOT NULL,
            reported_col50_pcr_act INTEGER NOT NULL,
            reported_col51_total_sc_crimes INTEGER NOT NULL,
            PRIMARY KEY (year, state_slug)
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE dataset_metadata (
            dataset_key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )

    cur.executemany(
        """
        INSERT INTO raw_ncrb_sc_district_2020 VALUES (
            :year, :state_ut, :state_slug, :sl_no, :district_name, :district_slug,
            :is_pseudo_district, :unit_type, :col3_poa_rw_ipc, :col4_murder,
            :col31_rape, :col43_poa_only, :col49_total_poa, :col50_pcr_act,
            :col51_total_sc_crimes, :source_mode
        )
        """,
        district_rows,
    )

    cur.executemany(
        """
        INSERT INTO raw_ncrb_sc_state_reported_2020 VALUES (
            :year, :state_ut, :state_slug, :reported_col3_poa_rw_ipc,
            :reported_col4_murder, :reported_col31_rape, :reported_col43_poa_only,
            :reported_col49_total_poa, :reported_col50_pcr_act,
            :reported_col51_total_sc_crimes
        )
        """,
        state_totals,
    )

    cur.executemany(
        "INSERT INTO dataset_metadata VALUES (?, ?)",
        [
            ("source_mode", district_rows[0]["source_mode"] if district_rows else "unknown"),
            ("reporting_caveat", REPORTING_CAVEAT),
        ],
    )

    conn.commit()
    conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest NCRB 2020 District-wise SC data")
    parser.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX)
    parser.add_argument("--extract-csv", type=Path, default=DEFAULT_EXTRACT_CSV)
    parser.add_argument("--benchmark-csv", type=Path, default=DEFAULT_BENCHMARK_CSV)
    parser.add_argument("--lgd-out", type=Path, default=DEFAULT_LGD_CSV)
    parser.add_argument("--db-out", type=Path, default=DEFAULT_SQLITE_DB)
    args = parser.parse_args()

    if args.xlsx.exists():
        print(f"[INFO] Parsing native Excel workbook: {args.xlsx}")
        district_rows, state_totals = parse_xlsx(args.xlsx)
    else:
        print(
            f"[INFO] Native .xlsx not found ({args.xlsx.name}); using verified CSV extract."
        )
        district_rows, state_totals = parse_csv_extract(
            args.extract_csv, args.benchmark_csv
        )

    write_csv(PROCESSED_DIR / "stg_ncrb_sc_district_2020.csv", district_rows)
    write_csv(PROCESSED_DIR / "stg_ncrb_sc_state_reported_2020.csv", state_totals)
    generate_lgd_scaffold(district_rows, args.lgd_out)
    load_sqlite(args.db_out, district_rows, state_totals)

    print(
        f"[OK] Loaded {len(district_rows)} district rows across "
        f"{len({r['state_ut'] for r in district_rows})} States/UTs into {args.db_out}"
    )
    print(f"[OK] Loaded {len(state_totals)} State/UT reported benchmark totals.")
    print(f"[OK] Merged LGD mapping scaffold (preserving manual edits): {args.lgd_out}")
    print(f"[CAVEAT] {REPORTING_CAVEAT}")


if __name__ == "__main__":
    main()
