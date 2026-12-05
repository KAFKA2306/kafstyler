---
type: reference
description: "財務3表と3図"
tags:
  - kafstyler/finance
---

# 財務3表

- PL、BS、CFの順。列は当期、比較期の順。PL・CFは前年同期、BSは原則前年度末。期間、連結範囲、会計基準、通貨、単位を明記する。
- 米ドルは百万ドル、日本円は億円。四捨五入した整数を3桁区切りで右寄せ（`---:`）。PL・CFは増減の符号、BSは公表残高の符号を使い、CFの流入には+を付ける。
- 各表5〜7行。内訳は親項目につき最大1行、`&emsp;うち` で字下げする。両期とも関連する主要項目の絶対額の1割未満で重要でない項目は省く。
- 財務諸表・注記・決算後の重要開示を一次資料で照合し、表と図で出典を共用する。算定値と現金等の範囲は項目名に示す。
- 結論と主要因を金額で説明する。表・図の読み上げ、脚注、定型補足は省く。

# Markdown

GFM表の項目セルに `<!-- fin:role=役割 -->` を付ける。

| 表 | 役割 |
| :--- | :--- |
| PL | revenue（売上高）、component（その他の収益・費用）、subtotal（小計）、profit（最終利益） |
| BS | assets（資産合計）、liabilities（負債合計）、equity（資本合計）、mezzanine（負債・資本外の独立表示項目） |
| CF | opening（期首現金等）、operating（営業CF）、investing（投資CF）、financing（財務CF）、other（その他の現金増減）、closing（期末現金等） |
| 共通 | detail（直前の項目の内訳） |

日付はISO形式、欠損は `—`。役割は原資料に従う。component・subtotal・mezzanine・other・detail は複数可。役割不明、必須値欠損、必須合計の重複、比較条件の不整合は該当図の生成を止める。旧形式は完全一致の対応表で変換する。

# 財務3図

| 図 | 形式 |
| :--- | :--- |
| Exhibit 1: Net income | 当期ウォーターフォール：revenue → component（表順）→ 差額 → profit |
| Exhibit 2: Balance sheet | 比較期末・当期末の資産の棒と、負債・mezzanine・資本の正負別積み上げ棒 |
| Exhibit 3: Cash flow | 当期ウォーターフォール：opening → operating → investing → financing → other → 差額 → closing |

差額：
- PL = profit − revenue − Σ(component)
- BS = assets − liabilities − equity − Σ(mezzanine)
- CF = closing − opening − operating − investing − financing − Σ(other)

subtotal・detail は集計しない。差額は「Difference」として独立表示する。ゼロ線を示す。見出しは Exhibit 番号と財務指標名（Exhibit 1 は profit の名称）。表示語彙は原資料と投資銀行の顧客向け資料の財務用語・通常の訳語に限る。

Markdownには表だけを書く。ビューが同じ数式で3図を描画する（LLM消費0トークン）。描画できない環境では表を表示する。事前生成は変更分のみ。

OSSは採用時点の直近半年に安定版が更新され、広く利用されるものに限る。図形式の変更には直近半年の投資銀行の顧客向け資料で複数の採用実績を要する。

[実例・出典](https://github.com/KAFKA2306/kafstyler/blob/6252511b225e9617d518db17a31f0c0dbcc0525b/skills/didactization/references/fin-styler.md#実例anthropic)

[GitHub Flavored Markdown](https://github.github.com/gfm/#tables-extension)・[Marked](https://marked.js.org/using_pro)・[Plotly.js: Waterfall](https://plotly.com/javascript/waterfall-charts/)・[Plotly.js: Layout](https://plotly.com/javascript/reference/layout/#layout-barmode)・[DOMPurify](https://github.com/cure53/DOMPurify)
