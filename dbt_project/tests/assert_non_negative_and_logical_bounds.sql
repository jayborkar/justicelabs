-- Singular dbt test: verify non-negative counts, logical sub-head bounds
-- (murder & rape are subsets of PoA r/w IPC), and clean non-blank labels.
select
    report_year,
    state_ut,
    district_name,
    poa_rw_ipc_cases,
    murder_cases,
    rape_cases,
    poa_only_cases,
    total_poa_cases,
    pcr_act_cases,
    total_sc_crime_cases
from {{ ref('mart_district_atrocities_2020') }}
where poa_rw_ipc_cases < 0
   or murder_cases < 0
   or rape_cases < 0
   or poa_only_cases < 0
   or total_poa_cases < 0
   or pcr_act_cases < 0
   or total_sc_crime_cases < 0
   or murder_cases > poa_rw_ipc_cases
   or rape_cases > poa_rw_ipc_cases
   or trim(state_ut) = ''
   or trim(district_name) = ''
