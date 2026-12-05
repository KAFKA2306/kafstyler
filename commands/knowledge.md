---
type: guide
description: "知識とデータの実行契約"
tags:
  - kafstyler/operation
---

# 知識とデータ

**OKF v0.3**：[仕様](https://github.com/open-knowledge-format/open-knowledge-format/blob/527e81aff55992be21507e97004286789126f88c/SPEC.md) · [okf-generate](https://github.com/open-knowledge-format/open-knowledge-format/blob/527e81aff55992be21507e97004286789126f88c/skills/okf-generate/SKILL.md) · [okf-consume](https://github.com/open-knowledge-format/open-knowledge-format/blob/527e81aff55992be21507e97004286789126f88c/skills/okf-consume/SKILL.md)。生成・更新はgenerate、読取り・検索はconsumeを使う。本文の仕様を複製しない。導入先が採用版の公式Skillを配布する。

CLI検索では、採用版の上流checkoutを `OKF_ROOT` に指定し、Python 3.12とPyYAML 6.0.2はmiseタスク内でuvが管理する。初回導入時だけ上流を利用環境の外部資材ディレクトリへ取得し、`git -C "$OKF_ROOT" checkout --detach 527e81aff55992be21507e97004286789126f88c` で採用版を指定する。Kafstyler本体のブランチは変更しない。例：`mise run okf-scan ./vault --grep "topic"`。出力はJSON。入力はbundle rootと検索条件。

**Knowledge Compiler 1.3.1**：[採用版README](https://github.com/GoogleCloudPlatform/knowledge-compiler/blob/52e0f4bd2a01f2dec55c380d9ed4b42d38ace7fe/README.md) · [CLI安定性契約](https://github.com/GoogleCloudPlatform/knowledge-compiler/blob/52e0f4bd2a01f2dec55c380d9ed4b42d38ace7fe/STABILITY.md)。実行にはmiseが管理するuvとPython 3.12を使い、上流の採用コミットをmise.tomlに固定する。単体CLIをホストへ明示的に導入する場合だけ以下を実行する（通常のmiseタスクには別途インストール不要）：

```sh
mise run vault-install
```

| 操作 | 共通タスク |
| --- | --- |
| 保管庫の初期化 | `mise run vault-init --target ./vault` |
| 原資料の取り込み | `mise run vault-extract ./source.pdf --vault ./vault` |
| 知識検索 | `mise run vault-query "topic" --vault ./vault --json` |
| 既知の誤情報を修正 | `mise run vault-correct "正しい記述" --stale "旧記述" --target "NOTE" --vault-path ./vault --apply --json` |
| グラフ表示 | `mise run vault-graph ./vault` |
| 既存の取り込み・修復・コミット | `OBSIDIAN_VAULT_PATH=/path/to/vault mise run vault-maintain` |

`vault-correct` は `--apply` がない場合は書き込まない。修正対象と新旧の記述が特定され、書き込みが認可された場合だけ実行する。上流が保持する歴史資料を改変しない。

保守の環境変数・排他・Git/非Gitモードは[既存スクリプト](../skills/canonicalize/scripts/vault-maintenance.sh)を正本とする。保守タスクは書き込みを伴うため閲覧用途では使わない。

その他の形式・意味の契約：[JSON Schema 2020-12](https://json-schema.org/draft/2020-12)（構造） · [W3C PROV-O](https://www.w3.org/TR/prov-o/)（来歴） · [DCAT 3](https://www.w3.org/TR/vocab-dcat-3/)（カタログ） · [SKOS](https://www.w3.org/TR/skos-reference/)（概念） · [dbt Sources](https://docs.getdbt.com/docs/build/sources)（データ依存） · [Obsidian Properties](https://obsidian.md/help/properties)（保管庫の属性）。案件の採用形式だけを使う。

## データ処理方式の選定

目的と読み書きの頻度、必要な同時実行、データ量、RAM・SSDの余力を先に定める。既存の正本と実行方式で足りるなら追加しない。保存形式・実行エンジン・変換管理・実装言語は別々に選ぶ。

| 条件 | 選定候補と公式根拠 |
| --- | --- |
| 単純な取得・変換・差分更新 | 既存CLI、SQL、逐次処理で足りるならDBや変換管理ツールを追加しない。既存のキー・更新識別子で訂正も扱う |
| ローカルの永続保存、キー検索、細かな更新 | SQLite。多数の同時書込やネットワーク越しの共有DBが必要ならクライアント・サーバー型も比較する。[Appropriate Uses](https://www.sqlite.org/whentouse.html) |
| 大きな範囲の集計・結合・分析 | DuckDB。組込み型の列指向分析エンジンであり、細かな更新・大量の同時小規模クエリが中心なら他方式も比較する。[Why DuckDB](https://duckdb.org/why_duckdb) |
| 既存Parquetの列・条件を絞った分析、交換・配布 | Parquetを直接読み、不要な複製を作らない。Parquetは保存形式であり実行エンジンではない。[File Formats](https://duckdb.org/docs/2.0/guides/performance/file_formats) |
| 同一データへの反復分析、結合の多いSQL | DuckDBの永続テーブルを候補にする。統計情報と読み込み済みデータを利用できる一方、取り込み時間・保存容量・正本の重複を考慮する。上記File Formats参照 |
| 複数の変換モデルの依存関係・選択実行・増分管理 | 既存dbtを維持、または管理負担の純減が見込める場合だけ採用する。単純なSQLに追加しない。増分は更新条件・一意キー・訂正の扱いを定める。[ref()](https://docs.getdbt.com/reference/dbt-jinja-functions/ref) · [Incremental Models](https://docs.getdbt.com/docs/build/incremental-models) |

RAM制約がある場合は、読み込む列・行、再計算範囲、結合・整列等の中間状態、同時実行を減らす順に検討する。DuckDBでは `threads`、`memory_limit`、SSD上の `temp_directory`、順序が不要な入出力の `preserve_insertion_order = false` を候補とする。固定値を全案件に強制せず、メモリ上限はプロセス全体の厳密な上限ではなく、退避不能な処理もあることを考慮する。[Tuning Workloads](https://duckdb.org/docs/2.0/guides/performance/how_to_tune_workloads)。既存の実行結果と制約から判断し、性能の未観測値を保証しない。

dbtは変換の管理層であり、同じSQLを同じエンジンで実行するだけではピークRAM削減を保証しない。言語変更より先に処理量・データ構造・アルゴリズムを見直す。既知の適用条件は再利用し、未掲載の条件や導入版の相違が判断を変える場合だけ公式資料へ戻る。

## 知識の検索・整形・変換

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
