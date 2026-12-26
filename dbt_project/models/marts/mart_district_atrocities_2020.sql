-- District-level reported atrocity mart (for heatmap layer; exclude pseudo-districts at map time)
select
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
    (poa_rw_ipc_cases + poa_only_cases) - total_poa_cases as poa_subtotal_diff,
    (total_poa_cases + pcr_act_cases) - total_sc_crime_cases as total_checksum_diff
from {{ ref('stg_ncrb_sc_district_2020') }}
