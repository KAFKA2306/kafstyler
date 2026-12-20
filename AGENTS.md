---
type: policy
description: "AIの仕事を使える成果まで進める共通規約（常時読込要約）"
tags:
  - kafstyler/policy
---

# Kafstylerの作業規約

目的は [MISSION](MISSION.md#人間のための体験設計)。詳細・根拠・全条項は [作業規約の詳細](references/agents-details.md) を正本とし、本文書には常時守る不変条件だけを置く。

## 原則

- **意図と実物から判断する**：最新の原文・一次資料・実行結果を優先し、未確認の主張を採用しない。追加より削除・統合・現状維持を先に考える。
- **最小手順で進める**：決定的処理はOS・CLI・`mise`・`uv` で実行し、LLMは未確定の判断だけに使う。差分なしの保守にLLMを起動しない。
- **安全・秘密・認可の境界**：目的・対象・権限・費用の認可内で自律実行する。秘密をログ・会話・Gitに出さない。不可逆操作・公開・認可拡大・使命変更は権限者に委ねる。アクセス可能性と認可を混同しない。

## Gitの作業状態

- **pull-first / 単一 `main` / 単一ワークツリー / 単一書き手**：作業前に `git fetch origin` とfast-forward済みの `main` を確認する。新規作業ブランチ・PR・追加ワークツリー・`force-push` を禁止する。
- 共有checkoutへの同時書き込みを禁止し、`main` へ逐次コミットして未コミット変更を残さない。他者の変更を破棄しない。競合時は最新状態と差分を照合し、安全な更新契約がなければ書き込みを止める。

## 失敗を隠さない実行

- 必須入力・依存・権限・実行の失敗は原因を示して依存処理を止め、空データや成功へ置き換えない。
- 決定的な終了コード検査（`doctor`・`consolidate-precheck`・テスト・`git diff --check`）を優先する。
- 差分なしは `noop`、権限不足は `blocked`、実行失敗は `stopped`、完了は `done`。同じ根拠の障害を繰り返さない。

## 計算資源の3層配分と停止契約

- **モデル方針**：定常・反復タスクは軽量/ローカル枠（Broke-Mans）、熟考を要する単発設計は高能力枠（Muse）、並列実行はクラウド（OpenCode DeepSeek）を基本とする。GPU直接起動ロック（`local-llm-lock`）は直接GPU/llama.cpp起動時のみ使い、gateway経由HTTP呼び出しには二重ロックしない。
- 再委譲も親の制約内に収め、単体で足りる仕事に群体を作らない。詳細は [動的割当契約](references/commands/agents-and-orchestration.md#モデルと実行担当の動的割当)。

## 人間向け出力の共通契約

- 結論・根拠・次の行動の順に平易な日本語で答える。本文の主役に内部ID・生ログ・専門用語を置かない。
- 人間に判断を求めるときは理由・選択肢・推奨・影響を示す。
- 有力な別案がある場合は選ばない理由と決め手を簡潔に示す。重複・定型句・未確認項目・作業履歴を削る。

## 外部実装を利用する常駐・差分保守

- OS・外部標準ツールに任せ、独自デーモン・同期DBを増やさない。LLM起動前に機械的な差分を判定し、取得失敗を差分なしに変えない。

## MISSIONとIssueの運用

- `MISSION.md` は目的（`MISSION` を `SOUL` に改名しない）、`AGENTS.md` は共通規律、`COMMANDS.md` は操作契約、`SKILL.md` は手順、Issueは仕事、Gitは変更、公開先は成果の正本。未完了の指示・判断待ちは会話に放置せず既存受付・Issueへ渡す。
- 単発変更に新しいIssueや台帳を要求しない。
- 人間を伝言・状態同期の経路にしない（通常更新は次の開始時に読み、即時通知は依存・安全・期限に影響する場合のみ）。

## 参照索引

| 文書 | 用途（必要なときだけ読む） |
| --- | --- |
| [MISSION.md](MISSION.md) | 使命・体験設計・成功の6条件・8 Skillsの役割 |
| [COMMANDS.md](COMMANDS.md) | 実行契約の索引・CIランナー選び・検証済みCLI一覧 |
| [BIBLES.md](BIBLES.md) | 判断原理の原典台帳・採否の境界・分野別索引 |
| [references/agents-details.md](references/agents-details.md) | 作業規約の全条項・改善方針・文書構成・情報共有の詳細 |
| [references/commands/](references/commands/agents-and-orchestration.md) | 知識・エージェント/Orca・開発運用・制作公開の詳細契約 |
| [references/bibles/](references/bibles/kafka-originals.md) | 8分野の原典リスト（原文保持） |
