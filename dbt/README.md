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
