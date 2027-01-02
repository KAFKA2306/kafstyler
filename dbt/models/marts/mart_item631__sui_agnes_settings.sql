select
    *,
    case
        when configured_status != 'reported' or effective_status != 'reported' then 'missing_comparison_value'
        when setting_key = 'mtp_mode' then 'source_specific_representations'
        when lower(trim(configured_value)) = lower(trim(effective_value)) then 'match'
        else 'differs'
    end as configured_effective_comparison_status,
    case
        when configured_status = 'reported'
         and effective_status = 'reported'
         and setting_key != 'mtp_mode'
        then lower(trim(configured_value)) = lower(trim(effective_value))
        else null
    end as configured_effective_match
from {{ ref('stg_item631__sui_agnes_settings') }}
