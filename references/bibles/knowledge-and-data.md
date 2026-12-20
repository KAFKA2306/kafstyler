---
type: reference
description: "知識とデータの原典（BIBLES.mdから原文移動）"
tags:
  - kafstyler/canon
---

台帳索引は [BIBLES.md](../../BIBLES.md) を正本とする。

## 知識とデータ

### 知識の構造
- [Diátaxis](https://diataxis.fr/how-to-use-diataxis/)：学習、実践、参照、理解の目的を分ける。
- [Noy / McGuinness・Ontology Development 101](https://protege.stanford.edu/publications/ontology_development/ontology101-noy-mcguinness.html)：概念、関係、対象範囲を明示する。
- [W3C・SKOS Reference](https://www.w3.org/TR/skos-reference/)：概念の識別、階層、関連、別名を区別する。
- [Industrial Ontologies Foundry・Ontology Portal](https://spec.industrialontologies.org/portal/)：産業分野の共通概念を整合させる。
- [W3C・PROV-O](https://www.w3.org/TR/prov-o/)：実体、活動、主体を区別して来歴を表す。
- [RFC 3986 §6.1・URIの同一性](https://www.rfc-editor.org/rfc/rfc3986.html#section-6.1)：URLの同一性は用途ごとに判定する。取得する文書と、根拠として示す引用箇所を区別する。
- [W3C・DCAT 3](https://www.w3.org/TR/vocab-dcat-3/)：データセットとその配布形態を区別する。

### データの設計と保守
- [Graefe・Query Evaluation Techniques for Large Databases（1993）](https://doi.org/10.1145/152610.152611)：結合・集計・ソートの実行方式、逐次処理、分割、並列処理とメモリ配分をデータ量・資源制約に応じて選ぶ。
- [Aggarwal・Vitter・The Input/Output Complexity of Sorting and Related Problems（1988）](https://research.ibm.com/publications/the-inputoutput-complexity-of-sorting-and-related-problems)：外部ソート等では主記憶容量とブロック単位の入出力回数を考慮し、外部記憶との転送を減らす。
- [Kimball Group・Grain](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/grain/)：一行が表す事実の粒度を先に定める。
- [Kimball Group・Star Schemas and OLAP Cubes](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/star-schema-olap-cube/)：測定事実と分析軸を分離し、粒度を保って結合する。
- [Microsoft・Star schema guidance](https://learn.microsoft.com/en-us/power-bi/guidance/star-schema)：事実と分析軸を分離する。製品固有の操作ではなくモデル構造の原理を参照する。
- [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html)：公開契約の変更と互換性の意味を区別する。
- [GOV.UK・Retire outdated content](https://guidance.publishing.service.gov.uk/writing-to-gov-uk-standards/plan-manage-content/retire-content/)：用途を失った情報の退役と利用者への影響を扱う。
