-- The daily table must add up to the window table for every customer.
with daily as (
    select experiment_id, user_id, sum(topups) as topups, sum(is_dark) as dark_days, sum(revenue) as revenue
    from {{ ref('exp_user_day_metrics') }}
    group by 1, 2
)
select *
from daily d
join {{ ref('exp_user_metrics') }} m using (experiment_id, user_id)
where d.topups <> m.topups or d.dark_days <> m.dark_days or abs(d.revenue - m.revenue) > 0.01
