---
type: guide
description: "制作・公開・分析の実行契約（COMMANDS.mdから原文移動）"
tags:
  - kafstyler/operation
---

索引は [COMMANDS.md](../../COMMANDS.md) を正本とする。

## 制作・公開・分析

製品固有のworkflow、Unityプロジェクト、公開先、データ契約、取引方針は対象案件の正本に置く。ここへ個別設定や成果を転記しない。

### 人間向け出力の共通契約

全Skillの回答・報告・文書・UI文言に適用し、読者が理解・判断・行動する負担を減らす。常時適用の要約は[AGENTS.md](../../AGENTS.md#日常の不変条件)。

- 問いに直接答え、根拠と次の行動を理解する順に示す。比較が判断に役立つときは有力な別案を一つ挙げ、選ばない理由と決め手を添える。
- 平易な語と具体的な動詞で、誰が何をするか・条件・原因・結果を明確にし、同じ概念には同じ語を使う。
- 数値の意味・出典・引用・判断を変える条件を保ち、事実と推測を区別する。仕様・監査・安全情報は必要事項を網羅する。
- 文章・表・図から理解しやすい形式を選ぶ。推敲例は[文章の原典](../bibles/mission-eval-writing.md#文章)。

### 共通デザインの適用

制作・改修前に導入先が指定するデザイン正本を取得し、実装・生成の必須入力とする。取得不能・必須トークン欠落時は該当制作を止める。正確な数値適用が必要な画像は決定的な描画処理を使う。

KAFKA2306の制作では[design](https://github.com/KAFKA2306/design)の[AGENTS.md](https://github.com/KAFKA2306/design/blob/main/AGENTS.md)、[トークン正本](https://github.com/KAFKA2306/design/blob/main/tokens/foundation.tokens.json)、[生成CSS](https://github.com/KAFKA2306/design/blob/main/styles/tokens.css)を使う。Web UIは利用先の採用版・既存同期入口を使い、画面・図表・バッジ・文書・画像生成にも用途に応じて共通視覚契約を適用する。

- 明示指定がない限りライトモード。紺（ネイビー系）は全テーマ・全制作物で使用しない。利用者が明示したテーマ選択は尊重するが、紺色禁止は維持する。
- 角丸・余白スケール・書体・影・操作寸法の具体値はトークン正本から取得する。無影・小さな角丸・抑制した余白で統一し、数値や色コードをKafstylerや利用先へ転記しない。粗いポインタの操作寸法にはdesignの共通タッチターゲットを使う。
- 導入先固有の色・テーマ・寸法等はその正本を更新する。designの正本とこの契約が矛盾する場合は、認可範囲でdesignの正本・生成経路を先に修正する。利用先での独自パレットやフォールバックによる迂回を禁止する。上流修正が未認可・不能なら該当制作を止め、原因と再開条件を示す。
#### 色彩・デザイン・UIの実装契約

初見の利用者が目的・現在の状態・次の操作をすぐ理解できるよう、最重要情報と一つの判断を先に示し、詳細は必要時に開けるようにする。人間向けの入口では内部ID・実行ログ・機械用の分類を主役にせず、必要な根拠と探索の経路を残す。用語・配置・状態を一貫させ、不要な説明・装飾・操作を除く。対象端末で実際に操作し、読込・空・失敗・狭幅・キーボード操作を必要に応じて確かめる。

視覚表現は[人間のための体験設計](../../MISSION.md#人間のための体験設計)に従い、利用者の目的達成、理解、感性を支える。第一印象・操作・利用後に残る価値を考え、色や装飾だけで代替しない。[色彩・アクセシビリティの原典](../bibles/design-and-ui.md#色彩アクセシビリティデザインシステム)と導入先のデザイン正本を参照する。

- 正本：共有する色・寸法・書体・余白は型付きDTCGトークンJSONに一元化し、CSS・型等は生成する。UI側の生値・独自複製を禁止する。Base → Functional → Componentの責務を分離し、利用側は役割トークンを参照する。Component固有の定義は必要な場合だけ。モード間は役割名を維持し差分のみ管理する。CSSはカスタムプロパティと必要に応じたカスケードレイヤーで統治する。未定義の必須トークンを任意の色や値で隠さない。
- 色彩：色相・明度・彩度を区別し、パレット設計にはOKLCHを優先する。意味色の役割を固定し、前景・背景の組を定義する。色だけで分類や状態を伝えず、文字・形状・模様・アイコン等を併用する。明度・彩度差で識別性を確保し、装飾色を機能色に流用しない。
- WCAG 2.2 AA：通常文字4.5:1以上、大きな文字（24 CSS px以上または約18.67 CSS px以上の太字）3:1以上、識別に必要なUI部品・状態・グラフィック3:1以上を実際の隣接色に対して確保する。通常面・補助面・各テーマを含める。適用除外は達成基準に従い、装飾境界全般に3:1を強制しない。OKLCH明度差をコントラスト比の代用にしない。
- 可読性と操作：相対的な文字サイズ、欧文80文字・日本語40文字以内を目安にした行長、自然な行揃え、最小限の強調、テキストのマークアップを用いる。拡大・狭幅でのリフローと利用者の文字間隔変更に耐える。ポインタのターゲットは原則24×24 CSS px以上（SC 2.5.8の例外を区別し、導入先のより厳しい寸法を優先）。ネイティブHTMLを優先し、必要なARIA・APGに従うキーボード操作、フォーカス表示、適切な状態通知を実装する。動きは必要最小限にし、prefers-reduced-motionを尊重する。
- 減算：装飾、影、過剰な丸み・アニメーション、独自部品を追加する前に、削除・統合・標準HTML/CSS・既存部品を選ぶ。視覚的階層は意味構造・余白・配置・必要な境界で示す。
- Web画面は、本文・表・リンクをまずHTMLで返す。事前に作れる画面は静的に生成し、リクエストごとに内容が変わる画面はサーバーで描画する。HTMLとCSSで足りる操作にJavaScriptは送らない。必要な場合も、操作する部品だけに読み込ませる。[Astro Islands](https://docs.astro.build/en/concepts/islands/)
- 完成条件：Contract（型・Props・正本トークン）、State（利用可能・読込・空・失敗・利用不能・必要な未確認状態と遷移）、Accessibility（WCAG 2.2 AA・意味・操作）、Journey（利用者の主目的をキーボードを含む操作で完遂）の4層を実装契約とする。外観だけで完成としない。

### デスクトップGUIの選定

新規の汎用デスクトップGUIは [Rust + GPUI](https://gpui.rs/) を第一候補とし、Electronの新規採用は原則行わない。対応OS・機能・アクセシビリティ・配布・上流の変更リスクを比較し、既存Web資産の再利用など合理性があればTauri等を選ぶ。既存製品は一律移植せず、同条件の実測と総保守負担で判断する。Rustはmise、依存・ビルドはCargoとロックファイルを用いる。

### 制作・公開・情報収集の具体操作

| 操作 | 定義済みの入口 |
| --- | --- |
| UIの構造と部品 | [Journey](https://github.com/KAFKA2306/design/blob/main/registry/ui/product/journey.ts) · [Decision](https://github.com/KAFKA2306/design/blob/main/registry/ui/product/decision.tsx) · [Content Schema](https://github.com/KAFKA2306/design/blob/main/artifacts/content.schema.json) · [Tokens](https://github.com/KAFKA2306/design/blob/main/tokens/foundation.tokens.json) · [Frontend Skill](https://github.com/KAFKA2306/design/blob/main/skills/frontend-design/SKILL.md)。利用先のdesign.config.jsonで採用版を指定 |
| 画面の生成 | [DemoLab](https://github.com/google-gemini/demolab#installation)、公式Skillを利用 |
| ComfyUIの選定・生成 | [公式文書](https://docs.comfy.org/) · [案件共通のworkflow選定](https://github.com/KAFKA2306/comfyui-workflows-factory/blob/main/docs/knowledge/best-workflows.md) → [公式テンプレート](https://github.com/Comfy-Org/workflow_templates) → [Workflow JSON](https://github.com/Comfy-Org/docs/blob/main/specs/workflow_json.mdx)。採用ノード・モデル・seed・入力・出力は案件workflowに固定 |
| 3D生成 | [Tripo Studio](https://www.tripo3d.ai/product-doc) · [Tripo API](https://developers.tripo3d.ai/en/docs/introduction) · [ComfyUI nodes](https://developers.tripo3d.ai/en/docs/comfyui-nodes)。画像からの復元、形状、トポロジー、動作の要求でモデルを選択 |
| 宣言的3Dモデリング | [Forma公式Skill](https://github.com/wrong-nebula/forma/blob/main/SKILL.md) · [公式CLI・MCP・WASM](https://github.com/wrong-nebula/forma#for-ai-agents)。寸法指定の小物・筐体・機械部品・メッシュの簡略化に適する場合に選ぶ。単位・座標・出力形式を明示し、strictの形状制約を実行時に適用する。単発はCLI、対話的編集は既存MCP接続を使う。採用版・ライセンスは利用先で管理し、リギング・アニメーション等はBlender等に委ねる。 |
| 3D編集・自動化 | `blender -b FILE.blend --python SCRIPT.py` / [Blender CLI](https://docs.blender.org/manual/en/latest/advanced/command_line/)。Unityは既存プロジェクトの[Unity MCP](https://github.com/CoplayDev/unity-mcp)または[Editorバッチ実行](https://docs.unity3d.com/2022.3/Documentation/Manual/EditorCommandLineArguments.html)を選ぶ。GUI不要の処理は `-batchmode`、描画不要なら `-nographics`、描画が必要ならグラフィックス環境を用意する。終了コード・ログ・必要な成果物で成否を確認 |
| Unity環境の準備 | [公式CLI](https://docs.unity.com/en-us/unity-cli/use-unity-cli)で採用版・必要なモジュールを導入し、`unity preflight --format json` の認証・ライセンス・Editor・利用条件の実状態を確認する（終了コード0だけでは準備完了でない）。[セキュリティ契約](https://docs.unity.com/en-us/unity-cli/unity-cli-security)に従い、信頼できる隔離環境・安全な資格情報保管を使う。コンテナは公式非対応。権限エラーを成功に置き換えず原因を解消する |
| VRChat | [指定Unity版](https://creators.vrchat.com/sdk/upgrade/current-unity-version/)と[VPM](https://vcc.docs.vrchat.com/vpm/)を正本とし、既存環境がなければ公式テンプレートと[VPM CLI](https://vcc.docs.vrchat.com/vpm/cli/)または[vrc-get](https://github.com/vrc-get/vrc-get)で構築する。Worlds・AvatarsのSDKと設定を分離し、採用Editor版・依存・ロックを案件に保持する。[Worlds MCP](https://github.com/swax/UnityMCP-VRC) · [unity-agent](https://github.com/lighfu/unity-agent) · [Modular Avatar Skill](https://github.com/lighfu/unity-agent/blob/master/Editor/Skills/modular-avatar.md) · [Avatar Build Skill](https://github.com/lighfu/unity-agent/blob/master/Editor/Skills/avatar-build.md)。実際のコンパイル・対象ビルドを区別し、アップロードは認可済みアカウントのみ |
| 文書・記事 | `npx zenn new:article` / `npx zenn preview`（[Zenn CLI](https://zenn.dev/zenn/articles/zenn-cli-guide)）。[日本語編集](https://imoz.jp/humanizer.ja.txt) · [imozuru](https://github.com/MaryCache/imozuru) · [yomiyasu](https://github.com/nanaism/yomiyasu)：didactizationで用途に合う既存資材のみ使用 |
| 図・可視化 | [Mermaid](https://mermaid.js.org/intro/) · [Graphviz](https://graphviz.org/documentation/)。必要なときだけ成果物に含める |
| 画像・動画・音声 | `magick INPUT OUTPUT`（[ImageMagick](https://imagemagick.org/script/command-line-processing.php)）、`ffmpeg -i INPUT OUTPUT`（[FFmpeg](https://ffmpeg.org/ffmpeg.html)）。出力形式・コーデックは案件で指定 |
| 市場・企業・金融 | 指数は[MSCI](https://www.msci.com/indexes/index-resources/index-methodology)・[S&P](https://www.spglobal.com/spdji/en/methodology/article/sp-us-indices-methodology/)方法論、企業は対象の開示・一次データ、信用構造は[BIS](https://www.bis.org/)・[ECB](https://www.ecb.europa.eu/)の公式公開資料。時点依存の数値・データIDを共通台帳に固定しない |
| 公開検索・GEO/AEO | [公開情報運用指針](https://zenn.dev/kafka2306/articles/6dd453d941b99f)。取得先と原文を分け、案件で必要な出典・データを保持する |

### 制作APIの入出力

生成・ダウンロードは明示的な呼び出しに限る。有料APIの生成・後処理は認可済みのアカウント・費用・モデル・入力で公式APIを直接使う。接続先・秘密は利用環境から渡す。

| 操作 | 実行契約 |
| --- | --- |
| ComfyUIローカル実行 | 認可済み `COMFY_URL` を指定し、GUI保存形式と区別したAPI用グラフを `mise run comfy-submit WORKFLOW.json` → `mise run comfy-history PROMPT_ID` → `mise run comfy-output FILENAME SUBFOLDER TYPE DESTINATION` で処理する（ルート直下のSUBFOLDERは空文字）。API形式のグラフJSONを `POST /prompt` の `prompt` に渡す。返却された `prompt_id` で `GET /history/{prompt_id}` を取得し、出力のfilename/subfolder/typeで `GET /view` を呼ぶ。[公式ルート](https://github.com/Comfy-Org/docs/blob/main/ja/development/comfyui-server/comms_routes.mdx) · [公式例](https://github.com/Comfy-Org/docs/blob/main/ja/development/comfyui-server/api-examples.mdx) |
| Tripo v3 | 既存タスクは `mise run tripo-task TASK_ID`（`TRIPO_API_KEY` は秘密管理から注入）。`POST /v3/files` で素材を登録、`POST /v3/generation/image-to-model` または `/v3/generation/multiview-to-model` で生成し、`GET /v3/tasks/{task_id}` で状態・成果URLを取得する。基点は `https://openapi.tripo3d.ai`、Bearer認証。HTTP成功とAPIの `code=0` を区別し、`status=success` の成果URLだけを利用する。[v3公式契約](https://developers.tripo3d.ai/en/docs/introduction) · [ライフサイクル](https://developers.tripo3d.ai/ja/docs/task-lifecycle) |
| Tripo後処理 | 同じv3契約の `POST /v3/models/texture`、`/v3/models/convert`、`/v3/mesh/decimate`、`/v3/animations/rig`、`/v3/animations/retarget` を要件に応じて使う。対象のモデル・タスクIDを明示し、旧v2契約と混ぜない |

使用するモデル・ノード・API版・入力JSON・出力先は案件の正本に固定する。
