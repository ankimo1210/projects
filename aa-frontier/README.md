# AAで見るOpenAIとAnthropicの性能・費用

[実装計画](../docs/superpowers/plans/2026-12-12-aa-frontier.md)に沿って、同じ評価と同じ費用定義を持つ候補だけを比較する。ローカルの個人用レポート。実データと生成物は `_data/aa-frontier/` に置き、Git に含めない。

## 2026年12月12日　取得範囲の確認

[AA Data API v2](https://artificialanalysis.ai/data-api/docs/reference) の言語モデル無料一覧にキーなしでアクセスし、HTTP 401 を確認した。[公式OpenAPI](https://artificialanalysis.ai/api/v2/openapi) は HTTP 200 で取得できた。以下のAPI欄は契約の仕様を確認した結果で、認証済み応答での各項目の充足率は未確認。

| 経路 | 確認した範囲 | 制約 |
|---|---|---|
| Free | 公開日、総合指数、分野別指数6種、入出力・キャッシュ読取・書込の単価、総合評価の総額とタスク単価 | 値は欠けうる。廃止済みのCoding・Agentic指数は対象外 |
| Pro等 | 個別ベンチ、混合単価、入力・推論・回答ごとの費用など | 契約変更は行わない |
| モデル別 performance | 7日・30日・90日の速度などの推移 | Commercial向け。価格・評価の年次履歴は確認できない |
| [Progress Index](https://artificialanalysis.ai/evaluations/artificial-analysis-progress-index) | 年別上位モデルの点数、長期比較の説明 | OpenAPIには対応する取得フィールドが見当たらない。推論設定の対応がない値は費用と結合しない |

[AA公開比較表](https://artificialanalysis.ai/models/comparisons)と各モデルのページで個別に確認した小標本を使う。日付はサイトのモデル公開日。取得日の値で固定するため、掲載時の料金、再評価の時期、提供の継続は分からない。

- 総合指数とタスク単価の比較は、[OpenAIの一覧](https://artificialanalysis.ai/models/creators/openai)と[Anthropicの一覧](https://artificialanalysis.ai/models/creators/anthropic)を、[OpenAIの測定表](https://artificialanalysis.ai/providers/openai/)と[Anthropicの測定表](https://artificialanalysis.ai/providers/anthropic/)、[GPT-6.2 Astra と Opus 5.5](https://artificialanalysis.ai/models/comparisons/gpt-6-2-astra-vs-claude-opus-5-5)、[Sol と Astra](https://artificialanalysis.ai/models/comparisons/gpt-6-2-sol-vs-gpt-6-2-astra) などと照合した。AA v5.0.2で2項目を確認できた18モデル・69設定（OpenAI 42、Anthropic 27）を収録。通常の提供条件の数値を採用し、Fast・Flex 等は混ぜない。公開精度で費用と点数がともに等しい場合は前線に両方を残し、図では1点にまとめる。
- 期初の2025年12月12日に含められるのは [gpt-oss-120b（High）](https://artificialanalysis.ai/models/gpt-oss-120b) の4点・0.35ドルと [Claude 4.5 Haiku（Reasoning）](https://artificialanalysis.ai/models/claude-4-5-haiku) の7点・0.53ドル。前者は公開ウェイトモデルで、AAのモデルページが示すタスク単価を採用。次に加わるのは2026年7月9日公開の [GPT-5.6 Terra](https://artificialanalysis.ai/models/gpt-5-6-terra) と [Luna](https://artificialanalysis.ai/models/gpt-5-6-luna)。7月8日までの横ばいには欠測が影響しており、この集計から市場の改善率は推定しない。
- 過去1年の標本は両社5設定ずつ。AA-LCR v1.1、Humanity’s Last Exam（HLE）、CritPt は各10件、GPQA Diamond は8件で入出力単価も確認。期初の [GPT-5.2](https://artificialanalysis.ai/models/gpt-5-2) と [Claude Opus 4.5](https://artificialanalysis.ai/models/claude-opus-4-5) の総合指数・タスク単価欄は N/A。
- 直近2モデルの比較は [GPT-6.3 Astra](https://artificialanalysis.ai/models/gpt-6-3-astra) の6設定と [Claude Fable 5.2](https://artificialanalysis.ai/models/claude-fable-5-2) の5設定。11件とも総合指数、Terminal-Bench 4.1、FrontierCode-AA 2.0、HLE-Diamond、AutomationBench-AA、タスク単価が揃った。3画面の重複を除くと76設定。
- [6月15日のv4.1発表](https://artificialanalysis.ai/articles/artificial-analysis-intelligence-index-v4-1)でタスク単価が導入された。[10月27日のv5発表](https://artificialanalysis.ai/articles/artificial-analysis-intelligence-index-v5)ではHLEがHLE-Diamondに替わった。[12月11日の発表](https://artificialanalysis.ai/articles/gpt-6-3-astra-new-number-two-intelligence)も個別事例の根拠になる。対象と版が違うため、記事間のスコア差は算出しない。

## 取得手順

WSLのリポジトリ直下で Node.js 26 を使用する。追加のパッケージは不要。APIを利用する場合は環境変数 `AA_API_KEY` を使用する。値をコードや引数に書かない。

```bash
node aa-frontier/src/source.mjs --out _data/aa-frontier/inputs
node --test aa-frontier/tests/*.test.mjs
```

Free応答で契約区分を確認し、上位プランなら完全版一覧を改めて取得する。作成元、公開制限フラグ（存在時）、ページの連続性、評価版、ID重複を確認し、全ページの検証が終わってから日付ごとに保存する。Freeの項目だけでは提供状態や利用制限を網羅できない。情報が不十分な設定は公開日の参考比較に限定する。

既存のAPI応答を使う場合は `--export ファイル名` を追加する。JSON に `asOf`（当時の記録日、YYYY-MM-DD）と `pages`（同一日・同一版の v2 一覧応答を先頭から順に並べた配列）を持たせる。表計算ファイルを直接読み込む機能はない。実際の列・単位・日付を確認してから変換する。

## 確認用レポート

公開ページから確認した値だけを入力する。入力JSONでは公開順の標本を `releaseSample`、直近2モデルの設定別標本を `pairSample` で識別する。`public:` から始まるIDはこの標本内の識別子。個別正答率は0〜1で保存し、表示時に百分率にする。図には取得日の単価を固定した旨を常時表示する。

```bash
node aa-frontier/src/build.mjs --input _data/aa-frontier/annual-sample --start 2025-12-12 --end 2026-12-12 --features _data/aa-frontier/estimate-features.json --agents _data/aa-frontier/coding-agents-2026-12-12.json
```

出力は `_data/aa-frontier/report.html`。当初の標本は `public-sample` と `coverage.csv` に残す。拡張標本の総合指数と単価の出典は `indexSource` に保持する。実際のAPI取得後は `--input _data/aa-frontier/inputs --out _data/aa-frontier/api.html` に切り替える。現状のHTMLは最新の1回分で公開順を再構成する。過去の提供・評価・価格の連続した記録は未入手であり、当時の比較は根拠付きの発表日の例に限定した。

レポートを開くと、日付バーを暦どおりの間隔で表示し、公開と公開の間を早送りしながら期末まで1回再生する。OSで動きを減らす設定を選んでいる場合は期末で静止する。バーの左右キーで1日ずつ、再生ボタンの両隣で公開日ごとに移動できる。「50点以上」は集計と表示の両方を絞り、該当する最初の公開日から始まる。前半の他のモデルは「過去1年のベンチマーク」で個別評価とトークン単価を確認できる。

散布図の横軸は「対数 (Log)」と「線形」を切り替えられる。初期表示は対数で、ゼロを含む場合は自動で線形になる。線形の目盛りはゼロから等間隔に並ぶ。縦横のグリッドは表示する目盛りに合わせて引く。横軸を切り替えても、再生位置、推定の設定、予算や前線の判定は変わらない。

「表示範囲」の両端をドラッグするか、左右の欄に下限と上限を入力する。片側だけの指定も可能。空欄の側は自動で決まり、「全範囲」で両方をリセットする。対数軸では下限に正の値を使う。横軸の指標ごとに範囲を保持し、再生中も固定する。変わるのは散布図の表示だけで、範囲外の点も前線判定・予算別集計・明細の対象に含める。

新設定の追加時には、前後の折れ線が曲がる横座標を合わせ、線の形だけを補間する。点の値と前線の判定は各公開日時点で切り替わる。線の途中を実在する設定として扱わない。下段の予算・目標の推移は実際の日付間隔で描く。

## Coding Agent Index

`--agents` を指定すると、[AAの公開ランキング](https://artificialanalysis.ai/agents/coding-agents)から取得した Codex × OpenAI と Claude Code × Anthropic の比較が最初に開く。横軸は1タスクの平均従量料金（ドル）、実行時間（分）、入出力合計（100万トークン、キャッシュ読取を含む）。入力からこのオプションを外すと従来の画面だけを生成できる。

- 2026年12月12日の[比較表](https://artificialanalysis.ai/agents/coding-agents/comparisons/claude-code-vs-codex)で Codex 19設定、Claude Code 9設定を確認した。ルーター、他社モデル、非公開構成を除いた。入力ファイルには取得ページのハッシュと公開グラフのデータを保存した。`indexScore` は0〜1、`costUsd` はドル、`agentWallTimeSec` は秒、`totalTokens` はトークン数。推論水準とモデルの組で総合指数の標本に対応付け、提供会社、公開日、3評価の平均と指数の一致を検査する。
- [評価方法](https://artificialanalysis.ai/methodology/coding-agents-benchmarking)では初版が2026年5月、v2.1 が11月。v2.1 に統一し、測定したエージェントの版や測定日とは別にモデル公開順で表示する。実測の対象は9月1日公開の Claude Fable 5.1 以降。9月3日から両社が揃う。旧版の実測を現在の指数に混ぜない。
- 9月1日より前は、各社のモデルを自社エージェントで使ったと仮定した推定を11設定に限って表示する。gpt-oss-120b は同条件での利用を確認できず除外した。総合指数とそのタスク単価が実測の4設定と、下記の最大4指標から両方を推定した7設定を区別する。7設定で推定に使う総合指数が学習範囲（28〜65点）を外れる。該当行には ※ を付けた。
- 総合指数、総合評価タスク単価の自然対数、提供会社、推論水準から、指数と横軸3項目の自然対数を個別に予測する。推論水準は low から max を1〜5とし、reasoning は high と同じ3に置く。標準化したリッジ回帰で罰則係数は1。全12モデルについて各モデルの全設定を一緒に除外して検証した。指数の平均絶対誤差は2.57点、横軸のずれの中央値は料金1.14倍、時間1.26倍、トークン数1.41倍。実測で料金の前線に入った12設定中、予測でも前線に入ったのは8設定。この誤差は古い設定への外挿や二段階推定の不確実性を含まない。

## 総合指数とタスク単価の補完

「総合指数とタスク単価」は AA 実測69設定を丸、独自推定7設定を白抜きのひし形で示す。推定値は `estimates` に分け、AA の数値には書き込まない。「5月28日で比較」で7設定が揃う日に移動できる。推定方法を切り替えると同じ日付、予算、目標で前線と集計を再計算する。`--features` を省くと総合指数の推定とそれを使う二段階推定は行わない。

- 補完用ファイルは標本の日付、評価版、`JSON.stringify(snapshot.rows)` の SHA-256 と照合する。`features` のキーは元の設定 ID。各設定には OpenRouter の AA ベンチマークの URL、HLE・CritPt・AA-LCR・Terminal-Bench 4.1 の百分率、AA の通常入出力単価（ドル／100万トークン）を記録する。
- 実測と説明変数が揃う15モデル53設定で標準化したリッジ回帰（罰則係数1、切片は対象外）を学習する。指数は3指標または4指標、単価の対数は加えて入出力単価の対数、推論水準、会社を使う。初期表示は4指標を優先し、Terminal-Bench 4.1 がない GPT-5.2 と Claude Opus 4.5 は3指標に戻す。
- モデルごとに全設定を抜いて交差検証した4指標の指数の平均絶対誤差は2.97点。単価は大きい方を小さい方で割った倍率の中央値が1.48倍で、53設定のうち12設定が2倍以上ずれた。推定対象の誤差は不明。将来のモデルも使った遡及推定であり、当時の価格、実測の履歴、確定した順位としては扱えない。

[Artificial Analysis](https://artificialanalysis.ai/) の測定値に基づく独自集計。外部配布・アップロードは行わない。
