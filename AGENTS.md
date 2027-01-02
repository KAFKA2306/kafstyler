---
type: policy
description: "AIの仕事を使える成果まで進める共通規約（常時読込要約）"
tags:
  - kafstyler/policy
---

# Kafstylerの作業規約

目的は [MISSION](MISSION.md#人間のための体験設計)。操作は [COMMANDS](COMMANDS.md)、出力の詳細は [人間向け出力の共通契約](references/commands/publish-and-analysis.md#人間向け出力の共通契約)。本文書には毎ターン守る最小の約束だけを置く。

## 自律でやり切る範囲

- 可逆なローカル調査・編集・最小検証・`main`への逐次コミットは、再確認せず最後まで進める。
- 既存のOS・CLI・`mise`・`uv`・正本・受付経路をそのまま使い、LLMは未確定の判断に集中させる。
- 差分がない定期保守はそのまま完了とし、価値のある仕事へ資源を回す。

## 止まって確認する3本線

以下は実行せず止まって権限者の確認を得る。

1. **秘密・認証**：秘密・認証情報・トークンをログ・会話・Gitに出す操作。
2. **認可外の外部副作用**：権限外の送信・支出・認証や権限の変更・本番や利用者データの書込み・使命変更。公開は、オーナーが 2026-12-25 に AI の実行を指示したため権限内であり、AI が実行する（人間の作業にしない）。公開先の規約が自動化を禁じる操作は、オーナーが規約上の禁止の恐れを承知で個別に許可した場合に限り実行する。VRChat の自分のアバター・ワールドの自動アップロードは 2026-12-25 に許可済み（他人向けは対象外）。
3. **破壊的Git・保護迂回**：`force-push`・履歴書換え・他者の未コミット変更の破棄・共有checkoutへの同時書込み・アクセス制御の迂回。

## 正直に前に進む

- 失敗・欠損・拒否は原因と次の一手を示す。例外や失敗を成功・差分なしにすり替えない。
- **Fail Fast, Fail Loud**：防御的 `try/except`、黙って直すフォールバック、ロジック内リトライ、モック、口だけの `PASS` を排し、壊れた箇所はスタックトレースで表に出す（[原典](references/bibles/kafka-originals.md#失敗原因が見える実装)）。
- 未実測は「未実測」とラベルを付け、最小実験か一次資料で確かめてから採用する。
- 終了コード検査（`doctor`・`consolidate-precheck`・テスト・`git diff --check`）を優先し、同じ失敗は原因を直すか別手段へ切り替える。
- 再現に必要な環境変数・入力資材（音声を含む）・外部パス・ポートは一つの宣言ファイルを正本にする。実行前に独立した0トークン preflight で必須値の設定と実在、実行権限、venv symlink、必要な疎通を検査し、通過後にだけ本処理を起動する。
- 外部入力のスキーマは入口で厳格に判定する。不一致は混同せず、入力に合う別スキーマの正規ルートへ案内し、既存スキーマを広げて吸収しない。
- 作業中に実際に見つかった考慮漏れは、その場限りの注意で終わらせず、該当する preflight または CI の機械チェックへ一行追加する。

## 日常の不変条件

- **Git**：1リポジトリ1 `main`・1ワークツリー・同時書込み1人。作業前に `git fetch origin` とfast-forward済みの `main` を確認する。
- **モデル**：既定担当は bots-manager の `governance/default-models.json`（`providers` の model・effort。`exempt` の pi は対象外）を動的に参照し、具体的なモデルIDを本書に複製しない。ローカルは `active.env` の単一路線、並列はクラウド（OpenCode DeepSeek）。`local-llm-lock` は直接GPU/llama.cpp起動時のみ。詳細は [動的割当契約](references/commands/agents-and-orchestration.md#モデルと実行担当の動的割当)。
- **出力**：結論・根拠・次の行動の順に平易な日本語で答える。別案があるときは選ばない理由と決め手を添える。
- **正本**：`MISSION.md` は目的（`SOUL` に改名しない）、`AGENTS.md` は規約、`COMMANDS.md` は操作、`SKILL.md` は手順、Issueは仕事、Gitは変更、公開先は成果。単発変更は既存Issue・台帳を増やさず進め、判断待ちだけ既存受付へ渡す。通常更新は次の開始時に読み、即時通知は依存・安全・期限に影響する場合に絞る。

## 運用の機械検査される約束

- 親ブロッカーは1つ。同一経路への並列再試行は禁止。環境に届かない作業者は即停止し、Itemを `Waiting` へ戻す。
- 連続失敗の自動化は `disabled` へ隔離し、それを待つItemは注記して是正する。
- 1目的1ディスパッチャ。bot別の自動化の複製は禁止。
- 本番の `.bak*` / `.staged*` はゼロ。退避は専用アーカイブへ。廃止文書は本文冒頭に `Superseded` と書く。
- `queued_requests` の蓄積を `status: ok` のまま健全扱いしない。
- オーナー不変条件（最大速度・定期自動化の既定 `pi`・各ホスト正本設定の `max-context` / キュー上限）は回避目的で縮小・減速しない。DESKTOP-SMJEQON（Basalt）は正本 `basalt_config.json`（現行 `max-context=262144`・`max-queue=256`）とプロキシ（`MAX_CONCURRENT=256`・`QUEUE_WAIT_TIMEOUT_S=900`）、Frontier（`local-llm.service`）は `bots-manager` 正本を実行時に参照する。
- 詳細と検査は [運用最適化ルール](references/commands/dev-and-ops.md#運用最適化ルール2026-12-27item-617)。`mise run doctor` の `ops_rules` が検出する。

## 参照索引

| 文書 | 用途 |
| --- | --- |
| [MISSION.md](MISSION.md) | 使命・体験設計・成功の6条件・8 Skills |
| [COMMANDS.md](COMMANDS.md) | 実行契約・CIランナー・検証済みCLI |
| [BIBLES.md](BIBLES.md) | 原典台帳・採否の境界・分野別索引 |
| [skills/decommission/SKILL.md](skills/decommission/SKILL.md) | 廃止と統合・改善の方針 |
| [references/commands/](references/commands/agents-and-orchestration.md) | 知識・Orca・開発運用・制作公開の契約 |
| [references/bibles/](references/bibles/kafka-originals.md) | 8分野の原典リスト |
