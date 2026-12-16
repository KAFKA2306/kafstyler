---
type: reference
description: "製品・案件を越えて再利用できる判断原理の原典索引"
tags:
  - kafstyler/canon
---
# 聖典台帳

聖典は、特定製品・環境・時点を越えて判断に使える原典だけを収録する。一次資料であることに加え、何を判断できるか、どの条件で適用できるかが明確なものを残す。原典は[共通規約](AGENTS.md#原則)に優先しない。

| 判断対象 | 原典 |
| --- | --- |
| 人間の体験・動機・学習 | [体験価値と学習](#体験価値と学習) |
| 問題・目的・意思決定・文章 | [使命・評価・執筆](#使命評価執筆) |
| 意味・分類・来歴・正本 | [知識とデータ](#知識とデータ) |
| 自律実行・監督・動的配分・引き継ぎ | [エージェント設計](#エージェント設計) |
| 開発・運用の構造 | [開発の原理](#開発の原理) |
| 利用者の目的・情報設計 | [設計とUI](#設計とui) |
| 資産配分・リスク・信用 | [金融と市場](#金融と市場) |

[かふかの原典](#かふかの原典)は横断的な著者別索引とする。

## 採否の境界

- 採用：一般化可能な理論、研究結果、設計原則、方法論、製品に依存しない意味・来歴の標準。
- 除外：製品マニュアル、CLI・API・設定仕様、導入・障害修復手順、製品発表、個別案件・時点依存の報告。必要時は利用先の正本や公式資料を直接参照する。
- 事例研究は、事例自体ではなく、適用条件を伴う再利用可能な判断原理を説明する原典に限る。
- 同じ原典を別分野に複製しない。外部原典の手順を一律の実行義務にしない。
- 件数・文字数の削減を目的にしない。原著・体系的な教科書・標準を優先するが、独自の原理、適用条件、実践手順、反例を持つ資料は併存させる。内容の実質的な重複または用途の消失を示せる場合だけ廃止する。新規採用に既存資料の削除を要求しない。

## 体験価値と学習

### 体験から逆算する
- [Hassenzahlほか・Designing Moments of Meaning and Pleasure (2013)](https://www.ijdesign.org/index.php/IJDesign/article/view/1480/589)：意味のある体験を先に定め、心理的欲求・具体的な行動・道具を区別する。事例から体験の時間的構造を抽出して別の場面へ応用する。事例から得た設計パターンは検証済みの万能手順ではない。
- [Hunicke、LeBlanc、Zubek・MDA](https://aaai.org/papers/ws04-04-001-mda-a-formal-approach-to-game-design-and-game-research/)：ルール・実際の挙動・体験を分け、その因果関係から設計と利用結果を検討する。
- [Tynan Sylvester・Designing Games](https://www.oreilly.com/library/view/designing-games/9781449338015/）：第1章のルールと行動から生じる出来事・感情、第2章の簡潔さ、第3章の技能、第11〜13章の試行・知識生成・依存関係から、体験の核と制作順序を考える。
- [Donald A. Norman・Emotional Design: People and Things](https://jnd.org/emotional-design-people-and-things/)：第一印象、利用時の体験、利用後に残る意味を区別し、見た目だけで使いやすさを判断しない。

- [Björk、Lundgren、Holopainen・Game Design Patterns (2003)](https://dl.digra.org/index.php/dl/article/view/60)：ゲームの構成要素と繰り返される相互作用を区別し、実例の分析・比較・新しい設計に用いる。パターンの採用だけで面白さを保証しない。
- [Houde、Hill・What do Prototypes Prototype? (1997)](https://hci.stanford.edu/courses/cs294h/2006/readings/houde-prototypes-97.pdf)：利用者にとっての役割、見た目と手触り、技術的な実装を区別し、未解決の問いに適した試作を選ぶ。外観の完成度を設計の確かさと混同しない。

### 操作・反応・演出
- [Hutchins、Hollan、Norman・Direct Manipulation Interfaces (1985)](https://doi.org/10.1207/s15327051hci0104_2)：意図から操作への距離と、結果から理解への距離を短くする。直接操作の長所と短所を認知的な負担から判断する。
- [Pichlmair、Johansen・Designing Game Feel: A Survey (2022)](https://researcher.itu.dk/p/en/research-outputs/designing-game-feel-a-survey)：200超の資料から、挙動の調整・反応の増幅・意図した操作の支援を区別する枠組みを提案。手触りと演出を混同しない。
- [The Effects of Juiciness in an Action RPG (2020)](https://doi.org/10.1016/j.entcom.2020.100359)：3,018人のアクションRPG実験では反応演出なし・極端な演出の双方が中間の二条件より体験・内発的動機・成績で劣った。演出の量を無条件に最大化せず、別の作品では実際に比較する。

### 動機・期待・緩急
- [Ryan、Deci・Self-Determination Theory and the Facilitation of Intrinsic Motivation](https://pubmed.ncbi.nlm.nih.gov/11392867/)：自律性・有能感・関係性を支える環境と内発的動機の関係を考える。利用者を操作する報酬設計に転用しない。
- [Ryan、Rigby、Przybylski・The Motivational Pull of Video Games (2006)](https://doi.org/10.1007/s11031-006-9051-8)：ゲームにおける自律性・有能感・関係性と楽しさの関連を四つの研究で検討する。継続率だけで価値を判断しない。
- [Csikszentmihalyi夫妻・Optimal Experience, Introduction to Part II (1988)](https://doi.org/10.1017/CBO9780511621956.005)：人の技能と状況の要求、明確な目標・反応・集中から没頭を考える。難しさを固定せず、目的と利用者に合わせる。
- [Loewenstein・The Psychology of Curiosity (1994)](https://doi.org/10.1037/0033-2909.116.1.75)：知識の不足を自覚することで生じる好奇心と、その一時性・満たされた際の失望を説明する理論。情報を不必要に隠して継続を誘導しない。

### 学習と実際の利用
- [National Academies・How People Learn II](https://www.nationalacademies.org/read/24783/chapter/2)：既有知識、学習の文脈、動機、別の状況への知識の転用を考慮する。
- [Wisniewski、Zierer、Hattie・The Power of Feedback Revisited (2020)](https://pubmed.ncbi.nlm.nih.gov/32038429/)：435研究のメタ分析。学習への反応は平均的に有益だが効果のばらつきが大きい。正誤や称賛の回数でなく、理解と次の改善に役立つ情報を選ぶ。
- [GOV.UK・Using moderated usability testing](https://www.gov.uk/service-manual/user-research/using-moderated-usability-testing)：対象利用者に中立的な課題を示し、操作を教えず観察する。実際の目的達成と障害を調べる。自由な遊びでは課題完遂を強制しない。

ゲームの設計原理は、別分野でも成立する体験の仮説として用いる。滞在時間・再訪・自己採点は、人間が得た価値そのものの証拠にしない。Webのアクセシビリティは[設計とUI](#設計とui)のWCAGを参照する。

## 使命・評価・執筆

### 問題の再定義
- [Donald A. Schön・The Reflective Practitioner](https://books.google.com/books?id=oYNHAAAAMAAJ)：行動中の振り返りから問題設定を更新する。
- [Kees Dorst・Frame Innovation](https://mitpress.mit.edu/9780262328852/frame-innovation/)：解決策の前に問題の枠組みを変える。
- [Ackoff、Magidson、Addison・Idealized Design](https://www.oreilly.com/library/view/idealized-design-creating/0131963635/ch01.html)：望ましい状態から現状を再構成する。
- [Chris Argyris・Double Loop Learning in Organizations](https://hbr.org/1977/09/double-loop-learning-in-organizations)：行動だけでなく前提と規則を問い直す。
- [Richard Hamming・You and Your Research](https://www.cs.virginia.edu/~robins/YouAndYourResearch)：重要な問題の選択を優先する。
- [Teresa Torres・Prioritize Opportunities, Not Solutions](https://www.producttalk.org/prioritize-opportunities/)：解決手段より利用者の機会を優先する。
- [熊井悠・Project as Code](https://qiita.com/kumai_yu/items/0aa2fc294f8e1347e36c)：意図・仕様・成果を区別し、引き継げる形にする。

### 減算による解決
- [SQLite・Quality Management](https://www.sqlite.org/qmplan.html)：品質規格から実際に品質を改善する要素を選び、開発に不要な文書や儀式を省く。SQLite固有の検証手順を他案件へ一律に要求しない。
- [Adamsほか・People systematically overlook subtractive changes](https://www.nature.com/articles/s41586-021-03380-y)：追加に偏る認知傾向を踏まえ、削除を候補にする。
- [Martin Fowler・YAGNI](https://martinfowler.com/bliki/Yagni.html)：現在必要でない機能を先回りして実装しない。
- [登大遊・論理的思考の放棄](https://softether.hatenadiary.org/entry/20070324/p1)：思考の前提を吟味する。

### 根拠と判断
- [Maierほか・LLMs Reproduce Human Purchase Intent via Semantic Similarity Elicitation of Likert Ratings](https://arxiv.org/abs/2510.08338)：合成回答の利用可能性を実験条件に限定する。
- [Bisbeeほか・Synthetic Replacements for Human Survey Data?](https://www.cambridge.org/core/journals/political-analysis/article/synthetic-replacements-for-human-survey-data-the-perils-of-large-language-models/B92267DC26195C7F36E63EA04A47D2FE)：合成回答と人間の観測を区別する。
- [AAPOR・Making Good Choices—and Explaining Them](https://aapor.org/announcements/making-good-choices/)：調査方法の選択と限界を説明する。
- [Meinckeほか・ChatGPT decreases idea diversity in brainstorming](https://www.nature.com/articles/s41562-025-02173-x)：生成案の多様性低下を考慮する。
- [Huangほか・Large Language Models Cannot Self-Correct Reasoning Yet](https://proceedings.iclr.cc/paper_files/paper/2024/hash/8b4add8b0aa8749d80a34ca5d941c355-Abstract-Conference.html)：独立した根拠のない自己修正を過信しない。

### 文章
- [freee・製品マニュアルの書き方をAIに教えたら、読みやすい文章を書くようになった話](https://developers.freee.co.jp/entry/freee-qa-advent-calendar2026-day9)：操作主体と自動処理を区別し、条件・結果・因果関係を平易な言葉で示す。執筆実務に基づく提案であり、効果の定量比較はない。
- [森畑研究室・良い発表をするために](https://www.graco.c.u-tokyo.ac.jp/labs/morihata/presentation_memo.htm)：聴衆との知識・見通し・動機の差から内容を選び、導入で要旨を示し、全体から細部へ構成する。
- [imoz・日本語の文章編集ガイド](https://imoz.jp/humanizer.ja.txt)：具体的な根拠と直接的な表現を優先する。
- [GOV.UK・Understand content design](https://guidance.publishing.service.gov.uk/writing-to-gov-uk-standards/plan-manage-content/understand-content-design/)：読者の必要から内容を決める。
- [George Mason University・White Papers](https://writingcenter.gmu.edu/writing-resources/different-genres/white-papers)：問題と根拠から技術的な提案を組み立てる。
- [NIST・Technical Series Publications Author Instructions](https://www.nist.gov/nist-research-library/nist-technical-series-publications-author-instructions)：技術文書の根拠と明確さを重視する。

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

## エージェント設計

### 実行と停止
- [van der Aalstほか・Workflow Patterns（2003）](https://doi.org/10.1023/A:1022883727209)：逐次、分岐、並列、合流などの制御構造を実行基盤に依存せず選ぶ。
- [Google Cloud・Graph Workflows in ADK](https://cloud.google.com/blog/topics/developers-practitioners/graph-workflows-in-adk-everything-you-need-to-know)：確定条件の分岐、依存関係、並列処理の合流、承認待ちと再開を実行基盤に委ねる。
- [Anthropic・Building effective AI agents](https://www.anthropic.com/research/building-effective-agents)：最小の構成から始め、決定的な手順と自律判断を分ける。
- [Google Cloud・Choose a design pattern for your agentic AI system](https://docs.cloud.google.com/architecture/choose-design-pattern-agentic-ai-system)：単体から始め、固定順序・独立処理・専門分担・条件分岐・反復に必要な構成だけ選ぶ。
- [Anthropic・Trustworthy agents in practice](https://www.anthropic.com/research/trustworthy-agents)：自律性と委任範囲を区別する。
- [Chenほか・Knowing When to Stop: The Evidence-Action Gap in Coding Agents](https://arxiv.org/abs/2610.31895)：障害の証拠と再試行・引き継ぎの判断を結ぶ。
- [Gloaguenほか・Coding Agents Don't Know When to Act](https://www.sri.inf.ethz.ch/publications/gloaguen2026coding)：介入すべき条件を考える。
- [Jeongほか・TIDE: Proactive Multi-Problem Discovery via Template-Guided Iteration](https://arxiv.org/abs/2606.04743)：複数の問題を発見する探索の原理を参照する。
- [Anthropic・Measuring AI agent autonomy in practice](https://www.anthropic.com/research/measuring-agent-autonomy)：自律性を稼働時間だけでなく介入条件から捉える。

### 資源制約と動的な仕事の配分
- [Smith・The Contract Net Protocol (1980)](https://doi.org/10.1109/TC.1980.1675516)：仕事の募集・能力や負荷に応じた応札・割当によって、固定担当に依存しない分散配分を設計する。
- [Ye・Tan・Agent Contracts (2026)](https://arxiv.org/abs/2601.08815v3)：入出力・成功条件・時間・資源上限を委譲契約として扱い、再委譲の合計が親の資源制約を超えないようにする。限定的な実験に基づく提案であり、全環境での削減効果は保証しない。
- [Ongほか・RouteLLM (2025)](https://arxiv.org/abs/2406.18665v4)：品質要件と費用の関係から実行時にモデルを選ぶ。評価対象のモデルとタスクに依存するため、固定順位や汎用的な性能保証と見なさない。

人間の統治対象は、単体LLMへの作業委任、複数担当の役割分担、オーケストレータによるモデルと順序の選択、群体の目標と資源制約、次段階の目的と評価基準へ移りうる。これは固定の導入順や製品構成ではなく、各仕事の目的・受入条件・資源範囲に合わせて担当と実行環境を選び直すための発展軸である。

### ハーネスと状態の継承
- [黒澤・Claude たちの伝書鳩になっていたので、ハーネスを1から作り直してみた](https://zenn.dev/trust/articles/claude-code-harness-redesign)：人間や単一の統括役への伝言の集中を避け、認可された共有状態と担当間の直接連携を使う。再開時は最新の役割・手順を取得し、訂正は適用範囲に応じた正本に戻す。実践事例であり、状態の陳腐化と長期記憶は未解決。新規の監視・検証工程を義務づけない。
- [Google Cloud・Choose your agentic AI architecture components](https://docs.cloud.google.com/architecture/choose-agentic-ai-architecture-components)：セッション内の状態とセッションを越える記憶を分離し、必要な情報だけ取得する。
- [Lauren Tan・pstack: Steer with principle names](https://github.com/cursor/plugins/blob/main/pstack/docs/guide/08-principles.md)：目的に応じた原則の選択、追加前の削減、決定的処理の外部化、可逆的な作業の自律実行を判断する。個別の検証・並列実行手順は共通規約に優先しない。
- [Anthropic・Effective harnesses for long-running agents](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents)：セッションの外に進捗と成果を保持する。
- [OpenAI・Harness engineering](https://openai.com/index/harness-engineering/)：エージェントが必要な文脈を環境から得られる構造を作る。
- [Anthropic・Effective context engineering for AI agents](https://www.anthropic.com/research/effective-context-engineering-for-ai-agents)：文脈の選択、圧縮、引き継ぎを設計する。
- [Anthropic・The components of agent memory](https://www.anthropic.com/research/components-of-agent-memory)：記憶の役割と保持条件を区別する。
- [Anthropic・Scaling Managed Agents with stable interfaces](https://www.anthropic.com/research/managed-agents)：状態と実行環境の分離という設計原理を参照する。
- [Anthropic・Building always-on agents](https://claude.com/resources/articles/building-always-on-agents)：イベント、記憶、権限、通知を分離する。
- [Chip Huyen・AI Engineering](https://www.oreilly.com/library/view/ai-engineering/9781098166298/)：AIシステムの目的、制約、構成を考える。
- [Manning・Agent Engineering](https://www.manning.com/books/agent-engineering)：エージェントシステムの設計方法を参照する。

### 改善の判断
- [RRSI（2026）](https://arxiv.org/abs/2609.24972)：改善に使った課題と評価する課題を分け、変更を小さく保ち、固有課題への過適合・費用増・不要な変更を除く。限られたモデル・評価環境の研究であり、全案件の改善や自動採用を保証しない。
- [Harness²（2026）](https://arxiv.org/abs/2610.14224)：同条件の試行で変更の効果を比較し、別案件に転用できる知見だけ引き継ぐ。追加試行の推論費用も含め、実行基盤の多重化は要求しない。
- [Gloaguenほか・Evaluating AGENTS.md (2026)](https://arxiv.org/abs/2602.11988)：評価対象では指示ファイルが一般に成功率を改善せず、推論費用が平均20%以上増えた。非標準の規約を優先し、追加指示の効果は対象タスクで比較する。
- [Agent Management Science（原文）](https://agent-sciences.org/blog/ams/)・[公開実験資料](https://github.com/agent-sciences/agent-management-science-results)：探索時の独立性と協調時の情報共有を区別し、課題・依存関係・費用に応じて組織構造を選ぶ。数学・プログラム再構築の限定的な実験であり、単一試行、計算費用の差、モデルによる証明判定、自己改善ログ未公開という制約がある。普遍的な性能保証や独立検証工程の義務としない。
- [Anthropic・Demystifying evals for AI agents](https://www.anthropic.com/research/demystifying-evals-for-ai-agents)：回答の自己申告と環境に残った結果を区別し、総合成績だけでなく既存能力の喪失にも注意する。
- [Anthropic・Harness design for long-running application development](https://www.anthropic.com/research/harness-design-long-running-apps)：生成と判断の責務を分け、目的に沿う具体的な判断条件を設ける。複数エージェント構成は必要な場合に限る。

### 監督と障害
- [METR・Takeaways from practicing incident investigation](https://metr.org/notes/2026-12-01-takeaways-from-practicing-incident-investigation/)：実行権限と基盤の認証情報の分離、独立した履歴による事実把握、事後の自己正当化と原因・意図・深刻さの判断を区別する。限定的な事例に基づく予備的研究ノートであり、意図的欺瞞の一般的証明ではない。既存の事故調査・判断に適用し、新規監査や常時記録を義務づけない。
- [Erlang/OTP・Supervisor Principles](https://www.erlang.org/doc/system/sup_princ.html)：実行者と監督者を分離し、再起動の範囲を制御する。
- [AWS・Making retries safe with idempotent APIs](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/)：再試行による二重反映を防ぐ。
- [Google SRE・Monitoring Distributed Systems](https://sre.google/sre-book/monitoring-distributed-systems/)：内部の稼働と利用者に現れる症状を区別する。
- [Google SRE・Addressing Cascading Failures](https://sre.google/sre-book/addressing-cascading-failures/)：有限の処理能力に対する受付制御・待機列・負荷遮断で連鎖障害を防ぐ。
- [AWS・Timeouts, retries, and backoff with jitter](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/)：実測に基づく期限、有限の再試行、バックオフとジッターで一時障害の増幅を防ぐ。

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

## 金融と市場

- [CFA Institute・Basics of Portfolio Planning and Construction](https://www.cfainstitute.org/insights/professional-learning/refresher-readings/2026/basics-of-portfolio-planning-and-construction)：目的、期間、許容損失、流動性、制約から投資方針を決める。
- [CFA Institute・Total Portfolio Approach](https://rpc.cfainstitute.org/research/reports/2026/total-portfolio-approach)：商品ごとの局所最適ではなく資産全体への寄与で判断する。
- [CFA Institute・Principles of Asset Allocation](https://www.cfainstitute.org/insights/professional-learning/refresher-readings/2026/principles-asset-allocation)：目的・負債・支出予定に対して配分を考える。
- [MSCI・Total-Portfolio Approach: Framework in Practice](https://www.msci.com/research-and-insights/paper/total-portfolio-approach-framework-in-practice)：共通リスク要因から実質的な集中を捉える。
- [Antti Ilmanen・Expected Returns（2011）](https://www.aqr.com/insights/research/book/expected-returns-an-investors-guide-to-harvesting-market-rewards)：過去の収益と将来の期待収益を区別する。
- [Vanguard・Four Principles for Investment Success](https://corporate.vanguard.com/content/corporatesite/us/en/corp/about-our-funds/how-we-invest/principles-for-investing-success.html)：目的、分散、費用、規律を優先する。
- [CFA Institute・Portfolio Performance Evaluation](https://www.cfainstitute.org/insights/professional-learning/refresher-readings/2026/portfolio-performance-evaluation)：実績、比較基準、費用、寄与を区別する。
- [Hyman Minsky・The Financial Instability Hypothesis（1992）](https://www.levyinstitute.org/pubs/wp74.pdf)：信用膨張と資金調達構造が金融の脆弱性を生む条件を考える。
- [Leopold Aschenbrenner・Situational Awareness: The Decade Ahead（2024）](https://situational-awareness.ai/)：計算資源・アルゴリズム効率・自律化から技術進歩の速度を推定し、研究開発の自己加速と半導体・電力・資本の物理的制約を結び付ける。予測は反証可能な仮説として扱う。[Letter 5（2026年11月24日）](https://gwern.net/doc/ai/scaling/economics/2026-11-24-leopoldaschenbrenner-situationalawareness-lpletter-5-q32026.pdf) は投資への適用事例。

### 短期の価格形成と予測検証

- [Lo・Mamaysky・Wang・Foundations of Technical Analysis（2000）](https://www.nber.org/papers/w7613)：チャート形状を機械的に定義し、条件付き収益分布を無条件の分布と比較する。
- [Connolly・Stivers・Momentum and Reversals in Equity-Index Returns（2003）](https://ideas.repec.org/a/bla/jfinan/v58y2003i4p1521-1556.html)：週次の指数収益と異常売買回転率・銘柄間分散の関係。後続週の観測による事後分類は事前の予測変数にしない。
- [Short-term Momentum（2022）](https://doi.org/10.1093/rfs/hhab055) と [Short-term reversals, short-term momentum, and news-driven trading activity（2021）](https://www.sciencedirect.com/science/article/pii/S0378426621000261)：個別株の月次収益と回転率・情報到来により継続と反転を識別する仮説。ETFへの適用は独立に検証する。
- [Nagel・Evaporating Liquidity（2012）](https://doi.org/10.1093/rfs/hhs066)：短期反転による流動性供給の期待収益は市場の混乱度（VIX）に依存する。
- [Jegadeeshほか・Short-Term Reversals and Longer-Term Momentum around the World（2025）](https://doi.org/10.1093/rfs/hhaf057)：短期反転から長期モメンタムへの移行と、情報・ノイズ取引の影響を期間別に検証する。
- [Hong・Torous・Valkanov・Do industries lead stock markets?（2007）](https://doi.org/10.1016/j.jfineco.2005.09.010) と [Tse・再検証（2015）](https://doi.org/10.1016/j.jempfin.2015.10.003)：業種先行性の仮説と反証を対で扱う。追試では10業種ETFのうち市場に先行したのは1本で、期間・データ改訂・逆方向の予測も検証する。
- [Sullivan・Timmermann・White・Data-Snooping, Technical Trading Rule Performance, and the Bootstrap（1999）](https://doi.org/10.1111/0022-1082.00163)：多数の売買規則からの事後選択による偏りを補正する。

市場の時点依存の観測と個人の投資方針は案件の正本で扱う。

## かふかの原典

### AIが増やす判断箇所
[なぜAIに任せるほど、あなたのコードは複雑になるのか](https://zenn.dev/kafka2306/articles/2026-08-16-ai-added-decision-cost-audit)：状態と分岐の重複を減らし、判断箇所を削る。

### Issue駆動開発
[AIに同じ指示を繰り返すのをやめた。Issue駆動開発という最小運用](https://zenn.dev/kafka2306/articles/issue-driven-development)：仕事を会話から独立させ、現在の仕様と変更履歴を分ける。

### 失敗原因が見える実装
[Crash-Driven Development](https://zenn.dev/kafka2306/articles/11cd731eebded1)：必須入力・依存・権限・実行の失敗を隠さず、原因を示す。

### 個人開発の次の一件
[ChatGPTに任せるべきはコードより「次の1件」だった](https://zenn.dev/kafka2306/articles/chatgpt-multiproject-autonomy)：実装量でなく次に解くべき仕事の選択を重視する。

### 外部実装の互換性と判定根拠
[「動く」と「使ってよい」を4状態に分ける](https://zenn.dev/kafka2306/articles/2026-08-14-05-compatibility-is-not-validation)：実行可能性と採用判断を区別する。

### 成果物を仕事の証拠にする
[成果物が仕事の証拠になるまで](https://zenn.dev/kafka2306/articles/2026-08-13-02-how-people-compress-a-person)：成果物から任せられる仕事を説明する。

### エージェント向けのフォルダ整理
[AIエージェントのためのディレクトリ管理指針](https://zenn.dev/kafka2306/articles/5c21f4d010baeb)：必要な情報へ到達できる構造にする。

### エージェント向け運用基盤
[agent-resources (agr) の設計思想](https://zenn.dev/kafka2306/articles/9f9997babac335)：エージェント共通の資源を整理し、利用側の重複を減らす。
