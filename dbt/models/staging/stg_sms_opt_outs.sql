select user_id, opted_out_ts, opted_out_ts::date as opted_out_date
from {{ source('raw', 'sms_opt_outs') }}
