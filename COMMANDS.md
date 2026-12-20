---
type: guide
description: "目的別の実行入口"
tags:
  - kafstyler/operation
---

# 実行契約

認可済みの既知コマンドは直ちに実行。共通タスクはKafstylerの配置先で `mise run TASK ARGS`。未知のタスクだけ `mise tasks`、引数は `mise run TASK --help`。以下は不足する契約だけ読む。

- [知識とデータ](#知識とデータ)
- [エージェント・連携](#エージェント連携)
- [開発・実行・運用](#開発実行運用)
- [制作・公開・分析](#制作公開分析)

既存CLI・公式Skill・miseを再利用し、版・契約の変更時だけ上流を読む。ホスト設定・秘密・費用認可は利用先に置く。不足時は停止する。新規操作は該当契約だけに追加する。

## CIのランナー選び

CIがある各リポジトリで、まず変更に無関係な処理と重複する処理を既存の起動条件から外す。同じ権限・必要な検証・入力・成果物の範囲で、前後を各3回以上、同じworkflowとイベントで測る。軽いものだけ標準の最小ランナーを試し、小型化で待ち時間や総実行時間が増えたら置き換えない。保護ルール・安全検査・配布監査と、ネットワークやOSなど独立に必要な条件は残す。

GitHub Actionsは `mise run ci-compare -- OWNER/REPO OLD_ID1,OLD_ID2,OLD_ID3 NEW_ID1,NEW_ID2,NEW_ID3`。GitHub CLIの既存認証で、同じ成功ジョブ・ステップが走った回の経過時間と全ランナーの実行秒を比べる。再実行は各runの最新attemptだけ。異なる検証、未取得、失敗、重複runは比較を拒否する。実行秒は課金分数ではなく、同名チェックでも中身や成果の同一性までは証明しない。採否は各リポジトリのPRに残し、新しい定期測定ジョブは作らない。[公式のランナー要件](https://docs.github.com/en/actions/how-tos/write-workflows/choose-where-workflows-run/choose-the-runner-for-a-job)

## 知識とデータ

**OKF v0.3**：[仕様](https://github.com/open-knowledge-format/open-knowledge-format/blob/527e81aff55992be21507e97004286789126f88c/SPEC.md) · [okf-generate](https://github.com/open-knowledge-format/open-knowledge-format/blob/527e81aff55992be21507e97004286789126f88c/skills/okf-generate/SKILL.md) · [okf-consume](https://github.com/open-knowledge-format/open-knowledge-format/blob/527e81aff55992be21507e97004286789126f88c/skills/okf-consume/SKILL.md)。生成・更新はgenerate、読取り・検索はconsumeを使う。本文の仕様を複製しない。導入先が採用版の公式Skillを配布する。

CLI検索では、採用版の上流checkoutを `OKF_ROOT` に指定し、Python 3.12とPyYAML 6.0.2はmiseタスク内でuvが管理する。初回導入時だけ上流を利用環境の外部資材ディレクトリへ取得し、`git -C "$OKF_ROOT" checkout --detach 527e81aff55992be21507e97004286789126f88c` で採用版を指定する。Kafstyler本体のブランチは変更しない。例：`mise run okf-scan ./vault --grep "topic"`。出力はJSON。入力はbundle rootと検索条件。

**Knowledge Compiler 1.3.1**：[採用版README](https://github.com/GoogleCloudPlatform/knowledge-compiler/blob/52e0f4bd2a01f2dec55c380d9ed4b42d38ace7fe/README.md) · [CLI安定性契約](https://github.com/GoogleCloudPlatform/knowledge-compiler/blob/52e0f4bd2a01f2dec55c380d9ed4b42d38ace7fe/STABILITY.md)。実行にはmiseが管理するuvとPython 3.12を使い、上流の採用コミットをmise.tomlに固定する。通常のmiseタスクには別途インストール不要。

| 操作 | 共通タスク |
| --- | --- |
| 単体CLIの明示導入 | `mise run vault-install` |
| 保管庫の初期化 | `mise run vault-init --target ./vault` |
| 原資料の取り込み | `mise run vault-extract ./source.pdf --vault ./vault` |
| 知識検索 | `mise run vault-query "topic" --vault ./vault --json` |
| 既知の誤情報を修正 | `mise run vault-correct "正しい記述" --stale "旧記述" --target "NOTE" --vault-path ./vault --apply --json` |
| グラフ表示 | `mise run vault-graph ./vault` |
| 既存の取り込み・修復・コミット | `OBSIDIAN_VAULT_PATH=/path/to/vault mise run vault-maintain` |

`vault-correct` は `--apply` がない場合は書き込まない。修正対象と新旧の記述が特定され、書き込みが認可された場合だけ実行する。上流が保持する歴史資料を改変しない。

保守の環境変数・排他・Git/非Gitモードは[既存スクリプト](skills/canonicalize/scripts/vault-maintenance.sh)を正本とする。保守タスクは書き込みを伴うため閲覧用途では使わない。

その他の形式・意味の契約：[JSON Schema 2020-12](https://json-schema.org/draft/2020-12)（構造） · [W3C PROV-O](https://www.w3.org/TR/prov-o/)（来歴） · [DCAT 3](https://www.w3.org/TR/vocab-dcat-3/)（カタログ） · [SKOS](https://www.w3.org/TR/skos-reference/)（概念） · [dbt Sources](https://docs.getdbt.com/docs/build/sources)（データ依存） · [Obsidian Properties](https://obsidian.md/help/properties)（保管庫の属性）。案件の採用形式だけを使う。

### データ処理方式の選定

| 条件 | 候補・公式根拠 |
| --- | --- |
| 広範囲の集計・結合 | [DuckDB](https://duckdb.org/why_duckdb) |
| 列の絞り込み・交換・配布 | [Parquet](https://duckdb.org/docs/current/guides/performance/file_formats)。反復分析・多数の結合はDuckDB永続テーブル |
| 複雑な変換依存関係・増分管理 | [dbt](https://docs.getdbt.com/docs/build/incremental-models) |

[DuckDBのRAM制約](https://duckdb.org/docs/current/guides/performance/how_to_tune_workloads)：`threads`、`memory_limit`、`temp_directory`、順序不要時の `preserve_insertion_order = false`。

### 知識の検索・整形・変換

| 操作 | 定義済みの入口 |
| --- | --- |
| OKFの生成・移行 | 上記の公式 `okf-generate` Skill。生成する文書に `type`、ルート目次に `okf_version: "0.3"`、サブ目次・logは仕様に従う。相対Markdownリンクを使う |
| OKFの絞り込み | `mise run okf-scan PATH --type TYPE` / `--tag TAG` / `--grep TEXT` |
| Obsidianの検索・読取 | `obsidian vault=VAULT search query="TEXT"` / `obsidian vault=VAULT read path="NOTE.md"`（[公式CLI](https://obsidian.md/help/cli)、[公式Skill](https://github.com/obsidianmd/obsidian-skills/blob/main/plugins/obsidian/skills/obsidian-cli/SKILL.md)） |
| Obsidianの属性・リンク・一覧 | [Properties](https://obsidian.md/help/properties) · [Tags](https://obsidian.md/help/tags) · [Links](https://obsidian.md/help/links) · [Bases](https://obsidian.md/help/bases)。CLI未導入なら既存Markdownを直接読む |
| Obsidian拡張 | [公式プラグイン台帳](https://github.com/obsidianmd/obsidian-releases/blob/master/community-plugins.json) · [配布契約](https://github.com/obsidianmd/obsidian-releases#community-plugins) · [対応版](https://docs.obsidian.md/Reference/Versions) |
| 知識の意味と来歴 | [Foundry Ontology](https://www.palantir.com/docs/foundry/ontology/overview/) · [Data Lineage](https://www.palantir.com/docs/foundry/data-lineage/overview/)：採用環境のオブジェクト・リンク・来歴を使う |
| dbt採用案件の操作 | `dbt ls --select SELECTOR`（対象の列挙）、`dbt run --select SELECTOR`（モデル実体化）、`dbt docs generate`（成果物生成）。[CLI](https://docs.getdbt.com/reference/dbt-commands) · [ref()](https://docs.getdbt.com/reference/dbt-jinja-functions/ref) |
| 形式変換 | `pandoc input.md -o output.docx`（[公式仕様](https://pandoc.org/MANUAL.html)）。出力形式に必要な依存は利用先で管理 |
| 構造データの入出力 | [Pydantic](https://pydantic.dev/docs/validation/latest/get-started/)：採用モデルの `model_validate` / `model_dump` を入出力契約として使う。独立した検証工程は作らない |
| 命名 | [Microsoft Naming Conventions](https://learn.microsoft.com/en-us/dotnet/standard/design-guidelines/general-naming-conventions)。対象言語・データモデルの公開契約を優先 |

## エージェント・連携

| 対象 | 実行入口・契約 |
| --- | --- |
| Kafstyler | [既存8 Skills](MISSION.md#8-skillsの役割)と[各CLIへの導入](README.md#プラグインの使い方) |
| 共通配布 | `mise run skills-export --output PATH`：[導入手順](README.md#プラグインの使い方)。標準Agent SkillsとGemini Apps用ZIPを生成する。Muse Code・Orca・他ハーネスの配置は公式仕様に従う |
| 外部Skill | [Agent Skills仕様](https://agentskills.io/specification)：SKILL.mdと必要時のscripts・references・assets |
| ツール接続 | [MCP Tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)：認可済みサーバーのtools/list・tools/call、宣言済み入出力 |
| HTTP API | [OpenAPI](https://spec.openapis.org/oas/latest.html)：対象サービスの採用版とoperationId・入力・認証 |
| Codex | [プラグイン](https://developers.openai.com/plugins/build/plugins) · [Skills](https://learn.chatgpt.com/docs/build-skills) |
| Antigravity | [CLI](https://antigravity.google/docs/getting-started?tab=cli) · [Headless](https://antigravity.google/docs/cli/headless/) |
| Orca | [接続入口](#orcaの操作契約) · [CLI](https://orca.dev/docs/cli/reference) · [Skills](https://orca.dev/docs/cli/skills)。導入済みなら `orca skills get orchestration --full` で契約を取得 |
| モデル候補の比較 | [モデル選定](#モデル選定)：候補比較は動的割当の一入力 |

既存実行基盤の単一書き手・認可・再開条件を守る。製品ごとの常駐実装やコマンド構文を自作しない。

### モデルと実行担当の動的割当

[計算資源の3層配分](AGENTS.md#計算資源の3層配分と停止契約)と[原典](BIBLES.md#資源制約と動的な仕事の配分)に従い、実行ID・能力・品質・利用枠・費用・期限・進捗から最小の担当と実行順を選ぶ。

| 状況 | 割当・切替 |
| --- | --- |
| 決定的に処理できる | OS・CLI・スクリプトで実行し、LLM利用を避ける（Tier 0） |
| 定型・小さな判断 | 受入条件を満たす利用可能なローカルまたは軽量・高速モデルを選ぶ |
| 設計・重要な仲裁・高摩擦の復旧 | 下位層で受入条件を満たせない場合に限り、高能力モデルへ渡す |
| 利用枠の残量が継続に足りなくなる見込み | 提供元の残量・上限表示を監視し、強制停止前に認可済み担当へ引き継ぐか、チェックポイントで一時停止する。上限・拒否は迂回しない |
| スロットル、長い待ち、進捗停滞、作業に対する過剰性能 | 残る仕事を分割するか、受入条件を満たす別の利用可能な担当へ移す |
| 担当を切り替える | 目的・受入条件、正本とチェックポイント、確定成果、未完了箇所・判断待ち、残る枠・権限を渡す。受領後に旧担当を止め、再委譲を含む消費・権限を親の制約内に収め、単一書き手を守る |

利用枠の不明を枯渇と見なさず、推測した閾値で運用しない。適任者がいなければ再開条件を残して停止する。既存の実行ID・利用計測・案件正本を使い、新しい割当台帳を設けない。

#### モデル選定

利用可能なモデル、予算、品質要件は導入先が指定する。第三者スコア・価格・パレートフロントで候補を選び、実行環境での利用可能性と区別する。取得元が非公式ミラーなら原典と取得経路を区別する。候補名・ベンチマークIDを実行IDと見なさず、認可済み環境が提供する実行IDと利用枠から選ぶ。対応が不明なら推測で起動しない。[選定器](skills/adjudicate/scripts/select-models.mjs)は `mise run model-select --policy PATH` で実行する。設定は `benchmark_source`（repository、url、pointer、max_source_age_days）、`benchmark`、`price`（input_weight、output_weight、max_usd）、`providers`、`quality_fraction`、`score_first` を持つ。結果は標準出力または `--write --output PATH` で利用先に保存する。`--resolve SKILL --output PATH` で保存結果を参照する。


**定額枠の使い分け（Orca Botsを含む）。** 最大化する対象は期限内の検証済み成果であり、消費トークン数ではない。

- 起動時に利用可能な認可済みプラン・実行ID・残量・更新時刻を取得する。既契約の未消化枠とローカルの追加負荷を優先して評価し、未契約のサービスや超過従量課金は自動で有効にしない。利用枠を意図的に使い切るための無価値な作業は禁止する。
- [Artificial Analysis](https://artificialanalysis.ai/leaderboards/models/) の同一版・推論設定の知能とタスク当たり費用を候補選定に使う。APIトークン単価、APIタスク費用、月額枠の実効費用を区別し、非公開の定額枠を推定値で埋めない。モデルの利用可否・上限は [Codex](https://developers.openai.com/codex/pricing/)、[Antigravity](https://antigravity.google/docs/models/)、[OpenCode Go](https://opencode.ai/ja/console/go) の公式情報と実行環境を照合する。Goのモデル別上限は共通枠の単独使用時の値であり合算しない。
- 定型処理・探索・独立検証は軽量モデル、通常の実装は品質条件を満たす費用対効果の高いモデル、難しい設計・障害・不可逆性の高い判断は高能力モデルへ割り当てる。CodexのAstra/Sol系、AntigravityのGemini系、OpenCode Goの高能力・Flash系は候補であり、名称やサービスだけで担当を固定しない。高能力担当から具体的な受入条件付きで安価な担当へ渡し、失敗・品質未達は原因を確認して必要な場合だけ昇格する。
- 候補は同じ受入条件・推論設定ごとの品質、実消費枠・費用、期限で比較し、利用可能な別候補が全指標で同等以上かつ一つ以上で優れる担当を通常割当から除外する。独立枠の残量・更新時刻、専門能力、権限、速度が違う場合は同一資源として扱わず、実行時に残る候補を再計算する。Goの月額枠による試算は同一料金基準でのみ比較し、CodexやAntigravityの非公開枠と混同しない。
- 実案件の受入条件を満たした成果数、完了時間、再作業、実消費枠・費用を既存履歴で比較し、同等品質なら少ない資源で達成する担当を選ぶ。ベンチマーク順位やリクエスト数を実成果の代用にしない。枠切替時は既存状態から再開し、同一案件の重複実行と書き込み競合を避ける。

#### ローカル推論の継続性

- 利用枠：受入条件を満たすローカル推論を優先する。週間・短期の残量と更新時刻を共有枠単位で確認し、枠不足時はクラウド依存工程だけ保留する。
- 接続・寿命：認可された推論入口を一元化し、各呼出元から準備完了を確認する。共有サーバーはOSが監督し、推論基盤がアイドル解放と再ロードを担う。
- 容量：整形済み入力と出力予約の合計を送信前に計測し、実効コンテキスト容量内に収める。
- 負荷：同時実行数・待機列・期限を制限し、接続・読込・待機・生成を区別する。一時障害は期限内にバックオフ付きで再試行し、反映状態から再開する。

[llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)・[systemd](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html)の標準機能を優先し、複数モデル管理には[llama-swap](https://github.com/mostlygeek/llama-swap)も比較する。実環境の障害条件で同等の機能・安全性・資源解放を確認して旧管理処理を廃止する。

### エージェントの起動・再開・拡張

| 操作 | 定義済みの入口 |
| --- | --- |
| 未完了作業の引き渡し | `mise run handoff --repo PATH --task - --runner agy --runner codex --runner claude`。承認済みの作業本文を標準入力へ渡す。`--runner` はその案件で許可された順に指定する。起動前に `--require-path PATH`、`--ensure-dir PATH`、`--require-env NAME`、`--require-cmd NAME`、`--require-head SHA`、`--check CMD` を必要に応じて反復指定できる。環境変数の値は表示しない。runner成功後、Git状態・祖先・公開確認を通過してから反復 `--verify CMD` を実行し、一つでも失敗すればhandoffも失敗する。コマンドは引数分割してshellなしで実行する。排他中に終了後のcheckoutとHEADの祖先関係も検査し、違反は成功にしない。Windowsはmsvcrt排他とプロセスツリー停止、POSIXはflockとプロセスグループ停止を使う。既定でoriginを必須とし、排他中・起動前にorigin/mainを30秒以内で取得してfast-forwardのみ許す。履歴分岐・取得失敗はAI起動前に停止し、既存コミットを破棄しない。終了時に取得済みHEADと異なる場合だけ実際のorigin/mainを30秒以内で再照合する。未反映・読取失敗・origin変更は成功にしない。ローカル完結が認可された案件だけ `--local-only` を指定する。Gitの一致はデプロイや受入条件の達成を証明しないため、呼び出し元は対象の公開先・実行結果で確認する。 [Antigravity](https://antigravity.google/docs/cli/headless/) · [Codex](https://developers.openai.com/codex/cli/) · [Claude Code](https://code.claude.com/docs/en/headless) |
| Codexの起動・再開 | `codex exec "TASK"`（単発）、`codex resume SESSION_ID`（既存）。[CLI](https://developers.openai.com/codex/cli/) · [Hooks](https://learn.chatgpt.com/docs/hooks) · [Plugin commands](https://learn.chatgpt.com/docs/developer-commands#codex-plugin) |
| Codex・ChatGPTの長期作業 | [Goals](https://developers.openai.com/cookbook/examples/codex/using_goals_in_codex) · [Codex Cloud](https://learn.chatgpt.com/docs/cloud) · [Scheduled tasks](https://learn.chatgpt.com/docs/automations) · [Dots](https://learn.chatgpt.com/docs/dots/tasks-and-memory)。採用環境でのみ利用 |
| OpenAIの非同期API | [Agents API sessions](https://developers.openai.com/api/docs/guides/agents-api/sessions) · [Automations](https://developers.openai.com/api/docs/guides/agents-api/sessions/automations) · [Session webhooks](https://developers.openai.com/api/docs/guides/agents-api/sessions/webhooks) · [Errors](https://developers.openai.com/api/docs/guides/agents-api/errors) · [Responses background mode](https://developers.openai.com/api/docs/guides/background)。既存IDと認可を再利用 |
| Antigravity拡張・実行 | `agy plugin install URL`（既存配布契約）。[Plugin作成](https://antigravity.google/docs/build-plugins/) · [JSON Schema](https://antigravity.google/schemas/v1/plugin.json) · [認証](https://antigravity.google/docs/install?tab=cli) · [Headless](https://antigravity.google/docs/cli/headless/) |
| DeepSeek Harness | `npx @deepseek-ai/dsh@VERSION web --no-open`。VERSIONは採用済みnpm版に置き換える。[公式README](https://github.com/deepseek-ai/deepseek-harness) · [公式操作・拡張](https://deepseek-harness.github.io/deepseek-harness/)。開発プレビューのため版とプロファイルを固定し、未導入なら自動起動しない |
| 共通の監督 | [tj-loop Skill](https://github.com/laiso/tj-loop/blob/8bc68994165cd2834bbbf3048fe3dd917b35c290/tj-loop/SKILL.md) · [agent-sessions-supervisor Skill](https://github.com/laiso/agent-sessions/blob/7bc74d7179de52cdbfe020700c434d60c5d68901/skills/agent-sessions-supervisor/SKILL.md) · [CLI README](https://github.com/laiso/agent-sessions/blob/7bc74d7179de52cdbfe020700c434d60c5d68901/README.md)。採用版checkout内で `./agent-sessions --source orca --format json`（一覧）、`./agent-sessions read TARGET`（読取）、認可された相手に限り `./agent-sessions send TARGET MESSAGE`（一度だけ送信）。既存ワーカーの観測・連絡に限定し、二重監督しない |
| 代替基盤 | [Rex](https://www.superlogical.com/rex/docs/installation) · [agent-dispatchの既存実装](https://github.com/shotayagami/agent-dispatch/tree/2fee8ad4f8644a1e6849ea14cf39d3f614e28a86) · [Symphony](https://openai.com/index/open-source-codex-orchestration-symphony/)。役割の不足があるときだけ置換候補にする |

### Orcaの操作契約

Orcaの状態を変える前に、実行版のSkillと返却されたIDを使う。基本の入口は `orca status --json`、作業場所は `orca worktree current --json`。Windows/macOSでは `orca`、Linuxでは `orca-ide`。一次資料は[CLI](https://orca.dev/docs/cli/reference)、[Orchestration](https://orca.dev/docs/cli/orchestration)、[Automations](https://orca.dev/docs/cli/automations)、[Bots](https://orca.dev/docs/bots)。版ごとの引数と復旧契約は `orca skills get orca-cli --full` / `orca skills get orchestration --full` を優先する。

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

Bot HomeはItemの作成・状態・担当変更に使う。現行CLIが示す確かな構文がない操作はUIを使い、コマンドを推測しない。Orcaの標準worktree・PR挙動は[Kafstylerのmain一本規則](AGENTS.md#gitの作業状態)を優先し、No Worktrees等の拡張を排他の代わりにしない。

## 開発・実行・運用

標準コマンドに独自ラッパーを重ねない。案件の定型処理は利用先のmiseタスクへ定義し、横断する契約だけ共有する。

### 変更範囲の探索・検証・復元

- 探索・編集：文字列は [`rg -n PATTERN PATH`](https://github.com/BurntSushi/ripgrep)、構文は [ast-grep](https://ast-grep.github.io/guide/rewrite-code)、依存関係は [Entire Graph](https://github.com/entireio/entire-graph/blob/main/docs/commands.md) の `query`・`impact`、dbtは [manifest](https://docs.getdbt.com/reference/artifacts/manifest-json)・[ノード選択](https://docs.getdbt.com/reference/node-selection/syntax)。置換前に対象を確認する。構文一致は意味の等価性を、依存解析は完全性や認可を保証しない。
- 検証・復元：Git差分と既存miseタスクを使い、確かな依存関係で検証範囲を絞る。不明なら必要な範囲を広げ、重要な不変条件には既存の性質ベーステストを使う。復元時は自分の変更だけを戻し、公開済みなら必要に応じて `git revert` する。
- 文脈：標準CLIで必要な範囲を取得し、不足する場合だけ [RTK](https://github.com/rtk-ai/rtk) を試す。診断・根拠の欠落時は原出力を読む。
- 来歴：既存履歴で不足する場合だけ [Entire Checkpoint](https://docs.entire.com/quickstart) を検討し、記録前に秘密情報・保存対象・保持期間・[ローカル保持設定](https://docs.entire.com/guides/checkpoints/keep-checkpoints-local) を確認する。未認可の外部送信は禁止。

導入は[採否手順](skills/adjudicate/SKILL.md#比較手順)に従い、実消費トークンを含む総負担が減る既存処理だけ置換する。推定節約量を実測としない。必須依存・重複フック・常時索引・新規同期・専用検証工程は増やさない。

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

PCのメモリ・電力計測は `mise run pc-opt-sample`（読み取り専用サンプル追記）・`mise run pc-opt-check`（安全な候補判定、差分なしはexit 1）・`mise run pc-opt-summarize -- --days 7`（0トークン集計）を使い、明示時のみ `uv run --no-project --python 3.12 scripts/pc_optimize.py apply` / `rollback --backup-dir DIR` を実行する。

ランタイム衛生・回復分類・差分スキップは `mise run doctor`（0トークン・2秒未満、正常0/警告1/阻害2）・`uv run --no-project --python 3.12 python -B skills/autocatalyze/scripts/orca-preflight.py classify-error <signal>`（上限付き回復方針）・`mise run consolidate-precheck -- --input PATH --state-file FILE [--commit-state]`（不変時exit 1でLLMスキップ、変化時exit 0、入力欠落exit 2）・`mise run usage-audit -- --day YYYY-MM-DD --compact [--html PATH] [--max-session-tokens N] [--max-session-hours H]`（OpenCode DB/log/`tool-output`/Codex/Pi読み取り専用集計＋長大・長期セッション検出、`--wsl-root` 明示時のみWSL探索）を使う。`mise run skills-export` は既定で共通文書を同梱せず正本リンクへ書き換え（`--include-common-docs` / `--offline` で同梱）、dirty checkoutはexit 2で拒否する（`--allow-dirty` で解除）。
`mise run local-llm-lock -- --slot SLUG [--lock-dir DIR] [--label TEXT] [--wait-ms MS] (--check | --run -- CMD...)` は直接GPU/llama.cppを起動する処理（検証・評価・性能計測・モデル取得）専用であり、gatewayでFIFO直列化済みのHTTP呼び出し元（pi/bots/automations）には絶対に使わない。
`mise run trim-output -- [--input PATH] [--max-lines N] [--max-bytes N] [--head N] [--tail N] [--max-errors N] [--save-dir DIR]` は0トークンで過大出力を先頭・中間エラー（重複除去・行番号付き）・末尾へ圧縮し、上限内はそのまま出力する。

転用キットは `mise run transfer-kit -- scaffold TARGET --kit SLUG --domain DOMAIN --title TITLE` で雛形を作り、`mise run transfer-kit -- validate KIT_DIR` で `transfer-kit.json` の来歴・機械ゲート（ケースは `kind` が `positive`/`negative`/`error` で、それぞれ `machine_gate.exit_codes` の `pass`/`fail`/`error` 終了コードを `expect_exit` に指定。既定は0/1/2）・人間確認ブリーフ・既存手順の変更/廃止を検証する。`--execute` を付けると機械ゲートを同梱フィクスチャに対して実行して期待終了コードと出力を確認する。契約の正本は [transfer_kit.py](scripts/transfer_kit.py)。

## 制作・公開・分析

製品固有のworkflow、Unityプロジェクト、公開先、データ契約、取引方針は対象案件の正本に置く。ここへ個別設定や成果を転記しない。

### 共通デザインの適用

制作・改修前に導入先が指定するデザイン正本を取得し、実装・生成の必須入力とする。取得不能・必須トークン欠落時は該当制作を止める。正確な数値適用が必要な画像は決定的な描画処理を使う。

KAFKA2306の制作では[design](https://github.com/KAFKA2306/design)の[AGENTS.md](https://github.com/KAFKA2306/design/blob/main/AGENTS.md)、[トークン正本](https://github.com/KAFKA2306/design/blob/main/tokens/foundation.tokens.json)、[生成CSS](https://github.com/KAFKA2306/design/blob/main/styles/tokens.css)を使う。Web UIは利用先の採用版・既存同期入口を使い、画面・図表・バッジ・文書・画像生成にも用途に応じて共通視覚契約を適用する。

- 明示指定がない限りライトモード。紺（ネイビー系）は全テーマ・全制作物で使用しない。利用者が明示したテーマ選択は尊重するが、紺色禁止は維持する。
- 角丸・余白スケール・書体・影・操作寸法の具体値はトークン正本から取得する。無影・小さな角丸・抑制した余白で統一し、数値や色コードをKafstylerや利用先へ転記しない。粗いポインタの操作寸法にはdesignの共通タッチターゲットを使う。
- 導入先固有の色・テーマ・寸法等はその正本を更新する。designの正本とこの契約が矛盾する場合は、認可範囲でdesignの正本・生成経路を先に修正する。利用先での独自パレットやフォールバックによる迂回を禁止する。上流修正が未認可・不能なら該当制作を止め、原因と再開条件を示す。
#### 色彩・デザイン・UIの実装契約

初見の利用者が目的・現在の状態・次の操作をすぐ理解できるよう、最重要情報と一つの判断を先に示し、詳細は必要時に開けるようにする。人間向けの入口では内部ID・実行ログ・機械用の分類を主役にせず、必要な根拠と探索の経路を残す。用語・配置・状態を一貫させ、不要な説明・装飾・操作を除く。対象端末で実際に操作し、読込・空・失敗・狭幅・キーボード操作を必要に応じて確かめる。

視覚表現は[人間のための体験設計](MISSION.md#人間のための体験設計)に従い、利用者の目的達成、理解、感性を支える。第一印象・操作・利用後に残る価値を考え、色や装飾だけで代替しない。[色彩・アクセシビリティの原典](BIBLES.md#色彩アクセシビリティデザインシステム)と導入先のデザイン正本を参照する。

- 正本：共有する色・寸法・書体・余白は型付きDTCGトークンJSONに一元化し、CSS・型等は生成する。UI側の生値・独自複製を禁止する。Base → Functional → Componentの責務を分離し、利用側は役割トークンを参照する。Component固有の定義は必要な場合だけ。モード間は役割名を維持し差分のみ管理する。CSSはカスタムプロパティと必要に応じたカスケードレイヤーで統治する。未定義の必須トークンを任意の色や値で隠さない。
- 色彩：色相・明度・彩度を区別し、パレット設計にはOKLCHを優先する。意味色の役割を固定し、前景・背景の組を定義する。色だけで分類や状態を伝えず、文字・形状・模様・アイコン等を併用する。明度・彩度差で識別性を確保し、装飾色を機能色に流用しない。
- WCAG 2.2 AA：通常文字4.5:1以上、大きな文字（24 CSS px以上または約18.67 CSS px以上の太字）3:1以上、識別に必要なUI部品・状態・グラフィック3:1以上を実際の隣接色に対して確保する。通常面・補助面・各テーマを含める。適用除外は達成基準に従い、装飾境界全般に3:1を強制しない。OKLCH明度差をコントラスト比の代用にしない。
- 可読性と操作：相対的な文字サイズ、欧文80文字・日本語40文字以内を目安にした行長、自然な行揃え、最小限の強調、テキストのマークアップを用いる。拡大・狭幅でのリフローと利用者の文字間隔変更に耐える。ポインタのターゲットは原則24×24 CSS px以上（SC 2.5.8の例外を区別し、導入先のより厳しい寸法を優先）。ネイティブHTMLを優先し、必要なARIA・APGに従うキーボード操作、フォーカス表示、適切な状態通知を実装する。動きは必要最小限にし、prefers-reduced-motionを尊重する。
- 減算：装飾、影、過剰な丸み・アニメーション、独自部品を追加する前に、削除・統合・標準HTML/CSS・既存部品を選ぶ。視覚的階層は意味構造・余白・配置・必要な境界で示す。
- Web画面は、本文・表・リンクをまずHTMLで返す。事前に作れる画面は静的に生成し、リクエストごとに内容が変わる画面はサーバーで描画する。HTMLとCSSで足りる操作にJavaScriptは送らない。必要な場合も、操作する部品だけに読み込ませる。[Astro Islands](https://docs.astro.build/en/concepts/islands/)
- 完成条件：Contract（型・Props・正本トークン）、State（利用可能・読込・空・失敗・利用不能・必要な未確認状態と遷移）、Accessibility（WCAG 2.2 AA・意味・操作）、Journey（利用者の主目的をキーボードを含む操作で完遂）の4層を実装契約とする。外観だけで完成としない。

### デスクトップGUIの選定

新規の汎用デスクトップGUIは [Rust + GPUI](https://gpui.rs/) を第一候補とし、Electronの新規採用は原則行わない。対応OS・機能・アクセシビリティ・配布・上流の変更リスクを比較し、既存Web資産の再利用など合理性があればTauri等を選ぶ。既存製品は一律移植せず、同条件の実測と総保守負担で判断する。Rustはmise、依存・ビルドはCargoとロックファイルを用いる。

### 制作・公開・情報収集の具体操作

| 操作 | 定義済みの入口 |
| --- | --- |
| UIの構造と部品 | [Journey](https://github.com/KAFKA2306/design/blob/main/registry/ui/product/journey.ts) · [Decision](https://github.com/KAFKA2306/design/blob/main/registry/ui/product/decision.tsx) · [Content Schema](https://github.com/KAFKA2306/design/blob/main/artifacts/content.schema.json) · [Tokens](https://github.com/KAFKA2306/design/blob/main/tokens/foundation.tokens.json) · [Frontend Skill](https://github.com/KAFKA2306/design/blob/main/skills/frontend-design/SKILL.md)。利用先のdesign.config.jsonで採用版を指定 |
| 画面の生成 | [DemoLab](https://github.com/google-gemini/demolab#installation)、公式Skillを利用 |
| ComfyUIの選定・生成 | [公式文書](https://docs.comfy.org/) · [案件共通のworkflow選定](https://github.com/KAFKA2306/comfyui-workflows-factory/blob/main/docs/knowledge/best-workflows.md) → [公式テンプレート](https://github.com/Comfy-Org/workflow_templates) → [Workflow JSON](https://github.com/Comfy-Org/docs/blob/main/specs/workflow_json.mdx)。採用ノード・モデル・seed・入力・出力は案件workflowに固定 |
| 3D生成 | [Tripo Studio](https://www.tripo3d.ai/product-doc) · [Tripo API](https://developers.tripo3d.ai/en/docs/introduction) · [ComfyUI nodes](https://developers.tripo3d.ai/en/docs/comfyui-nodes)。画像からの復元、形状、トポロジー、動作の要求でモデルを選択 |
| 宣言的3Dモデリング | [Forma公式Skill](https://github.com/wrong-nebula/forma/blob/main/SKILL.md) · [公式CLI・MCP・WASM](https://github.com/wrong-nebula/forma#for-ai-agents)。寸法指定の小物・筐体・機械部品・メッシュの簡略化に適する場合に選ぶ。単位・座標・出力形式を明示し、strictの形状制約を実行時に適用する。単発はCLI、対話的編集は既存MCP接続を使う。採用版・ライセンスは利用先で管理し、リギング・アニメーション等はBlender等に委ねる。 |
| 3D編集・自動化 | `blender -b FILE.blend --python SCRIPT.py` / [Blender CLI](https://docs.blender.org/manual/en/latest/advanced/command_line/)。Unityは既存プロジェクトの[Unity MCP](https://github.com/CoplayDev/unity-mcp)または[Editorバッチ実行](https://docs.unity3d.com/2022.3/Documentation/Manual/EditorCommandLineArguments.html)を選ぶ。GUI不要の処理は `-batchmode`、描画不要なら `-nographics`、描画が必要ならグラフィックス環境を用意する。終了コード・ログ・必要な成果物で成否を確認 |
| Unity環境の準備 | [公式CLI](https://docs.unity.com/en-us/unity-cli/use-unity-cli)で採用版・必要なモジュールを導入し、`unity preflight --format json` の認証・ライセンス・Editor・利用条件の実状態を確認する（終了コード0だけでは準備完了でない）。[セキュリティ契約](https://docs.unity.com/en-us/unity-cli/unity-cli-security)に従い、信頼できる隔離環境・安全な資格情報保管を使う。コンテナは公式非対応。権限エラーを成功に置き換えず原因を解消する |
| VRChat | [指定Unity版](https://creators.vrchat.com/sdk/upgrade/current-unity-version/)と[VPM](https://vcc.docs.vrchat.com/vpm/)を正本とし、既存環境がなければ公式テンプレートと[VPM CLI](https://vcc.docs.vrchat.com/vpm/cli/)または[vrc-get](https://github.com/vrc-get/vrc-get)で構築する。Worlds・AvatarsのSDKと設定を分離し、採用Editor版・依存・ロックを案件に保持する。[Worlds MCP](https://github.com/swax/UnityMCP-VRC) · [unity-agent](https://github.com/lighfu/unity-agent) · [Modular Avatar Skill](https://github.com/lighfu/unity-agent/blob/master/Editor/Skills/modular-avatar.md) · [Avatar Build Skill](https://github.com/lighfu/unity-agent/blob/master/Editor/Skills/avatar-build.md)。実際のコンパイル・対象ビルドを区別し、アップロードは認可済みアカウントのみ |
| 文書・記事 | `npx zenn new:article` / `npx zenn preview`（[Zenn CLI](https://zenn.dev/zenn/articles/zenn-cli-guide)）。[日本語編集](https://imoz.jp/humanizer.ja.txt) · [imozuru](https://github.com/MaryCache/imozuru) · [yomiyasu](https://github.com/nanaism/yomiyasu)：didactizationで用途に合う既存資材のみ使用 |
| 図・可視化 | [Mermaid](https://mermaid.js.org/intro/) · [Graphviz](https://graphviz.org/documentation/)。必要なときだけ成果物に含める |
| 画像・動画・音声 | `magick INPUT OUTPUT`（[ImageMagick](https://imagemagick.org/script/command-line-processing.php)）、`ffmpeg -i INPUT OUTPUT`（[FFmpeg](https://ffmpeg.org/ffmpeg.html)）。出力形式・コーデックは案件で指定 |
| 市場・企業・金融 | 指数は[MSCI](https://www.msci.com/indexes/index-resources/index-methodology)・[S&P](https://www.spglobal.com/spdji/en/methodology/article/sp-us-indices-methodology/)方法論、企業は対象の開示・一次データ、信用構造は[BIS](https://www.bis.org/)・[ECB](https://www.ecb.europa.eu/)の公式公開資料。時点依存の数値・データIDを共通台帳に固定しない |
| 公開検索・GEO/AEO | [公開情報運用指針](https://zenn.dev/kafka2306/articles/6dd453d941b99f)。取得先と原文を分け、案件で必要な出典・データを保持する |

### 制作APIの入出力

生成・ダウンロードは明示的な呼び出しに限る。有料APIの生成・後処理は認可済みのアカウント・費用・モデル・入力で公式APIを直接使う。接続先・秘密は利用環境から渡す。

| 操作 | 実行契約 |
| --- | --- |
| ComfyUIローカル実行 | 認可済み `COMFY_URL` を指定し、GUI保存形式と区別したAPI用グラフを `mise run comfy-submit WORKFLOW.json` → `mise run comfy-history PROMPT_ID` → `mise run comfy-output FILENAME SUBFOLDER TYPE DESTINATION` で処理する（ルート直下のSUBFOLDERは空文字）。API形式のグラフJSONを `POST /prompt` の `prompt` に渡す。返却された `prompt_id` で `GET /history/{prompt_id}` を取得し、出力のfilename/subfolder/typeで `GET /view` を呼ぶ。[公式ルート](https://github.com/Comfy-Org/docs/blob/main/ja/development/comfyui-server/comms_routes.mdx) · [公式例](https://github.com/Comfy-Org/docs/blob/main/ja/development/comfyui-server/api-examples.mdx) |
| Tripo v3 | 既存タスクは `mise run tripo-task TASK_ID`（`TRIPO_API_KEY` は秘密管理から注入）。`POST /v3/files` で素材を登録、`POST /v3/generation/image-to-model` または `/v3/generation/multiview-to-model` で生成し、`GET /v3/tasks/{task_id}` で状態・成果URLを取得する。基点は `https://openapi.tripo3d.ai`、Bearer認証。HTTP成功とAPIの `code=0` を区別し、`status=success` の成果URLだけを利用する。[v3公式契約](https://developers.tripo3d.ai/en/docs/introduction) · [ライフサイクル](https://developers.tripo3d.ai/ja/docs/task-lifecycle) |
| Tripo後処理 | 同じv3契約の `POST /v3/models/texture`、`/v3/models/convert`、`/v3/mesh/decimate`、`/v3/animations/rig`、`/v3/animations/retarget` を要件に応じて使う。対象のモデル・タスクIDを明示し、旧v2契約と混ぜない |

使用するモデル・ノード・API版・入力JSON・出力先は案件の正本に固定する。
