with raw as (
    select json as record
    from read_json_objects(
        '{{ env_var("KAFSTYLER_PC_OPT_TELEMETRY_GLOB", "C:/Users/100ca/AppData/Local/Kafstyler/pc-opt/telemetry/*.jsonl") }}'
    )
), projected as (
    select
        json_extract_string(record, '$.ts') as observation_timestamp,
        try_cast(json_extract_string(record, '$.ts') as timestamptz) as observation_at,
        json_extract_string(record, '$.hostname') as host_identity,
        json_extract_string(record, '$.mode') as mode,
        try_cast(json_extract_string(record, '$.system.used_mb') as double) as host_ram_used_mb,
        try_cast(json_extract_string(record, '$.system.available_mb') as double) as host_ram_available_mb,
        try_cast(json_extract_string(record, '$.system.cpu_percent') as double) as host_cpu_percent,
        try_cast(json_extract_string(record, '$.gpu.memory_used_mb') as double) as gpu_memory_used_mb,
        try_cast(json_extract_string(record, '$.gpu.memory_total_mb') as double) as gpu_memory_total_mb,
        try_cast(json_extract_string(record, '$.gpu.utilization_percent') as double) as gpu_utilization_percent
    from raw
)
select
    observation_timestamp,
    observation_at,
    host_identity,
    mode,
    host_ram_used_mb,
    host_ram_available_mb,
    host_cpu_percent,
    gpu_memory_used_mb,
    gpu_memory_total_mb,
    gpu_utilization_percent,
    cast(null as varchar) as model_alias,
    cast(null as varchar) as run_id,
    'pc_opt_telemetry_jsonl' as source_kind,
    'canonical_file_source' as source_status,
    24 as freshness_threshold_hours,
    case
        when observation_at is null then 'missing_timestamp'
        when observation_at < current_timestamp - interval '24 hours' then 'stale'
        else 'fresh_within_24_hours'
    end as freshness_status
from projected
