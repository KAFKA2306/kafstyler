# Kafstyler dbt 層

Kafstyler自身の運用テレメトリ（`~/.kafstyler/gate.jsonl`・`~/.kafstyler/runtime-updates.jsonl`）を DuckDB + dbt で変換・検証する正本レイヤー。
ニュース収集・配信は `M:\obsidian\essential-news\dbt` が担い、ここでは重複させない。

## 構成

- `models/staging/stg_kafstyler__gate_events.sql` — 停止ゲートイベントの正規化
- `models/staging/stg_kafstyler__runtime_updates.sql` — CLI自律更新ログの正規化
- `models/intermediate/int_gate_events_daily.sql` — 日別 × エージェント × 結果の集計
- `models/marts/mart_agent_gate_summary.sql` — エージェント別の通過・ブロック・未読込率
- `models/marts/mart_runtime_health.sql` — CLIツール別の最新更新ステータス

## 実行

```sh
mise run dbt-build
```

単一ランタイム pin（`uv run --no-project --python 3.12 --with dbt-duckdb`）で実行し、DuckDB の v69/v68 版違いクラッシュを防ぐ。ビルドは一時 DB（`dbt/target/.kafstyler.tmp.duckdb`）へ書き込み、`dbt build` が終了コード `0` のときのみ `os.replace()` で `dbt/target/kafstyler.duckdb` をアトミックに入れ替える。失敗時は一時 DB を削除し、直前の正常 DB をそのまま残す。

環境変数 `KAFSTYLER_GATE_LOG`・`KAFSTYLER_RUNTIME_UPDATES_LOG` で入力パス、`KAFSTYLER_DUCKDB_PATH` で出力 DuckDB パスを差し替え可能。

## 今後 dbt へ移行する Python 集計

- `scripts/agent_usage.py` — セッションログからのスキル読込率集計
- `skills/autocatalyze/scripts/orca_usage_audit.py` — OpenCode / Codex / Pi 利用量・パレート配分
- `scripts/pc_optimize.py summarize` — PCメモリ・電力テレメトリ集計

## Gate ?????

`mart_agent_gate_summary` ? staging/intermediate models ? gate ???????????`scripts/agent_usage.py` ?? home ? gate ledger ? optional usage-rules ? dbt ????JSON ??????????????? (`window_days`)?????????? exclusion?unverified ??????split??? gate violation ? dbt model variables ? SQL ????????? ledger?dbt/DuckDB ????????????????????Python ???????????????

Windows ?? WSL user ??? dbt input contract (`KAFSTYLER_GATE_LOG`) ???????????`agent-usage` ? Python 3.12 ? `dbt-duckdb==1.12.0` ? `uv` ? offline ?????? DuckDB ? build ???? mart ??????????? `target/kafstyler.duckdb` ?????????

## Item 514 cutover evidence

| Behavior | Before cutover | After cutover / same fixture |
| --- | --- | --- |
| Period | Python applied `--days` and `--gate-hours`; dbt summarized all recorded dates. | dbt uses a shared `as_of`, `window_days`, and `gate_hours` for the scoped event model and mart. |
| Exclusion | Python applied an exclusion only when its exact outcome counts matched; dbt counted those rows. | dbt applies the same exact-count rule before daily aggregation and returns matched/count/applied audit fields. A deliberate expected-count mismatch keeps the rows. |
| Unverified origin | Python counted and labeled matching rows; dbt had no annotation. | dbt counts and labels matching rows without excluding them. |
| Split | Python compared scoped outcomes around the exact timestamp; dbt had no split. | dbt derives before/after outcome counts from scoped event timestamps. |
| Missing input | Python treated an absent ledger as an empty ledger; dbt failed while reading an absent file. | Both the consumer and dbt fail fast with the missing ledger path; there is no Python fallback. |

The integration fixture retained the legacy Python results: Claude `{pass: 1, unloaded: 1}`, Codex `{fault: 1}`, Pi `{blocked: 1, pass: 1}`, one violation, one applied two-row exclusion, one counted unverified row, and split counts of one blocked before / one pass after. With the exclusion expectation intentionally changed, dbt reports it unapplied and Pi returns `{blocked: 2, pass: 2}`. `scripts/test_agent_usage.py` asserts these cases and that the input ledger bytes stay unchanged.

The Windows live-log entry `mise run agent-usage -- --days 1 --no-wsl --json` completed through dbt; its latest observed report had 4 recent violations and the existing 24-row exclusion applied. The full `--json` run measured Windows and WSL kafka successfully; WSL root failed closed because its offline uv cache lacks `dbt-duckdb==1.12.0`. No WSL data was substituted or counted as zero. To unblock root, provision the pinned dbt package in that user?s uv cache through the approved local environment path, then rerun the same command.

Other zero-token handoffs: `mise run dbt-build` remains the atomic persistent dbt build (43/43 passed); `mise run agent-hooks -- check --no-wsl --json` identifies stale hook verification/distribution state, whose owning code is `scripts/agent_hooks.py`; `mise run doctor` is the broader owner in `skills/autocatalyze/scripts/orca-preflight.py`, but this run emitted no output for over 90 seconds and was interrupted. Gate events are produced by `scripts/agent_gate.py`. Run `agent-hooks verify` only when a token-using runtime verification is authorized; diagnose the doctor timeout before relying on that check.

The Kafstyler sync script refused to update its user-level checkout because of another worker?s untracked `verify.log`. That file was preserved; `git fetch origin` updated only refs to `2d7e2021af5be8643c10f3367cbf02ab2d802be1`, and the current remote `AGENTS.md`, `MISSION.md`, `autocatalyze`, and `canonicalize` guidance was read with `git show` without changing the checkout.
