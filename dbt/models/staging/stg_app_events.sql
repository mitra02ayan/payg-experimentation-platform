select
    event_id,
    session_id,
    user_id,
    event_ts,
    event_ts::date as event_date,
    event_name,
    app_version
from {{ source('raw', 'app_events') }}
