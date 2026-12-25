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

環境変数 `KAFSTYLER_GATE_LOG`・`KAFSTYLER_RUNTIME_UPDATES_LOG` で入力パスを差し替え可能。

## 今後 dbt へ移行する Python 集計

- `scripts/agent_usage.py` — セッションログからのスキル読込率集計
- `skills/autocatalyze/scripts/orca_usage_audit.py` — OpenCode / Codex / Pi 利用量・パレート配分
- `scripts/pc_optimize.py summarize` — PCメモリ・電力テレメトリ集計
