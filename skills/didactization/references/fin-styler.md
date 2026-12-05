---
type: reference
description: "財務3表と財務3図の共通Markdown規約"
tags:
  - kafstyler/finance
---

# 財務3表と財務3図

## 財務3表

- PL、BS、CFの順に掲載する。列は当期、比較期の順。PL・CFは前年同期、BSは原則として前年度末。対象期間、連結範囲、会計基準、通貨、単位を明記する。
- 米ドルは百万ドル、日本円は億円。四捨五入した整数を3桁区切りで右寄せ（`---:`）。PLは利益への寄与、CFは現金への寄与、BSは公表残高の符号を使う。CFの流入には+を付ける。
- 各表5〜7行を目安とする。内訳は親項目につき最大1行、`&emsp;うち` で字下げする。両期とも関連する主要項目の絶対額の1割未満で重要でない項目は省く。
- 財務諸表、注記、決算後の重要開示を一次資料で照合する。出典は表と図で共用し、算定値と現金等の範囲は項目名に示す。
- 結論と主要な変動要因を金額で説明する。表・図の読み上げ、脚注、定型補足は省く。

## Markdown

GFM表の項目セル末尾に `<!-- fin:role=役割 -->` を付ける。

| 表 | 役割 | 意味 |
| :--- | :--- | :--- |
| PL | `revenue` | 売上高 |
| PL | `component` | 売上高以外の重複しない収益・費用（複数可） |
| PL | `subtotal` | 小計（複数可） |
| PL | `profit` | 比較対象の最終利益 |
| BS | `assets` | 資産合計 |
| BS | `liabilities` | 負債合計 |
| BS | `equity` | 資本合計 |
| BS | `mezzanine` | 負債・資本に含まれない独立表示項目（複数可） |
| CF | `opening` | 期首現金等 |
| CF | `operating` | 営業CF |
| CF | `investing` | 投資CF |
| CF | `financing` | 財務CF |
| CF | `other` | 上記3区分に含まれない現金増減（複数可） |
| CF | `closing` | 期末現金等 |
| 共通 | `detail` | 直前の親項目の内訳 |

- 数値欄は符号付き整数（3桁区切り可）または欠損 `—`。期間はISO形式の日付・日付範囲。
- 役割は原資料に従う。旧形式は完全一致の対応表で変換する。役割不明、必須値欠損、必須合計の重複、通貨・単位・会計範囲・比較期間の不整合があれば該当図の生成を止める。

## 財務3図

### Exhibit 1: Net income

当期のウォーターフォール：売上高（revenue）→ 収益・費用（component、表順）→ 差額 → 最終利益（profit）。

差額 = profit − revenue − Σ(component)。

### Exhibit 2: Balance sheet

比較期末・当期末ごとに、assets の棒と liabilities・mezzanine・equity の正負別積み上げ棒を並べる。積み上げ位置と符号付き合計を区別する。

差額 = assets − liabilities − equity − Σ(mezzanine)。

### Exhibit 3: Cash flow

当期のウォーターフォール：opening → operating → investing → financing → other → 差額 → closing。比較期も同じ式を使い、現金等の範囲を揃える。

差額 = closing − opening − operating − investing − financing − Σ(other)。

### 描画

- subtotal・detail は集計しない。差額があれば「Difference」（差額）として独立表示する。
- ゼロ線を示す。[共通デザイン規約](../../../AGENTS.md#色彩デザインuiの実装契約)に従う。
- 見出しは Exhibit 番号と財務指標名のみ（Exhibit 1 は profit の名称）。表示語彙は投資銀行の顧客向け資料と原資料の財務用語および通常の訳語に限る。

表記の参照先：[Goldman Sachs Equity Research（Exhibit 12–13、2026-10-15）](https://www.goldmansachs.com/pdfs/insights/goldman-sachs-research/music-in-the-air-10-years-on/report.pdf#page=11)、[J.P. Morgan Asset Management（2026-11-02）](https://am.jpmorgan.com/us/en/asset-management/per/insights/market-insights/market-updates/bulletins/3q26-earnings-bulletin-will-future-profits-justify-todays-spend/)。

## 自動生成

Markdownには表だけを書く。Markdownビューの共通処理で表を解析し、[Plotly.js](https://plotly.com/javascript/) の `waterfall`（PL・CF）と `bar`（BS、`barmode: 'relative'`）で描画する。描画に必要な機能だけを読み込む。LLM消費は0トークン。事前生成する場合は変更分だけ処理する。描画できない環境では表を表示する。

実装には採用時点の直近半年に安定版が更新された、広く使われるOSSを用いる。図形式の変更には直近半年の投資銀行の顧客向け資料で複数の採用実績を要する。

## 実例：Anthropic

Anthropic, PBC｜2026年Q3累計｜連結｜US GAAP｜百万ドル（USD M、四捨五入）

### 損益計算書（PL）

| 項目 | 2026-01-01〜09-30 | 2025-01-01〜09-30 |
| :--- | ---: | ---: |
| 売上高 <!-- fin:role=revenue --> | 33,242 | 2,545 |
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
| 売上高 <!-- fin:role=revenue --> | 42,350 | 37,368 |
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
