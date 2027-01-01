-- Singular dbt test: verify LGD crosswalk seed has no duplicate
-- (state_slug, ncrb_district_slug) keys and matches every district unit row.
with seed_dups as (
    select
        state_slug,
        ncrb_district_slug,
        count(*) as cnt
    from {{ ref('lgd_district_mapping') }}
    group by 1, 2
    having count(*) > 1
),
missing_from_seed as (
    select
        d.state_slug,
        d.district_slug as ncrb_district_slug,
        0 as cnt
    from {{ ref('stg_ncrb_sc_district_2020') }} d
    left join {{ ref('lgd_district_mapping') }} l
        on d.state_slug = l.state_slug
       and d.district_slug = l.ncrb_district_slug
    where l.ncrb_district_slug is null
)
select * from seed_dups
union all
select * from missing_from_seed
