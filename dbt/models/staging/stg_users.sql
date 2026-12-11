-- Customers. New customers' activation deposit includes 7 days of light (business rule).
select
    user_id,
    signup_date,
    region,
    product_id_at_signup,
    app_version,
    sms_opt_in_at_signup,
    signup_date >= date '{{ var("data_start_date") }}'                        as is_new_customer,
    case when signup_date >= date '{{ var("data_start_date") }}'
         then signup_date + interval 6 day end::date       as deposit_credit_end_date
from {{ source('raw', 'users') }}
