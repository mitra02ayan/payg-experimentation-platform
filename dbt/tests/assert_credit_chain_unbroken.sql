-- Every top-up starts from where the previous one left off: a broken chain would mean lost or duplicated payments.
with ordered as (
    select
        t.user_id, t.topup_id, t.credit_end_before,
        lag(t.credit_end_after) over (partition by t.user_id order by t.topup_ts) as previous_end,
        coalesce(o.credit_end_date, u.deposit_credit_end_date)                     as starting_end
    from {{ ref('stg_topups') }} t
    join {{ ref('stg_users') }} u using (user_id)
    left join {{ ref('stg_credit_opening_balances') }} o using (user_id)
)
select * from ordered
where credit_end_before <> coalesce(previous_end, starting_end)
