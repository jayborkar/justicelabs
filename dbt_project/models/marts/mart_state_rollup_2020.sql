-- State/UT rollup mart comparing sum(district_cases) against NCRB reported
-- 'Total Districts' across ALL 7 tracked columns.
--
-- Uses FULL OUTER JOIN so that:
--   1. States/UTs present in the benchmark table but missing from district rows
--      are surfaced as 'missing_district_rows' instead of silently dropped.
--   2. States/UTs present in district rows with no benchmark row are surfaced
--      as 'missing_state_benchmark'.
--
-- Methodological caveat: NCRB records registered FIRs only. Higher counts may
-- reflect higher incidence or better FIR registration and victim reporting.

with district_agg as (
    select
        report_year,
        state_ut,
        state_slug,
        count(*) as district_unit_count,
        sum(case when is_pseudo_district then 1 else 0 end) as pseudo_district_count,
        sum(poa_rw_ipc_cases) as sum_poa_rw_ipc,
        sum(murder_cases) as sum_murder,
        sum(rape_cases) as sum_rape,
        sum(poa_only_cases) as sum_poa_only,
        sum(total_poa_cases) as sum_total_poa,
        sum(pcr_act_cases) as sum_pcr_act,
        sum(total_sc_crime_cases) as sum_district_cases
    from {{ ref('mart_district_atrocities_2020') }}
    group by 1, 2, 3
)
select
    coalesce(d.report_year, r.year) as report_year,
    coalesce(d.state_ut, r.state_ut) as state_ut,
    coalesce(d.state_slug, r.state_slug) as state_slug,
    coalesce(d.district_unit_count, 0) as district_unit_count,
    coalesce(d.pseudo_district_count, 0) as pseudo_district_count,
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
    r.reported_col51_total_sc_crimes as state_reported_total,
    d.sum_poa_rw_ipc - r.reported_col3_poa_rw_ipc as diff_col3_poa_rw_ipc,
    d.sum_murder - r.reported_col4_murder as diff_col4_murder,
    d.sum_rape - r.reported_col31_rape as diff_col31_rape,
    d.sum_poa_only - r.reported_col43_poa_only as diff_col43_poa_only,
    d.sum_total_poa - r.reported_col49_total_poa as diff_col49_total_poa,
    d.sum_pcr_act - r.reported_col50_pcr_act as diff_col50_pcr_act,
    d.sum_district_cases - r.reported_col51_total_sc_crimes as variance_cases,
    case
        when d.state_slug is null then 'missing_district_rows'
        when r.state_slug is null then 'missing_state_benchmark'
        when d.sum_poa_rw_ipc = r.reported_col3_poa_rw_ipc
         and d.sum_murder = r.reported_col4_murder
         and d.sum_rape = r.reported_col31_rape
         and d.sum_poa_only = r.reported_col43_poa_only
         and d.sum_total_poa = r.reported_col49_total_poa
         and d.sum_pcr_act = r.reported_col50_pcr_act
         and d.sum_district_cases = r.reported_col51_total_sc_crimes
        then 'matched'
        else 'mismatch'
    end as coverage_status
from district_agg d
full outer join {{ source('raw_ncrb', 'raw_ncrb_sc_state_reported_2020') }} r
    on d.report_year = r.year
   and d.state_slug = r.state_slug
