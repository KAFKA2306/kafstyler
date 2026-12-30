-- Daily x agent x outcome x reason (detail) breakdown of stop-gate events.
-- Reads directly from stg_kafstyler__gate_events so skip reasons
-- (e.g. no_reply_turn, session_sticky, FileNotFoundError) stay visible
-- without altering existing agent_usage mart contracts.
select
    event_date,
    agent,
    outcome,
    coalesce(detail, '(empty)') as reason,
    count(*) as event_count,
    count(distinct session_id) as unique_sessions
from {{ ref('stg_kafstyler__gate_events') }}
group by 1, 2, 3, 4
order by event_date desc, agent, outcome, event_count desc, reason
