with ranked as (
    select
        tool_name,
        updated_at,
        version_before,
        version_after,
        is_ok,
        detail,
        row_number() over (
            partition by tool_name
            order by updated_at desc
        ) as rn
    from {{ ref('stg_kafstyler__runtime_updates') }}
)

select
    tool_name,
    updated_at as last_updated_at,
    version_before,
    version_after,
    is_ok,
    detail
from ranked
where rn = 1
order by tool_name
