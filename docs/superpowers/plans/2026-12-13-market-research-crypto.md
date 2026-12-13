# Market Research Crypto Dashboard Implementation Plan

> **For agentic workers**　実装時は `superpowers:subagent-driven-development` または `superpowers:executing-plans` を使う。各項目を `- [ ]` で追跡する。

**Goal**　BTC価格を支える保有需要の逆算と、BTC・ETHの値動きの寄与分解、他資産との比較を同じ時点で再現できるようにする。

**Architecture**　`market-research` の「保存データ」から暗号資産専用画面へ分岐する。取得は明示実行に限定し、既存の版管理を使う。計算はStreamlitや通信に依存しない関数に分ける。

**Tech Stack**　WSL Ubuntu、Python ≥3.12、NumPy、pandas、exchange-calendars、DuckDB、Streamlit、Plotly、pytest、Ruff。既存の宣言依存のみ。

**Spec**　[暗号資産の価格分析ダッシュボード　初版の仕様](../specs/2026-12-13-market-research-crypto-design.md)。2026-12-13、T1〜T10実装済み。[検証結果と制約](../../../market-research/docs/STATUS.md)を参照。実装前の基準は `c982e5b29`。

**完了記録**　チェックは各項目の受入内容に対応する。テスト名・手順は計画時の例で、実装では同等のケースをまとめ、評価と相対価格の画面を `app_crypto_valuation.py` と `app_crypto_relative.py` に分離した。`app/main.py` には暗号資産の画面を指定して開く処理だけを追加。既定の入口と7画面を維持した。英語件名は変更の区切りを示す。認証の必要なALFREDは合成データで検証した。

## Global Constraints

- [既存ガイド](../../../market-research/docs/DATA.md)に従う。データ取得はCLI、画面はローカル読取のみ。デモと既存7画面、公開API、DBスキーマ、既存の暗号資産UTC日足を維持する。
- WSLのリポジトリルートで `uv run --no-sync` を使う。作業データは `_data/market-research/crypto/` 内。実データやAPIキーをテスト・Git・ログに入れない。
- 価格はUSD建ての確定終値のみ。仕様3節の時刻・単位・欠測規則を全工程で共有。現値、仮定、モデル出力、後日取得した履歴の区別を保つ。
- 例示データは「計算例」でのみ使用。未知の値は空欄と理由で示す。基準時刻はオフセット必須、内部ではUTCに変換する。
- 日次の同時点説明を翌日予測、過去版の再現、因果推定、売買判定に転用しない。

## Review Focus

1. データが空の初回、手入力の例が実勢値に見える。T2で明示的な計算例と空状態を確認する。
2. 米国夏時間の移行や短縮日で1時間ずれる。T3で実際のカレンダーと境界足を検査する。
3. 改定・未公表・休場を混ぜると差分が別期間になる。T5で未来版と欠損をまたぐ変化を排除する。
4. 当日の急落を係数推定に含めると残差が縮む。T7で当日以降の値を変更し、係数が不変であることを確認する。
5. 極端な日が続くと相対価格の類似事例が水増しされる。T9で連続シグナルと未成熟な事例を除く。

---

## 実装順と見積もり

初版は前案のPhase 1〜4。最初に数値を確かめられるよう、取得環境に依存しない評価を先に動かす。

| 節目 | 作業 | 受入時にできること | 目安 |
|---|---|---|---:|
| A　評価・逆算（Phase 2） | T1 → T2 | 外部データなしで評価図と逆算を試し、前提を保存できる | 1.5〜2日 |
| B　市場データ・概況（Phase 1） | T3 → T4 → T5 → T6 | 保存価格を2種類の時刻で比較し、Aに実勢値を渡せる | 3〜4日 |
| C　変動要因（Phase 3） | T5 → T7、T6＋T7 → T8 | 寄与の合計と実績の一致、学習外の説明力を点検できる | 2〜3日 |
| D　相対価格・受入（Phase 4） | T5 → T9、T8＋T9 → T10 | 相対的な強弱と過去の類似例を調べ、全画面を再現できる | 2〜3日 |

1人で8.5〜12人日程度の設計見積もり。契約や認証の待ち時間・後続のPhase 5〜7は別枠。T1〜2とT3〜5、T7とT9はそれぞれ並行可。共有UIの変更はT2 → T6 → T8 → T10の順に統合する。

**配置**　以下の `M/` は `market-research/src/market_research/`、`C/` はその中の `research/crypto/`、`T/` は `market-research/tests/`。新設する計算モジュールは責務ごとに1つ、`M/app_crypto.py` で画面と入力を束ねる。共通fixtureは `T/conftest.py` に集める。

**各タスクの進め方**　テスト例はpytest本体に入れる検証式の抜粋。下記のWSL関数をリポジトリルートで一度定義する。各タスクの `crypto_check` を実装前に実行して対象の未実装による失敗を確認し、実装後に同じコマンドで全件PASSを確認する。最後に担当ファイルだけを差分確認し、記載の英語件名をコミット単位の目安とする。

```bash
crypto_check() {
    uv run --no-sync pytest -q "$@"
}
```

### T1　BTCの評価・逆算

**新規**　`C/__init__.py`、`C/valuation.py`、`T/test_crypto_valuation.py`。

**入出力**　`Scenario(gold_usd: float, share: float, probability: float, failure_usd: float, supply: float, years: int, discount: float)` と `Allocation(name: str, assets: float, adoption: float, weight: float)` は不変。`evaluate(price: float, s: Scenario) -> Valuation` は `value, required_total, required_share, required_probability, required_discount, reasons` を返す。逆算不能な欄は `None`、理由は欄別の辞書。`allocation_total(rows: tuple[Allocation, ...]) -> float` と `settlement_balance(annual_usd: float, days: float) -> float` はUSDを返す。`required_weight(total: float, rows: tuple[Allocation, ...], name: str) -> float | None` は選択した主体の必要配分率を返す。

- [x] `test_round_trip`、`test_impossible_probability`、`test_zero_probability`、`test_holding_balance` を作る。

```python
s = Scenario(14e12, .20, .70, 0, 21e6, 5, .10)
v = evaluate(47700, s)
assert v.value == pytest.approx(57952.65682)
assert v.required_total == pytest.approx(2304639810000)
assert v.required_probability == pytest.approx(.5761599525)
assert v.required_discount == pytest.approx(.14367777)
assert evaluate(47700, replace(s, gold_usd=8.5e12)).required_total == v.required_total
assert evaluate(v.value, s).required_share == pytest.approx(.20)
assert evaluate(47700, replace(s, probability=0)).required_total is None
assert "required_probability" in evaluate(47700, replace(s, share=.05)).reasons
assert allocation_total((Allocation("年金", 100e12, .5, .05),)) == 2.5e12
assert required_weight(v.required_total, (Allocation("年金", 100e12, .5, .05),), "年金") == pytest.approx(.0460927962)
assert settlement_balance(1e12, 1) == pytest.approx(1e12 / 365)
```

- [x] `crypto_check market-research/tests/test_crypto_valuation.py` で失敗を確認。
- [x] 仕様4節を実装。非有限値、P・G・N・Tの非正、r≤−1、負の残高や期間、確率・採用率・配分率の範囲外、主体名重複を拒否。S＝F、p＝0、負の必要額、p*範囲外、終価ゼロは該当欄に理由を返す。F>0でも往復させ、途中で丸めない。
- [x] 同じテストを再実行。変更単位は `feat: calculate BTC scenarios and implied assumptions`。

### T2　保存データが空でも使える評価画面

**変更**　`M/app_real.py` の `render_real_app` 155行直後。**新規**　`M/app_crypto.py`、`C/scenario_io.py`、`T/test_crypto_app.py`、`T/test_crypto_scenario_io.py`、`T/conftest.py`。

**入出力**　`render_crypto_app(store: ResearchStore, snapshots: dict[str, Snapshot], *, as_of: datetime) -> None`。`dump_scenario(s: Scenario, rows: tuple[Allocation, ...]) -> bytes` と `load_scenario(raw: bytes) -> tuple[Scenario, tuple[Allocation, ...]]` はUTF-8のJSON形式v1。スキーマと単位を明示し、入力値だけを受け渡す。

- [x] `test_empty_example_and_reset` と `test_scenario_round_trip` を追加。`tests/test_workflow.py` のAppTestにならい `tmp_path`、通信禁止、`MARKET_RESEARCH_DATA_ROOT` を使う。`app` は「保存データ」を開いた状態。

```python
app.sidebar.radio(key="saved_view").set_value("暗号資産").run()
assert not app.exception
assert any("保存価格なし" in w.value for w in app.info)
app.button(key="crypto_example").click().run()
assert any(w.label == "計算例の現在評価（USD）" and w.value == "57,953" for w in app.metric)
assert load_scenario(dump_scenario(s, rows)) == (s, rows)
```

- [x] `crypto_check market-research/tests/test_crypto_{app,scenario_io}.py market-research/tests/test_workflow.py` で新規テストの失敗を確認。
- [x] サイドバーに `saved_view` を追加。既定は「市場全般」。暗号資産を選んだときだけ専用描画後にreturn。`app/main.py`、`TITLES`、一般画面の計算を保持する。
- [x] 金対比5・10・15・20・30%、確率30・50・70・90%を初期格子にし、VとPの差がゼロになる等高線を表示。交差がない場合は範囲外と表示。F・N・T・r・Gを変更可能にし、主体別配分による評価額はSを置換して共通式で求める。選択主体の必要配分率は（必要総額−他主体の定着時保有額）÷（対象資産×採用率）。ゼロ除算や0〜100%外の解は理由を示す。決済残高は別表にする。入力リセット、JSONの読込・保存と未知版・不正値の拒否をテストする。
- [x] 同じテストを再実行し、一般画面に戻れることも確認。変更単位は `feat: add offline crypto valuation workspace`。

### T3　米国引けとUTC日末の取得時刻を固定する

**新規**　`M/coinbase.py`、`T/test_crypto_coinbase.py`。既存の `M/calendars.py` と `M/contracts.py` を参照。

**入出力**　`close_grid(start: date, end: date) -> pd.DataFrame` は両端を含む日付を索引に `utc_end, ny_end` をUTCで返す。`parse_candles(raw: bytes, start: datetime, stop: datetime) -> dict[datetime, float]` は足の終了時刻からUSD終値への写像。

- [x] `test_dst_early_close_and_holiday` と `test_only_requested_hours` を作る。データは順不同、境界前の余分な行、6要素の出来高付きと5要素を含める。

```python
grid = close_grid(date(2026, 3, 6), date(2026, 11, 27))
assert grid.loc[date(2026, 3, 6), "ny_end"] == pd.Timestamp("2026-03-06 21:00Z")
assert grid.loc[date(2026, 3, 9), "ny_end"] == pd.Timestamp("2026-03-09 20:00Z")
assert pd.isna(grid.loc[date(2026, 11, 26), "ny_end"])
assert grid.loc[date(2026, 11, 27), "ny_end"] == pd.Timestamp("2026-11-27 18:00Z")
assert grid.loc[date(2026, 11, 27), "utc_end"] == pd.Timestamp("2026-11-28 00:00Z")
assert parse_candles(b"[[3600,1,4,2,3,10],[0,1,3,1,2]]", h1, h2) == {h2: 3.0}
```

- [x] `crypto_check market-research/tests/test_crypto_coinbase.py` で失敗を確認。h1・h2はUNIX起点の1・2時間後。
- [x] `auto_session_calendar("XNYS", …)` を前後7日余裕を持って呼び、範囲で切る。週末だけの要求にも対応。開始秒が `[start, stop)` に入る行の第5要素を終了時刻に対応付け、非正・非有限・不正な時刻・競合する同時刻を拒否。同値の重複は1件にする。
- [x] 再実行。変更単位は `feat: align Coinbase hourly closes to UTC and NY sessions`。

### T4　明示取得と不変スナップショット

**変更**　`M/coinbase.py`。**新規**　`market-research/scripts/fetch_crypto_closes.py`、`T/test_crypto_ingestion.py`。既存の `M/fetch.py`、`M/storage.py` を再利用する。

**入出力**　`ingest_closes(store: ResearchStore, product: str, start: date, end: date, *, client: HttpClient, now: Callable[[], datetime]) -> Snapshot`。スクリプトは `--data-root --product --start --end` を必須とし、商品ごとにID・観測時刻・欠測数をJSONで返す。

- [x] `test_page_boundary_and_last_hour`、`test_failure_never_promotes_partial`、`test_raw_tamper` を作る。固定時計と偽HTTPで13日分を渡し、2ページ目の失敗、引けをまたぐ通信、更新時の旧版保持も確認。

```python
assert len(client.calls) == 2
assert (snap.key.identity, snap.key.interval, snap.key.currency) == ("CRYPTO:BTC-USD", "1h", "USD")
assert all(b.bar_end - b.bar_start == timedelta(hours=1) for b in view.bars)
assert all(b.bar_end <= started_at <= b.observed_at for b in view.bars)
with pytest.raises(FetchError):
    ingest_closes(empty_store, "BTC-USD", start, end, client=broken_page_two, now=clock)
assert not any(x.complete for x in empty_store.snapshots())
```

- [x] `crypto_check market-research/tests/test_crypto_ingestion.py` で失敗を確認。
- [x] [Exchange candles](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-candles) を `granularity=3600`、最大12日＝288時間で分割。対象はBTC・ETH・SOL・ADA・XRPのUSDペアだけ。[公開APIの制限](https://docs.cdp.coinbase.com/exchange/rest-api/rate-limits)を考慮し直列で最大5要求/秒、429・5xxの再試行は既存 `HttpClient.get` に任せる。自動代替なし。
- [x] 取得開始以前に終了したT3の対象足だけを `PriceBar` にする。`available_at` と `observed_at` は各ページ取得完了時。`revision_id` は取得時刻とページハッシュから生成。未到来の足は採らず、欠測は期待時刻との差で求める。
- [x] `CacheKey("coinbase","prices",instrument.instrument_id,"1h","USD","raw",request_json=…)` に日付範囲、商品、抽出規則v1、取引日表・版・digestを入れる。全ページの原文と取得境界を1回の `store.save` に渡す。1商品・1年以下で区切り、年度をまたぐときは複数回実行する。全欠測・通信失敗では完了版を発行しない。`ingestion.cache_key` の日足契約は維持する。
- [x] 再実行。変更単位は `feat: save explicit crypto close snapshots`。

### T5　分析用の価格・マクロを同一区間で作る

**新規**　`C/panel.py`、`T/test_crypto_panel.py`。**変更**　`T/conftest.py`。

**入出力**　`build_panel(store: ResearchStore, ids: dict[str, tuple[str, ...]], *, start: date, end: date, as_of: datetime, clock: Literal["utc","ny"], exclusions: dict[tuple[str, date], str] | None = None) -> Panel`。`Panel` は `levels, changes, sources, issues` の4つのDataFrameと `clock, as_of` を持つ。水準と変化はUTC終端を索引、列は `BTC, ETH, SOL, ADA, XRP, QQQ, GLD, DFII10, DTWEXBGS` の選択分。変化は小数対数差、DFII10だけbp。

- [x] `test_no_bridge_across_gap`、`test_unreleased_or_future_vintage`、`test_mismatched_usdt_or_hour`、`test_disjoint_versions` を追加。100・欠測・110の価格列、金利2.50→2.55%、二つの改定版を用意。

```python
assert panel.changes["BTC"].iloc[1:3].isna().all()
assert panel.changes["DFII10"].iloc[1] == pytest.approx(5)
assert pd.isna(panel.levels.loc[unreleased, "DTWEXBGS"])
assert early.levels.loc[d, "DFII10"] != revised.levels.loc[d, "DFII10"]
with pytest.raises(ValueError):
    build_panel(store, usdt_ids, start=a, end=b, as_of=cutoff, clock="ny")
```

- [x] `crypto_check market-research/tests/test_crypto_panel.py` で失敗を確認。
- [x] 逐一 `store.get_snapshot` で元データを照合。時刻・単位エラーは原因と対象の版を示し、無関係な評価は継続する。価格は `load_price_dataset(store,(id,),as_of=…,currency="USD",adjustment="raw")` で読む。商品・市場・provider・interval・確定・品質・時刻を照合。銘柄ごとに重ならない取得期間だけを連結し、重複版は再選択を促す。端点欠落・品質不良は当該セルに理由を付ける。
- [x] `macro_snapshot_table(store,id,as_of=…)` の `period_start` をNY営業日へ結合。系列ごとに1版、`alfred`、系列ID、`daily`、`nsa`、`percent/index` をkeyとrequest_jsonで照合。未公表の最新行がなくても経済日の格子は残す。
- [x] T3の格子に載せてから差分を取る。UTC表示は暗号資産に限定。米株の分割等で利用者が除外する場合は`exclusions` の（銘柄、終端の営業日）に理由を指定し、該当する差分を欠測にする。`close_history` の同日内の時刻集約は使わない。
- [x] 再実行。変更単位は `feat: build auditable aligned crypto market panels`。

### T6　概況と実データによる評価を接続

**変更**　`M/app_real.py` の204〜208行、`M/app_crypto.py`、`T/test_crypto_app.py`。**新規**　`C/overview.py`、`T/test_crypto_overview.py`。

**入出力**　`overview(panel: Panel, end: datetime, periods: int) -> pd.DataFrame`。銘柄別に終値、単純騰落率、最新有効時刻、件数、欠測理由を返す。`implied_history(prices: pd.Series, s: Scenario) -> pd.DataFrame` はT1の出力を日付ごとに返す。

- [x] `test_same_price_and_endpoint` と `test_switch_clock_and_snapshot` を作る。BTCを100→110、ETH末日欠測で確認する。

```python
assert summary.loc["BTC","change"] == pytest.approx(.10)
assert pd.isna(summary.loc["ETH","change"])
assert history.loc[end,"required_total"] == pytest.approx(evaluate(110, s).required_total)
assert len(general_app.tabs) == 7
```

- [x] `crypto_check market-research/tests/test_crypto_{overview,app}.py market-research/tests/test_workflow.py` で新規テストの失敗を確認。
- [x] 一般画面の主価格候補を既存の日足に限定。暗号資産ではT5の版を銘柄別に明示選択し、対象期間、基準時刻、終端、最終利用日を表示。除外するETF区間と理由の入力をT5に渡す。1・5・20区間の全リターンが有効なときだけ期間値を出す。計算窓の履歴は表示範囲で切らない。
- [x] 選択したBTC終値を評価画面へ渡し、計算例と明示切替。固定仮定の逆算時系列を追加。版や時刻を変えたら古い選択日の値を残さない。T8・T10の指標は機能追加時に表示する。
- [x] 再実行。変更単位は `feat: connect offline market overview to BTC valuation`。

### T7　事後の寄与分解と説明力

**新規**　`C/attribution.py`、`T/test_crypto_attribution.py`。

**入出力**　`attribute(panel: Panel, target: Literal["BTC","ETH"], *, window: int, macro: bool, peers: bool) -> Attribution`。`Attribution` は同じ終端索引の `parts, betas, diagnostics`。`parts` は切片、要因別寄与、残差。`diagnostics` は実績、M0・M1・M2の当てはめ値、訓練の開始・終了・件数、欠測理由。`score(diagnostics: pd.DataFrame, models: tuple[str, ...]) -> pd.DataFrame` は共通日数、RMSE、M0対比の改善率を返す。

- [x] `test_future_shock_does_not_change_beta`、`test_peer_overlap`、`test_rank_and_zero_denominator`、`test_common_sample_and_negative_score` を作る。独立した説明列に既知係数を掛けた合成系列の当日以降だけを変える。

```python
assert base.betas.loc[t,"QQQ"] == pytest.approx(1.5)
np.testing.assert_allclose(base.betas.loc[t], shocked.betas.loc[t], atol=1e-10)
assert shocked.parts.loc[t,"residual"] - base.parts.loc[t,"residual"] == pytest.approx(.03)
assert base.parts.loc[t].sum() == pytest.approx(actual.loc[t], abs=1e-10)
assert score(worse, ("M1",)).loc["M1","improvement"] < 0
assert pd.isna(score(flat, ("M1",)).loc["M1","improvement"])
```

- [x] `crypto_check market-research/tests/test_crypto_attribution.py` で失敗を確認。
- [x] NY格子上の当日より前、直近 `2 × window` 区間内から最新の有効 `window` 件を使う。M2評価時にはM0・M1も同じ訓練標本で再推定する。`numpy.linalg.lstsq` で切片込み。列の分散ゼロ、rank不足、標本不足、当日入力欠測は推定せず理由を返す。
- [x] T5の仕様列でM1を当てはめる。M2を選んだときだけ比較3銘柄をすべて必要とし、同じ訓練Xに対して平均リターンqを回帰する。`u = q − Xγ` を作りM1の残差をuに回帰。`βu × (q_t − X_t γ)` が当日の追加寄与。uの分散が数値誤差以下ならM2を保留する。対象と無関係なETHまたはBTCを暗号指数に組み込まない。
- [x] 全行で実績との誤差を絶対値 `1e-10` 以下に検査。M0の誤差平方和ゼロは改善率未定義。係数・当日寄与・モデル間の改善幅のテストを再実行。変更単位は `feat: decompose crypto returns with lagged factor estimates`。

### T8　寄与、残差、説明力の画面

**新規**　`M/app_crypto_attribution.py`、`T/test_crypto_attribution_view.py`。**変更**　`C/attribution.py`、`M/app_crypto.py`、`T/test_crypto_app.py`。

**入出力**　`C/attribution.py` の `summarize(result: Attribution, end: datetime, periods: int) -> pd.Series` は項目別の対数寄与合計。`M/app_crypto_attribution.py` の `render_attribution(result: Attribution, target: str, end: datetime, periods: int) -> None` には概況と同じT7の結果を渡す。モデル、対象、窓は親画面で選ぶ。

- [x] `test_waterfall_reconciles`、`test_incomplete_period`、`test_no_silent_fallback` を作る。二日の実績が+10%、−10%の場合、対数和と単純騰落率をそれぞれ確認。

```python
assert total.sum() == pytest.approx(np.log(.99))
assert np.expm1(total.sum()) == pytest.approx(-.01)
assert summarize(incomplete, end, 2).isna().all()
assert any("DTWEXBGS" in w.value for w in missing_macro_app.warning)
```

- [x] `crypto_check market-research/tests/test_crypto_{attribution_view,app}.py` で失敗を確認。
- [x] 既定窓252、切替90。対数寄与を100倍し単位を「対数変化 × 100」とする。切片・残差を含む滝グラフ、欠測で線が途切れる累積残差、係数と直近252区間の共通評価日の説明力・件数を表示する。UTC選択時はNY切替を案内する。
- [x] 概況に選択期間内の絶対残差最大日と符号付きの値を表示。同率なら直近の日を採る。クリックで対象日と1区間を選択し、同日の相対価格も開ける状態にする。明示的なモデル選択とデータ不足時の表示を再テスト。変更単位は `feat: show residual events and attribution diagnostics`。

### T9　相対価格と類似局面

**新規**　`C/relative.py`、`T/test_crypto_relative.py`。

**入出力**　`pair_history(panel: Panel, a: str, b: str, *, years: int, window: int) -> pd.DataFrame` は `ratio, r_a, r_b, beta, adjusted, percentile, n`。`similar_events(history: pd.DataFrame, end: datetime, *, side: Literal["low","high"], horizon: int) -> pd.DataFrame` は事例開始、満了、比率の対数変化、戻ったかを返す。

- [x] `test_beta_adjusted_difference`、`test_past_only_midrank`、`test_nonoverlap_and_maturity` を作る。100→110なら比率変化は10%。対数リターン0.06と0.04、β＝1.5を別に検査する。

```python
assert row.adjusted == pytest.approx(0, abs=1e-10)
assert midrank(np.array([1., 2., 2., 3.]), 2.) == pytest.approx(.5)
assert after_future_edit.loc[t,"percentile"] == before.loc[t,"percentile"]
assert events.index.tolist() == [dates[0], dates[7]]  # 0,1,7,12で極端、5区間後、末日13
assert (events["maturity"] <= dates[13]).all()
```

- [x] `crypto_check market-research/tests/test_crypto_relative.py` で失敗を確認。
- [x] 比率は同時点のA/B。βは直前の90または252有効区間で切片付き回帰、分母の分散ゼロなら未算出。調整差に切片は引かない。過去1・3・5暦年の当日を除く値で `midrank(history: np.ndarray, value: float) -> float` を呼び、`(小さい数＋同値数/2)/n` を計算する。対象年数を覆わない場合や格子の80%未満なら、呼出側で分位を保留する。
- [x] 下位10%以下・上位90%以上の各方向で、極端な範囲に入った日を古い順に採用。初回の有効分位は候補、連続中は除外する。途中の欠測直後は再突入とみなさない。前事例の満了前に始まる事例は除く。5・20区間ごとに全端点が有効で選択日までに満了したものだけを数える。低位なら上昇、高位なら下落を「戻り方向」とする。
- [x] 再実行。変更単位は `feat: compare relative prices and nonoverlapping historical events`。

### T10　相対価格の表示と初版受入

**変更**　`M/app_crypto.py`、`T/test_crypto_app.py`、`market-research/README.md`、`market-research/docs/DATA.md`、`market-research/docs/STATUS.md`。**新規**　`T/test_crypto_workflow.py`。

**入出力**　`render_relative(panel: Panel, end: datetime, periods: int) -> None` をT9につなぐ。日付・時計・版・例示状態は既存3ビューと共有する。

- [x] `test_offline_round_trip` を作る。偽HTTPから保存した合成の複数年価格とマクロで通信禁止のAppTestを行う。T8の残差日を開き、そのまま相対価格へ移る。

```python
assert not app.exception
assert app.session_state["crypto_end"] == selected_date
assert any(w.label == "ETH/BTC" for w in app.metric)
assert any("GLD口数" in w.value for w in app.caption)
assert not network_calls
```

- [x] `crypto_check market-research/tests/test_crypto_{workflow,app}.py` で失敗を確認。
- [x] 仕様5節の3ペアを表示し、UTCはETH/BTCに限定。各方向の件数、中央値、25・75分位、戻り方向の比率、個別の日付と結果を表示する。事例ゼロなら「該当なし」。低分位を売買ラベルに変換しない。
- [x] 以下の回帰検証と手動受入を完了し、使った版・対象期間・除外件数・残った制約をSTATUSに記録する。READMEとDATAに利用手順を追加。変更単位は `feat: complete crypto relative value and offline workflow`。

## 回帰検証と手動受入

実装前に既存の `market-research/tests` の成否を控える。実装後は以下をWSLのリポジトリルートで実行し、pytestの失敗0件、Ruffの指摘と未整形0件、差分検査の出力なしを確認する。既存の失敗は初版由来の不具合と分けて記録する。

```bash
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 uv run --no-sync pytest -q market-research/tests
uv run --no-sync ruff check market-research/src market-research/tests market-research/scripts/fetch_crypto_closes.py
uv run --no-sync ruff format --check market-research/src market-research/tests market-research/scripts/fetch_crypto_closes.py
git diff --check -- market-research
```

以下は**実装後**の小規模な確認例。新規スクリプトはT4で作る。最初に1商品・2週間で応答形状、取得可否、欠測を点検。短い期間では価格表示と評価だけを確認し、長期計算は「履歴不足」を期待する。

```bash
export MARKET_RESEARCH_DATA_ROOT="$PWD/_data/market-research/crypto"
root="$MARKET_RESEARCH_DATA_ROOT"
start=2026-03-02
end=2026-03-15
for product in BTC-USD ETH-USD; do
    uv run --no-sync python market-research/scripts/fetch_crypto_closes.py \
        --data-root "$root" --product "$product" --start "$start" --end "$end"
done
for pair in XNAS:QQQ XNYS:GLD; do
    symbol="${pair#*:}"
    uv run --no-sync market-research --data-root "$root" fetch-prices \
        --provider yfinance --market "${pair%:*}" --symbol "$symbol" --provider-symbol "$symbol" \
        --currency USD --timezone America/New_York --adjustment raw --start "$start" --end "$end"
done
if [ -n "${FRED_API_KEY:-}" ]; then
    for pair in DFII10:percent DTWEXBGS:index; do
        uv run --no-sync market-research --data-root "$root" fetch-macro \
            --provider alfred --series-id "${pair%:*}" --unit "${pair#*:}" \
            --frequency daily --seasonal-adjustment nsa --start "$start" --end "$end"
    done
fi
uv run --no-sync streamlit run market-research/app/main.py
```

- [x] 取得処理を終了してから画面を開き「保存データ → 暗号資産」で明示選択。3月6日と9日の1時間足の終端を原データと照合。週末を挟む区間、UTC切替、空の保存先、JSON保存と再読込、一般画面への復帰を確認する。
- [x] 次に取得可能な2年分を年ごとに分割して90・252区間の係数と寄与を確認。比較3銘柄はT4と同じ操作で追加する。利用できない商品、認証不足、短い履歴のある機能は未検証と明記し、必須データ不足の状態で実データ受入済みとしない。
- [x] 5年分位とその後の類似例には5年を超える履歴が要る。最長6年を初期調査枠とし、年単位で過去分を固定、更新は直近年の選択版だけを交換する。短い疎通用の版とは重ねない。全5銘柄を6年間取得すると約26.3万本の時間足、1本150バイトなら原本約40MB、抽出後は約1.85万本。保存全体の目安は数百MB、価格配列は2,200日×9列×8バイトで約0.16MB。年・銘柄別に逐次処理し実測値を記録する。
- [x] ブラウザーで通常幅と幅390pxの軸・凡例・負符号・表の横スクロールを点検。1つの実績日を選び、T1の逆算、T7の寄与合計、T9の両脚を別計算で照合する。同じ保存版、基準時刻、設定で再起動後も一致することを確認する。

Phase 5以降は[仕様6節](../specs/2026-12-13-market-research-crypto-design.md#6-初版後の工程と着手条件)の取得条件と検証項目ごとに分け、初版の結果を見て実装順を決める。
