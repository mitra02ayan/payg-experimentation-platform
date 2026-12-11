/*
  Where did the customers go? Assignment counts by variant and app version, next to the customers who
  actually saw the treatment (EXP-03 banner views). Used to diagnose a sample ratio mismatch.
*/
with assigned as (
    select a.experiment_id, a.variant, u.app_version, count(*) as assigned_users
    from {{ ref('stg_experiment_assignments') }} a
    join {{ ref('stg_users') }} u using (user_id)
    group by 1, 2, 3
),
exposed as (
    -- customers who saw the upgrade banner during EXP-03, and what the assignment log says about them
    select
        'EXP-03'                                   as experiment_id,
        coalesce(a.variant, 'not logged')          as variant,
        s.app_version,
        count(distinct s.user_id)                  as exposed_users
    from {{ ref('int_sessions') }} s
    join {{ ref('experiments') }} e on e.experiment_id = 'EXP-03'
    left join {{ ref('stg_experiment_assignments') }} a on a.user_id = s.user_id and a.experiment_id = 'EXP-03'
    where s.saw_upgrade_banner and s.session_date between e.start_date::date and e.end_date::date
    group by 1, 2, 3
)
select
    coalesce(a.experiment_id, x.experiment_id) as experiment_id,
    coalesce(a.variant, x.variant)             as variant,
    coalesce(a.app_version, x.app_version)     as app_version,
    coalesce(a.assigned_users, 0)              as assigned_users,
    x.exposed_users
from assigned a
full outer join exposed x using (experiment_id, variant, app_version)
order by 1, 2, 3
