#!/usr/bin/env python3
"""
Load normalized NCRB 2020 staging CSVs into PostgreSQL (schema: ncrb).

Creates (idempotently) and populates:
  - ncrb.raw_ncrb_sc_district_2020
  - ncrb.raw_ncrb_sc_state_reported_2020
  - ncrb.dataset_metadata

Connection parameters default to local Homebrew PostgreSQL and can be
overridden with standard libpq environment variables:
  PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE, PGSCHEMA
"""

from __future__ import annotations

import argparse
import csv
import getpass
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import psycopg2
from psycopg2.extras import execute_values

REPO_ROOT = Path(__file__).resolve().parents[2]
PROCESSED_DIR = REPO_ROOT / "data" / "processed"
sys.path.insert(0, str(REPO_ROOT / "src" / "ingestion"))

from ingest_ncrb_sc_2020 import REPORTING_CAVEAT  # noqa: E402

DEFAULT_DISTRICT_CSV = PROCESSED_DIR / "stg_ncrb_sc_district_2020.csv"
DEFAULT_STATE_CSV = PROCESSED_DIR / "stg_ncrb_sc_state_reported_2020.csv"


def connect_pg(dbname: str | None = None):
    kwargs: dict[str, object] = {
        "host": os.environ.get("PGHOST", "localhost"),
        "port": int(os.environ.get("PGPORT", "5432")),
        "user": os.environ.get("PGUSER", getpass.getuser()),
        "dbname": dbname or os.environ.get("PGDATABASE", "justicelabs"),
    }
    password = os.environ.get("PGPASSWORD")
    if password is not None:
        kwargs["password"] = password
    return psycopg2.connect(**kwargs)


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_postgres(
    district_csv: Path,
    state_csv: Path,
    schema: str = "ncrb",
) -> None:
    district_rows = read_csv_rows(district_csv)
    state_rows = read_csv_rows(state_csv)
    if not district_rows or not state_rows:
        raise ValueError("Input CSVs must be non-empty before loading PostgreSQL.")

    source_mode = district_rows[0].get("source_mode", "unknown")

    conn = connect_pg()
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(f"CREATE SCHEMA IF NOT EXISTS {schema};")

                cur.execute(
                    f"""
                    CREATE TABLE IF NOT EXISTS {schema}.raw_ncrb_sc_district_2020 (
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
                    );
                    """
                )

                cur.execute(
                    f"""
                    CREATE TABLE IF NOT EXISTS {schema}.raw_ncrb_sc_state_reported_2020 (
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
                    );
                    """
                )

                cur.execute(
                    f"""
                    CREATE TABLE IF NOT EXISTS {schema}.dataset_metadata (
                        dataset_key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    );
                    """
                )

                cur.execute(f"TRUNCATE TABLE {schema}.raw_ncrb_sc_district_2020;")
                cur.execute(f"TRUNCATE TABLE {schema}.raw_ncrb_sc_state_reported_2020;")

                execute_values(
                    cur,
                    f"""
                    INSERT INTO {schema}.raw_ncrb_sc_district_2020 (
                        year, state_ut, state_slug, sl_no, district_name,
                        district_slug, is_pseudo_district, unit_type,
                        col3_poa_rw_ipc, col4_murder, col31_rape,
                        col43_poa_only, col49_total_poa, col50_pcr_act,
                        col51_total_sc_crimes, source_mode
                    ) VALUES %s
                    """,
                    [
                        (
                            int(r["year"]),
                            r["state_ut"],
                            r["state_slug"],
                            int(r["sl_no"]),
                            r["district_name"],
                            r["district_slug"],
                            int(r["is_pseudo_district"]),
                            r["unit_type"],
                            int(r["col3_poa_rw_ipc"]),
                            int(r["col4_murder"]),
                            int(r["col31_rape"]),
                            int(r["col43_poa_only"]),
                            int(r["col49_total_poa"]),
                            int(r["col50_pcr_act"]),
                            int(r["col51_total_sc_crimes"]),
                            r["source_mode"],
                        )
                        for r in district_rows
                    ],
                )

                execute_values(
                    cur,
                    f"""
                    INSERT INTO {schema}.raw_ncrb_sc_state_reported_2020 (
                        year, state_ut, state_slug,
                        reported_col3_poa_rw_ipc, reported_col4_murder,
                        reported_col31_rape, reported_col43_poa_only,
                        reported_col49_total_poa, reported_col50_pcr_act,
                        reported_col51_total_sc_crimes
                    ) VALUES %s
                    """,
                    [
                        (
                            int(r["year"]),
                            r["state_ut"],
                            r["state_slug"],
                            int(r["reported_col3_poa_rw_ipc"]),
                            int(r["reported_col4_murder"]),
                            int(r["reported_col31_rape"]),
                            int(r["reported_col43_poa_only"]),
                            int(r["reported_col49_total_poa"]),
                            int(r["reported_col50_pcr_act"]),
                            int(r["reported_col51_total_sc_crimes"]),
                        )
                        for r in state_rows
                    ],
                )

                loaded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                for key, val in [
                    ("report_year", "2020"),
                    ("source_mode", source_mode),
                    ("reporting_caveat", REPORTING_CAVEAT),
                    ("loaded_at_utc", loaded_at),
                ]:
                    cur.execute(
                        f"""
                        INSERT INTO {schema}.dataset_metadata (dataset_key, value)
                        VALUES (%s, %s)
                        ON CONFLICT (dataset_key) DO UPDATE SET value = EXCLUDED.value;
                        """,
                        (key, val),
                    )

                cur.execute(
                    f"SELECT COUNT(*), COUNT(DISTINCT state_slug), SUM(col51_total_sc_crimes) "
                    f"FROM {schema}.raw_ncrb_sc_district_2020;"
                )
                d_cnt, d_states, d_sum = cur.fetchone()
                cur.execute(
                    f"SELECT COUNT(*), SUM(reported_col51_total_sc_crimes) "
                    f"FROM {schema}.raw_ncrb_sc_state_reported_2020;"
                )
                s_cnt, s_sum = cur.fetchone()

                print(
                    f"[OK] Loaded {d_cnt} district rows across {d_states} States/UTs "
                    f"(sum={d_sum}) into {schema}.raw_ncrb_sc_district_2020"
                )
                print(
                    f"[OK] Loaded {s_cnt} benchmark rows (sum={s_sum}) "
                    f"into {schema}.raw_ncrb_sc_state_reported_2020"
                )
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Load normalized NCRB 2020 CSVs into PostgreSQL"
    )
    parser.add_argument("--district-csv", type=Path, default=DEFAULT_DISTRICT_CSV)
    parser.add_argument("--state-csv", type=Path, default=DEFAULT_STATE_CSV)
    parser.add_argument("--schema", default=os.environ.get("PGSCHEMA", "ncrb"))
    args = parser.parse_args()
    load_postgres(args.district_csv, args.state_csv, schema=args.schema)


if __name__ == "__main__":
    main()
