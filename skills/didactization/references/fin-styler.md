---
type: reference
description: "財務3表と3図の自動生成規約"
tags:
  - kafstyler/finance
---

# 財務3表と3図（fin-styler）

財務3表、3図をまとめた1枚の図、主要な変動要因の金額による説明を必ず掲載する。Markdown表を表示データの正本とする。

## 財務3表

- PL、BS、CFの順。四半期は単独3カ月、通期は1会計年度。列は当期、比較期の順。PL・CFは前年同期、BSは当期末と原則前年度末を比較する。累計値しかない四半期のPL・CFは差分で算定し、CFの期首は四半期開始時点とする。
- 企業、期間、連結範囲、会計基準、通貨、単位を明記。米ドルは百万ドル、日本円は億円。四捨五入した整数を3桁区切りで右寄せ（`---:`）。PLは利益への寄与、CFは現金への寄与、BSは公表残高の符号を用い、CFの流入には+を付ける。
- 各表5〜7行。必須合計と重要項目を残し、内訳は親項目につき最大1行、`&emsp;うち` で字下げする。両期とも関連する主要項目の絶対額の1割未満で重要でない項目は省く。
- 財務諸表・注記・決算後の重要開示を一次資料で照合し、表と図で出典を共用する。算定値と現金等の範囲は項目名に示す。表・図の読み上げ、脚注、定型補足は省く。

## データ契約

項目セル末尾に `<!-- fin:role=役割 -->` を付ける。日付はISO形式、数値欄は符号付き整数または欠損 `—`。

| 表 | 役割 |
| :--- | :--- |
| PL | revenue（売上高）、component（重複しない収益・費用）、subtotal（小計）、profit（最終利益） |
| BS | assets（資産合計）、liabilities（負債合計）、equity（資本合計）、mezzanine（負債・資本外の独立表示項目） |
| CF | opening（期首現金等）、operating（営業CF）、investing（投資CF）、financing（財務CF）、other（3区分外の現金増減）、closing（期末現金等） |
| 共通 | detail（直前の親項目の内訳） |

component・subtotal・mezzanine・other・detailは複数可、その他は各表に1行必須。役割は原資料に従い、旧形式は既知の項目名の完全一致でのみ変換する。役割不明、必須値欠損、必須合計の重複、通貨・単位・連結範囲・比較期間の不整合は該当図の生成を止める。

## 財務3図

表と同じ期間のExhibit 1〜3を順に並べ、1枚の図として本文に埋め込む。埋め込めない環境では同じ図を添付する。個別図は補助とする。

| 図 | 形式 |
| :--- | :--- |
| Exhibit 1: Net income | 当期ウォーターフォール：revenue → component（表順）→ Difference → profit |
| Exhibit 2: Balance sheet | 比較期末・当期末ごとに資産の棒と負債・mezzanine・資本の正負別積み上げ棒を並べる |
| Exhibit 3: Cash flow | 当期ウォーターフォール：opening → operating → investing → financing → other → Difference → closing |

Differenceは掲載項目と合計の差額であり、実在する勘定科目ではない。独立表示し、subtotal・detailは集計しない。

- PL = profit − revenue − Σ(component)
- BS = assets − liabilities − equity − Σ(mezzanine)
- CF = closing − opening − operating − investing − financing − Σ(other)

ゼロ線を示す。見出しはExhibit番号と財務指標名（Exhibit 1はprofitの名称）。表示語彙は原資料と投資銀行の顧客向け資料の財務用語・通常の訳語に限る。

## 自動化

企業・期間を入力とし、公式API・XBRL等による一次資料取得、勘定科目の対応付け、期間差分・単位換算・丸め、Markdown表作成、表からの描画まで共通プログラムで処理する。LLM消費は0トークン。LLMは変動要因の解釈と本文執筆に限る。図専用の数値・コードを都度作らない。

出典と取得時点を保持し、変更分だけ再取得・再生成する。不明な数値・勘定科目を推測で補わず、失敗時は利用可能な表と未完了の理由を示す。

OSSは採用時点の直近半年に安定版が更新され、広く利用されるものに限る。図形式の変更には直近半年の投資銀行の顧客向け資料で複数の採用実績を要する。

## 聖典

- [Goldman Sachs Equity Research — Music in the Air（Exhibit 12–13）](https://www.goldmansachs.com/pdfs/insights/goldman-sachs-research/music-in-the-air-10-years-on/report.pdf#page=11)
- [Plotly.js: Waterfall](https://plotly.com/javascript/waterfall-charts/)
- [Plotly.js: Layout](https://plotly.com/javascript/reference/layout/#layout-barmode)
