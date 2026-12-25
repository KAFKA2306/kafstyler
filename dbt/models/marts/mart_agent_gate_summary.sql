select
    event_date,
    agent,
    sum(event_count) as total_events,
    sum(case when outcome = 'pass' then event_count else 0 end) as pass_events,
    sum(case when outcome = 'blocked' then event_count else 0 end) as blocked_events,
    sum(case when outcome = 'unloaded' then event_count else 0 end) as unloaded_events,
    sum(case when outcome = 'fault' then event_count else 0 end) as fault_events,
    round(
        100.0 * sum(case when outcome = 'pass' then event_count else 0 end)
        / nullif(sum(event_count), 0),
        1
    ) as pass_rate_pct
from {{ ref('int_gate_events_daily') }}
group by 1, 2
order by event_date desc, agent
