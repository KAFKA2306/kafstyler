select record_id
from {{ ref('mart_item631__sui_agnes_resources') }}
where record_id = 'gpu-1951'
  and (
      gpu_used_mib is distinct from 15767
      or gpu_free_mib is distinct from 229
      or gpu_total_reported_mib is distinct from 16303
      or gpu_used_plus_free_mib is distinct from 15996
      or gpu_reported_total_minus_used_free_mib is distinct from 307
  )

union all

select record_id
from {{ ref('mart_item631__sui_agnes_resources') }}
where record_id in ('gpu-pre-stop', 'gpu-post-stop')
  and (
      gpu_total_reported_mib is not null
      or gpu_used_plus_free_mib is not null
      or gpu_reported_total_minus_used_free_mib is not null
  )
