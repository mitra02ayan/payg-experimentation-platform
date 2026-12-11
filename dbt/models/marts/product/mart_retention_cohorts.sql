/*
  App retention for customers who signed up during the data window, by signup week.
  A customer is retained in week N if they opened the app between day 7N and day 7N+6 after signup.
  Only weeks that are fully observed are reported.
*/
with new_customers as (
    select user_id, signup_date, date_trunc('week', signup_date)::date as cohort_week
    from {{ ref('stg_users') }}
    where is_new_customer
),
opens as (
    select distinct s.user_id, datediff('day', n.signup_date, s.session_date) // 7 as week_n
    from {{ ref('int_sessions') }} s
    join new_customers n using (user_id)
    where s.session_date >= n.signup_date
),
weeks as (select range as week_n from range(0, 13))
select
    n.cohort_week,
    w.week_n,
    count(distinct n.user_id)                                         as cohort_size,
    count(distinct o.user_id)                                         as retained_users,
    count(distinct o.user_id) / count(distinct n.user_id)             as retention_rate
from new_customers n
cross join weeks w
left join opens o on o.user_id = n.user_id and o.week_n = w.week_n
where n.signup_date + to_days(cast(7 * w.week_n + 6 as integer)) <= date '{{ var("data_end_date") }}'
group by 1, 2
order by 1, 2
