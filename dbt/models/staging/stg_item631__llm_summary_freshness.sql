with summary as (
    select
        json_extract_string(json, '$.generated_at_jst') as summary_generated_at,
        case
            when regexp_matches(json_extract_string(json, '$.generated_at_jst'), '(Z|[+-][0-9]{2}:[0-9]{2})$')
            then try_cast(json_extract_string(json, '$.generated_at_jst') as timestamptz)
            else cast(null as timestamptz)
        end as summary_generated_at_utc,
        case
            when regexp_matches(json_extract_string(json, '$.generated_at_jst'), '(Z|[+-][0-9]{2}:[0-9]{2})$')
            then 'explicit_timezone_offset'
            else 'missing_or_unqualified_timestamp'
        end as summary_timestamp_status
    from read_json_objects(
        '{{ env_var("KAFSTYLER_LLM_DAILY_SUMMARY_PATH", "C:/Users/100ca/.orca/bots/bots-hr-manager/state/local-llm-daily-decode-summary.json") }}'
    )
), csv_source as (
    select
        max(case
            when regexp_matches(observed_at, '(Z|[+-][0-9]{2}:[0-9]{2})$')
            then try_cast(observed_at as timestamptz)
            else cast(null as timestamptz)
        end) as latest_source_observed_at,
        max_by(
            observed_at,
            case
                when regexp_matches(observed_at, '(Z|[+-][0-9]{2}:[0-9]{2})$')
                then try_cast(observed_at as timestamptz)
                else cast(null as timestamptz)
            end
        ) as latest_source_observed_at_raw,
        count(*) as source_row_count,
        count(*) filter (where regexp_matches(observed_at, '(Z|[+-][0-9]{2}:[0-9]{2})$')) as qualified_timestamp_row_count
    from read_csv_auto(
        '{{ env_var("KAFSTYLER_LLM_METRICS_CSV_PATH", "C:/Users/100ca/.orca/bots/bots-hr-manager/state/item25121/elt/vllm_metrics_snapshots.csv") }}',
        all_varchar = true
    )
)
select
    summary.summary_generated_at,
    summary.summary_generated_at_utc,
    summary.summary_timestamp_status,
    csv_source.latest_source_observed_at,
    csv_source.latest_source_observed_at_raw,
    csv_source.source_row_count,
    csv_source.qualified_timestamp_row_count,
    case
        when summary.summary_generated_at_utc is not null and csv_source.latest_source_observed_at is not null
        then date_diff('second', summary.summary_generated_at_utc, csv_source.latest_source_observed_at)
        else null
    end as source_observation_after_summary_seconds,
    cast(null as varchar) as host_identity,
    cast(null as varchar) as model_alias,
    cast(null as varchar) as run_id,
    'dbt_llm_radar_daily_summary_and_source_csv' as source_kind,
    case
        when summary.summary_timestamp_status != 'explicit_timezone_offset' then 'missing_summary_timestamp_or_offset'
        when summary.summary_generated_at_utc is null then 'unparseable_summary_timestamp'
        when csv_source.latest_source_observed_at is null then 'missing_source_timestamp'
        when csv_source.latest_source_observed_at > summary.summary_generated_at_utc then 'stale'
        else 'summary_not_behind_latest_source_row'
    end as freshness_status
from summary
cross join csv_source
