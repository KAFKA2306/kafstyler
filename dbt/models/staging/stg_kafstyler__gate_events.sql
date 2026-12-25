-- Read live Kafstyler gate telemetry JSONL directly via DuckDB (read-only).
-- Override path with env var KAFSTYLER_GATE_LOG if needed.
with raw as (
    select
        "at" as raw_at,
        agent,
        session as session_id,
        outcome,
        detail
    from read_json_auto(
        '{{ env_var("KAFSTYLER_GATE_LOG", "C:/Users/100ca/.kafstyler/gate.jsonl") }}'
    )
)

select
    cast(raw_at as timestamptz) as event_at,
    cast(raw_at as date) as event_date,
    lower(trim(agent)) as agent,
    trim(session_id) as session_id,
    lower(trim(outcome)) as outcome,
    nullif(trim(detail), '') as detail
from raw
