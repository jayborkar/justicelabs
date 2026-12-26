-- PostgreSQL-compatible staging model (also valid in SQLite/DuckDB)
select
    cast(year as integer) as report_year,
    trim(state_ut) as state_ut,
    state_slug,
    cast(sl_no as integer) as sl_no,
    trim(district_name) as district_name,
    district_slug,
    cast(is_pseudo_district as integer) = 1 as is_pseudo_district,
    unit_type,
    cast(col3_poa_rw_ipc as integer) as poa_rw_ipc_cases,
    cast(col4_murder as integer) as murder_cases,
    cast(col31_rape as integer) as rape_cases,
    cast(col43_poa_only as integer) as poa_only_cases,
    cast(col49_total_poa as integer) as total_poa_cases,
    cast(col50_pcr_act as integer) as pcr_act_cases,
    cast(col51_total_sc_crimes as integer) as total_sc_crime_cases,
    source_mode
from {{ source('raw_ncrb', 'raw_ncrb_sc_district_2020') }}
