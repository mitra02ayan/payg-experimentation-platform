select experiment_id, user_id
from {{ ref('exp_user_metrics') }}
group by 1, 2
having count(*) > 1
