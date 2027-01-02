select record_id
from {{ ref('stg_item631__sui_agnes_observations') }}
where record_id = 'task-18-unlabeled'
  and (
      record_type is distinct from 'unlabeled_timing_task'
      or case_label is not null
      or case_mapping_status is distinct from 'unlabeled_do_not_map_to_pi'
      or process_exit_code is not null
  )
