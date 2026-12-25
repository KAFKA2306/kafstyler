-- Read live Kafstyler runtime-updates JSONL directly via DuckDB (read-only).
-- Override path with env var KAFSTYLER_RUNTIME_UPDATES_LOG if needed.
with raw as (
    select
        "at" as raw_at,
        step as tool_name,
        before as version_before,
        after as version_after,
        ok as is_ok,
        detail
    from read_json_auto(
        '{{ env_var("KAFSTYLER_RUNTIME_UPDATES_LOG", "C:/Users/100ca/.kafstyler/runtime-updates.jsonl") }}'
    )
)

select
    cast(raw_at as timestamptz) as updated_at,
    lower(trim(tool_name)) as tool_name,
    nullif(trim(version_before), '') as version_before,
    nullif(trim(version_after), '') as version_after,
    coalesce(is_ok, false) as is_ok,
    nullif(trim(detail), '') as detail
from raw
