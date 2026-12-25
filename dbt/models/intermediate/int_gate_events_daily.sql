select
    event_date,
    agent,
    outcome,
    count(*) as event_count,
    count(distinct session_id) as unique_sessions
from {{ ref('stg_kafstyler__gate_events') }}
group by 1, 2, 3
