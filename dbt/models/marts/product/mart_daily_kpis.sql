-- Daily product health: who is a customer, who uses the app, who pays, who is in the dark.
with days as (
    select range::date as day
    from range(date '{{ var("data_start_date") }}', date '{{ var("data_end_date") }}' + interval 1 day, interval 1 day)
),
customers as (
    select d.day, count(*) as customers
    from days d join {{ ref('stg_users') }} u on u.signup_date <= d.day
    group by d.day
),
app as (
    select session_date as day, count(distinct user_id) as app_dau, count(*) as sessions
    from {{ ref('int_sessions') }} group by 1
),
pay as (
    select topup_date as day, count(*) as topups, sum(amount) as revenue, sum(fee) as fees,
           avg(is_on_time::int) as on_time_topup_rate
    from {{ ref('stg_topups') }} group by 1
),
dark as (
    select d.day, count(*) as customers_dark
    from days d join {{ ref('int_dark_spells') }} s on d.day between s.dark_start and s.dark_end
    group by d.day
)
select
    d.day,
    c.customers,
    coalesce(a.app_dau, 0)                                   as app_dau,
    coalesce(a.sessions, 0)                                  as sessions,
    coalesce(p.topups, 0)                                    as topups,
    coalesce(p.revenue, 0)                                   as revenue,
    coalesce(p.fees, 0)                                      as fees,
    p.on_time_topup_rate,
    coalesce(k.customers_dark, 0)                            as customers_dark,
    coalesce(k.customers_dark, 0) / c.customers              as dark_rate
from days d
join customers c using (day)
left join app a using (day)
left join pay p using (day)
left join dark k using (day)
order by d.day
