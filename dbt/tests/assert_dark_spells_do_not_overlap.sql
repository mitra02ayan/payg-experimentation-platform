select a.user_id
from {{ ref('int_dark_spells') }} a
join {{ ref('int_dark_spells') }} b
  on a.user_id = b.user_id and a.dark_start < b.dark_start and a.dark_end >= b.dark_start
