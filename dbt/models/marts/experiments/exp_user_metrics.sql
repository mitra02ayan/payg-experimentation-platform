/*
  One row per experiment x assigned customer: every metric the analysis needs, measured in the
  experiment window, plus the same metrics in the pre-period (the 28 days before start) for CUPED.
  Ratio metrics are kept as numerator and denominator so the analysis can apply the delta method.
*/
with exps as (
    select
        experiment_id,
        start_date::date                                                        as start_date,
        end_date::date                                                          as end_date,
        (start_date::date - to_days({{ var('pre_period_days') }}))::date        as pre_start,
        (start_date::date - interval 1 day)::date                               as pre_end
    from {{ ref('experiments') }}
),

assigned as (
    select a.experiment_id, a.user_id, a.variant, e.start_date, e.end_date, e.pre_start, e.pre_end
    from {{ ref('stg_experiment_assignments') }} a
    join exps e using (experiment_id)
),

payments as (
    select
        a.experiment_id, a.user_id,
        count(t.topup_id) filter (where t.topup_date between a.start_date and a.end_date)                     as topups,
        count(t.topup_id) filter (where t.topup_date between a.start_date and a.end_date and t.is_on_time)    as on_time_topups,
        coalesce(sum(t.amount) filter (where t.topup_date between a.start_date and a.end_date), 0)            as revenue,
        coalesce(sum(t.fee) filter (where t.topup_date between a.start_date and a.end_date), 0)               as fees,
        count(t.topup_id) filter (where t.topup_date between a.pre_start and a.pre_end)                       as pre_topups,
        count(t.topup_id) filter (where t.topup_date between a.pre_start and a.pre_end and t.is_on_time)      as pre_on_time_topups,
        coalesce(sum(t.amount) filter (where t.topup_date between a.pre_start and a.pre_end), 0)              as pre_revenue,
        coalesce(sum(t.fee) filter (where t.topup_date between a.pre_start and a.pre_end), 0)                 as pre_fees
    from assigned a
    left join {{ ref('stg_topups') }} t
      on t.user_id = a.user_id and t.topup_date between a.pre_start and a.end_date
    group by 1, 2
),

dark as (
    select
        a.experiment_id, a.user_id,
        -- DuckDB's greatest/least skip NULLs, so customers with no spells must be excluded explicitly
        coalesce(sum(greatest(0, datediff('day', greatest(s.dark_start, a.start_date), least(s.dark_end, a.end_date)) + 1)) filter (where s.user_id is not null), 0) as dark_days,
        coalesce(sum(greatest(0, datediff('day', greatest(s.dark_start, a.pre_start), least(s.dark_end, a.pre_end)) + 1)) filter (where s.user_id is not null), 0)   as pre_dark_days
    from assigned a
    left join {{ ref('int_dark_spells') }} s
      on s.user_id = a.user_id and s.dark_end >= a.pre_start and s.dark_start <= a.end_date
    group by 1, 2
),

upgrades as (
    select a.experiment_id, a.user_id, count(*) > 0 as upgraded
    from assigned a
    join {{ ref('stg_upgrades') }} u on u.user_id = a.user_id and u.upgrade_date between a.start_date and a.end_date
    group by 1, 2
),

opt_outs as (
    select a.experiment_id, a.user_id, count(*) > 0 as opted_out
    from assigned a
    join {{ ref('stg_sms_opt_outs') }} o on o.user_id = a.user_id and o.opted_out_date between a.start_date and a.end_date
    group by 1, 2
),

sessions as (
    select
        a.experiment_id, a.user_id,
        count(*) filter (where s.session_date between a.start_date and a.end_date) as sessions,
        count(*) filter (where s.session_date between a.pre_start and a.pre_end)   as pre_sessions
    from assigned a
    join {{ ref('int_sessions') }} s on s.user_id = a.user_id and s.session_date between a.pre_start and a.end_date
    group by 1, 2
)

select
    a.experiment_id,
    a.user_id,
    a.variant,
    u.app_version,
    u.region,
    u.is_new_customer,
    p.topups,
    p.on_time_topups,
    p.revenue,
    p.fees,
    d.dark_days,
    coalesce(g.upgraded, false)::int     as upgraded,
    coalesce(o.opted_out, false)::int    as opted_out,
    coalesce(s.sessions, 0)              as sessions,
    p.pre_topups,
    p.pre_on_time_topups,
    p.pre_revenue,
    p.pre_fees,
    d.pre_dark_days,
    coalesce(s.pre_sessions, 0)          as pre_sessions
from assigned a
join {{ ref('stg_users') }} u using (user_id)
join payments p using (experiment_id, user_id)
join dark d using (experiment_id, user_id)
left join upgrades g using (experiment_id, user_id)
left join opt_outs o using (experiment_id, user_id)
left join sessions s using (experiment_id, user_id)
