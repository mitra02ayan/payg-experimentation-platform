select user_id, as_of_date, credit_end_date
from {{ source('raw', 'credit_opening_balances') }}
