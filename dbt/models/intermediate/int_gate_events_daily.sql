{% set gate_hours = var('gate_hours', 24) %}
{% set as_of = var('as_of', none) %}
{% if as_of %}
{% set clock = "cast('" ~ as_of ~ "' as timestamptz)" %}
{% else %}
{% set clock = 'current_timestamp' %}
{% endif %}

select
    event_date,
    agent,
    outcome,
    count(*) as event_count,
    count(distinct session_id) as unique_sessions,
    count_if(origin_unverified) as unverified_events,
    count_if(event_at >= {{ clock }} - ({{ gate_hours }} * interval '1 hour')
             and outcome in ('unloaded', 'fault')) as violations,
    any_value(excluded_rules) as excluded_rules,
    any_value(unverified_rules) as unverified_rules
from {{ ref('int_gate_events_scoped') }}
group by 1, 2, 3
