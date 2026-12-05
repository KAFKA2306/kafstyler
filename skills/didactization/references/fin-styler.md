---
type: reference
description: "財務3表と財務3図の共通Markdown規約"
tags:
  - kafstyler/finance
---

# 財務3表の書き方と財務3図の生成

- PL、BS、CFの順に3表を必ず本文に載せる。PLとCFは前年同期、BSは原則として前年度末と比較する。対象期間、連結範囲、会計基準、報告通貨、単位を明記する。
- 米ドルは百万ドル（USD M）、日本円は億円に統一する。小数第1位を四捨五入して整数とし、3桁区切りで右寄せ（`---:`）する。数値欄に説明を入れない。CFは流入を+、流出を-で示す。
- 各表5〜7行を目安に、収益・費用の構成と財務リスクが分かる勘定科目を選ぶ。重要な内訳は勘定科目ごとに最大1行とし、`&emsp;うち` で1段字下げする。両期とも関連する主要項目の絶対額の1割未満で、分析上重要でない項目は省く。
- 財務諸表、注記、決算後の重要開示を一次資料で照合する。各表と対応図で出典を共用する。算定値や現金等の範囲は項目名に示す。本文は結論と、業績・財務リスク・資金繰りの判断を変える主要因だけに絞る。原因と金額を一次資料の範囲で示し、表・図の読み上げ、一般論、脚注、定型補足は省く。

## 機械可読の入力契約

Markdownの財務3表を表示・図の共通正本とする。図のために別の数値を記述しない。GFM表の項目セル末尾に `<!-- fin:role=役割 -->` を付ける。コメントは通常表示に現れない。表の見出し、比較列（当期、比較期の順）、単位、会計基準、連結範囲、出典を保持する。

| 表 | 役割 | 意味 |
| :--- | :--- | :--- |
| PL | `component` | 対象利益に寄与する重複のない符号付き収益・費用 |
| PL | `subtotal` | 小計 |
| PL | `profit` | 比較対象とする最終利益。同じ帰属範囲で各期1つ |
| BS | `assets` | 資産合計 |
| BS | `liabilities` | 負債合計 |
| BS | `equity` | 資本合計。負の値も可 |
| BS | `mezzanine` | 負債・資本のいずれにも含まれない独立表示項目 |
| CF | `opening` | 期首現金等 |
| CF | `operating` | 営業CF |
| CF | `investing` | 投資CF |
| CF | `financing` | 財務CF |
| CF | `other` | 上記3区分と重複しない現金増減項目（為替等） |
| CF | `closing` | 期末現金等 |
| 共通 | `detail` | 直前の親項目に含まれる内訳。集計対象外 |

- 役割は表内で解釈する。企業固有の名称や業種を判定条件にしない。PLの component、BSの mezzanine、CFの other は複数行を許容し、その他の必須合計は各表1行とする。subtotal は複数行を許容する。detail は親項目の直後に置く。
- PLの収益・利益への正の寄与は正、費用・損失への負の寄与は負とする。BSは公表された残高の符号、CFは現金への寄与の符号を保つ。金融商品などの分類は原資料の表示に従い、名称から推測しない。
- 数値セルは符号付き整数と桁区切りを許容する。欠損は `—` とし、ゼロを代入しない。期間はISO形式の日付または日付範囲を使う。図で使用する各行は同じ通貨・単位・比較可能な期間・会計範囲を持つ。
- 旧形式の入力は完全一致の明示的な対応表でのみ変換できる。不明な役割、重複合計、欠損必須値、比較不能な期間・範囲は該当図の生成を停止し、原因を示す。曖昧な分類をLLMや名前の類似度で補わない。

## 財務3図の生成契約

表から固定数式で3図を生成する。集合棒グラフへの代替、個別企業用テンプレート、図ごとの手入力、LLM・外部AI APIによる解析・分類・描画・タイトル生成を必要としない。図は各表に対応させる。描画手段がない環境では表を保持し、図の未生成を明示する。

### Exhibit 1: Net income

比較期の profit を起点とし、各 component の当期値 − 比較期値を表順に積み上げ、当期 profit で終えるウォーターフォール。subtotal と detail は加算しない。帰属範囲を揃える。

差額 = 当期 profit − 比較期 profit − component の前年差合計。

### Exhibit 2: Balance sheet

比較期末・当期末のそれぞれについて、資産合計の棒と、負債・独立表示項目・資本の正負別積み上げ棒を並べる。負の資本などはゼロ線の下に描く。detail は重複計上しない。正負の積み上げ位置と符号付き合計を区別する。

各期の差額 = assets − liabilities − equity − mezzanine の合計。

### Exhibit 3: Cash flow

当期 opening を起点とし、operating、investing、financing、other の順に符号付きで増減を積み上げ、closing で終えるウォーターフォール。比較期も同じ規則で生成可能とする。期首・期末・CFの現金等の定義を揃える。

各期の差額 = closing − opening − operating − investing − financing − other の合計。

### 共通の描画規則

表記の参照先：[Goldman Sachs Equity Research（Exhibit 12–13、2026-10-15）](https://www.goldmansachs.com/pdfs/insights/goldman-sachs-research/music-in-the-air-10-years-on/report.pdf#page=11)、[J.P. Morgan Asset Management（2026-11-02）](https://am.jpmorgan.com/us/en/asset-management/per/insights/market-insights/market-updates/bulletins/3q26-earnings-bulletin-will-future-profits-justify-todays-spend/)。

- 差額がゼロでなければ「Difference」（差額）を独立項目として符号付きで表示する。丸めや省略による差額を特定の費用・為替等に帰属させない。BSの不一致も隠さない。
- 合計・起点・終点、正の増減、負の増減、差額の意味を固定し、色以外にも符号・項目名・凡例で区別する。ゼロ線を明示し、負値・大きな値・長い名称を切り捨てない。共通デザイン規約に従う。
- 図の見出しは Exhibit 番号と財務指標名だけを用いる。勘定科目は原資料の名称を維持する。投資銀行の顧客向け資料で実際に使われる財務用語とその通常の訳語のみを使用し、造語、独自の分類名、説明的な副題を発明しない。内部処理の役割名は表示しない。Exhibit 1 の利益指標名は表の profit と一致させる。数値、単位、比較期間は表と一致させ、出典は共用する。差額は図内に表示する。差額の原因や業績の因果関係を自動断定しない。
- Markdownの構文解析 → 役割付き数値の抽出 → 必須入力と会計範囲の確認 → 固定数式 → 描画とする。入力と描画規則の同一バージョンから同一の図を生成し、変更のない入力は再生成しない。ファイル単位の独立処理と差分ビルドを可能にする。グラフ生成時のLLM消費は0とする。
- 描画エンジンとフロントエンドは導入先の実行契約で管理する。採用時点の直近半年に安定版更新があり広く利用されるOSSを選ぶ。新しい図形式の採用は直近半年の顧客向け投資銀行資料で複数の採用実績を確認して判断し、流行だけで既存の3図を置換しない。

## 実例：Anthropic

Anthropic, PBC｜2026年Q3累計｜連結｜US GAAP｜百万ドル（USD M、四捨五入）

### 損益計算書（PL）

| 項目 | 2026-01-01〜09-30 | 2025-01-01〜09-30 |
| :--- | ---: | ---: |
| 売上高 <!-- fin:role=component --> | 33,242 | 2,545 |
| 営業費用 <!-- fin:role=component --> | -34,502 | -7,769 |
| &emsp;うち計算資源・インフラ費 <!-- fin:role=detail --> | -18,808 | -4,381 |
| 営業利益 <!-- fin:role=subtotal --> | -1,260 | -5,224 |
| 金融商品公正価値変動損益 <!-- fin:role=component --> | -94,324 | -20,107 |
| その他損益（純額） <!-- fin:role=component --> | -10,397 | -3 |
| 純利益 <!-- fin:role=profit --> | -104,039 | -25,107 |

出典：[Form 424B4 F-8・注記2](https://www.sec.gov/Archives/edgar/data/2130357/000162828026074944/anthropicpbc-424b4.htm)

### 貸借対照表（BS）

| 項目 | 2026-09-30 | 2025-12-31 |
| :--- | ---: | ---: |
| 資産合計 <!-- fin:role=assets --> | 154,320 | 24,661 |
| &emsp;うち現金及び現金同等物 <!-- fin:role=detail --> | 95,562 | 17,388 |
| 負債合計 <!-- fin:role=liabilities --> | 146,683 | 45,397 |
| &emsp;うち転換社債 <!-- fin:role=detail --> | 130,502 | 41,677 |
| 償還可能転換優先株 <!-- fin:role=mezzanine --> | 157,510 | 29,769 |
| 株主資本 <!-- fin:role=equity --> | -149,873 | -50,505 |

出典：[Form 424B4 F-6–7](https://www.sec.gov/Archives/edgar/data/2130357/000162828026074944/anthropicpbc-424b4.htm)

### キャッシュフロー計算書（CF）

| 項目 | 2026-01-01〜09-30 | 2025-01-01〜09-30 |
| :--- | ---: | ---: |
| 期首現金等（制限付き現金含む） <!-- fin:role=opening --> | 17,401 | 3,154 |
| 営業CF <!-- fin:role=operating --> | +6,569 | -2,024 |
| 投資CF <!-- fin:role=investing --> | -36,546 | -2,007 |
| &emsp;うち短期投資純購入（算定値） <!-- fin:role=detail --> | -33,418 | -1,822 |
| 財務CF <!-- fin:role=financing --> | +110,735 | +18,508 |
| &emsp;うち優先株発行手取 <!-- fin:role=detail --> | +110,432 | +16,548 |
| 期末現金等（制限付き現金含む） <!-- fin:role=closing --> | 98,152 | 17,632 |

出典：[Form 424B4 F-13–14](https://www.sec.gov/Archives/edgar/data/2130357/000162828026074944/anthropicpbc-424b4.htm)

## 実例：ソフトバンクグループ

ソフトバンクグループ株式会社（9984）｜2027年3月期中間期｜連結｜IFRS｜億円（四捨五入）

### 損益計算書（PL）

| 項目 | 2026-04-01〜09-30 | 2025-04-01〜09-30 |
| :--- | ---: | ---: |
| 売上高 <!-- fin:role=component --> | 42,350 | 37,368 |
| 売上原価 <!-- fin:role=component --> | -20,380 | -17,766 |
| 投資損益合計 <!-- fin:role=component --> | 17,258 | 39,267 |
| &emsp;うちSVF事業 <!-- fin:role=detail --> | 7,056 | 34,155 |
| 販売費及び一般管理費 <!-- fin:role=component --> | -23,688 | -16,169 |
| 財務費用（支払利息） <!-- fin:role=component --> | -7,907 | -3,400 |
| 親会社帰属純利益 <!-- fin:role=profit --> | -7,680 | 29,241 |

出典：[決算短信 p.34・59–60](https://group.softbank/media/Project/sbg/sbg/pdf/ir/financials/financial_reports/financial-report_q2fy2026_01_ja.pdf#page=36)

### 貸借対照表（BS）

| 項目 | 2026-09-30 | 2026-03-31 |
| :--- | ---: | ---: |
| 資産合計 <!-- fin:role=assets --> | 693,872 | 607,495 |
| &emsp;うちSVFの投資 <!-- fin:role=detail --> | 265,380 | 234,957 |
| 負債合計 <!-- fin:role=liabilities --> | 499,909 | 402,811 |
| &emsp;うち有利子負債（算定値） <!-- fin:role=detail --> | 325,912 | 246,851 |
| 資本合計 <!-- fin:role=equity --> | 193,963 | 204,684 |
| &emsp;うち親会社の所有者に帰属する持分 <!-- fin:role=detail --> | 163,966 | 176,218 |

出典：[決算短信 p.32–33](https://group.softbank/media/Project/sbg/sbg/pdf/ir/financials/financial_reports/financial-report_q2fy2026_01_ja.pdf#page=34)

### キャッシュフロー計算書（CF）

| 項目 | 2026-04-01〜09-30 | 2025-04-01〜09-30 |
| :--- | ---: | ---: |
| 期首現金等 <!-- fin:role=opening --> | 53,622 | 37,130 |
| 営業CF <!-- fin:role=operating --> | -5,273 | -1,199 |
| 投資CF <!-- fin:role=investing --> | -53,728 | -3,309 |
| &emsp;うちSVFの投資取得 <!-- fin:role=detail --> | -32,356 | -14,066 |
| 財務CF <!-- fin:role=financing --> | +80,491 | +16,720 |
| &emsp;うち有利子負債純調達額（算定値） <!-- fin:role=detail --> | +82,959 | +26,211 |
| 期末現金等 <!-- fin:role=closing --> | 74,322 | 49,808 |

出典：[決算短信 p.40–41](https://group.softbank/media/Project/sbg/sbg/pdf/ir/financials/financial_reports/financial-report_q2fy2026_01_ja.pdf#page=42)
