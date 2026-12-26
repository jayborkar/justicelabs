-- Singular dbt test: fails if ANY State/UT is missing district rows, missing
-- a benchmark row, or mismatches NCRB reported totals on ANY of the 7 tracked
-- columns (Col 3, Col 4, Col 31, Col 43, Col 49, Col 50, Col 51).
select
    report_year,
    state_ut,
    coverage_status,
    diff_col3_poa_rw_ipc,
    diff_col4_murder,
    diff_col31_rape,
    diff_col43_poa_only,
    diff_col49_total_poa,
    diff_col50_pcr_act,
    variance_cases
from {{ ref('mart_state_rollup_2020') }}
where coverage_status <> 'matched'
