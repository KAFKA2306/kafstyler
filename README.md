---
type: guide
description: "人間の理解・感性・主体性・実現力を広げる設計思想と8 Skillsの使い方。"
tags:
  - kafstyler/guide
---

# Kafstyler

<p align="center">
  <img src="assets/kafstyler.webp" width="160" alt="Kafstylerのキツネのマスコット">
</p>

**世界を深く理解し、自分で選び、より多くの可能性を実現する。**

Kafstylerは、調査・開発・創作を通じて、理解を深め、自分で判断し、使える成果を得るための8つのAIスキルです。たとえば使いにくい画面の改善なら、原因を調べ、改善案を比較し、認可された範囲で実装・検証・公開まで進めます。

Codex・Antigravity CLIなどのAIエージェントと既存の起動基盤を使い、認可された使命の範囲で問題の発見から実装・公開までを継続します。AIや端末が変わっても、一人の構想、美学、探究心を引き継ぎます。

[まず一件試す](#まず一件試す) · [目的からSkillを選ぶ](#成果から使い方を選ぶ) · [導入する](#プラグインの使い方)

![画面改善の一例：原因の発見、改善案の比較、実装と実操作による検証、成果と知見の提供](assets/workflow.svg)

## まず一件試す

[導入](#プラグインの使い方)後、対象プロジェクトを開き、次の依頼を送ります。Codexでは `$autocatalyze`、Antigravity CLIでは `/autocatalyze` を付けます。

```text
このプロジェクトの目的と既存Issueを読み、
人間にとって最も価値のある改善を一件選び、認可された範囲で実装・公開してください。
必要なSkillを使い、残った仕事は既存の正本に引き継いでください。
```

## 成果から使い方を選ぶ

やりたいことをそのまま依頼できます。専門的な仕事だけを任せるなら、対応するSkillを直接呼び出します。

![目的と体験、根拠、成果、知識の継承と減算という役割から8スキルを選ぶ](assets/skill-map.svg)

| やりたいこと | 依頼例 | Skill |
| --- | --- | --- |
| 使える成果を届ける | 最も価値のある改善を一件、実装・公開して | [autocatalyze](skills/autocatalyze/SKILL.md) |
| 本当に必要なものを見つける | 今の前提を疑い、もっと良い完成像を考えて | [reconceptualize](skills/reconceptualize/SKILL.md) |
| 面白く、使いやすくする | 実例を研究し、初見の分かりやすさと体験の奥深さを改善して | [experientialize](skills/experientialize/SKILL.md) |
| 情報を一か所から使う | 分散した資料・データを出典付きで統合して | [canonicalize](skills/canonicalize/SKILL.md) |
| 納得して選ぶ | 候補の品質・費用を同じ条件で比較して | [adjudicate](skills/adjudicate/SKILL.md) |
| 思い込みをなくす | この仮説を一次資料と反例から検証して | [disprove](skills/disprove/SKILL.md) |
| 理解し、応用できるようにする | 原理が分かり、別の問題にも使える教材にして | [didactization](skills/didactization/SKILL.md) |
| 無駄な仕組みをなくす | 必要な価値を残し、重複・旧方式・運用負担を減らして | [decommission](skills/decommission/SKILL.md) |

[8 Skillsの役割](MISSION.md#8-skillsの役割)と[人間のための体験設計](MISSION.md#人間のための体験設計)に基づきます。Kafstylerは常駐サービスではなく、既存の起動基盤や[Orca](references/commands/agents-and-orchestration.md#orcaの操作契約)と組み合わせます。

## プラグインの使い方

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

[接続手順](references/commands/agents-and-orchestration.md#orcaの操作契約)から既存のAgents・Skills・Automations・Botsを利用する。main一本・単一書き手を守る。

### Muse Code・Orca・その他のAgent Skills対応ハーネス

[最新の配布物](https://github.com/KAFKA2306/kafstyler/releases/latest) はmainの正本から自動生成・公開される。生成コマンドを利用者が実行する必要はない。

[標準Agent Skills一式（ZIP）](https://github.com/KAFKA2306/kafstyler/releases/latest/download/agent-skills.zip) を既存のインストーラー・導入先の管理機能に渡す。展開後の `agents/skills/<name>/SKILL.md` は標準形式。Muse Code・Orcaの共通配置先は `~/.agents/skills/`（プロジェクト単位なら `.agents/skills/`）。Cursor、OpenCode、Gemini CLI、GitHub Copilot等は[対応ハーネス一覧](https://github.com/vercel-labs/skills/blob/main/docs/agents.md)に従う。ネイティブプラグインが利用できる場合は既存の導入・更新経路を優先し、二重登録しない。

### Gemini Apps（チャット版）

以下の完成済みZIPを[Gemini](https://gemini.google.com/) のカスタマイズ → スキル → 作成 → アップロードから個別にインポートする。

| Skill | ZIP |
| --- | --- |
| autocatalyze | [autocatalyze.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/autocatalyze.zip) |
| reconceptualize | [reconceptualize.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/reconceptualize.zip) |
| experientialize | [experientialize.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/experientialize.zip) |
| canonicalize | [canonicalize.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/canonicalize.zip) |
| adjudicate | [adjudicate.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/adjudicate.zip) |
| disprove | [disprove.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/disprove.zip) |
| didactization | [didactization.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/didactization.zip) |
| decommission | [decommission.zip](https://github.com/KAFKA2306/kafstyler/releases/latest/download/decommission.zip) |

[Google公式の移行仕様](https://support.google.com/gemini/answer/18977944)。ZIP直下にSKILL.mdとMarkdown参照資料を収録する。外部API用スクリプト・CLIは同梱しない。登録・更新はGeminiの公式機能に従う（公開配布とアカウント内インストールは別操作）。

### 配布物の保守

main上の配布対象の変更でGitHub Actionsが `mise run skills-export` を実行し、正本のコミットに対応したリリースを公開する。同梱外のKafstyler資料も同じコミットを参照する。生成物はGitに重複保存しない。公開処理であり検証専用CIではない。手動生成は開発時のみ。

### プラグインの更新

Codexは `codex plugin marketplace upgrade kafstyler` を使う。

## 実行基盤と外部資源

共通タスクは `mise tasks` で一覧表示し、`mise run TASK` で実行します。詳細は[実行契約](COMMANDS.md)。

## ミッション・聖典・作業規約

[MISSION](MISSION.md) · [BIBLES](BIBLES.md) · [AGENTS](AGENTS.md) · [実行索引](COMMANDS.md)

## 一次資料の新着を確認する

[開発元の取得先](scripts/primary-sources.toml)を[定期実行](.github/workflows/primary-source-watch.yml)で30分ごとに確認します。初回は既存URLを基準にし、2回目以降に初めて見つけた記事リンクと、更新履歴・仕様の本文差分だけを `new-primary-sources` に残します。取得・照合・次回の基準への反映はすべてAIなしで行います。失敗は実行ログに残し、前回の基準を消しません。公開の実行には記事本文や認証情報を渡しません。

自分の端末で本文まで保存する場合は、共有しないSQLiteを指定します。初回は本文を取得せず、次回から新規の原典だけを取得します。本文欄を取得できなければ、未保存のまま再試行します。

```sh
python3.12 scripts/watch_primary_sources.py --state "$HOME/.cache/kafstyler/primary-sources.sqlite" --capture-body
```

既存のローカル実行担当を呼ぶには末尾の `--on-candidate` にその起動コマンドを渡します。新規の候補1件をJSONで渡し、成功したものだけを引き渡し済みにします。受け手はURLで重複を防いでください。新着がないときは担当を起動しません。Orca の `--precheck` など終了コードで起動を制御する基盤では `--precheck` を付けると、新着1件以上で一覧を標準出力して終了コード0、0件で終了コード1、全件失敗で終了コード2を返します。

採用は[聖典の採否](BIBLES.md#採否の境界)に従います。現行手順との違い、試す案件、変える一行、撤回条件を先に決めます。実際の利用経路で改善を確認できた場合だけ既存の正本を置き換えます。フィードの取得や候補への登録だけで、規約・スキルは変えません。
