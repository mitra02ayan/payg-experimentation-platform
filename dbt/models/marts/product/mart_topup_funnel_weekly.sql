-- Weekly in-app top-up funnel: open app -> view balance -> start top-up -> payment succeeds.
select
    date_trunc('week', session_date)::date                               as week_start,
    count(*)                                                             as sessions,
    count(*) filter (where viewed_balance)                               as viewed_balance,
    count(*) filter (where started_topup)                                as started_topup,
    count(*) filter (where completed_topup)                              as completed_topup,
    count(*) filter (where viewed_balance) / count(*)                    as view_rate,
    count(*) filter (where started_topup) / count(*)                     as start_rate,
    count(*) filter (where completed_topup)
        / nullif(count(*) filter (where started_topup), 0)               as payment_success_rate
from {{ ref('int_sessions') }}
group by 1
order by 1
