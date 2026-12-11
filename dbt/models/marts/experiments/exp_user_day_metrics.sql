/*
  One row per experiment x assigned customer x day of the experiment. Used to replay an experiment
  day by day: daily monitoring, the peeking problem, sequential tests and novelty effects.
*/
with assigned as (
    select a.experiment_id, a.user_id, a.variant, e.start_date::date as start_date, e.end_date::date as end_date
    from {{ ref('stg_experiment_assignments') }} a
    join {{ ref('experiments') }} e using (experiment_id)
),
grid as (
    select a.*, d.range::date as day, datediff('day', a.start_date, d.range::date) + 1 as day_number
    from assigned a,
         range(a.start_date, a.end_date + interval 1 day, interval 1 day) d
),
daily_topups as (
    select user_id, topup_date as day, count(*) as topups, count(*) filter (where is_on_time) as on_time_topups,
           sum(amount) as revenue, sum(fee) as fees
    from {{ ref('stg_topups') }} group by 1, 2
),
daily_upgrades as (
    select distinct user_id, upgrade_date as day from {{ ref('stg_upgrades') }}
)
select
    g.experiment_id, g.user_id, g.variant, g.day, g.day_number,
    coalesce(t.topups, 0)          as topups,
    coalesce(t.on_time_topups, 0)  as on_time_topups,
    coalesce(t.revenue, 0)         as revenue,
    coalesce(t.fees, 0)            as fees,
    exists (select 1 from {{ ref('int_dark_spells') }} s
            where s.user_id = g.user_id and g.day between s.dark_start and s.dark_end)::int as is_dark,
    (u.user_id is not null)::int   as upgraded
from grid g
left join daily_topups t on t.user_id = g.user_id and t.day = g.day
left join daily_upgrades u on u.user_id = g.user_id and u.day = g.day
