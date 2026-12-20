---
name: autocatalyze
description: "MISSIONから仕事を自律選定し実装・制作・公開まで進める。定時・イベント・中断再開・既存エージェントの監督を担う。"
---

# 自律実行

[共通規約](../../AGENTS.md) に従う。

## 判断の根拠

- [かふかの原典](../../references/bibles/kafka-originals.md)：次に解くべき一件を選び、Issue駆動で引き継ぎ、Crash-Driven Developmentに従って失敗を隠さず止める。
- [エージェント設計](../../references/bibles/agent-design.md)：Anthropicの最小構成・委任範囲・状態継承、Erlang/OTPの監督原則、AWSの冪等性から、実行・監督・再開方法を選ぶ。
- [開発の原理](../../references/bibles/dev-principles.md)：UNIXの責務分離、DORAの主線統合、Google SREのToil削減を運用設計に用いる。

## 一件を成果まで進める

1. MISSION・既存Issue・利用結果・障害・費用から、利用者の理解・判断・実現できることを最も増やす一件を選ぶ。基盤改善はその成果への寄与で選ぶ。未依頼の根本問題は [reconceptualize](../reconceptualize/SKILL.md) で扱う。期待便益が改善費用を上回らなければ現状維持を選ぶ。
2. 対象、仕様、成果、入力、権限、費用、書き手を特定する。[canonicalize](../canonicalize/SKILL.md) の参照を使い、既存担当・作業場所を再利用する。
3. 正規の実行入口・更新契約を確認し、実行可能な仕事から着手する。コード変更の探索・検証・復元は [変更範囲の実行契約](../../references/commands/dev-and-ops.md#変更範囲の探索検証復元) に従い、未知の操作は [実行索引](../../COMMANDS.md)、判断は必要に応じて [adjudicate](../adjudicate/SKILL.md)・[disprove](../disprove/SKILL.md) を使う。
4. 価値の仮説を確かめられる最小の成果を実装・制作し、認可済み公開先へ届ける。利用者の入口から実際に使えることを確かめ、価値を生まない作業は広げない。体験設計は [experientialize](../experientialize/SKILL.md)、破壊的移行は [decommission](../decommission/SKILL.md)、文章は [didactization](../didactization/SKILL.md) を使う。
5. 共通Git規約に従いmainへ非強制更新する。完了した既存Issueは閉じ、未完了なら原因と再開条件を残す。

未達なら停止箇所と次の一手を既存Issue・定期タスクに渡し、次回はそこから実行する。ローカル担当へは [handoff](../../references/commands/agents-and-orchestration.md#エージェント連携) で承認済みの本文をそのまま渡す。同じ箇所で止まったら原因を直すか別の手段へ切り替える。

## エージェント実行構造の選択

単体・既存CLIを起点とし、単体で達成できない理由がある場合だけ構造を増やす。[エージェント設計の原典](../../references/bibles/agent-design.md)を参照する。

- 確定処理・認可・必須順序・閉じた分岐は既存コードや実行基盤に委ね、曖昧な判断だけモデルへ渡す。独立した読み取りは並列化できるが、合流に必要な結果が欠けた状態で依存処理を進めない。専門担当は責務・必要な文脈・道具が明確に分かれる場合だけ使う。
- 複数担当で仮説・解法を探索する必要がある場合は、同じ目的・制約・一次情報から互いの途中結論を見ずに候補を出し、選択・依存作業・実装の段階で必要な情報を共有する。意見の一致を独立した根拠の代わりにしない。単体・独立並列・協調・専門分担は課題の不確実性、依存関係、費用に応じて選び、実行中も必要な境界で切り替える。
- 各実行境界で[動的割当契約](../../references/commands/agents-and-orchestration.md#モデルと実行担当の動的割当)を適用し、軽量担当で足りる箇所を移譲する。
- 反復は試行上限内で外部操作の結果を次の判断に使い、成果が得られたら終了する。認可待ちは実行基盤で中断・再開する。
- 道具は必要な責務と権限に絞り、読み取りと副作用を区別する。実行時の入力・権限・エラー契約に従い、副作用の再試行は冪等な操作か既存の反映状態を使う。
- 引き継ぐ情報を実行中の状態、確定事実、再利用できる知見、成果物の四つに分ける。既存のセッション・案件正本・知識正本・公開先を使い、必要な識別子、事実、出典、未完了箇所だけを渡す。推測を確定事実にせず、知見は出典と訂正・削除可能性を保持する。新規の記憶DB・状態台帳は作らない。

## 常駐・定期・イベント・再開

- 起動：[常駐・差分保守の共通規約](../../AGENTS.md#外部実装を利用する常駐差分保守)に従い、権限・費用・期限を引き継ぐ。
- 差分：取得→ID・更新識別子による差分判定→必要な処理→反映→必要な通知。取得成功かつ差分なしならnoop。
- 再開：既存案件と正本から最後に反映された成果、未完了工程、判断待ちを読み、未完了箇所から続ける。応答途絶時は反映済みかを外部状態から判断し二重処理を避ける。
- 障害：[失敗を隠さない実行](../../AGENTS.md#失敗を隠さない実行)に従う。権限者の判断が必要な問いは具体化して既存受付経路へ渡す。
- 監督：既存セッションの状態、担当、進捗、障害、判断待ちを読む。正常な担当へ余計な指示を送らない。必要な場合だけ認可済み担当に具体的な再開指示を渡し、競合する担当を増やさない。

## 実行入口

- Orca：[操作契約](../../references/commands/agents-and-orchestration.md#orcaの操作契約) に従い、既存Workspace・checkoutと受付・監督経路を使う。
- Codex、Antigravity、公式Skill、tj-loop、agent-sessions：起動・再開・監督は [エージェント実行契約](../../references/commands/agents-and-orchestration.md#エージェント連携)。既存セッションIDを保持し別の仕組みを重ねない。
- Orcaのローカル利用量・日別ベースライン・差分確認は `uv run --offline --no-project --python 3.12 python skills/autocatalyze/scripts/orca_usage_audit.py --day YYYY-MM-DD --compact` を使う。初回は `--save-baseline PATH`、比較時は同じ日付で `--before PATH` を付ける。欠測をゼロにせず、同じ実行IDを重複加算しない。
- [知識取り込み・保守](../../references/commands/knowledge-and-data.md#知識とデータ)、[開発・配布](../../references/commands/dev-and-ops.md#開発実行運用)、[制作・公開](../../references/commands/publish-and-analysis.md#制作公開分析)。

返すものは利用者が得た成果と参照先、何が分かったか、次に価値を生む一手、必要な障害・再開条件。
