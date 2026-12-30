{% set rules = var('usage_rules', {}) %}
{% set exclusions = rules.get('exclude', []) %}
{% set unverified = rules.get('unverified', []) %}
{% set splits = rules.get('split', []) %}
{% set window_days = var('window_days', 30) %}
{% set as_of = var('as_of', none) %}
{% if as_of %}
{% set clock = "cast('" ~ as_of ~ "' as timestamptz)" %}
{% else %}
{% set clock = 'current_timestamp' %}
{% endif %}

with exclude_rules as (
    {% if exclusions %}
    select * from (values
        {% for rule in exclusions %}
        ({{ loop.index }}, '{{ rule['agent'] | replace("'", "''") }}',
         '{{ rule['session'] | replace("'", "''") }}',
         cast('{{ rule['from'] | replace("'", "''") }}' as timestamptz),
         cast('{{ rule['to'] | replace("'", "''") }}' as timestamptz),
         '{{ tojson(rule['expect']) | replace("'", "''") }}'::json,
         '{{ rule.get('reason', '') | replace("'", "''") }}')
        {% if not loop.last %},{% endif %}
        {% endfor %}
    ) as r(rule_id, agent, session_id, from_at, to_at, expected, reason)
    {% else %}
    select 0::integer as rule_id, ''::varchar as agent, ''::varchar as session_id,
           null::timestamptz as from_at, null::timestamptz as to_at, '{}'::json as expected,
           ''::varchar as reason
    where false
    {% endif %}
),
exclude_hits as (
    select r.rule_id, e.outcome, count(*) as actual_count
    from exclude_rules r
    join {{ ref('stg_kafstyler__gate_events') }} e
      on e.agent = r.agent and e.session_id = r.session_id
     and e.event_at between r.from_at and r.to_at
    group by r.rule_id, e.outcome
),
exclude_status as (
    select r.*,
           not exists (
               select 1 from json_each(r.expected) expected
               left join exclude_hits h on h.rule_id = r.rule_id and h.outcome = expected.key
               where try_cast(expected.value as integer) != coalesce(h.actual_count, 0)
           ) and not exists (
               select 1 from exclude_hits h
               left join json_each(r.expected) expected on expected.key = h.outcome
               where expected.key is null
           ) as applied
    from exclude_rules r
),
unverified_rules as (
    {% if unverified %}
    select * from (values
        {% for rule in unverified %}
        ({{ loop.index }}, '{{ rule['agent'] | replace("'", "''") }}',
         '{{ rule['session'] | replace("'", "''") }}',
         cast('{{ rule['from'] | replace("'", "''") }}' as timestamptz),
         cast('{{ rule['to'] | replace("'", "''") }}' as timestamptz),
         '{{ rule.get('reason', '') | replace("'", "''") }}')
        {% if not loop.last %},{% endif %}
        {% endfor %}
    ) as r(rule_id, agent, session_id, from_at, to_at, reason)
    {% else %}
    select 0::integer as rule_id, ''::varchar as agent, ''::varchar as session_id,
           null::timestamptz as from_at, null::timestamptz as to_at, ''::varchar as reason
    where false
    {% endif %}
),
exclude_audit as (
    select coalesce(json_group_array(json_object(
        'agent', agent, 'session', session_id, 'from', cast(from_at as varchar), 'to', cast(to_at as varchar),
        'expect', expected, 'reason', reason, 'matched', matched, 'counts', counts, 'applied', applied
    )), '[]'::json) as details
    from (
        select r.agent, r.session_id, r.from_at, r.to_at, r.expected, r.reason, r.applied,
               coalesce(sum(h.actual_count), 0) as matched,
               coalesce((select json_group_object(h2.outcome, h2.actual_count)
                         from exclude_hits h2 where h2.rule_id = r.rule_id), '{}'::json) as counts
        from exclude_status r left join exclude_hits h using (rule_id)
        group by r.rule_id, r.agent, r.session_id, r.from_at, r.to_at, r.expected, r.reason, r.applied
    )
),
unverified_hits as (
    select r.rule_id, e.outcome, count(*) as actual_count
    from unverified_rules r
    join {{ ref('stg_kafstyler__gate_events') }} e
      on e.agent = r.agent and e.session_id = r.session_id
     and e.event_at between r.from_at and r.to_at
    group by r.rule_id, e.outcome
),
unverified_audit as (
    select coalesce(json_group_array(json_object(
        'agent', agent, 'session', session_id, 'from', cast(from_at as varchar), 'to', cast(to_at as varchar),
        'reason', reason, 'matched', matched, 'counts', counts
    )), '[]'::json) as details
    from (
        {% if unverified %}
        select r.agent, r.session_id, r.from_at, r.to_at, r.reason,
               coalesce(sum(h.actual_count), 0) as matched,
               coalesce((select json_group_object(h2.outcome, h2.actual_count)
                         from unverified_hits h2 where h2.rule_id = r.rule_id), '{}'::json) as counts
        from unverified_rules r left join unverified_hits h using (rule_id)
        group by r.rule_id, r.agent, r.session_id, r.from_at, r.to_at, r.reason
        {% else %}
        select ''::varchar as agent, ''::varchar as session_id, null::timestamptz as from_at,
               null::timestamptz as to_at, ''::varchar as reason, 0::bigint as matched, '{}'::json as counts
        where false
        {% endif %}
    )
),
kept as (
    select e.*,
           exists (
               select 1 from unverified_rules r
               where e.agent = r.agent and e.session_id = r.session_id
                 and e.event_at between r.from_at and r.to_at
           ) as origin_unverified
    from {{ ref('stg_kafstyler__gate_events') }} e
    where e.event_at >= {{ clock }} - ({{ window_days }} * interval '1 day')
      and not exists (
          select 1 from exclude_status r
          where r.applied and e.agent = r.agent and e.session_id = r.session_id
            and e.event_at between r.from_at and r.to_at
      )
)

select
    event_at,
    cast(event_at as date) as event_date,
    agent,
    session_id,
    outcome,
    origin_unverified,
    (select details from exclude_audit) as excluded_rules,
    (select details from unverified_audit) as unverified_rules
from kept
