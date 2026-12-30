{% set rules = var('usage_rules', {}) %}
{% set splits = rules.get('split', []) %}

with split_rules as (
    {% if splits %}
    select * from (values
        {% for rule in splits %}
        ({{ loop.index }}, '{{ rule['agent'] | replace("'", "''") }}',
         cast('{{ rule['at'] | replace("'", "''") }}' as timestamptz),
         '{{ rule.get('reason', '') | replace("'", "''") }}')
        {% if not loop.last %},{% endif %}
        {% endfor %}
    ) as r(rule_id, agent, split_at, reason)
    {% else %}
    select 0::integer as rule_id, ''::varchar as agent, null::timestamptz as split_at, ''::varchar as reason
    where false
    {% endif %}
),
split_sides as (
    select r.rule_id, r.agent, r.split_at, r.reason,
           count_if(d.event_at < r.split_at and d.outcome != 'skip') as before_total,
           count_if(d.event_at < r.split_at and d.outcome = 'pass') as before_pass,
           count_if(d.event_at >= r.split_at and d.outcome != 'skip') as after_total,
           count_if(d.event_at >= r.split_at and d.outcome = 'pass') as after_pass,
           coalesce((select json_group_object(outcome, event_count) from (
               select outcome, count(*) as event_count from {{ ref('int_gate_events_scoped') }} x
               where x.agent = r.agent and x.event_at < r.split_at group by outcome
           )), '{}'::json) as before_counts,
           coalesce((select json_group_object(outcome, event_count) from (
               select outcome, count(*) as event_count from {{ ref('int_gate_events_scoped') }} x
               where x.agent = r.agent and x.event_at >= r.split_at group by outcome
           )), '{}'::json) as after_counts
    from split_rules r left join {{ ref('int_gate_events_scoped') }} d on d.agent = r.agent
    group by r.rule_id, r.agent, r.split_at, r.reason
),
split_audit as (
    select coalesce(json_group_array(json_object(
        'agent', agent, 'at', cast(split_at as varchar), 'reason', reason,
        'before', json_object('counts', before_counts,
                             'decisions', before_total,
                             'pass_rate', case when before_total = 0 then null else round(before_pass * 1.0 / before_total, 3) end),
        'after', json_object('counts', after_counts,
                            'decisions', after_total,
                            'pass_rate', case when after_total = 0 then null else round(after_pass * 1.0 / after_total, 3) end)
    )), '[]'::json) as details
    from split_sides
)

select
    agent,
    sum(case when outcome != 'skip' then event_count else 0 end) as total_events,
    sum(case when outcome = 'pass' then event_count else 0 end) as pass_events,
    sum(case when outcome = 'blocked' then event_count else 0 end) as blocked_events,
    sum(case when outcome = 'unloaded' then event_count else 0 end) as unloaded_events,
    sum(case when outcome = 'fault' then event_count else 0 end) as fault_events,
    sum(case when outcome = 'skip' then event_count else 0 end) as skip_events,
    sum(unverified_events) as unverified_events,
    sum(violations) as violations,
    round(100.0 * sum(case when outcome = 'pass' then event_count else 0 end)
          / nullif(sum(case when outcome != 'skip' then event_count else 0 end), 0), 1) as pass_rate_pct,
    any_value(excluded_rules) as excluded_rules,
    any_value(unverified_rules) as unverified_rules,
    (select details from split_audit) as split_rules
from {{ ref('int_gate_events_daily') }}
group by 1
order by agent
