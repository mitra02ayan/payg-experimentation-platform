select user_id, upgrade_ts, upgrade_ts::date as upgrade_date, from_product_id, to_product_id
from {{ source('raw', 'upgrades') }}
