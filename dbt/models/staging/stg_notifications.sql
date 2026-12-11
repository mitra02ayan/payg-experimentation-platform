select notification_id, user_id, sent_ts, sent_ts::date as sent_date, channel, template
from {{ source('raw', 'notifications') }}
