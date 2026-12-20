---
type: reference
description: "開発の原理の原典（BIBLES.mdから原文移動）"
tags:
  - kafstyler/canon
---

台帳索引は [BIBLES.md](../../BIBLES.md) を正本とする。

## 開発の原理

- [Mokhov・Mitchell・Peyton Jones・Build systems à la carte: theory and practice（2020）](https://doi.org/10.1017/S0956796820000088)：依存関係に基づく実行順序と再実行の要否を区別し、変更の影響がある処理だけを選ぶ。依存関係の取りこぼしがあれば正しさを保証できない。
- [Claessen・Hughes・QuickCheck（2000）](https://research.chalmers.se/en/publication/?id=237427)：個別例の列挙ではなく守るべき性質と入力生成から反例を探す。生成範囲・性質の妥当性が必要であり、全入力の正しさの証明ではない。
- [McIlroy・Pinson・Tague・UNIX Time-Sharing System: Foreword（1978）](https://doi.org/10.1002/j.1538-7305.1978.tb02135.x)：小さな責務と組み合わせ可能な入出力を選ぶ。
- [Parnas・On the Criteria to Be Used in Decomposing Systems into Modules（1972）](https://doi.org/10.1145/361598.361623)：処理順ではなく変更される設計判断を隠す境界で責務を分け、変更の波及を減らす。
- [DORA・Trunk-based development](https://dora.dev/capabilities/trunk-based-development/)：長期分岐を避け、小さな変更を共通の主線へ統合する。
- [Google SRE・Eliminating Toil](https://sre.google/workbook/eliminating-toil/)：反復的で永続的価値を生まない運用作業を減らす。

### 性能と資源管理

- [Dean・Ghemawat・Performance Hints](https://abseil.io/fast/hints.html)：不要な計算・確保・コピーを省き、計算量とデータ局所性を改善する。主に単一バイナリを対象とする。
- [Google・Performance Guide](https://abseil.io/fast/)：実運用の負荷と全体の便益を基準に最適化を選び、マイクロベンチマークの限界と計測費用を考慮する。
- [Amdahl・Validity of the Single Processor Approach to Achieving Large Scale Computing Capabilities（1967）](https://doi.org/10.1145/1465482.1465560)：固定した仕事量では改善できない部分が全体の高速化を制限する。並列化を無条件に増やさない。
- [Brendan Gregg・Systems Performance 第2版（2020）](https://www.brendangregg.com/systems-performance-2nd-edition-book.html)：アプリ、OS、ハードウェアを横断し、利用率・飽和・エラー・待ち時間から資源制約と改善効果を考える。
- [Brendan Gregg・Performance Analysis Methodology](https://www.brendangregg.com/methodology.html)：利用状況・飽和・待ち時間からボトルネックを絞る。調査費用と改善の見込みも比較する。
- [Arpaci-Dusseau夫妻・Operating Systems: Three Easy Pieces](https://pages.cs.wisc.edu/~remzi/OSTEP/)：仮想化・並行処理・永続化から資源の割当、寿命、競合、退避を理解する。
- [Bryant・O'Hallaron・Computer Systems: A Programmer's Perspective](https://csapp.cs.cmu.edu/3e/perspective.html)：メモリ階層、局所性、計算とI/Oのコストからデータ表現と処理方式を選ぶ。
- [Denning・The Working Set Model for Program Behavior（1968）](https://doi.org/10.1145/363095.363141)：アクセスの局所性と作業集合から必要な常駐資源と退避の関係を考える。単純な常駐量削減が高速化を保証するわけではない。
- [Nethercoteほか・The Rust Performance Book: General Tips](https://nnethercote.github.io/perf-book/general-tips.html)：言語に依存しない性能改善の考え方を参照する。Rust固有の手法は利用先で判断する。
- [Nea・Memory policy](https://github.com/Agustin-Delgado/nea/blob/main/docs/memory.md)：必要な状態と実行資源を分け、活動状況に応じて低負荷化・休眠・解放を選ぶ事例。共有基盤、再開費用、失われる状態、必須の背景処理、物理メモリとコミット量の違いを考慮する。製品固有の手法と開発元の測定値は他環境に一般化しない。

### ドメイン・型・境界

- [Eric Evans・DDD Reference](https://www.domainlanguage.com/ddd/reference/)：業務概念をモデルに対応させ、不変条件を守る整合性境界を定める。
- [Alexis King・Parse, don’t validate（2019）](https://lexi-lambda.github.io/blog/2019/11/05/parse-don-t-validate/)：外部入力を境界で型へ変換し、確定した制約を型に保持して不正状態と重複判定を減らす。
- [Bertrand Meyer・Applying Design by Contract（1992）](https://doi.org/10.1109/2.161279)：操作の事前条件・事後条件・不変条件で責務を定義する。

### 3D制作と意味ベースの操作

- [Forma・公式設計と比較資料](https://github.com/wrong-nebula/forma)：AIが形状を生成する場合は、頂点番号やGUI状態への依存を減らし、寸法・単位・意味ベースの面／辺選択・宣言的な形状演算を優先する。形状処理は専用の決定的なエンジンに委ね、必要な成果形式と軽量な可視化を直接出力する。公開比較は寸法指定の多面体モデルに限られ、制作全般での優位やBlender全体の代替を示さない。

個別の開発ツールや制作手法は案件の目的と制約に合わせて選び、必要時に公式資料を直接参照する。
