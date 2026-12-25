---
type: guide
description: "知識とデータの実行契約（COMMANDS.mdから原文移動）"
tags:
  - kafstyler/operation
---

索引は [COMMANDS.md](../../COMMANDS.md) を正本とする。

## 知識とデータ

**OKF v0.3**：[仕様](https://github.com/open-knowledge-format/open-knowledge-format/blob/527e81aff55992be21507e97004286789126f88c/SPEC.md) · [okf-generate](https://github.com/open-knowledge-format/open-knowledge-format/blob/527e81aff55992be21507e97004286789126f88c/skills/okf-generate/SKILL.md) · [okf-consume](https://github.com/open-knowledge-format/open-knowledge-format/blob/527e81aff55992be21507e97004286789126f88c/skills/okf-consume/SKILL.md)。生成・更新はgenerate、読取り・検索はconsumeを使う。本文の仕様を複製しない。導入先が採用版の公式Skillを配布する。

CLI検索では、採用版の上流checkoutを `OKF_ROOT` に指定し、Python 3.12とPyYAML 6.0.2はmiseタスク内でuvが管理する。初回導入時だけ上流を利用環境の外部資材ディレクトリへ取得し、`git -C "$OKF_ROOT" checkout --detach 527e81aff55992be21507e97004286789126f88c` で採用版を指定する。Kafstyler本体のブランチは変更しない。例：`mise run okf-scan ./vault --grep "topic"`。出力はJSON。入力はbundle rootと検索条件。

**Knowledge Compiler**：上流の[README](https://github.com/GoogleCloudPlatform/knowledge-compiler/blob/52e0f4bd2a01f2dec55c380d9ed4b42d38ace7fe/README.md)と[CLI安定性契約](https://github.com/GoogleCloudPlatform/knowledge-compiler/blob/52e0f4bd2a01f2dec55c380d9ed4b42d38ace7fe/STABILITY.md)を正本とする。Kafstyler本体には7個の `vault-*` ラッパーやbash保守スクリプトを重複保持しない。必要な案件だけ `uv tool run --python 3.12 --from "knowledge-compiler[extract] @ git+https://github.com/GoogleCloudPlatform/knowledge-compiler.git@52e0f4bd2a01f2dec55c380d9ed4b42d38ace7fe" <vault-init|vault-extract|vault-query|vault-correct|vault-graph>` を直接呼ぶ。

**正本 dbt 一覧**：

| 領域 | 正本パス / プロジェクト | DuckDB・層構成 | 実行入口 |
| --- | --- | --- | --- |
| ニュース統合（`essential-news`） | `M:\obsidian\essential-news\dbt`（`essential_news`） | `M:\obsidian\essential-news\dbt\target\essential_news.duckdb`（`staging`=view、`intermediate`=view、`marts`=table） | `scripts\essential_news.py run --precheck`（10件の自動実行が参照） |
| Kafstyler 運用テレメトリ | [dbt/](../../dbt/README.md) | `dbt/target/kafstyler.duckdb`（`gate.jsonl`・`runtime-updates.jsonl` → `staging → intermediate → marts`） | `mise run dbt-build` |

退役済み・退役中（正本ではない）：`puff_essence_news` / `M:\obsidian\essence-news`（`puff` が退役済み、`puff-2\state\backups\2026-12-25\decommission` に退避、`M:\obsidian\essence-news` は不在）、`bot\skills\essence-news`（`data\news.duckdb`）/ `M:\obsidian\aschenbrenner`（オーナー承認 `e5504`、`bot:aschenbrenner` へ引き継ぎ済み）。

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
