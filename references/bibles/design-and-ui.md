---
type: reference
description: "設計とUIの原典（BIBLES.mdから原文移動）"
tags:
  - kafstyler/canon
---

台帳索引は [BIBLES.md](../../BIBLES.md) を正本とする。

## 設計とUI

- [Design Council・Double Diamond](https://www.designcouncil.org.uk/resources/the-double-diamond/)：問題の探索と解決案の探索を分け、各段階で選択肢を絞る。
- [GOV.UK・Solve a whole problem for users](https://www.gov.uk/service-manual/service-standard/point-2-solve-a-whole-problem)：単独機能でなく利用者が達成したい目的全体を扱う。
- [英国国家統計局・Designing content to meet user needs](https://service-manual.ons.gov.uk/content/writing-for-users/user-needs)：提供者の都合でなく利用者の情報需要から設計する。
- [Nielsen Norman Group・The Layer-Cake Pattern of Scanning Content on the Web](https://www.nngroup.com/articles/layer-cake-pattern-scanning/)：見出しを使って必要な情報へ到達しやすくする。

### 色彩・アクセシビリティ・デザインシステム

- [JIS Z 8721:1993（日本規格協会）](https://webdesk.jsa.or.jp/books/W11M0090/index/?bunsyo_id=JIS+Z+8721%3A1993)：表面色の色相・明度・彩度による表示。マンセル値とCSSのOKLCH座標は同一ではない。
- [W3C CSS Color Module Level 4](https://www.w3.org/TR/css-color-4/)：知覚に近い色空間で明度・彩度・色相を扱う。OKLCHの明度はWCAGコントラスト比そのものではない。
- [WCAG 2.2](https://www.w3.org/TR/WCAG22/)：色単独依存（1.4.1）、文字コントラスト（1.4.3）、拡大・リフロー・文字間隔（1.4.4・1.4.10・1.4.12）、非文字コントラスト（1.4.11）、キーボードとフォーカス（2.1・2.4）、最小ターゲット（2.5.8）。各達成基準の例外と適合レベルを区別する。
- [W3C Using ARIA](https://www.w3.org/TR/using-aria/)・[ARIA APG](https://www.w3.org/WAI/ARIA/apg/)：ネイティブ要素を優先し、複合操作は意味・状態・キーボード操作・フォーカスを一体で設計する。
- [デジタル庁 カラー](https://design.digital.go.jp/dads/foundations/color/)・[タイポグラフィ](https://design.digital.go.jp/dads/foundations/typography/)・[ローカルデザインシステム](https://design.digital.go.jp/dads/guidance/local-design-system/)：役割色、可読性、共通のアクセシビリティ構造とブランド固有の値の分離。
- [CUDO 推奨配色セット](https://cudo.jp/?page_id=1565)：色覚の多様性、面積に応じた明度・彩度、識別しやすい組み合わせ。
- [Design Tokens Format Module 2025.10](https://www.w3.org/community/reports/design-tokens/CG-FINAL-format-20251028/)：交換可能な型付きトークンと参照。W3C Community Group最終報告でありW3C Recommendationではない。
- [GitHub Primer Color usage](https://primer.style/product/getting-started/foundations/color-usage/)・[Material Design 3 Color roles](https://m3.material.io/styles/color/roles)：基礎色と役割色の分離、テーマ間の役割名の維持、前景と背景の対。
- [MDN CSS Custom Properties](https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Cascading_variables/Using_custom_properties)・[Cascade layers](https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Styling_basics/Cascade_layers)・[prefers-reduced-motion](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/At-rules/%40media/prefers-reduced-motion)：標準の値配布、優先順序と利用者の動き抑制設定。
