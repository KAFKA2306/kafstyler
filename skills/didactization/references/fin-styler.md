---
type: reference
description: "決算分析で財務3表を比較し、同じデータから3図を自動描画する規約"
tags:
  - kafstyler/finance
---

# 財務3表と3図（fin-styler）

利益の源泉、資産と資金調達の構成、現金の増減を示す。金額と期間比較は表、財務構造は図、変動要因は本文で伝える。Markdownの3表を表示データの正本とする。

## 財務3表

- 損益計算書（PL）、貸借対照表（BS）、キャッシュフロー計算書（CF）を必ずこの順に掲載する。四半期決算は単独3カ月、通期決算は1会計年度に統一する。列は当期、比較期の順。PL・CFは前年同四半期または前年度、BSは当期末と原則前年度末を比較する。四半期のPL・CFが累計でのみ公表される場合は差分で算定し、CFの期首は当該四半期の開始時点とする。対象企業、期間、連結範囲、会計基準、通貨、単位を明記する。
- 米ドルは百万ドル、日本円は億円。四捨五入した整数を3桁区切りで右寄せ（`---:`）。PLは利益への寄与、CFは現金への寄与、BSは公表残高の符号を使い、CFの流入には+を付ける。
- 各表5〜7行。必須合計を残し、重要な収益・費用・財務リスクを示す項目を選ぶ。内訳は親項目につき最大1行、`&emsp;うち` で字下げする。両期とも関連する主要項目の絶対額の1割未満で重要でない項目は省く。
- 財務諸表・注記・決算後の重要開示を一次資料で照合し、表と図で出典を共用する。算定値と現金等の範囲は項目名に示す。
- 結論と主要な変動要因を金額で説明する。表・図の読み上げ、脚注、定型補足は省く。

## Markdownのデータ契約

Markdown表の項目セル末尾に `<!-- fin:role=役割 -->` を付け、項目名の表記に依存せず図を生成できるようにする。例：`売上高 <!-- fin:role=revenue -->`。

| 表 | 役割 |
| :--- | :--- |
| PL | revenue（売上高）、component（重複しないその他の収益・費用）、subtotal（小計）、profit（最終利益） |
| BS | assets（資産合計）、liabilities（負債合計）、equity（資本合計）、mezzanine（負債・資本外の独立表示項目） |
| CF | opening（期首現金等）、operating（営業CF）、investing（投資CF）、financing（財務CF）、other（3区分外の現金増減）、closing（期末現金等） |
| 共通 | detail（直前の親項目の内訳） |

日付はISO形式、数値欄は符号付き整数または欠損 `—`。役割は原資料に従う。component・subtotal・mezzanine・other・detail は複数可、その他の各役割は各表に1行必須。旧形式は項目名が完全一致する既知の対応表でのみ変換する。役割不明、必須値欠損、必須合計の重複、通貨・単位・連結範囲・比較期間の不整合は該当図の生成を止める。

## 財務3図

表と同じ期間のExhibit 1〜3を順に並べ、1枚の図として本文に埋め込む。個別図は補助とする。

| 図 | 形式 |
| :--- | :--- |
| Exhibit 1: Net income | 当期ウォーターフォール：revenue → component（表順）→ 差額 → profit |
| Exhibit 2: Balance sheet | 比較期末・当期末ごとに、資産の棒と負債・mezzanine・資本の正負別積み上げ棒を並べる |
| Exhibit 3: Cash flow | 当期ウォーターフォール：opening → operating → investing → financing → other → 差額 → closing |

差額は掲載項目だけでは合計に一致しない金額であり、実在する勘定科目ではない。

- PL = profit − revenue − Σ(component)
- BS = assets − liabilities − equity − Σ(mezzanine)
- CF = closing − opening − operating − investing − financing − Σ(other)

subtotal・detail は二重計上を防ぐため集計しない。差額は「Difference」として独立表示する。ゼロ線を示す。見出しは Exhibit 番号と財務指標名（Exhibit 1 は profit の名称）。表示語彙は原資料と投資銀行の顧客向け資料の財務用語・通常の訳語に限る。

## 自動取得・描画

企業と対象期間を指定し、公式APIやXBRLなどから一次資料を取得する。勘定科目の対応付け、期間差分の計算、単位換算、丸め、Markdown表の作成、図の生成まで共通プログラムで処理する。データ取得から描画までLLMの消費は0トークン。LLMは変動要因の解釈と本文の執筆にだけ使う。

図はMarkdown表の役割と数値から生成する。図専用の数値やコードを都度作らない。本文に埋め込めない環境では、同じ1枚の図を添付する。財務3表・1枚の図・変動要因の説明をそろえて完了とする。

出典と取得時点を保持し、変更分だけ再取得・再生成する。取得できない数値や対応不明の勘定科目を推測で補わない。処理に失敗した場合は取得済みの表を示し、未完了の理由を伝える。

OSSは採用時点の直近半年に安定版が更新され、広く利用されるものに限る。図形式の変更には直近半年の投資銀行の顧客向け資料で複数の採用実績を要する。

## 公式資料

投資銀行の語彙・図形式の実例：[Goldman Sachs Equity Research — Music in the Air（Exhibit 12–13）](https://www.goldmansachs.com/pdfs/insights/goldman-sachs-research/music-in-the-air-10-years-on/report.pdf#page=11)

[Plotly.js: Waterfall](https://plotly.com/javascript/waterfall-charts/)・[Plotly.js: Layout](https://plotly.com/javascript/reference/layout/#layout-barmode)
