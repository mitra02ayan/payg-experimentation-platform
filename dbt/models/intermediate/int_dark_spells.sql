/*
  Periods when a customer's light was off. Credit is a running balance: every top-up extends the
  credit end date, so a customer is dark from the day after their credit ends until the day before
  their next top-up, or until the end of the data if they never paid again.
  One row per spell: dark_start and dark_end are both inclusive.
*/
with starting_credit as (
    select
        u.user_id,
        coalesce(o.credit_end_date, u.deposit_credit_end_date) as credit_end_date
    from {{ ref('stg_users') }} u
    left join {{ ref('stg_credit_opening_balances') }} o using (user_id)
),

gaps_before_topups as (
    select
        user_id,
        (credit_end_before + interval 1 day)::date as dark_start,
        (topup_date - interval 1 day)::date        as dark_end
    from {{ ref('stg_topups') }}
    where topup_date > credit_end_before + interval 1 day
),

last_credit as (
    select
        s.user_id,
        greatest(s.credit_end_date, coalesce(max(t.credit_end_after), s.credit_end_date)) as credit_end_date
    from starting_credit s
    left join {{ ref('stg_topups') }} t using (user_id)
    group by s.user_id, s.credit_end_date
),

after_last_credit as (
    select
        user_id,
        (credit_end_date + interval 1 day)::date as dark_start,
        date '{{ var("data_end_date") }}'         as dark_end
    from last_credit
    where credit_end_date < date '{{ var("data_end_date") }}'
)

select user_id, dark_start, dark_end, datediff('day', dark_start, dark_end) + 1 as dark_days
from gaps_before_topups
union all
select user_id, dark_start, dark_end, datediff('day', dark_start, dark_end) + 1
from after_last_credit
