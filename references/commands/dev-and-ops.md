---
type: guide
description: "開発・実行・運用の実行契約（COMMANDS.mdから原文移動）"
tags:
  - kafstyler/operation
---

索引は [COMMANDS.md](../../COMMANDS.md) を正本とする。

## 開発・実行・運用

標準コマンドに独自ラッパーを重ねない。案件の定型処理は利用先のmiseタスクへ定義し、横断する契約だけ共有する。

### 変更範囲の探索・検証・復元

- 探索・編集：文字列は [`rg -n PATTERN PATH`](https://github.com/BurntSushi/ripgrep)、構文は [ast-grep](https://ast-grep.github.io/guide/rewrite-code)、依存関係は [Entire Graph](https://github.com/entireio/entire-graph/blob/main/docs/commands.md) の `query`・`impact`、dbtは [manifest](https://docs.getdbt.com/reference/artifacts/manifest-json)・[ノード選択](https://docs.getdbt.com/reference/node-selection/syntax)。置換前に対象を確認する。構文一致は意味の等価性を、依存解析は完全性や認可を保証しない。
- 検証・復元：Git差分と既存miseタスクを使い、確かな依存関係で検証範囲を絞る。不明なら必要な範囲を広げ、重要な不変条件には既存の性質ベーステストを使う。復元時は自分の変更だけを戻し、公開済みなら必要に応じて `git revert` する。
- 文脈：標準CLIで必要な範囲を取得し、不足する場合だけ [RTK](https://github.com/rtk-ai/rtk) を試す。診断・根拠の欠落時は原出力を読む。
- 来歴：既存履歴で不足する場合だけ [Entire Checkpoint](https://docs.entire.com/quickstart) を検討し、記録前に秘密情報・保存対象・保持期間・[ローカル保持設定](https://docs.entire.com/guides/checkpoints/keep-checkpoints-local) を確認する。未認可の外部送信は禁止。

再現可能な実行契約は [共通規約](../../AGENTS.md#正直に前に進む) に従う。環境・入力資材・外部パス・ポートの宣言を一つの正本に集約し、実行前の独立した0トークン preflight で必須値の設定と実在、実行権限、venv symlink、必要な疎通を確認する。入力スキーマの不一致は入口で拒否して適合する正規ルートへ案内し、既存スキーマを緩めない。実際に発生した考慮漏れは preflight または既存CI検査へ機械チェックとして追加する。

導入は[採否手順](../../skills/adjudicate/SKILL.md#比較手順)に従い、実消費トークンを含む総負担が減る既存処理だけ置換する。推定節約量を実測としない。必須依存・重複フック・常時索引・新規同期・専用検証工程は増やさない。

### 開発・OS・配布の具体操作

| 操作 | コマンド・契約 |
| --- | --- |
| 開発環境 | `mise install` / `mise exec -- COMMAND` / `mise run TASK`。[tools/env](https://mise.jdx.dev/configuration.html) · [tasks](https://mise.jdx.dev/tasks/task-configuration.html)。共有版は設定に置き、言語別の重複経路を増やさない |
| Gitの作業状態 | `git status --short` / `git diff` / `git status --porcelain=v1 -uall` / `git worktree list --porcelain` / `git branch --list`。必要な変更を `git add PATH` → `git commit -m MESSAGE` → `git push origin main`。非強制、単一書き手。[Git](https://git-scm.com/docs) |
| GitHubの作業 | `gh issue list --repo OWNER/REPO --state open` / `gh issue view NUMBER --repo OWNER/REPO` / `gh issue comment NUMBER --body TEXT` / `gh issue close NUMBER`。Issueは既存の仕事と結果の入口。[GitHub CLI](https://cli.github.com/manual/) |
| Python依存 | `uv sync --locked` / `uv run COMMAND` / `uv lock`（更新時のみ）/[uv](https://docs.astral.sh/uv/) |
| Python整形・型 | `uv run ruff format PATH`、[Ruff](https://docs.astral.sh/ruff/) · [ty](https://docs.astral.sh/ty/)。型解析・静的解析の専用検証工程は起動しない |
| データ・ローカルDB | `sqlite3 -readonly DB "SELECT ..."` / `duckdb -c "SELECT ..."`（[SQLite CLI](https://sqlite.org/cli.html) · [DuckDB CLI](https://duckdb.org/docs/stable/clients/cli/overview)）。SQLは明示されたデータ契約に従う |
| APIと構造データ | `curl --fail-with-body URL` / `jq FILTER FILE`（[jq](https://jqlang.org/manual/)） / [OpenAPI](https://spec.openapis.org/oas/latest.html)。認証・書込みは対象サービスの認可範囲 |
| HTTP実装 | [Hono](https://hono.dev/docs/) と対象のWeb標準 |
| 運用と同期 | [`rclone copy SOURCE DEST`](https://rclone.org/commands/rclone_copy/)。削除を伴うsyncは既存の認可されたキャッシュ処理以外で無条件に使わない。[combine](https://rclone.org/combine/) · [XDG](https://specifications.freedesktop.org/basedir-spec/latest/) |
| OSの起動契約 | [systemd.timer](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html) · [Windows Task Scheduler](https://learn.microsoft.com/en-us/windows/win32/taskschd/task-scheduler-start-page) · [WSL相互運用](https://learn.microsoft.com/en-us/windows/wsl/wsl-config#interop-settings) · `Get-Command NAME`。既存スケジュールを利用 |
| インフラ | `pulumi stack select STACK` / `pulumi up`。認可されたstackのみ変更。[Pulumi IaC](https://www.pulumi.com/docs/iac/) |
| リリース・依存更新 | [Renovate](https://docs.renovatebot.com/) · [mise manager](https://docs.renovatebot.com/modules/manager/mise/) · [Automerge](https://docs.renovatebot.com/key-concepts/automerge/) · [Release Please](https://github.com/googleapis/release-please)。既存の配布構成を利用 |
| 秘密情報 | [SOPS](https://getsops.io/docs/) · [mise連携](https://mise.jdx.dev/environments/secrets/sops.html) · [Gitleaks](https://github.com/gitleaks/gitleaks)。秘密をログや会話に出さない。独立した検査ジョブは追加しない |
| 実行資材 | [agrの設計思想](https://zenn.dev/kafka2306/articles/9f9997babac335) · [公式Agent Skills配布仕様](https://agentskills.io/specification)。既存資材から選び、個別のインストール手順を複製しない |

PCのメモリ・電力計測は `mise run pc-opt-sample`（読み取り専用サンプル追記）・`mise run pc-opt-check`（安全な候補判定、差分なしはexit 1）・`mise run pc-opt-summarize -- --days 7`（0トークン集計。0=予算内、1=超過か欠測、2=破損行・読取不能などのエラー）を使い、明示時のみ `uv run --no-project --python 3.12 scripts/pc_optimize.py apply` / `rollback --backup-dir DIR` を実行する。

ランタイム衛生・回復分類・差分スキップは `mise run doctor`（0トークン、正常0/警告1/阻害2。有効な自動化が2回連続で結果未達、または実行記録を読めない場合は警告）・`mise run outcomes -- [--days N]`（Orcaの実行記録とItemから到達率・失敗原因・証拠のない完了と、完了メモかコメントに `使用先: <実際に使った場所>` の行がある完了（使用済み）を数える。2026-12-23以降の完了で使用先がなければ `doctor` は警告する。改善の前後比較はこの数値を使う）・`uv run --no-project --python 3.12 python -B skills/autocatalyze/scripts/orca-preflight.py classify-error <signal>`（上限付き回復方針）・`mise run consolidate-precheck -- --input PATH --state-file FILE [--commit-state]`（不変時exit 1でLLMスキップ、変化時exit 0、入力欠落exit 2）・`mise run usage-audit -- --day YYYY-MM-DD --compact [--html PATH] [--max-session-tokens N] [--max-session-hours H]`（OpenCode DB/log/`tool-output`/Codex/Pi読み取り専用集計＋長大・長期セッション検出、`--wsl-root` 明示時のみWSL探索）を使う。`mise run skills-export` は既定で共通文書を同梱せず正本リンクへ書き換え（`--include-common-docs` / `--offline` で同梱）、dirty checkoutはexit 2で拒否する（`--allow-dirty` で解除）。
`mise run local-llm-lock -- --slot SLUG [--lock-dir DIR] [--label TEXT] [--wait-ms MS] (--check | --run -- CMD...)` は直接GPU/llama.cppを起動する処理（検証・評価・性能計測・モデル取得）専用であり、gatewayでFIFO直列化済みのHTTP呼び出し元（pi/bots/automations）には絶対に使わない。
`mise run trim-output -- [--input PATH] [--max-lines N] [--max-bytes N] [--head N] [--tail N] [--max-errors N] [--save-dir DIR]` は0トークンで過大出力を先頭・中間エラー（重複除去・行番号付き）・末尾へ圧縮し、上限内はそのまま出力する。

転用キットは `mise run transfer-kit -- scaffold TARGET --kit SLUG --domain DOMAIN --title TITLE` で雛形を作り、`mise run transfer-kit -- validate KIT_DIR` で `transfer-kit.json` の来歴・機械ゲート（ケースは `kind` が `positive`/`negative`/`error` で、それぞれ `machine_gate.exit_codes` の `pass`/`fail`/`error` 終了コードを `expect_exit` に指定。既定は0/1/2）・人間確認ブリーフ・既存手順の変更/廃止を検証する。`--execute` を付けると機械ゲートを同梱フィクスチャに対して実行して期待終了コードと出力を確認する。契約の正本は [transfer_kit.py](../../scripts/transfer_kit.py)。

## Helium 実績パターン（Claude 再現・0トークン）

1. **退避・容量削減（bundle + verify + LEDGER）**
   ```sh
   mise run hygiene-vault-audit -- --root PATH --top 10 --min-mb 50
   mise run hygiene-quarantine -- --dest DEST --git-bundle --ledger DEST/LEDGER.md TARGET...
   ```
   `0`=検証済み退避 / `2`=bundle・verify・SHA不一致、対象欠損、またはgitリポジトリのHEADが `origin/main` に含まれない・確認できない（移動前停止。解除フラグなし）。
2. **誤った「異常なし」防止（3値終了コード + Orca CLI 解決）**
   走査系は `0`=行動対象あり / `1`=差分なし正常 / `2`=走査失敗 `scan_failed` を守る。Windows で GUI の `Orca.exe`（rc=3罠）を拾わないよう `resolve_orca_cli()`（`ORCA_CLI_COMMAND` → `orca.cmd` 同居 `orca.exe` → `%LOCALAPPDATA%\Programs\orca\resources\bin\orca.exe`）を使う。
3. **DuckDB 安全ビルド（単一 `uv py312` + アトミック入替）**
   ```sh
   mise run dbt-build
   ```
   一時DBへ書き込み、`dbt build` が `0` のときだけ `os.replace()` で本番DBへ差し替え。DuckDB v69/v68 クラッシュを単一 pin で防止。
4. **`.agents/skills` 二重コピー検知**
   ```sh
   mise run hygiene-preflight -- --repo .
   ```
   symlink / Windows Directory Junction 以外の実体ディレクトリを検出し `1` で通知。
5. **他bot所有リポジトリの除外**
   ```sh
   mise run hygiene-preflight -- --repo . --owner-targets owned.json --fail-on-dirty-upstream ../upstream
   ```
   非所有repoは `0` でスキップ、上流dirty時は0トークンで `1` 終了。
6. **定量 UI・サイレントエラー監査（KaihenFactory PR #47 方式）**
   状態別の固定文字数・`#[allow(dead_code)]`・サイレントエラー・反転エラーの件数を変更前後で実測し、口頭判断を排除する。

**ブランチ規約の優先順位**：リポジトリ固有規約がブランチ作成を禁じる場合とグローバル規約が `main` 直 push を禁じる場合が衝突したら、リポジトリ明示の正本ブランチ規約に従い、リモート保護エラー時は黙って停止せず即報告する。

## 運用最適化ルール（2026-12-27・Item 617）

出典は bots-manager の全エージェント共通規約（`governance/agent-operational-rules.md`）と Kafstyler `AGENTS.md`。AGENTS.md には要約だけを置き、判定は次の機械検査に従う。

### 実行・再試行・ブロッカー

- 親ブロッカーは1つだけにする。同一経路への並列再試行は禁止する。環境に届かない作業（例: サンドボックスから WSL に届かない）で停滞した作業者は即停止し、Item を `Waiting` に戻す。
- 同一例外で連続失敗する自動化は放置せず `disabled` へ隔離する。Item が待つ自動化が `disabled` なら、Item に注記して是正する。
- 1目的1ディスパッチャ。bot ごとに同じ目的の自動化を複製しない（同じ `prompt`、または有効な同名の自動化は重複）。

### 正本・成果物

- 本番ディレクトリに `.bak*` / `.staged*` を残さない（ゼロ原則）。退避は専用のアーカイブ（`~/.local/state/local-llm-archive/<date>-<item>/`）へ移す。
- 廃止した設計文書は、タイトルだけでなく本文冒頭に `Superseded` と明記する（frontmatter に `superseded_by:` を持つ文書が対象）。

### 滞留とオーナー不変条件

- `queued_requests` の蓄積を `status: ok` のまま健全扱いしない。`>= 10` は `CONGESTED` と明示して報告する（判定は bots-manager 側の `enforce_ops_rules.py`）。
- オーナー不変条件は回避目的で変更・縮小・減速しない: 最大速度と定期自動化の既定は `pi`（オーナーの上書きを除く）。コンテキスト長・キュー上限・タイムアウトはハードコードせず各ホストの正本設定を実行時参照する — DESKTOP-SMJEQON（Basalt）は `~/.local/etc/basalt_config.json`（現行 `max-context=262144`・`max-queue=256`）と `~/.local/bin/dory_ondemand_proxy.py`（現行 `MAX_CONCURRENT=256`・`QUEUE_WAIT_TIMEOUT_S=900`）、Frontier 側は `bots-manager` 正本（`active.env` / `enforce_ops_rules.py`）に従う。

### 機械検査（0トークン・読み取り専用）

`mise run doctor` の `ops_rules` 項目が次を検査する。違反は警告（exit 1）で、証拠（ファイル名・自動化ID・Item番号）を出す。

| 検査 | 違反の定義 |
| --- | --- |
| `live_backup_files` | リポジトリ内（追跡・未追跡・無視を含む）の `*.bak*` / `*.staged*` |
| `production_backup_files` | エージェント本番ディレクトリ（`~/.codex/skills/kafstyler`・`~/.agents/skills`・`~/.gemini/config`・`~/.pi/agent`・`~/.config/opencode`・`~/.local/bin`・orca の claude-profiles）内の `*.bak*` / `*.staged*`（`--agent-home` で指定） |
| `superseded_without_banner` | `superseded_by:` を持つ `.md` の先頭1200字に `Superseded` がない |
| `automation.duplicate_enabled` | 有効な自動化の同名、または同一 `prompt` |
| `automation.disabled_wait_refs` | 未完了の Item の待機文が、無効化された自動化のIDプレフィックス（8字）を指す |
| `automation.measured` | Orca の自動化・Item を読めない（未計測は緑にしない） |

規約の同期ドリフト（`plugin_mirror`）と連続失敗（`delivery.stuck_automations`）は既存項目が検査する。WSL の `active.env`・`queued_requests` は `enforce_ops_rules.py` が検査し、本リポジトリの doctor の対象外。
