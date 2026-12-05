---
type: guide
description: "継続するAIエージェントの設計思想、7 Skillsの責務、利用例と導入方法。"
tags:
  - kafstyler/guide
---

# Kafstyler

**一度の指示を、継続する成果へ。**

Kafstylerは、Claude Code・Codex・Antigravity CLIなどのAIエージェントに、問題の発見から案件選定、実装、公開、知識の蓄積までを任せる7 Skillsです。

一人の構想を、AIや端末が変わっても継続する知能機関へ変えることを目指します。既存の起動基盤と組み合わせ、認可された使命の範囲で次の仕事を見つけ、成果を積み上げます。

[できること](#kafstylerが変えること) · [利用例](#成果から使い方を選ぶ) · [まず一件試す](#まず一件試す) · [導入する](#プラグインの使い方)

## Kafstylerが変えること

[目的と成功条件](MISSION.md)・[7 Skillsの役割](MISSION.md#7-skillsの役割)。Kafstylerは常駐サービスではなく、既存のスケジューラーや[Orca](COMMANDS.md#orcaの操作契約)などと組み合わせます。

## 成果から使い方を選ぶ

以下は導入先での利用例です。

| 分野 | 具体的な使い方 |
| --- | --- |
| ソフトウェア開発 | 既存Issueから価値の高い改善を選び、利用者に届く形で公開する |
| データ・市場調査 | 系列ID・単位・公表日・出典をそろえ、改定を同じ正本へ反映する |
| 科学・製造 | 論文から材料・温度・圧力・加工条件と適用限界を整理し、再利用できる知識にする |
| 文章・教材制作 | 読者の問いから構成を決め、一次資料や失敗から得た知見を説明する |
| 画像・3D制作 | 用途・寸法・形式を定め、外部標準ツールで制作・公開する |
| 長期保守 | 変更のある対象だけを処理し、古い経路や重複ジョブを廃止する |

## まず一件試す

対象プロジェクトを開き、autocatalyzeを呼び出して次の依頼を送ります。

```text
このプロジェクトの目的と既存Issueを読み、
最も価値のある改善を一件選び、認可された範囲で実装・公開してください。
必要なSkillを使い、残った仕事は既存の正本に引き継いでください。
```

特定の判断だけを任せるなら、データの統合にはcanonicalize、方式の比較にはadjudicate、不要な仕組みの整理にはdecommissionを直接選べます。

## プラグインの使い方

### Claude Code

```sh
claude plugin install kafstyler --marketplace KAFKA2306/agent-resources --scope user
```

[配布元](https://github.com/KAFKA2306/agent-resources/blob/main/.claude-plugin/marketplace.json)

### Codex

```sh
codex plugin marketplace add KAFKA2306/kafstyler
codex plugin add kafstyler@kafstyler
```

### Antigravity CLI

```sh
agy plugin install https://github.com/KAFKA2306/kafstyler
```

### Orca

[接続手順](COMMANDS.md#orcaの操作契約)から既存のAgents・Skills・Automations・Botsを利用する。main一本・単一書き手を守る。

### Muse Code・Orca・その他のAgent Skills対応ハーネス

[最新の配布物](https://github.com/KAFKA2306/kafstyler/releases/latest) はmainの正本から自動生成・公開される。生成コマンドを利用者が実行する必要はない。

[標準Agent Skills一式（ZIP）](https://github.com/KAFKA2306/kafstyler/releases/latest/download/agent-skills.zip) を既存のインストーラー・導入先の管理機能に渡す。展開後の `agents/skills/<name>/SKILL.md` は標準形式。Muse Code・Orcaの共通配置先は `~/.agents/skills/`（プロジェクト単位なら `.agents/skills/`）。Cursor、OpenCode、Gemini CLI、GitHub Copilot等は[対応ハーネス一覧](https://github.com/vercel-labs/skills/blob/main/docs/agents.md)に従う。ネイティブプラグインが利用できる場合は既存の導入・更新経路を優先し、二重登録しない。

### Gemini Apps（チャット版）

以下の完成済みZIPを[Gemini](https://gemini.google.com/) のカスタマイズ → スキル → 作成 → アップロードから個別にインポートする。

| Skill | ZIP |
| --- | --- |
| autocatalyze | [autocatalyze.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/autocatalyze.zip) |
| reconceptualize | [reconceptualize.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/reconceptualize.zip) |
| canonicalize | [canonicalize.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/canonicalize.zip) |
| adjudicate | [adjudicate.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/adjudicate.zip) |
| disprove | [disprove.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/disprove.zip) |
| didactization | [didactization.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/didactization.zip) |
| decommission | [decommission.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/decommission.zip) |

[Google公式の移行仕様](https://support.google.com/gemini/answer/18977944)。ZIP直下にSKILL.mdとMarkdown参照資料を収録する。外部API用スクリプト・CLIは同梱しない。登録・更新はGeminiの公式機能に従う（公開配布とアカウント内インストールは別操作）。

### 配布物の保守

main上の配布対象の変更でGitHub Actionsが `mise run skills-export` を実行し、正本のコミットに対応したリリースを公開する。生成物はGitに重複保存しない。公開処理であり検証専用CIではない。手動生成は開発時のみ。

### 依頼を送って使う

Claude Codeでは `/kafstyler:autocatalyze`、Codexでは `$autocatalyze`、Antigravity CLIでは `/autocatalyze` を使う。

### プラグインの更新

Claude Codeは `claude plugin update kafstyler@kafka-agent-tools`、Codexは `codex plugin marketplace upgrade kafstyler` を使う。

## 実行基盤と外部資源

共通タスクは `mise tasks` で一覧表示し、`mise run TASK` で実行します。詳細は[実行契約](COMMANDS.md)。

## ミッション・聖典・作業規約

[MISSION](MISSION.md) · [BIBLES](BIBLES.md) · [AGENTS](AGENTS.md) · [実行索引](COMMANDS.md)
