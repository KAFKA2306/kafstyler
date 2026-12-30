---
type: guide
description: "エージェント・連携の実行契約（COMMANDS.mdから原文移動）"
tags:
  - kafstyler/operation
---

索引は [COMMANDS.md](../../COMMANDS.md) を正本とする。

## エージェント・連携

| 対象 | 実行入口・契約 |
| --- | --- |
| Kafstyler | [既存8 Skills](../../MISSION.md#8-skillsの役割)と[各CLIへの導入](../../README.md#プラグインの使い方) |
| 共通配布 | `mise run skills-export --output PATH`：[導入手順](../../README.md#プラグインの使い方)。標準Agent SkillsとGemini Apps用ZIPを生成する。Muse Code・Orca・他ハーネスの配置は公式仕様に従う |
| 外部Skill | [Agent Skills仕様](https://agentskills.io/specification)：SKILL.mdと必要時のscripts・references・assets |
| ツール接続 | [MCP Tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)：認可済みサーバーのtools/list・tools/call、宣言済み入出力 |
| HTTP API | [OpenAPI](https://spec.openapis.org/oas/latest.html)：対象サービスの採用版とoperationId・入力・認証 |
| Codex | [プラグイン](https://developers.openai.com/plugins/build/plugins) · [Skills](https://learn.chatgpt.com/docs/build-skills) |
| Antigravity | [CLI](https://antigravity.google/docs/getting-started?tab=cli) · [Headless](https://antigravity.google/docs/cli/headless/) |
| Orca | [接続入口](#orcaの操作契約) · [CLI](https://orca.dev/docs/cli/reference) · [Skills](https://orca.dev/docs/cli/skills)。導入済みなら `orca skills get orchestration --full` で契約を取得 |
| モデル候補の比較 | [モデル選定](#モデル選定)：候補比較は動的割当の一入力 |

既存実行基盤の単一書き手・認可・再開条件を守る。製品ごとの常駐実装やコマンド構文を自作しない。

### モデルと実行担当の動的割当

[計算資源の配分原則](../../MISSION.md#組織エントロピーを反転する四原則)と[原典](../bibles/agent-design.md#資源制約と動的な仕事の配分)に従い、実行ID・能力・品質・利用枠・費用・期限・進捗から最小の担当と実行順を選ぶ。

| 状況 | 割当・切替 |
| --- | --- |
| 決定的に処理できる | OS・CLI・スクリプトで実行し、LLM利用を避ける（Tier 0） |
| 定型・小さな判断 | 受入条件を満たす利用可能なローカルまたは軽量・高速モデルを選ぶ |
| 設計・重要な仲裁・高摩擦の復旧 | 下位層で受入条件を満たせない場合に限り、高能力モデルへ渡す |
| 利用枠の残量が継続に足りなくなる見込み | 提供元の残量・上限表示を監視し、強制停止前に認可済み担当へ引き継ぐか、チェックポイントで一時停止する。上限・拒否は迂回しない |
| スロットル、長い待ち、進捗停滞、作業に対する過剰性能 | 残る仕事を分割するか、受入条件を満たす別の利用可能な担当へ移す |
| 担当を切り替える | 目的・受入条件、正本とチェックポイント、確定成果、未完了箇所・判断待ち、残る枠・権限を渡す。受領後に旧担当を止め、再委譲を含む消費・権限を親の制約内に収め、単一書き手を守る |

利用枠の不明を枯渇と見なさず、推測した閾値で運用しない。適任者がいなければ再開条件を残して停止する。既存の実行ID・利用計測・案件正本を使い、新しい割当台帳を設けない。

**既定担当の正本。** 既定の担当（provider ごとの model と effort）は bots-manager の `governance/default-models.json` が唯一の正であり、本契約・[AGENTS.md](../../AGENTS.md)・[COMMANDS.md](../../COMMANDS.md) はそのキーを動的に参照する。`providers` の `codex`・`claude`・`antigravity` の `model` と `effort` は、起動時にその正本から読む。具体的なモデルIDや effort 値を契約文書へ複製しない。`exempt` に入る `pi` は対象外で、ローカル既定は `active.env` / `models.json` の動的管理に従う。

#### モデル選定

利用可能なモデル、予算、品質要件は導入先が指定する。第三者スコア・価格・パレートフロントで候補を選び、実行環境での利用可能性と区別する。取得元が非公式ミラーなら原典と取得経路を区別する。候補名・ベンチマークIDを実行IDと見なさず、認可済み環境が提供する実行IDと利用枠から選ぶ。対応が不明なら推測で起動しない。[選定器](../../skills/adjudicate/scripts/select-models.mjs)は `mise run model-select --policy PATH` で実行する。設定は `benchmark_source`（repository、url、pointer、max_source_age_days）、`benchmark`、`price`（input_weight、output_weight、max_usd）、`providers`、`quality_fraction`、`score_first` を持つ。結果は標準出力または `--write --output PATH` で利用先に保存する。`--resolve SKILL --output PATH` で保存結果を参照する。


**定額枠の使い分け（Orca Botsを含む）。** 最大化する対象は期限内の検証済み成果であり、消費トークン数ではない。

- 起動時に利用可能な認可済みプラン・実行ID・残量・更新時刻を取得する。既契約の未消化枠とローカルの追加負荷を優先して評価し、未契約のサービスや超過従量課金は自動で有効にしない。利用枠を意図的に使い切るための無価値な作業は禁止する。
- [Artificial Analysis](https://artificialanalysis.ai/leaderboards/models/) の同一版・推論設定の知能とタスク当たり費用を候補選定に使う。APIトークン単価、APIタスク費用、月額枠の実効費用を区別し、非公開の定額枠を推定値で埋めない。モデルの利用可否・上限は [Codex](https://developers.openai.com/codex/pricing/)、[Antigravity](https://antigravity.google/docs/models/)、[OpenCode Go](https://opencode.ai/ja/console/go) の公式情報と実行環境を照合する。Goのモデル別上限は共通枠の単独使用時の値であり合算しない。
- 定型処理・探索・独立検証は軽量モデル、通常の実装は品質条件を満たす費用対効果の高いモデル、難しい設計・障害・不可逆性の高い判断は高能力モデルへ割り当てる。Codex・Antigravity の既定担当は正本 `default-models.json` の `providers` を参照し、OpenCode Goの高能力・Flash系は候補として扱う。モデルのファミリー名や製品名で担当を固定せず、名称やサービスだけで担当を決めない。高能力担当から具体的な受入条件付きで安価な担当へ渡し、失敗・品質未達は原因を確認して必要な場合だけ昇格する。
- 候補は同じ受入条件・推論設定ごとの品質、実消費枠・費用、期限で比較し、利用可能な別候補が全指標で同等以上かつ一つ以上で優れる担当を通常割当から除外する。独立枠の残量・更新時刻、専門能力、権限、速度が違う場合は同一資源として扱わず、実行時に残る候補を再計算する。Goの月額枠による試算は同一料金基準でのみ比較し、CodexやAntigravityの非公開枠と混同しない。
- 実案件の受入条件を満たした成果数、完了時間、再作業、実消費枠・費用を既存履歴で比較し、同等品質なら少ない資源で達成する担当を選ぶ。ベンチマーク順位やリクエスト数を実成果の代用にしない。枠切替時は既存状態から再開し、同一案件の重複実行と書き込み競合を避ける。

#### 実測パレート配分（正本・更新規則）

既存の [orca_usage_audit.py](../../skills/autocatalyze/scripts/orca_usage_audit.py) `--pareto` が OpenCode DB・Codex・Pi の実履歴（生プロンプト非保存）を `(source, provider, model)` 単位で集計し、`cost_group`（`cloud_priced` / `local_zero_cost` / `subscription_or_unpriced`）を分離したままパレート比較する。第三者スコア選定の [select-models.mjs](../../skills/adjudicate/scripts/select-models.mjs) とは入力を混同せず、外部ポリシーJSONを更新する前に実測軸と未測軸を切り分けて確認する。

- **0トークン更新コマンド**:
  `uv run --no-project --managed-python --python 3.12 python -B skills/autocatalyze/scripts/orca_usage_audit.py --pareto --exclude-window START_ISO..END_ISO [--min-pareto-samples 10] [--html PATH]`
- **実測軸と未測軸**: 比較対象は `cache_hit_ratio`（高ほど良い）・`actionable_error_rate`（Piの空 `errorMessage` ノイズ除外、低ほど良い）・`cost_per_1m_tokens`（`cloud_priced` 同士のみ、低ほど良い）。`unmeasured_axes`（`task_quality`, `wall_latency_p95`）は同等と仮定しない。ローカル推論の量子化容量計算は `#139` / `bots manager` の管轄。
- **更新規則**: 既知の障害期間（例: `2026-12-20T00:00:00+09:00..2026-12-20T10:05:00+09:00`）は `--exclude-window` で除外し、`excluded_windows` 件数を明示する。`records < --min-pareto-samples`（既定 `10`）は `insufficient_samples` として判定から外す。他Botの本番設定を変更する前は必ずオーナー承認を得る。

#### ローカル推論の継続性

- 利用枠：受入条件を満たすローカル推論を優先する。週間・短期の残量と更新時刻を共有枠単位で確認し、枠不足時はクラウド依存工程だけ保留する。
- 接続・寿命：認可された推論入口を一元化し、各呼出元から準備完了を確認する。共有サーバーはOSが監督し、推論基盤がアイドル解放と再ロードを担う。
- 容量：整形済み入力と出力予約の合計を送信前に計測し、実効コンテキスト容量内に収める。
- 負荷：同時実行数・待機列・期限を制限し、接続・読込・待機・生成を区別する。一時障害は期限内にバックオフ付きで再試行し、反映状態から再開する。

[llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)・[systemd](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html)の標準機能を優先し、複数モデル管理には[llama-swap](https://github.com/mostlygeek/llama-swap)も比較する。実環境の障害条件で同等の機能・安全性・資源解放を確認して旧管理処理を廃止する。

### エージェントの起動・再開・拡張

| 操作 | 定義済みの入口 |
| --- | --- |
| 未完了作業の引き渡し | `mise run handoff --repo PATH --task - --runner agy --runner codex --runner claude`。承認済みの作業本文を標準入力へ渡す。 起動前に正本のスキル本文を一つ組み込む（既定 `autocatalyze`、切替は `--skill NAME`）。欠落・不正ならrunnerは起動しない。標準エラーのスキル名とSHA-256は投入した版を示し、成果への適用は既存の `--verify` で別に確認する。`--runner` はその案件で許可された順に指定する。起動前に `--require-path PATH`、`--ensure-dir PATH`、`--require-env NAME`、`--require-cmd NAME`、`--require-head SHA`、`--check CMD` を必要に応じて反復指定できる。環境変数の値は表示しない。runner成功後、Git状態・祖先・公開確認を通過してから反復 `--verify CMD` を実行し、一つでも失敗すればhandoffも失敗する。コマンドは引数分割してshellなしで実行する。排他中に終了後のcheckoutとHEADの祖先関係も検査し、違反は成功にしない。Windowsはmsvcrt排他とプロセスツリー停止、POSIXはflockとプロセスグループ停止を使う。既定でoriginを必須とし、排他中・起動前にorigin/mainを30秒以内で取得してfast-forwardのみ許す。履歴分岐・取得失敗はAI起動前に停止し、既存コミットを破棄しない。終了時に取得済みHEADと異なる場合だけ実際のorigin/mainを30秒以内で再照合する。未反映・読取失敗・origin変更は成功にしない。ローカル完結が認可された案件だけ `--local-only` を指定する。Gitの一致はデプロイや受入条件の達成を証明しないため、呼び出し元は対象の公開先・実行結果で確認する。 [Antigravity](https://antigravity.google/docs/cli/headless/) · [Codex](https://developers.openai.com/codex/cli/) · [Claude Code](https://code.claude.com/docs/en/headless) |
| Codexの起動・再開 | `codex exec "TASK"`（単発）、`codex resume SESSION_ID`（既存）。[CLI](https://developers.openai.com/codex/cli/) · [Hooks](https://learn.chatgpt.com/docs/hooks) · [Plugin commands](https://learn.chatgpt.com/docs/developer-commands#codex-plugin) |
| Codex・ChatGPTの長期作業 | [Goals](https://developers.openai.com/cookbook/examples/codex/using_goals_in_codex) · [Codex Cloud](https://learn.chatgpt.com/docs/cloud) · [Scheduled tasks](https://learn.chatgpt.com/docs/automations) · [Dots](https://learn.chatgpt.com/docs/dots/tasks-and-memory)。採用環境でのみ利用 |
| OpenAIの非同期API | [Agents API sessions](https://developers.openai.com/api/docs/guides/agents-api/sessions) · [Automations](https://developers.openai.com/api/docs/guides/agents-api/sessions/automations) · [Session webhooks](https://developers.openai.com/api/docs/guides/agents-api/sessions/webhooks) · [Errors](https://developers.openai.com/api/docs/guides/agents-api/errors) · [Responses background mode](https://developers.openai.com/api/docs/guides/background)。既存IDと認可を再利用 |
| Antigravity拡張・実行 | `agy plugin install URL`（既存配布契約）。[Plugin作成](https://antigravity.google/docs/build-plugins/) · [JSON Schema](https://antigravity.google/schemas/v1/plugin.json) · [認証](https://antigravity.google/docs/install?tab=cli) · [Headless](https://antigravity.google/docs/cli/headless/) |
| DeepSeek Harness | `npx @deepseek-ai/dsh@VERSION web --no-open`。VERSIONは採用済みnpm版に置き換える。[公式README](https://github.com/deepseek-ai/deepseek-harness) · [公式操作・拡張](https://deepseek-harness.github.io/deepseek-harness/)。開発プレビューのため版とプロファイルを固定し、未導入なら自動起動しない |
| 共通の監督 | [tj-loop Skill](https://github.com/laiso/tj-loop/blob/8bc68994165cd2834bbbf3048fe3dd917b35c290/tj-loop/SKILL.md) · [agent-sessions-supervisor Skill](https://github.com/laiso/agent-sessions/blob/7bc74d7179de52cdbfe020700c434d60c5d68901/skills/agent-sessions-supervisor/SKILL.md) · [CLI README](https://github.com/laiso/agent-sessions/blob/7bc74d7179de52cdbfe020700c434d60c5d68901/README.md)。採用版checkout内で `./agent-sessions --source orca --format json`（一覧）、`./agent-sessions read TARGET`（読取）、認可された相手に限り `./agent-sessions send TARGET MESSAGE`（一度だけ送信）。既存ワーカーの観測・連絡に限定し、二重監督しない |
| 代替基盤 | [Rex](https://www.superlogical.com/rex/docs/installation) · [agent-dispatchの既存実装](https://github.com/shotayagami/agent-dispatch/tree/2fee8ad4f8644a1e6849ea14cf39d3f614e28a86) · [Symphony](https://openai.com/index/open-source-codex-orchestration-symphony/)。役割の不足があるときだけ置換候補にする |

### Orcaの操作契約

Orcaの状態を変える前に、実行版のSkillと返却されたIDを使う。基本の入口は `orca status --json`、作業場所は `orca worktree current --json`。Windows/macOSでは `orca`、Linuxでは `orca-ide`。一次資料は[CLI](https://orca.dev/docs/cli/reference)、[Orchestration](https://orca.dev/docs/cli/orchestration)、[Automations](https://orca.dev/docs/cli/automations)、[Bots](https://orca.dev/docs/bots)。版ごとの引数と復旧契約は `orca skills get orca-cli --full` / `orca skills get orchestration --full` を優先する。

#### 公式参照と作業者の共通契約

Orcaの仕様本文はここに複製しない。必要な操作は次の動的参照で確認する。

- `orca skills get orca-cli --reference bots|items|automations`（用途別の参照）、`orca skills get orchestration`（Orchestrationの版固有手順）、および各コマンドの `--help`。

worker・agentは次の3点を守る。

1. 案件作業は、まず `orca bot item show <n>` で受付内容を読み、既存のワークツリー・パスを起点にする。
2. `find /` などルート無制限の走査、無制限再帰の `grep` を使わない。対象ディレクトリと境界（パス・深さ・対象拡張子）を明示して検索する。
3. 仕様が新しいOrca操作は記憶でコマンドを組み立てず、先に公式skillまたは `--help` で確認する。

#### 役割を選ぶ

| 機能 | 使う場面と正本 |
| --- | --- |
| Bot | 目的・担当領域・道具・会話・Item・Automationを持つ継続的なエージェント。責務はBotの説明とSOULに置き、MISSIONやAGENTSの代わりにしない |
| Item | Botに渡す個別の受付・進捗・判断待ち。人の判断はNeeds you、外部条件待ちは理由付きWaiting。同じhostのBotへ再割当すると引継ぎとして起動し、自分への割当では起動しない。再割当でもリンク・コメント・状態を保つ。担当BotのItemに紐づけて起動するには `worker-start --item ITEM_NUMBER` を使う。自分のItemはIn progressになるが、Needs you中は維持され、他BotのItemは状態を変えない |
| Workspace | 実際に編集・実行する既存worktreeまたはfolder。Kafstylerではmainの既存checkoutを使い、同じcheckoutの書込み担当を一人にする |
| Run | Orchestrationの永続名前空間とホーム受信箱。workerの配置やスケジュールは担わない |
| Task | Run内の成果・依存関係付き作業。状態はpending / ready / dispatched / completed / failed / blocked |
| Dispatch | Taskの一回のworker実行試行。worker_doneの完了権限と通信先になる |
| Automation | Botまたはprojectの予定・connector event・webhook起動。反復または実イベントが必要な場合にだけ作り、`--precheck` とrun履歴で条件・結果を確認する |

単発のBot仕事や継続受付はItemを使う。複数workerの依存・再試行・完了を追跡する必要がある場合だけRun/Task/Dispatchを使う。繰返し・connectorイベント・webhookで起動する仕事はAutomationにし、単発の待ちはOrchestrationのTaskやBotのItemへ記録する。既存実行状態に独立台帳を重ねない。

#### Orchestration・通信・復旧

```sh
orca skills get orchestration --full
orca orchestration run-create --objective "目的"
orca orchestration task-create --spec "成果・完了条件" --task-title "作業名" --run RUN_ID
orca orchestration worker-start --task TASK_ID --run RUN_ID --worktree current --agent codex
orca orchestration send --type worker_done --subject "完了" --body "成果・残件" --task-id TASK_ID --dispatch-id DISPATCH_ID --outcome succeeded
```

`task-create` の依存指定は必要な場合だけ行う。開始後は同じOrca checkoutに別の書込みworkerを重ねず、Orcaの通知を待つ。起床通知がメッセージ全体を含む場合はその内容を処理し、`check --run RUN_ID` を指示された場合だけ未読mailを読む。通常の `check` はFIFOで一件を受領済みにする。`--peek` は消費しない。`send` は受信先を起こすが、配達は読了を意味しない。workerは `ask` で判断を求め、完了時はtask IDとdispatch IDを付けた `worker_done --outcome succeeded|failed` を一度だけ送る。成功はTaskをcompleted、失敗報告はfailedにする。作業が完了していても見つけた不具合があれば、失敗を隠さず成果と不具合を報告する。

通常はpending（依存待ち）→ ready → dispatched → completed/failed。判断gateでblockedになることもある。workerが報告せず終了したDispatchは失敗になり、Taskは通常readyへ戻る。`--retry-of` による連続3回のDispatch失敗でcircuit breakerがTaskをfailedにする。worker自身のfailed報告はこの回数に含まれない。`lost` や `stop_unknown` は終了の証拠ではない。停止・再試行の前に `worker-show` でlivenessとstopReasonを確認する。`worker-stop` は明示的な取消に使い、停止確認が取れないときは繰り返さない。`worker-abandon` はプロセスを止めず終了も証明しない。settled後の端末解放は `worker-release`。不明な書込要求は新規IDで再実行せず、同じ返却request IDの `--retry-request` で記録済みの結果を確認する。

#### Automation

予定は `--trigger hourly|daily|weekdays|weekly`、許可されたcron/RRULE、またはBot専用の `--on EVENT`（connector event/webhook）から設定する。`--trigger` と `--on` は同じAutomationに併用できず、繰返し予定とイベント起動は別にする。Botの単発待ちは `--once --by ISO_TIME` を使える。Botは `--bot NAME` でBotのfolder内に実行し、project automationは既存worktreeに `--workspace`、新しいworktreeに `--repo` またはprojectを指定する。`--precheck COMMAND` は予定起動の直前だけ実行され、終了コード0以外・エラー・timeoutならrunをskipし、履歴に残す。手動実行時はprecheckを迂回する。`automations list/show/runs` で現在設定と結果を確認する。

Kafstylerのローカル補助は用途を分ける。`mise run orca-preflight --repo PATH` はmain・単一worktree・clean checkoutを確認するが、複数ホストの排他はしない。`mise run gate` は決定的な事前・事後条件、`mise run handoff` はOrcaのTask/Dispatch/mailを使わない単発CLI実行を担う。Orca内で追跡・通信・再試行が必要な作業にはOrchestrationを使う。これらの補助は単一書き手規則を強制する唯一の仕組みとは扱わない。

Bot HomeはItemの作成・状態・担当変更に使う。現行CLIが示す確かな構文がない操作はUIを使い、コマンドを推測しない。Orcaの標準worktree・PR挙動は[Kafstylerのmain一本規則](../../AGENTS.md#日常の不変条件)を優先し、No Worktrees等の拡張を排他の代わりにしない。

### 決定論0トークン制御面 × 隔離worktree単一書き手 × 条件付き弾性スプリット

定期確認・事前検査・完了ゲート・通知重複抑止・意図監査・質問検査はLLMを起動せず、以下の `mise` タスク（`mise.toml` 正本・すべて `--json` 対応）で決定論的に処理する。実装はすべて Python 3.12 標準ライブラリのみで fail-closed とする。

| コマンド（実装） | 主な引数 | 終了コード契約 |
| --- | --- | --- |
| `mise run safe-dispatch` ([safe_dispatch.py](../../scripts/safe_dispatch.py)) | `--repo PATH` / `--worktree PATH`（優先）, `--strict`, `--default-models PATH`, `--scan-file PATH`（反復可）, `--now ISO`, `--json` | `0`=OK/WARN、`2`=BLOCKED/ERROR（ローカルLLM予約枠 `02:00-03:00` / `10:00-11:00` / `16:00-17:00 JST`、`--strict` 時のdirty/untracked、`default-models.json` 不備やハードコードモデル検出、`--now` 不正） |
| `mise run evidence-to-done` ([evidence_to_done.py](../../scripts/evidence_to_done.py)) | `--text STR` / `--file PATH`（省略時はstdin）, `--images PATH...`, `--strict`, `--json` | `0`=PASS、`1`=`--file` 不在、`2`=FAIL（`使用先:` 欠落・プレースホルダ、PNG不在/空/ヘッダ不正/MD5重複、`--strict` 時の `TODO`/`WIP`/`FIXME`/`TBD`/`HACK`/`PENDING` や `未確認` 等のマーカー） |
| `mise run state-watch` ([state_watch.py](../../scripts/state_watch.py)) | `--file PATH` / `--url URL` / `--text STR`（省略時はstdin）, `--state PATH`, `--prev-sha256 SHA`, `--mode auto\|json\|text\|raw`, `--timeout SEC`（既定15）, `--dry-run`, `--json` | `0`=CHANGED（`canonical_sha256` 変化または初回）、`1`=NO_DIFF、`2`=FETCH_ERROR（読取/取得失敗・state JSON不正） |
| `mise run alert-dedupe` ([alert_dedupe.py](../../scripts/alert_dedupe.py)) | `--worker ID` `--task ID` `--state STR` `--state-file PATH`（必須）, `--now ISO`, `--dry-run`, `--json` | `0`=NOTIFY（新規または状態遷移）、`1`=SUPPRESS（同一状態連続）、`2`=ERROR（入力空・`--now` 不正・state JSON不正） |
| `mise run owner-intent-audit` ([owner_intent_audit.py](../../scripts/owner_intent_audit.py)) | `--path PATH`（必須・反復可・file/dir）, `--fail-on-conflict`, `--json` | `0`=PASS、`2`=FAIL（パス不在・非file/dir、または `--fail-on-conflict` 時に矛盾候補あり） |
| `mise run needs-you-lint` ([needs_you_lint.py](../../scripts/needs_you_lint.py)) | `--file PATH` / `--text JSON`（省略時はstdin）, `--require-recommended`, `--json` | `0`=PASS、`2`=FAIL（JSON不正、`--file` 不在、`question` 空/プレースホルダ、`options` 2件未満/重複、`recommended` 範囲外/不一致/bool、`--require-recommended` 時の欠落） |

**単一書き手と隔離worktree。** 既定は1リポジトリ1 `main`・1ワークツリー・同時書込み1人とする。並列作業やPR分離が必要な場合のみ隔離worktreeを割り当て、1 worktree あたり書き手は1人に限定する。

**常時Swarm回避の弾性スプリット基準。** 常駐のSwarm編成は避け、次の条件をすべて満たす場合だけ一時的に分割し、完了・統合後に畳む。

- **分割してよい条件**: 対象ファイル・worktree・状態ファイルが互いに独立しており、単一書き手を維持できる。`safe-dispatch` が `0` を返し、利用枠・キューに余力がある。
- **分割しない条件**: 同一 checkout / 同一正本への同時書込みが発生する、前段の完了が後段の設計を決める直列依存がある、または `state-watch` が `NO_DIFF`（`1`）・`safe-dispatch` が `BLOCKED`（`2`）を返した。
- **収束と完了**: 各workerの成果は `evidence-to-done`（必要時 `--images` / `--strict`）で検査し、通知は `alert-dedupe` で状態遷移時のみ送る。判断待ちを人へ返す前は `needs-you-lint` で検証する。
