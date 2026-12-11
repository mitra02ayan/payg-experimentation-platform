-- The assignment service can log a customer more than once; the first assignment is the one that counts.
select experiment_id, user_id, variant, assigned_ts
from {{ source('raw', 'experiment_assignments') }}
qualify row_number() over (partition by experiment_id, user_id order by assigned_ts) = 1
