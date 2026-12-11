select
    topup_id,
    user_id,
    topup_ts,
    topup_ts::date                                as topup_date,
    channel,
    days_bought,
    amount,
    fee,
    credit_end_before,
    credit_end_after,
    -- on time = paid while the light was still on (credit had not yet run out)
    topup_ts::date <= credit_end_before           as is_on_time
from {{ source('raw', 'topups') }}
