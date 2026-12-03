---
type: reference
description: "構成・統合・運用負荷の判断原理"
tags:
  - kafstyler/canon
---
# 開発の原理

- [McIlroy・Pinson・Tague・UNIX Time-Sharing System: Foreword（1978）](https://doi.org/10.1002/j.1538-7305.1978.tb02135.x)：小さな責務と組み合わせ可能な入出力を選ぶ。
- [DORA・Trunk-based development](https://dora.dev/capabilities/trunk-based-development/)：長期分岐を避け、小さな変更を共通の主線へ統合する。
- [Google SRE・Eliminating Toil](https://sre.google/workbook/eliminating-toil/)：反復的で永続的価値を生まない運用作業を減らす。

## 3D制作と意味ベースの操作

- [Forma・公式設計と比較資料](https://github.com/wrong-nebula/forma)：AIが形状を生成する場合は、頂点番号やGUI状態への依存を減らし、寸法・単位・意味ベースの面／辺選択・宣言的な形状演算を優先する。形状処理は専用の決定的なエンジンに委ね、必要な成果形式と軽量な可視化を直接出力する。公開比較は寸法指定の多面体モデルに限られ、制作全般での優位やBlender全体の代替を示さない。

個別の開発ツールや制作手法は案件の目的と制約に合わせて選び、必要時に公式資料を直接参照する。
