# 価格・マクロ・財務の取得と時点別保存

更新日: 2026-09-27。実装範囲と検証結果は [STATUS](STATUS.md)。

## WSLで実行する

WindowsのPowerShellからは、先に `wsl.exe -d Ubuntu` でWSLへ入ります。
以降は作業中のリポジトリのルートから実行してください。WindowsパスをLinuxコマンドに渡しません。
`uv sync --package market-research --group dev` の後、以下のCLIを利用できます。

```bash
uv run --no-sync market-research fetch-prices \
  --provider binance --market CRYPTO --symbol BTCUSDT --provider-symbol BTCUSDT \
  --currency USDT --timezone UTC --adjustment raw --start 2026-09-24 --end 2026-09-25
uv run --no-sync market-research snapshots --limit 10
```

`start` / `end` は両端を含むセッション日です。返された `snapshot_id` と
`observed_at` を、次のオフライン読取へ指定します。プレースホルダーは実際の出力へ置換します。

```bash
uv run --no-sync market-research prices \
  --snapshot-id '<snapshot_id>' --as-of '<observed_at: UTCオフセット付きISO日時>'
```

出力はJSONで、価格の品質、除外行と理由、入力の `raw_hash`、取得時刻を含みます。
J-Quantsの正常な無約定・終日売買停止日のnull行は `gaps` に `no_trade` として保持し、
他の日は読み出せます。全日が無約定でも監査用snapshotを保存し、価格は補完しません。
`snapshots` はmanifestの一覧で、入力実体の全件検査ではありません。
`prices` は選んだsnapshotのSHA256を照合します。取得前の日時には、その取得で初めて知った価格を返しません。
当時の版を持たない過去の意思決定を、今日のダウンロードで再現したとは扱いません。

## 取得元

| provider | adjustment | 入力・制約 |
|---|---|---|
| yfinance | `raw` / `unknown` | `auto_adjust=False`。`Adj Close` は `unknown`。ライブラリから返った表を精度を落とさず保存する（HTTP応答そのものではない） |
| stooq | `unknown` | CSVの調整方式をrawと決めつけない。HTMLの検証画面は `provider_challenge` エラー |
| jquants | `raw` / `split` | V2日足。環境変数 `JQUANTS_API_KEY`。4桁指定に対する5桁コードも照合。配当込みとは扱わない |
| binance | `raw` | 公開Spot APIのUTC日足。`BTCUSDT`なら通貨は `USDT`。出来高の単位はbase asset |

取得元・銘柄記号・市場・通貨は呼出側が明示します。別providerへの自動代替はありません。
暗号資産はUTCの0時から翌日0時。FXは明示時間表があってもlive quoteとして未確定・warnを維持します。

仕様確認先: [yfinance history](https://ranaroussi.github.io/yfinance/reference/api/yfinance.Ticker.history.html)、
[J-Quants V2日足](https://jpx-jquants.com/ja/spec/eq-bars-daily)、
[Binance Spot市場データ](https://developers.binance.com/en/docs/catalog/core-trading-spot-trading/api/rest-api/market)。

## 日米株の取引時間表

東証 `XTKS`、NYSE `XNYS`、NASDAQ `XNAS` は `--calendar` 省略時に
`exchange-calendars` の取引日・開始/終了時刻を利用します。`XNAS` は同ライブラリの
`XNYS` カレンダーへの別名です。明示した `--calendar /absolute/path/sessions.json` は
自動表より優先します。その他の株式市場とFXには明示スケジュールが必要です。
次はJSONの形式例です。手動指定では休日・短縮日・DSTを確認してください。
取得行の未登録日や市場不一致はエラーになり、通常取引日へ補完しません。

```json
{
  "market": "XTKS",
  "version": "verified-source-and-date",
  "sessions": [
    {"date": "2026-09-25", "open": "2026-09-25T09:00:00+09:00", "close": "2026-09-25T15:30:00+09:00"}
  ]
}
```

確認先は [JPX取引時間](https://www.jpx.co.jp/english/equities/trading/domestic/01.html)、
[NYSE休日・取引時間](https://www.nyse.com/trade/hours-calendars)、
[exchange-calendars](https://pypi.org/project/exchange_calendars/)。
スケジュールの版・ハッシュ・使用期間の内容をsnapshotの `key.request_json` に保存します。
対象範囲に取引日がなければ取得前にエラーにします。将来の臨時休場はライブラリの版に
まだ反映されないことがあるため、公式情報を確認した明示スケジュールで上書きしてください。

## マクロ・財務の明示取得

読取は `--snapshot-id` とUTCオフセット付きの `--as-of` を指定します。読取コマンドは通信しません。
必要な引数を省くとエラーになり、系列や単位を推測しません。取得時のrawとmanifestはGit外へ保存します。

```bash
uv run --no-sync market-research fetch-macro --provider esri-calendar
uv run --no-sync market-research releases \
  --snapshot-id '<calendar_snapshot_id>' --as-of '<calendar_observed_at>'
uv run --no-sync market-research fetch-macro --provider esri-gdp \
  --calendar-snapshot-id '<calendar_snapshot_id>' \
  --period-start 2026-04-01 --release-kind 1st_prelim
uv run --no-sync market-research fetch-macro --provider mof-jgb \
  --tenor-years 10 --start 2026-09-24 --end 2026-09-26
uv run --no-sync market-research macro \
  --snapshot-id '<macro_snapshot_id>' --as-of '<UTCオフセット付きISO日時>'
```

ALFREDは `FRED_API_KEY` を設定し、`--provider alfred --series-id GDP --start ... --end ...`
に `--unit`・`--frequency`・`--seasonal-adjustment` を付けます。e-Statは
`ESTAT_APP_ID` と、`--provider estat --stats-data-id ... --indicator ... --unit ...`
`--frequency monthly|annual --class tab=... --class area=... --class cat01=...` を指定します。
分類は表ごとに照合し、未指定の次元が返れば拒否します。SECは連絡先を含む
`SEC_USER_AGENT` を設定して、次の形で取得・読取します。

```bash
uv run --no-sync market-research fetch-fundamentals \
  --cik 320193 --taxonomy us-gaap --concept Assets --unit USD --form 10-K
uv run --no-sync market-research fundamentals \
  --snapshot-id '<fundamental_snapshot_id>' --as-of '<UTCオフセット付きISO日時>'
```

`--allow-stale` は取得失敗時だけ、同一条件の完成snapshotを `stale: true` と理由付きで返します。
ALFRED・e-Stat・ESRI GDP・MoFのページ/ファイル途中失敗は未完成snapshotを残し、
同じ条件に `--resume` を付けて続きから取得できます。未完成値は読取できません。
ESRIの公表一覧は取得時点の「予定」または「過去に掲載」の区別です。
予定日を過ぎただけでは実際の公表と断定せず、GDP CSVを取得できた回だけ数値版にします。
1次・2次速報のESRIメニューURLは指定回の公式パスと一致させ、改定値の指定URLは
見出しに対象期・改定回を要求します。CSVの最終四半期も対象期と照合します。
ALFRED・SECの公表日/提出日は日付精度なので、翌NY暦日00時からの推定時刻として扱います。
当日に取得した版は保存できますが、その推定時刻までは時点別読取に現れません。
MoF・e-Statには過去の正確な公表時刻を付与せず、取得完了以降のsnapshotとします。
MoFの未完成取得を月またぎで再開すると、移管済みの日付を落とさないよう履歴CSVを再取得します。
ALFRED・e-Statの保存ページは資格情報を除いたJSONで、元のHTTP応答のバイト列とは一致しません。

仕様確認先: [ALFRED観測API](https://fred.stlouisfed.org/docs/api/fred/series_observations.html)、
[ESRI公表予定](https://www.esri.cao.go.jp/jp/sna/kouhyou/kouhyou_top.html)、
[MoF金利Q&A](https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/qa.htm)、
[e-Stat API 3.0](https://www.e-stat.go.jp/api/api-info/e-stat-manual)、
[SEC companyfacts](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)。

## 保存・失敗・再開

- 既定の保存先は `Path.home() / '.local/share/market-research'`。cwdから独立しています。
  変更する場合は `market-research --data-root /absolute/path ...` とサブコマンドの前に指定します。
- `research.duckdb` にmanifest・価格revision・マクロvintage・財務ファクト、`raw/<hash先頭2文字>/<hash>` に入力を保存。
  rawが同じなら実体を共有し、異なる版は上書きしません。DBは単一writerを前提とします。
- 同じrevisionに違う内容が届いたら保存batch全体をrollbackします。既に書いたrawだけが残る場合が
  ありますが、完成manifestに結び付かず、問い合わせには使われません。自動削除は行いません。
- HTTPは最大3試行、各10秒timeout。429・5xx・networkを再試行し、認証エラーは即座に止めます。
  `Retry-After` が30秒を超える場合は早く再送せず失敗します。yfinanceは専用ライブラリの
  10秒timeout付き呼出を1回行い、共通HTTPの再試行は適用しません。
- 通常は失敗をエラーにします。`fetch-prices --allow-stale` を付けた場合だけ、同じ条件の
  完成snapshotを使い、`stale: true` と失敗理由を返します。保存済み価格の取得日時は更新しません。
- J-Quantsが途中で失敗した場合、取得済みページと次のcursorを未完成manifestに保持します。
  同じ引数に `--resume` を足すと続きから再開。未完成データは価格読取へ渡しません。
  完成後は古い未完成snapshotを再開対象にしません。cursor失効時は `--resume` なしで再取得します。
- 足の確定判定には取得開始時刻を使い、開始〜完了の間に閉場した値を確定扱いしません。
  J-Quantsはページごとの開始・完了時刻をraw envelopeへ保存し、再開後も元の取得時刻を維持します。
- 未確定足は取得時の状態を保持します。後日読んでも確定へ昇格しません。
  確定した値が必要なら再取得し、別revisionとして保存します。

入力raw・DB・credentialをGitへ追加しないでください。共有の定時処理や旧DBはこのCLIから変更しません。

### マクロ・財務の今回の検証

fixtureのテストで公表直前・同時・改定後、日付精度と夏冬時刻、途中再開、分類・単位の不一致、
同じ提出データの再取得、snapshot別の読取を確認しました。公開元の2026-09-27ライブ疎通は
Git外の一時保存先で実施し、ESRI公表一覧148件、2026年4–6月期1次速報のGDP表129行、
MoFの履歴・当月CSV両方を取得しました。MoFの2026-09-24〜26・10年の指定範囲は1行で、
CLIからの取得とオフライン読取も確認しました。資格情報が設定されていなかったため、
ALFRED・e-Stat・SECのライブ疎通は未実施です。独立レビューの重要4件を修正した後、
122件のmemberテストとESRI/MoFの同じ小範囲の公開疎通を再確認しました。
その後、取引所カレンダー自動解決の7件を追加し、memberテストは129件成功。
2026-09-24〜25の `IBM` と `7203.T` を手動JSONなしで各2足取得・再読込し、
カレンダーの版をmanifestへ保存できました。
レスポンス本体はGitに入れていません。

## 今回の検証

86件のオフラインテストで、未確定足、取引時刻、認証・再試行、保存・rollback・破損、
改定前後、取得→再open→読取、明示stale fallback、ページ再開を確認しました。
独立レビューで指摘された無約定日、閉場をまたぐ取得、翌日再開と暗号資産の日付を回帰テストで修正しています。

2026-09-27のライブ確認（2026-09-24〜25の公開データ、Git外の一時保存先）:

| 取得元 | 結果 |
|---|---|
| Binance BTCUSDT | 2行取得・保存・再読込一致。実CLIのfetch/prices/snapshotsも成功 |
| yfinance BTC-USD | 2行取得・保存・再読込一致 |
| yfinance IBM / 7203.T | 2026-09-24〜25に明示スケジュールを渡し、NYSE・東証とも2足取得、除外0件、再読込2足 |
| Stooq IBM | JavaScriptによるブラウザ検証HTMLが返り、CSV取得できず。回避せずエラーとして記録 |
| J-Quants | 合成V2応答で検証。ライブ認証・契約範囲の疎通は未検証 |

Binance入力SHA256: `a8c9098137659555289a1ffac9394c45193cf1e0924c4f23ef79a01b8b6808d2`。
ライブの入力実体はGitへ入れていません。取得元の将来の稼働や任意の銘柄・期間まで保証する結果ではありません。

## 暗号資産の価格分析

WSLのリポジトリルートで実行する。実行例は2025年初から2026年12月12日まで。
保存中は同じDuckDBに別プロセスからアクセスしない。1回の取得は1銘柄ずつ行う。
価格はUSD建てで統一し、既存のBinance UTC日足は別系列として残す。

```bash
export MARKET_RESEARCH_DATA_ROOT="$PWD/_data/market-research/crypto"
root="$MARKET_RESEARCH_DATA_ROOT"

# 1商品・1暦年以内。比較3銘柄を使わなければ BTC-USD ETH-USD の2件でよい。
for product in BTC-USD ETH-USD SOL-USD ADA-USD XRP-USD; do
    for year in 2025 2026; do
        end="$year-12-31"
        if [ "$year" = 2026 ]; then end=2026-12-12; fi
        uv run --no-sync python market-research/scripts/fetch_crypto_closes.py \
            --data-root "$root" --product "$product" --start "$year-01-01" --end "$end" || break
    done
done

for pair in XNAS:QQQ XNYS:GLD; do
    uv run --no-sync market-research --data-root "$root" fetch-prices \
        --provider yfinance --market "${pair%:*}" --symbol "${pair#*:}" \
        --provider-symbol "${pair#*:}" --currency USD --timezone America/New_York \
        --adjustment raw --start 2025-01-01 --end 2026-12-12 > /dev/null || break
done
uv run --no-sync market-research --data-root "$root" snapshots --limit 20
```

実質金利・ドル指数を追加する場合は既存の `FRED_API_KEY` 設定を使う。
マクロは1系列につき対象期間を含む1版を選ぶ。

```bash
for pair in DFII10:percent DTWEXBGS:index; do
    uv run --no-sync market-research --data-root "$MARKET_RESEARCH_DATA_ROOT" fetch-macro \
        --provider alfred --series-id "${pair%:*}" --unit "${pair#*:}" --frequency daily \
        --seasonal-adjustment nsa --start 2025-01-01 --end 2026-12-12 || break
done
```

- [Coinbase Exchange](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-candles) の時間足を12日ずつ取得する。日付Dの翌日00時UTCに終わる足と、Dの米国株引けに終わる足の終値を抽出する。NY引けは夏時間・冬時間・短縮日で異なる。売買のない時間の補完はしない。CLIの `missing` は取得開始までに終了すべき時点のうち欠落した件数。
- 米国株の休場を挟む区間には週末分も含む。UTC日末表示は暗号資産だけを表示する。取引日表と保存時の引けが不一致の場合は版を確認する。金はGLDの1口価格を使い、金現物1オンスと区別する。
- 更新時は当年の年初から新しい終端までを取り直す。ETFとマクロは調査期間の全体を取り直す。取得後に「現在時刻に更新」→「履歴の長い版を選択」を押す。自動選択は期間が長い順、同じ長さなら取得が新しい順。価格は互いに重ならない期間をまとめ、マクロは系列ごとに1版。短い新版を使う場合は「利用する保存版」で選び直す。手動で期間を重ねると当該系列は利用できない。
- 自動選択は保存版を部分的に切り出さない。例えば1〜11月の版と11〜12月の版だけがあると、前者を選び12月は対象から外れる。終了日と銘柄ごとの最終有効時刻を確認する。元ファイルの照合に失敗した銘柄は警告を出して除き、復旧後の画面操作で再照合する。
- ETFの分割等が疑われるときは「ETFの異常区間を除外」に `QQQ,2026-01-05,分割を調査中` のように、変化区間の終了日と理由を入れる。無効な入力はエラーを示し、同じ版・基準時刻での直前の有効な指定を維持する。除外対象のリターンは欠測とし、元の価格は残す。概況の基準値、該当ペアの価格比の図と分位は除外した区間の終端から再開する。全行を空にすると除外を解除する。
- 画面では「基準時刻」以前に取得・公表済みの版だけを読む。過去の各終了日にはその版の経済日の値を使う。金利・ドルの観測時刻はNY引けと異なる場合がある。マクロの公表が遅れると当該モデルは欠測になる。価格のみの分析に戻す場合は実質金利とドルの選択を外す。事後の同時変動の説明に限られ、売買時に得られた予測成績を示さない。
- M1はQQQとGLD、任意で実質金利の変化幅（bp）・広義ドルの対数変化を加える。M2はさらにSOL・ADA・XRPの等ウェイト対数変化からM1との共動を除いた成分を使う。3銘柄は事後に固定しており、暗号資産全体の指数とは区別する。直前の推定窓の2倍以内で90または252個の有効区間を取る。
- 1・3・5年の分位は当日を除く期間で8割以上の観測と期間全体を覆う履歴が必要。連続する極端な分位では初日だけを数え、満了前の重複と欠測を挟む結果は除外する。分位の高さや安さだけで平均回帰を判断しない。
- JSONには金と保有主体別の仮定を保存する。日付や価格の版、決済残高の試算値、APIキーは含まない。同じ分析を再現するには画面の出典欄にある版IDと基準時刻、終了日、推定条件も控える。
