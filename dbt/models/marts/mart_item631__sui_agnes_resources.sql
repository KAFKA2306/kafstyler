select
    record_id,
    record_type,
    timestamp_type,
    observation_at,
    observation_timestamp,
    window_label,
    snapshot_phase,
    gpu_used_mib,
    gpu_free_mib,
    gpu_total_reported_mib,
    case
        when gpu_total_reported_mib is not null and gpu_used_mib is not null and gpu_free_mib is not null
        then gpu_used_mib + gpu_free_mib
        else null
    end as gpu_used_plus_free_mib,
    case
        when gpu_total_reported_mib is not null and gpu_used_mib is not null and gpu_free_mib is not null
        then gpu_total_reported_mib - (gpu_used_mib + gpu_free_mib)
        else null
    end as gpu_reported_total_minus_used_free_mib,
    gpu_utilization_percent,
    host_ram_available_gib,
    host_ram_total_gib,
    host_identity,
    model_alias,
    model_canonical_id,
    model_sha256,
    run_id,
    report_id,
    source_message_ids,
    source_artifact,
    source_kind,
    source_status,
    freshness_status,
    model_identity_status,
    note
from {{ ref('stg_item631__sui_agnes_observations') }}
where record_type in ('gpu_snapshot', 'host_ram_snapshot')
