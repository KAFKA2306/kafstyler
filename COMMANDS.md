---
type: guide
description: "目的別の実行入口（索引）"
tags:
  - kafstyler/operation
---

# 実行契約

認可済みの既知コマンドは直ちに実行する。共通タスクはKafstylerの配置先で `mise run TASK ARGS`。未知のタスクだけ `mise tasks`、引数は `mise run TASK --help`。

## 迷ったらこのコマンドだけ（0トークン・再現保証）

| 場面 | コマンド | 終了コードの意味 | 次の行動 |
| --- | --- | --- | --- |
| 作業開始前（ブランチ・ランタイム・リンク） | `mise run hygiene-preflight` | `0`正常 / `1`要修正 | 指摘項目を直して作業開始 |
| 変更後の統合検証 | `mise run check` | `0`全通過 / `1`失敗 / `2`設定不備 | 失敗箇所を直して再実行 |
| 運用データの集計・テスト（dbt） | `mise run dbt-build` | `0`全モデル・テスト通過 / `2`main checkoutでは実行拒否 | linked worktreeで実行し `dbt/target/kafstyler.duckdb` を利用 |
| 不要ファイルの安全な退避 | `mise run hygiene-quarantine -- --dest DIR [--dry-run] FILE...` | `0`SHA一致確認済み / `2`欠損・不一致 | `manifest.json` を確認 |
| Vault・散乱データの棚卸し | `mise run hygiene-vault-audit -- --root PATH` | `0`一覧出力 / `2`パス不存在 | dbt未整備・肥大Vaultを特定 |
| Helium実績パターン（退避・3値終了・atomic dbt） | [dev-and-ops.md](references/commands/dev-and-ops.md#helium-実績パターンclaude-再現0トークン) | パターン別 `0/1/2` | コピペ手順をそのまま実行 |

## CIのランナー選び

変更に無関係な処理と重複処理を起動条件から外し、同じ権限・検証・入力・成果物で前後各3回以上を同じworkflow/イベントで測る。GitHub Actionsは `mise run ci-compare -- OWNER/REPO OLD_ID1,OLD_ID2,OLD_ID3 NEW_ID1,NEW_ID2,NEW_ID3`。[公式のランナー要件](https://docs.github.com/en/actions/how-tos/write-workflows/choose-where-workflows-run/choose-the-runner-for-a-job)・詳細は [開発・実行・運用](references/commands/dev-and-ops.md) を参照。

## 分野別コマンド詳細

| 分野 | 詳細ファイル | 主な内容 |
| --- | --- | --- |
| 知識とデータ | [references/commands/knowledge-and-data.md](references/commands/knowledge-and-data.md) | OKF v0.3、Knowledge Compiler、DuckDB/Parquet/dbt選定、Obsidian、形式変換 |
| エージェント・連携 | [references/commands/agents-and-orchestration.md](references/commands/agents-and-orchestration.md) | 動的割当・モデル選定、定額枠、ローカル推論、handoff、Orca操作契約・Automation |
| 開発・実行・運用 | [references/commands/dev-and-ops.md](references/commands/dev-and-ops.md) | 変更範囲探索・検証、Git/GitHub/uv/mise、運用・衛生・圧縮・転用キット |
| 制作・公開・分析 | [references/commands/publish-and-analysis.md](references/commands/publish-and-analysis.md) | 共通デザイン・UI実装契約、デスクトップGUI選定、3D/Unity/VRChat、ComfyUI/Tripo API |

## 検証済みローカルCLI早見表

| コマンド / 入口 | 用途 |
| --- | --- |
| `mise run check` | 0トークン統合検証（全リポジトリ`cdd-check`・`ux-journey`自己監査・全unittest） |
| `mise run cdd-check` | ASTによるCDD・Trust-Gate静的検査（bare `except:`・silent catch・mock・未理由`time.sleep`） |
| `mise run doctor` | ランタイム衛生・設定lint・Watermark確認・運用不変条件（`ops_rules`：live .bak*、Superseded、重複自動化、無効化済み自動化の待ち参照）（0トークン、正常0/警告1/阻害2） |
| `mise run agent-hooks install\|check\|verify\|uninstall` | 全AIサービスへ8スキルの導入、毎ターンの経路指示、停止ゲート（Claude Code・Codex・pi・Antigravity は Stop で（Antigravity は本体の回答だけが対象で、取消・エラー・上限停止は通す）、最新の user 入力以降のそのターンにスキル読込の成功がなければ回答終了を拒否。前のターンの読込は数えない。ツール結果・フックの指摘・圧縮要約・バックグラウンド完了通知は user 入力に数えない。1ターン3回まで拒否した後は `unloaded` と記録して通す。transcript を保存しない実行は読込を確認できず、1回拒否してエラーを出す）、Node・uv・各CLIの自律更新（`install` が実行、`check` が動作確認。更新履歴は `~/.kafstyler/runtime-updates.jsonl`）。`check` は未導入・古い・実セッション未確認・動作しないもので非0。`verify` はモデルを使う |
| `mise run agent-usage -- [--days N] [--no-wsl] [--json]` | 0トークン・読み取りのみ。環境（Windows、WSL の root・kafka）とサービスごとに、回答数・スキル読込回数・呼び出し率、ゲート判定を表示（`py -3` 不要）。読めないログは `UNREADABLE` と表示して終了コード 1。台帳の行の除外は `~/.kafstyler/usage-rules.json`（件数と理由を必ず表示） |
| `uv run --no-project --python 3.12 python -B skills/autocatalyze/scripts/orca-preflight.py classify-error <signal>` | 障害シグナルの上限付き回復分類 |
| `mise run consolidate-precheck -- --input PATH --state-file FILE [--commit-state]` | 差分なし時 exit 1 でLLM起動をスキップ（変化時0/入力欠落2） |
| `mise run local-llm-lock -- --slot SLUG [--lock-dir DIR] [--label TEXT] [--wait-ms MS] (--check \| --run -- CMD...)` | 直接GPU/llama.cpp起動専用ロック（gateway経由HTTP呼出には不使用） |
| `mise run trim-output -- [--input PATH] [--max-lines N] [--max-bytes N] [--head N] [--tail N] [--max-errors N] [--save-dir DIR]` | 過大出力の先頭・重複除去エラー・末尾圧縮（0トークン） |
| `mise run usage-audit -- --day YYYY-MM-DD --compact [--pareto] [--exclude-window START..END] [--html PATH] [--max-session-tokens N] [--max-session-hours H]` | OpenCode/Codex/Pi利用量集計、長大・長期セッション検出、実測パレート配分（[正本](references/commands/agents-and-orchestration.md#実測パレート配分正本更新規則)） |
| `mise run skills-export --output PATH [--include-common-docs] [--allow-dirty]` | Agent Skills配布パッケージ生成（既定は共通文書非同梱） |
| `mise run transfer-kit -- scaffold \| validate [--execute]` | 転用キットの雛形生成と来歴・機械ゲート検証（正本: [transfer_kit.py](scripts/transfer_kit.py)） |
| `mise run ux-journey -- scaffold \| validate PATH [--root DIR] [--verify-proofs] [--require-feel] [--json]` | カスタマージャーニー・ストーリー・機能配置の0トークン検証（未実証段階・`unverified` 項目は exit `1` FAIL、`--require-feel` で legacy `v2` も exit `1`、正本: [ux_journey_check.py](scripts/ux_journey_check.py)、自己監査: [kafstyler-ux-journey.json](references/kafstyler-ux-journey.json)） |
| `uv run --no-project --python 3.12 python -B scripts/watch_primary_sources.py` | 一次資料監視（`scripts/primary-sources.toml` に基づく差分確認） |
| `mise run orca-preflight --repo PATH` | `main`・単一worktree・clean checkout確認 |
| `mise run handoff --repo PATH --task - --runner ...` | 排他・origin照合・検証付き単発CLI引き渡し |
| `mise run pc-opt-sample` / `pc-opt-check` / `pc-opt-summarize` | PCメモリ・電力の読み取り専用計測・候補判定・0トークン集計 |
| `mise run model-select --policy PATH` | モデル候補のパレート選定（[select-models.mjs](skills/adjudicate/scripts/select-models.mjs)） |
| `mise run dbt-build` | Kafstylerのdbt-duckdbモデルを `staging → intermediate → marts` でビルド・テスト（[dbt/README.md](dbt/README.md)） |
| `mise run okf-scan PATH` | OKF v0.3 バンドルのJSON検索 |
| `mise run comfy-submit` / `comfy-history` / `comfy-output` / `tripo-task` | ComfyUIローカル実行・Tripo v3タスク照会 |
