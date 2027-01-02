---
type: reference
description: "エージェント設計の原典（BIBLES.mdから原文移動）"
tags:
  - kafstyler/canon
---

台帳索引は [BIBLES.md](../../BIBLES.md) を正本とする。

## エージェント設計

### 実行と停止
- [van der Aalstほか・Workflow Patterns（2003）](https://doi.org/10.1023/A:1022883727209)：逐次、分岐、並列、合流などの制御構造を実行基盤に依存せず選ぶ。
- [Google Cloud・Graph Workflows in ADK](https://cloud.google.com/blog/topics/developers-practitioners/graph-workflows-in-adk-everything-you-need-to-know)：確定条件の分岐、依存関係、並列処理の合流、承認待ちと再開を実行基盤に委ねる。
- [Anthropic・Building effective AI agents](https://www.anthropic.com/research/building-effective-agents)：最小の構成から始め、決定的な手順と自律判断を分ける。
- [Google Cloud・Choose a design pattern for your agentic AI system](https://docs.cloud.google.com/architecture/choose-design-pattern-agentic-ai-system)：単体から始め、固定順序・独立処理・専門分担・条件分岐・反復に必要な構成だけ選ぶ。
- [Anthropic・Trustworthy agents in practice](https://www.anthropic.com/research/trustworthy-agents)：自律性と委任範囲を区別する。
- [Chenほか・Knowing When to Stop: The Evidence-Action Gap in Coding Agents](https://arxiv.org/abs/2610.31895)：障害の証拠と再試行・引き継ぎの判断を結ぶ。
- [Gloaguenほか・Coding Agents Don't Know When to Act](https://www.sri.inf.ethz.ch/publications/gloaguen2026coding)：介入すべき条件を考える。
- [Jeongほか・TIDE: Proactive Multi-Problem Discovery via Template-Guided Iteration](https://arxiv.org/abs/2606.04743)：複数の問題を発見する探索の原理を参照する。
- [Anthropic・Measuring AI agent autonomy in practice](https://www.anthropic.com/research/measuring-agent-autonomy)：自律性を稼働時間だけでなく介入条件から捉える。

### 決定表とエージェント判断（DMN 1.6）
- [OMG・Decision Model and Notation (DMN), v1.6](https://www.omg.org/spec/DMN/1.6/)：決定要件・決定ロジックと決定表の一次標準。入力節（input clause）が入力式・値を定め、出力節（output clause）が出力を定め、hit policy が一致した規則から返す結果を定める。実装例として、[Camunda 8.8・Hit policy](https://docs.camunda.io/docs/8.8/components/modeler/dmn/decision-table-hit-policy/) は `UNIQUE` で複数規則が一致した場合の評価失敗を説明する。後者の具体的なエラー処理は実装依存であり、標準の意味と分ける。

決定表、確率的モデル、意思決定エージェントは役割が異なる。決定表は、完全に宣言された入力、ルール、hit policy、式言語と実行契約のもとで、閉じた規則を再現可能に適用する。確率的モデルは学習済みのパラメーターから確率・スコアや推定を出し、意思決定エージェントは観測・ツール実行・意味解釈をつないで行動案を作る。確率推定や開かれた意味解釈を、決定表の結果と同一視しない。

dbt の実測値と状態を、識別子・観測時刻・品質や欠損状態とともに決定表へ渡し、明示したポリシー結果を bot の許可済み動作へ対応付ける。閉じた条件、検証、しきい値、再現可能なタスク・環境設定、正確な状態は決定的なコードとツールで処理し、モデルは意味の曖昧さに限って使う。モデルの意味判断はポリシーに渡す証拠であり、単独では権限にならず、人間の承認境界を越えない。

- `UNIQUE` は既定の hit policy で、最大一つの規則だけが一致できる。同じ入力に複数規則が一致する表は欠陥として修正する。重なりを許す hit policy は、重なった場合の業務上の意味が明示されているときだけ選ぶ。
- 規則が一致しない場合、既定出力が宣言されていればその値、なければ `null` が返る。これは「否」や `false` を意味しない。既定出力または一致しない場合の明示状態（例: 保留・要確認）を定義し、未定義の結果を bot の実行許可へ変換しない。
- 欠損・不明は `false` や数値 `0` で代用せず、`null` または明示した状態値として表す。FEEL の `null` は真偽値・数値とは別だが、FEEL では式の評価エラーも `null` になり得る。欠損と評価エラーの区別が必要なら、入力品質を別フィールドで運ぶか、採用する式言語と実装のエラー契約を明示する。
- 適用範囲は、入力を測定・型付けでき、規則と結果を列挙できる判断である。同一の全入力、固定した DMN 定義・式言語・エンジン版でも結果が変わる、隠れた状態や未記録入力に結果が依存する、または結果が実際には確率推定・意味判断に左右されるなら、決定表の再現性という前提は反証される。外部依存を特定・固定できなければ、その部分を確率的判断または未確定として扱い、決定済みと報告しない。
- 決定的ツールの出力を要約するときも、終了コードと完全な証拠へのパスを残す。出力バイト数の減少だけでは、全体のトークン数や費用が下がったとは判断しない。

### 資源制約と動的な仕事の配分
- [Smith・The Contract Net Protocol (1980)](https://doi.org/10.1109/TC.1980.1675516)：仕事の募集・能力や負荷に応じた応札・割当によって、固定担当に依存しない分散配分を設計する。
- [Ye・Tan・Agent Contracts (2026)](https://arxiv.org/abs/2601.08815v3)：入出力・成功条件・時間・資源上限を委譲契約として扱い、再委譲の合計が親の資源制約を超えないようにする。限定的な実験に基づく提案であり、全環境での削減効果は保証しない。
- [Ongほか・RouteLLM (2025)](https://arxiv.org/abs/2406.18665v4)：品質要件と費用の関係から実行時にモデルを選ぶ。評価対象のモデルとタスクに依存するため、固定順位や汎用的な性能保証と見なさない。

### マルチエージェントの採用と適用境界（Anthropic聖典採用・Item 673）
Anthropic一次資料を聖典採用する。単体・最小構成を既定とし（[Building effective AI agents](https://www.anthropic.com/research/building-effective-agents) 参照）、複数エージェント化は以下の実証と適用境界で判断する。
- [Anthropic・How we built our multi-agent research system](https://www.anthropic.com/research/multi-agent-research-system)：breadth-first researchで+90.2%の性能向上。一方、トークン消費は約15倍になるため、並列探索の価値が費用に見合う課題に限定する。
- [Anthropic・Claude Code Agent Teams](https://docs.anthropic.com/en/docs/claude-code/agent-teams)：共有タスクと直接連携を持つチーム構成の公式設計を参照する。
- [MAST（Cemriほか・2025）](https://arxiv.org/abs/2503.13657)：マルチエージェント系では41–86.7%の失敗率と14の失敗モードが報告されており、協調設計の欠陥を前提に検証・停止条件を設ける。
- [MIT・Towards a Science of Scaling Agent Systems](https://www.media.mit.edu/projects/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/overview/)：単体成功率が45%超の課題では協調利益がゼロまたは負になり得るため、無条件の分割・並列化を避ける。
- [AgentPrune（Zhangほか・2024）](https://arxiv.org/abs/2410.02506)：エージェント間通信グラフのsparse化で費用を$43.7→$5.6へ削減。全結合通信を避け、必要な辺だけを残す。

人間の統治対象は、単体LLMへの作業委任、複数担当の役割分担、オーケストレータによるモデルと順序の選択、群体の目標と資源制約、次段階の目的と評価基準へ移りうる。これは固定の導入順や製品構成ではなく、各仕事の目的・受入条件・資源範囲に合わせて担当と実行環境を選び直すための発展軸である。

### ハーネスと状態の継承
- [黒澤・Claude たちの伝書鳩になっていたので、ハーネスを1から作り直してみた](https://zenn.dev/trust/articles/claude-code-harness-redesign)：人間や単一の統括役への伝言の集中を避け、認可された共有状態と担当間の直接連携を使う。再開時は最新の役割・手順を取得し、訂正は適用範囲に応じた正本に戻す。実践事例であり、状態の陳腐化と長期記憶は未解決。新規の監視・検証工程を義務づけない。
- [Google Cloud・Choose your agentic AI architecture components](https://docs.cloud.google.com/architecture/choose-agentic-ai-architecture-components)：セッション内の状態とセッションを越える記憶を分離し、必要な情報だけ取得する。
- [Lauren Tan・pstack: Steer with principle names](https://github.com/cursor/plugins/blob/main/pstack/docs/guide/08-principles.md)：目的に応じた原則の選択、追加前の削減、決定的処理の外部化、可逆的な作業の自律実行を判断する。個別の検証・並列実行手順は共通規約に優先しない。
- [Anthropic・Effective harnesses for long-running agents](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents)：セッションの外に進捗と成果を保持する。
- [OpenAI・Harness engineering](https://openai.com/index/harness-engineering/)：エージェントが必要な文脈を環境から得られる構造を作る。
- [Anthropic・Effective context engineering for AI agents](https://www.anthropic.com/research/effective-context-engineering-for-ai-agents)：文脈の選択、圧縮、引き継ぎを設計する。
- [Anthropic・The components of agent memory](https://www.anthropic.com/research/components-of-agent-memory)：記憶の役割と保持条件を区別する。
- [Anthropic・Scaling Managed Agents with stable interfaces](https://www.anthropic.com/research/managed-agents)：状態と実行環境の分離という設計原理を参照する。
- [Anthropic・Building always-on agents](https://claude.com/resources/articles/building-always-on-agents)：イベント、記憶、権限、通知を分離する。
- [Chip Huyen・AI Engineering](https://www.oreilly.com/library/view/ai-engineering/9781098166298/)：AIシステムの目的、制約、構成を考える。
- [Manning・Agent Engineering](https://www.manning.com/books/agent-engineering)：エージェントシステムの設計方法を参照する。

### 改善の判断
- [RRSI（2026）](https://arxiv.org/abs/2609.24972)：改善に使った課題と評価する課題を分け、変更を小さく保ち、固有課題への過適合・費用増・不要な変更を除く。限られたモデル・評価環境の研究であり、全案件の改善や自動採用を保証しない。
- [Harness²（2026）](https://arxiv.org/abs/2610.14224)：同条件の試行で変更の効果を比較し、別案件に転用できる知見だけ引き継ぐ。追加試行の推論費用も含め、実行基盤の多重化は要求しない。
- [Gloaguenほか・Evaluating AGENTS.md (2026)](https://arxiv.org/abs/2602.11988)：評価対象では指示ファイルが一般に成功率を改善せず、推論費用が平均20%以上増えた。非標準の規約を優先し、追加指示の効果は対象タスクで比較する。
- [Agent Management Science（原文）](https://agent-sciences.org/blog/ams/)・[公開実験資料](https://github.com/agent-sciences/agent-management-science-results)：探索時の独立性と協調時の情報共有を区別し、課題・依存関係・費用に応じて組織構造を選ぶ。数学・プログラム再構築の限定的な実験であり、単一試行、計算費用の差、モデルによる証明判定、自己改善ログ未公開という制約がある。普遍的な性能保証や独立検証工程の義務としない。
- [Anthropic・Demystifying evals for AI agents](https://www.anthropic.com/research/demystifying-evals-for-ai-agents)：回答の自己申告と環境に残った結果を区別し、総合成績だけでなく既存能力の喪失にも注意する。
- [Anthropic・Harness design for long-running application development](https://www.anthropic.com/research/harness-design-long-running-apps)：生成と判断の責務を分け、目的に沿う具体的な判断条件を設ける。複数エージェント構成は必要な場合に限る。

### 監督と障害
- [METR・Takeaways from practicing incident investigation](https://metr.org/notes/2026-12-01-takeaways-from-practicing-incident-investigation/)：実行権限と基盤の認証情報の分離、独立した履歴による事実把握、事後の自己正当化と原因・意図・深刻さの判断を区別する。限定的な事例に基づく予備的研究ノートであり、意図的欺瞞の一般的証明ではない。既存の事故調査・判断に適用し、新規監査や常時記録を義務づけない。
- [Erlang/OTP・Supervisor Principles](https://www.erlang.org/doc/system/sup_princ.html)：実行者と監督者を分離し、再起動の範囲を制御する。
- [AWS・Making retries safe with idempotent APIs](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/)：再試行による二重反映を防ぐ。
- [Google SRE・Monitoring Distributed Systems](https://sre.google/sre-book/monitoring-distributed-systems/)：内部の稼働と利用者に現れる症状を区別する。
- [Google SRE・Addressing Cascading Failures](https://sre.google/sre-book/addressing-cascading-failures/)：有限の処理能力に対する受付制御・待機列・負荷遮断で連鎖障害を防ぐ。
- [AWS・Timeouts, retries, and backoff with jitter](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/)：実測に基づく期限、有限の再試行、バックオフとジッターで一時障害の増幅を防ぐ。

### 7層構成と境界契約（2026-12-30 オーナー確定・厳密版）
全体の名前：**kafstyler**。推測や未検証の完了表現を含めず、未導入・未接続のものは「要確認/未導入」ラベルを残す。

| 層 | 構成要素（厳密版） | 粒度 | 主キー | 単一書き手 | 失敗時動作 | 二重書き防止 | 状態・備考 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 規約 | kafstyler, スキル8件, 聖典 | 1判断・1規約更新 | `item_id` / commit SHA | 規約・手順の正本（Git `main`） | 判断不能・根拠不足は停止して確認 | 単一正本・1ワークツリー・1書き手 | 運用中 |
| 実行 | Orca, Codex, Antigravity, pi, hermes | 1ディスパッチ・1セッション・1成果物 | `task_id` + `dispatch_id` / `session_id` / `run_id` | Orca runtime / 担当エージェント | 例外を隠さず報告・通知し親へ返す | 1目的1ディスパッチャ / 冪等キー | 運用中（Antigravity・hermesのStopゲート連携は要確認） |
| 常駐 | Hermes フック, cron, orca | 1イベント・1定期実行 | `hook_id` / `job_id` + `run_at` | 各常駐ランタイム | 連続失敗は `disabled` へ隔離・通知 | 排他ロック / 1目的1ディスパッチャ | 運用中（Hermes フックの詳細範囲は要確認） |
| 定量 | dbt, DuckDB | 1レコード・1集計モデル | モデルごとの業務主キー | dbt build / run | fail-closed（欠損・型不一致で失敗） | incremental unique key / 全件再構築 | 運用中 |
| 記憶 | Git, orca, Obsidian, Graphiti | 1コミット・1状態・1ノート・1エピソード | commit SHA / `session_id` / ノートパス / `episode_id` | 各正本（Git `main` 等） | 欠損・競合を表面化 | 単一書き手 / 冪等キー | Git・orca・Obsidianは運用中、**Graphitiは要確認/未導入（DESKTOP-SMJEQON 側では未導入・Docker 不在、upstream 未実装・未接続）** |
| 目 | dlt, RSSHub, changedetection | 1取得イベント・1差分 | `source_id` + `fetched_at` / コンテンツhash | 各取得・監視ジョブ | Fail Loud（取得失敗を記録し停止） | hash / 取得時刻による重複排除 | **dlt・RSSHub・changedetectionは要確認/未導入（DESKTOP-SMJEQON 側では未導入・Docker 不在）**。現行は `state_watch` / `source_watch_gate` / `watch_primary_sources` の3系統重複あり |
| 推論 | Neutrino-2, Muse-Glimmer, basalt | 1推論リクエスト | `request_id` | 各推論エンドポイント | タイムアウト・失敗をそのまま返す | 再試行上限・キュー制御 | sui（DESKTOP-SMJEQON）実測で `Muse-Glimmer-1.5-30B` / `basalt` が `127.0.0.1:18788 (proxy) / 8080` で稼働中、`Neutrino-2` は frontier 側（接続状況は要確認） |

#### 未接続TOP3
1. **定量 ↔ 記憶（Graphiti）**（dbt + DuckDB と Graphiti の連携は未実装・未接続）
2. **目 → 記憶（Graphiti）**（一次取得から Graphiti への記憶投入は未実装・未接続）
3. **実行（Orca） → 外部接点**（Orca から接点・sui等への直接通知経路は未接続）

#### 目の3系統重複
- `state_watch` / `source_watch_gate` / `watch_primary_sources` の3系統が並存しており、整理・統合は未実施。
