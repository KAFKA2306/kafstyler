# Item 631 local LLM evidence in dbt

This slice exposes the Sui Agnes handoff as report-sourced evidence and keeps the Frontier PC optimizer and daily decode summary as independent sources. It does not make the Sui seed live-refreshable.

## Sui Agnes report evidence

`item631_sui_agnes_settings` keeps startup-script configuration, reported process argv, and proxy values in separate columns. Only explicitly reported, non-secret settings are included. Settings and timing cases have no wall-clock timestamp because none was supplied; their model/run IDs and model SHA-256 are also unknown. The five process timing rows retain task 18 as an unlabeled row and do not identify it as Pi. Four labeled cases are exposed in `mart_item631__sui_agnes_cases`; latency is client-reported seconds, prompt/eval throughput is tokens per second, and draft acceptance uses generated draft tokens as the denominator. `repeat_count` stays null.

The source is the owner-provided handoff (`msg_490081fa044e`, `msg_259aa84eb96a`) and the reported remote `agnes-cuda135-prod.err.log`; that remote file is not mounted in this repository. The seed is historical report evidence, not a raw-log ingestion feed. GPU and host RAM snapshots remain separate rows with no case-level join. The 19:51 GPU row preserves used 15,767 MiB, free 229 MiB, and reported total 16,303 MiB; the mart separately shows used-plus-free 15,996 MiB and reported-total-minus-used-plus-free 307 MiB. It does not infer corrected free memory.

## Independent local sources

`stg_item631__pc_opt_telemetry` reads the existing `pc_optimize.py` JSONL contract through `KAFSTYLER_PC_OPT_TELEMETRY_GLOB`. It selects only timestamp, host, mode, host memory/CPU, and GPU memory/utilization fields. It does not join to Sui; model alias and run ID remain null because the PC telemetry contract does not provide them. Freshness uses a 24-hour threshold relative to dbt execution time and is labeled `fresh_within_24_hours`, `stale`, or `missing_timestamp`.

`stg_item631__llm_summary_freshness` compares only the summary generation timestamp to the latest `observed_at` in the canonical CSV. Both timestamps must include an explicit timezone offset before comparison; the raw strings and parsed instants remain separate columns. It emits the signed comparison delta in seconds, source row count, qualified timestamp row count, and a `stale` status when the CSV has a later observation. The CSV may append between builds, so the view reports its latest row at dbt execution time. This source is not joined to the Sui cases or GPU rows.

## Limits and cross-item contract

The Item 361 note names `stg_local_llm__kv_occupancy`, `mart_local_llm_kv_occupancy`, and `mart_vram_model_budget`, but no physical SQL paths or accessible project contracts were supplied here. This slice therefore uses Item 631 names and does not claim compatibility with Item 361. Canonical model ID/SHA, case wall-clock timestamps, repeat counts, per-case GPU samples, and a raw remote log mount remain unavailable. Item 631 completion still requires its existing artifact/UI/browser proof.
