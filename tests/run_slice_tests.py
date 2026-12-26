#!/usr/bin/env python3
"""
Local end-to-end test runner for the Week 1 NCRB thin vertical slice.

Executes:
  1. Unit tests for ingestion edge cases (Metro regex precedence + LGD merge
     preservation across re-runs).
  2. SQLite-compatible equivalents of the PostgreSQL dbt models and singular
     reconciliation test:
       - stg_ncrb_sc_district_2020
       - mart_district_atrocities_2020
       - mart_state_rollup_2020 (FULL OUTER JOIN, all 7 column diffs)
       - assert_district_sum_equals_state_total (where coverage_status <> 'matched')

against data/processed/justicelabs.db and reports pass/fail counts, coverage
gaps, state variances, and pseudo-district edge cases.
"""

from __future__ import annotations

import csv
import sqlite3
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "processed" / "justicelabs.db"
sys.path.insert(0, str(REPO_ROOT / "src" / "ingestion"))

from ingest_ncrb_sc_2020 import (  # noqa: E402
    LGD_FIELDNAMES,
    REPORTING_CAVEAT,
    classify_police_unit,
    generate_lgd_scaffold,
)


def run_unit_tests() -> int:
    """Verify regex precedence and LGD merge preservation."""
    failures = 0
    print("=== UNIT TESTS: CLASSIFIER & LGD MERGE ===")

    classifier_cases = [
        ("Hyderabad Metro", "telangana", (False, "urban_rural_or_commissionerate")),
        ("Cyberabad Commissionerate", "telangana", (False, "urban_rural_or_commissionerate")),
        ("Kolkata Metro Railway", "west_bengal", (True, "railway_police")),
        ("Metro Rail", "maharashtra", (True, "railway_police")),
        ("Metro", "delhi", (True, "railway_police")),
        ("Jaipur Metro", "rajasthan", (True, "railway_police")),
        ("GRP", "haryana", (True, "railway_police")),
        ("SRP(Cuttack)", "odisha", (True, "railway_police")),
        ("W.Rly Ahmedabad", "gujarat", (True, "railway_police")),
        ("All Districts", "puducherry", (True, "aggregate_row")),
        ("Anantapur", "andhra_pradesh", (False, "standard_district")),
    ]
    for name, state_slug, expected in classifier_cases:
        actual = classify_police_unit(name, state_slug=state_slug)
        if actual != expected:
            failures += 1
            print(f"  [FAIL] classify_police_unit({name!r}, {state_slug!r}) -> {actual} != {expected}")

    if failures == 0:
        print(f"  [PASS] {len(classifier_cases)}/{len(classifier_cases)} police-unit classification checks")

    # Test LGD merge preservation
    with tempfile.TemporaryDirectory() as tmp:
        lgd_file = Path(tmp) / "lgd_test.csv"
        batch1 = [
            {
                "state_ut": "Uttar Pradesh",
                "state_slug": "uttar_pradesh",
                "district_name": "Hathras",
                "district_slug": "hathras",
                "unit_type": "standard_district",
                "is_pseudo_district": 0,
            },
            {
                "state_ut": "Karnataka",
                "state_slug": "karnataka",
                "district_name": "Bengaluru Rural",
                "district_slug": "bengaluru_rural",
                "unit_type": "standard_district",
                "is_pseudo_district": 0,
            },
        ]
        generate_lgd_scaffold(batch1, lgd_file)

        # Simulate manual curation for Hathras
        with lgd_file.open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        for r in rows:
            if r["ncrb_district_slug"] == "hathras":
                r["lgd_state_code"] = "9"
                r["lgd_district_code"] = "759"
                r["lgd_district_name_official"] = "Hathras"
                r["mapping_status"] = "verified"
                r["notes"] = "Verified against lgdirectory.gov.in"
        with lgd_file.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=LGD_FIELDNAMES, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)

        # Re-run with a partial batch containing only Hathras + a new unit
        batch2 = [
            batch1[0],
            {
                "state_ut": "Andhra Pradesh",
                "state_slug": "andhra_pradesh",
                "district_name": "Anantapur",
                "district_slug": "anantapur",
                "unit_type": "standard_district",
                "is_pseudo_district": 0,
            },
        ]
        generate_lgd_scaffold(batch2, lgd_file)

        with lgd_file.open(newline="", encoding="utf-8") as f:
            merged = {
                (r["state_slug"], r["ncrb_district_slug"]): r for r in csv.DictReader(f)
            }

        hathras = merged.get(("uttar_pradesh", "hathras"), {})
        if (
            hathras.get("lgd_district_code") == "759"
            and hathras.get("lgd_state_code") == "9"
            and hathras.get("mapping_status") == "verified"
            and hathras.get("notes") == "Verified against lgdirectory.gov.in"
            and ("karnataka", "bengaluru_rural") in merged
            and ("andhra_pradesh", "anantapur") in merged
        ):
            print("  [PASS] generate_lgd_scaffold() preserves manual LGD edits and absent rows")
        else:
            failures += 1
            print(f"  [FAIL] generate_lgd_scaffold() did not preserve edits: {merged}")

    return failures


def main() -> int:
    failures = run_unit_tests()

    if not DB_PATH.exists():
        print(f"[FAIL] SQLite database not found at {DB_PATH}. Run ingest_ncrb_sc_2020.py first.")
        return 1

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Build SQLite-executable equivalents of the PostgreSQL dbt models
    cur.executescript(
        """
        DROP VIEW IF EXISTS stg_ncrb_sc_district_2020;
        CREATE VIEW stg_ncrb_sc_district_2020 AS
        SELECT
            CAST(year AS INTEGER) AS report_year,
            TRIM(state_ut) AS state_ut,
            state_slug,
            CAST(sl_no AS INTEGER) AS sl_no,
            TRIM(district_name) AS district_name,
            district_slug,
            CAST(is_pseudo_district AS INTEGER) AS is_pseudo_district,
            unit_type,
            CAST(col3_poa_rw_ipc AS INTEGER) AS poa_rw_ipc_cases,
            CAST(col4_murder AS INTEGER) AS murder_cases,
            CAST(col31_rape AS INTEGER) AS rape_cases,
            CAST(col43_poa_only AS INTEGER) AS poa_only_cases,
            CAST(col49_total_poa AS INTEGER) AS total_poa_cases,
            CAST(col50_pcr_act AS INTEGER) AS pcr_act_cases,
            CAST(col51_total_sc_crimes AS INTEGER) AS total_sc_crime_cases,
            source_mode
        FROM raw_ncrb_sc_district_2020;

        DROP TABLE IF EXISTS mart_district_atrocities_2020;
        CREATE TABLE mart_district_atrocities_2020 AS
        SELECT
            report_year,
            state_ut,
            state_slug,
            district_name,
            district_slug,
            unit_type,
            is_pseudo_district,
            poa_rw_ipc_cases,
            murder_cases,
            rape_cases,
            poa_only_cases,
            total_poa_cases,
            pcr_act_cases,
            total_sc_crime_cases,
            (poa_rw_ipc_cases + poa_only_cases) - total_poa_cases AS poa_subtotal_diff,
            (total_poa_cases + pcr_act_cases) - total_sc_crime_cases AS total_checksum_diff
        FROM stg_ncrb_sc_district_2020;

        DROP TABLE IF EXISTS mart_state_rollup_2020;
        CREATE TABLE mart_state_rollup_2020 AS
        WITH district_agg AS (
            SELECT
                report_year,
                state_ut,
                state_slug,
                COUNT(*) AS district_unit_count,
                SUM(CASE WHEN is_pseudo_district = 1 THEN 1 ELSE 0 END) AS pseudo_district_count,
                SUM(poa_rw_ipc_cases) AS sum_poa_rw_ipc,
                SUM(murder_cases) AS sum_murder,
                SUM(rape_cases) AS sum_rape,
                SUM(poa_only_cases) AS sum_poa_only,
                SUM(total_poa_cases) AS sum_total_poa,
                SUM(pcr_act_cases) AS sum_pcr_act,
                SUM(total_sc_crime_cases) AS sum_district_cases
            FROM mart_district_atrocities_2020
            GROUP BY 1, 2, 3
        )
        SELECT
            COALESCE(d.report_year, r.year) AS report_year,
            COALESCE(d.state_ut, r.state_ut) AS state_ut,
            COALESCE(d.state_slug, r.state_slug) AS state_slug,
            COALESCE(d.district_unit_count, 0) AS district_unit_count,
            COALESCE(d.pseudo_district_count, 0) AS pseudo_district_count,
            d.sum_poa_rw_ipc,
            d.sum_murder,
            d.sum_rape,
            d.sum_poa_only,
            d.sum_total_poa,
            d.sum_pcr_act,
            d.sum_district_cases,
            r.reported_col3_poa_rw_ipc,
            r.reported_col4_murder,
            r.reported_col31_rape,
            r.reported_col43_poa_only,
            r.reported_col49_total_poa,
            r.reported_col50_pcr_act,
            r.reported_col51_total_sc_crimes AS state_reported_total,
            d.sum_poa_rw_ipc - r.reported_col3_poa_rw_ipc AS diff_col3_poa_rw_ipc,
            d.sum_murder - r.reported_col4_murder AS diff_col4_murder,
            d.sum_rape - r.reported_col31_rape AS diff_col31_rape,
            d.sum_poa_only - r.reported_col43_poa_only AS diff_col43_poa_only,
            d.sum_total_poa - r.reported_col49_total_poa AS diff_col49_total_poa,
            d.sum_pcr_act - r.reported_col50_pcr_act AS diff_col50_pcr_act,
            d.sum_district_cases - r.reported_col51_total_sc_crimes AS variance_cases,
            CASE
                WHEN d.state_slug IS NULL THEN 'missing_district_rows'
                WHEN r.state_slug IS NULL THEN 'missing_state_benchmark'
                WHEN d.sum_poa_rw_ipc = r.reported_col3_poa_rw_ipc
                 AND d.sum_murder = r.reported_col4_murder
                 AND d.sum_rape = r.reported_col31_rape
                 AND d.sum_poa_only = r.reported_col43_poa_only
                 AND d.sum_total_poa = r.reported_col49_total_poa
                 AND d.sum_pcr_act = r.reported_col50_pcr_act
                 AND d.sum_district_cases = r.reported_col51_total_sc_crimes
                THEN 'matched'
                ELSE 'mismatch'
            END AS coverage_status
        FROM district_agg d
        FULL OUTER JOIN raw_ncrb_sc_state_reported_2020 r
            ON d.report_year = r.year
           AND d.state_slug = r.state_slug;
        """
    )

    total_rows = cur.execute("SELECT COUNT(*) FROM mart_district_atrocities_2020").fetchone()[0]
    rollup_states = cur.execute("SELECT COUNT(*) FROM mart_state_rollup_2020").fetchone()[0]
    benchmark_states = cur.execute("SELECT COUNT(*) FROM raw_ncrb_sc_state_reported_2020").fetchone()[0]
    all_india_sum = cur.execute("SELECT SUM(total_sc_crime_cases) FROM mart_district_atrocities_2020").fetchone()[0]
    source_mode = cur.execute(
        "SELECT DISTINCT source_mode FROM stg_ncrb_sc_district_2020"
    ).fetchone()[0]
    print(f"\n=== DATASET COVERAGE ({source_mode}) ===")
    print(f"District rows loaded : {total_rows}")
    print(f"States/UTs in rollup : {rollup_states} (benchmark table has {benchmark_states} States/UTs)")
    print(f"Total cases summed   : {all_india_sum}")

    # Test 1: Horizontal checksums (Col 3 + Col 43 == Col 49; Col 49 + Col 50 == Col 51)
    bad_poa = cur.execute(
        "SELECT state_ut, district_name, poa_rw_ipc_cases, poa_only_cases, total_poa_cases "
        "FROM mart_district_atrocities_2020 WHERE poa_subtotal_diff <> 0"
    ).fetchall()
    bad_tot = cur.execute(
        "SELECT state_ut, district_name, total_poa_cases, pcr_act_cases, total_sc_crime_cases "
        "FROM mart_district_atrocities_2020 WHERE total_checksum_diff <> 0"
    ).fetchall()

    print(f"\n=== TEST 1: HORIZONTAL ROW CHECKSUMS ===")
    if not bad_poa and not bad_tot:
        print(f"[PASS] {total_rows}/{total_rows} rows satisfy Col3 + Col43 == Col49 AND Col49 + Col50 == Col51")
    else:
        failures += len(bad_poa) + len(bad_tot)
        print(f"[FAIL] poa_subtotal_diff failures: {len(bad_poa)}, total_checksum_diff failures: {len(bad_tot)}")
        for r in bad_poa:
            print("  BAD POA:", dict(r))
        for r in bad_tot:
            print("  BAD TOT:", dict(r))

    # Test 2: Singular dbt test — coverage_status == 'matched' across ALL 7 columns
    print(f"\n=== TEST 2: FULL OUTER JOIN STATE CHECKSUM (ALL 7 COLUMNS) ===")
    state_rows = cur.execute("SELECT * FROM mart_state_rollup_2020 ORDER BY state_ut").fetchall()
    matched_count = 0
    for r in state_rows:
        if r["coverage_status"] == "matched":
            matched_count += 1
            print(
                f"  [PASS] {r['state_ut']:<28} districts={r['district_unit_count']:>2} "
                f"(pseudo={r['pseudo_district_count']:>2})  sum={r['sum_district_cases']:>5} == reported={r['state_reported_total']:>5}"
            )
        else:
            failures += 1
            print(
                f"  [FAIL] {r['state_ut']:<28} status={r['coverage_status']} "
                f"diffs=(c3={r['diff_col3_poa_rw_ipc']}, c4={r['diff_col4_murder']}, "
                f"c31={r['diff_col31_rape']}, c43={r['diff_col43_poa_only']}, "
                f"c49={r['diff_col49_total_poa']}, c50={r['diff_col50_pcr_act']}, "
                f"c51={r['variance_cases']})"
            )

    print(f"\nSummary: {matched_count}/{rollup_states} States/UTs passed ALL 7 column rollups.")

    # Edge-case breakdown
    print(f"\n=== EDGE-CASE & PSEUDO-DISTRICT INVENTORY ===")
    for row in cur.execute(
        """
        SELECT unit_type, is_pseudo_district, COUNT(*) AS cnt,
               SUM(total_sc_crime_cases) AS total_cases
        FROM mart_district_atrocities_2020
        GROUP BY 1, 2
        ORDER BY 2 DESC, 3 DESC
        """
    ):
        print(
            f"  unit_type={row['unit_type']:<32} is_pseudo={row['is_pseudo_district']}  "
            f"rows={row['cnt']:>3}  cases={row['total_cases']:>5}"
        )

    nonzero_pseudo = cur.execute(
        """
        SELECT state_ut, district_name, unit_type, total_sc_crime_cases
        FROM mart_district_atrocities_2020
        WHERE is_pseudo_district = 1 AND total_sc_crime_cases > 0
        ORDER BY total_sc_crime_cases DESC
        """
    ).fetchall()
    print("\nNon-zero pseudo-district units (must be retained for state checksums!):")
    for r in nonzero_pseudo:
        print(f"  - {r['state_ut']} / {r['district_name']} ({r['unit_type']}): {r['total_sc_crime_cases']} cases")

    print(f"\n=== METHODOLOGICAL CAVEAT ===\n{REPORTING_CAVEAT}")

    conn.close()
    print(f"\n=== OVERALL RESULT: {'PASS' if failures == 0 else 'FAIL'} ({failures} failures) ===")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
