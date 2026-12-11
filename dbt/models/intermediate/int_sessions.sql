-- One row per app session, with the funnel steps reached in that session.
select
    session_id,
    any_value(user_id)                                         as user_id,
    any_value(app_version)                                     as app_version,
    min(event_ts)                                              as session_start,
    min(event_ts)::date                                        as session_date,
    count(*)                                                   as events,
    bool_or(event_name = 'view_balance')                       as viewed_balance,
    bool_or(event_name = 'start_topup')                        as started_topup,
    bool_or(event_name = 'topup_success')                      as completed_topup,
    bool_or(event_name = 'topup_failed')                       as failed_topup,
    bool_or(event_name = 'upgrade_banner_view')                as saw_upgrade_banner,
    bool_or(event_name = 'upgrade_started')                    as started_upgrade
from {{ ref('stg_app_events') }}
group by session_id
