# johnhull Coverage Roadmap — Hull 11e + Beyond Hull

Spec: `docs/superpowers/specs/2026-06-07-johnhull-full-coverage-design.md`

| # | Volume | Chapters | Status |
|---|--------|----------|--------|
| — | `notebooks/bsm_chapter15.ipynb` | 15 | done |
| — | `interest_rate_models/ir_models.ipynb` | 31, 32, 33 | done |
| 1 | `volumes/01_foundations` | 13, 14 | done |
| 2 | `volumes/02_options_basics` | 10, 11, 12, 17, 18 | done |
| 3 | `volumes/03_greeks` | 19 | done |
| 4 | `volumes/04_futures_forwards_rates` | 2, 3, 4, 5, 6 | done |
| 5 | `volumes/05_vol_smile_estimation` | 20, 23 | done |
| 6 | `volumes/06_numerical_methods` | 21, 27 | done（§27.1–§27.8 は節単位で受入済み） |
| 7 | `volumes/07_swaps` | 7, 34 | done |
| 8 | `volumes/08_risk_var` | 22 | done |
| 9 | `volumes/09_credit_xva` | 9, 24, 25 | done（数値例のある節は vol 28 と hullkit のテストで実装・固定。残りは `docs/SECTION_AUDIT_2026-09-14.md` §4.5） |
| 10 | `volumes/10_exotics_martingales` | 26, 28 | done（§26.1–§26.17 は節単位で受入済み） |
| 11 | `volumes/11_ir_derivatives_market` | 29, 30 | done |
| 12 | `volumes/12_qualitative_summary` | 1, 8, 16, 35, 36, 37 | done |

Shared module: `johnhull/hullkit` (uv workspace member) — 72 public + 110 private modules as of 2026-10-09, including two validated RB-F04 private modules integrated into main. P3–P7 logic, accepted BGM/business models, and completed RB-F07/RB-F05 studies are retained. The catalogue is `MODEL_INDEX.md`; earlier development branches are retained.

## 現在地（本編完了・RB-F04本研究は保留）

読むガイド（2026-12-06）：公開mainへの統合候補でT2の数値・地図の64テスト、Book生成、PC・モバイル幅の表示とリンクを再検証した。第8・13章のGE原典照合と初読点検を行い、第13章の用語を初出で説明した。[今回の条件と結果](docs/READING_GUIDE_STATUS.md)。T3以降はユーザーの次の判断を待つ。

**説明拡充（T1まで）：** [章ごとに読むガイド](docs/READING_GUIDE_PLAN_2026-10-18.md)の§7の1〜3を本人が承認。
`codex/reading-guide`（main `7f668a39` から分離）の初稿e491b454をClaudeが独立検証し、§2の指摘を修正した。
α/T/p*・単位・CRRの導出・用語・危機時の観測値・丸めの説明と検査道具を整えた。修正版の数値44 tests・2幅の表示と390px目視・lint・Book・共有runtime・通常releaseはPASS。
全体testは11,907 passed / 76 skipped、SDEのtypecheck・lint・build・12 testsもPASS。8e3cbe9dのcommit後のtracked releaseもPASS。
T1修正では、台帳artifact検査はClaudeが基点と同じ158エラーと確認した記録を保持し、再実行・修正しなかった。既存証跡の全面的な鮮度を承認したとは扱わない。
修正8e3cbe9dはClaudeの再検証を通過し、ユーザーの読後判断も完了。2026-10-19の指示によりmain a115b2cbまでを作業branchへ取り込み、T2（用語集・全モデル地図・章間のつながり・パイロット改訂）を実装・検査した。T3は影響の測定だけ行い、T2の報告後に停止する。mainへのmergeとpushはしない（作業branchは初稿e491b454までpush済み、以後は未push）。
既存 notebook・補足教材・節台帳と本編の受入件数は変更しない。[作業状態と検証](docs/READING_GUIDE_STATUS.md)。

**T2（2026-10-19）：** main a115b2cbまでの取り込みはd040c960。用語集、対象178行を135カードへまとめた6系統・27関係の対話地図、全37章のつながり、Ch13/Ch8の改訂を提出する。訳語は「二項ツリー」。鮮度20 tests・数値44 tests・Book/MathJax・1280/390pxの操作と目視・lint・全体test（11,927 passed / 76 skipped、SDE 12 tests）・通常release・共有runtimeはPASS。strict gateは同じ158エラー、Bookは既存153 WARNING＋1 ERROR、新規の診断0。既存30冊の本文DOMは不変。T3の影響はD1 33節、台帳のHTML 43節・89参照、既存画像518枚・21.6 MBが再描画の基準。[検証と出典](docs/validation/reading-guide/t2-2026-10-19.json)／[T3見積もり](docs/validation/reading-guide/t3-impact-2026-10-19.md)。Claudeの独立検証とユーザーの確認を待ち、T3・B1以降・main統合・pushは行わない。

追加研究の準備（2026-10-25）：DSINCによるAmerican putの[設計](docs/superpowers/specs/2026-10-25-dsinc-american-design.md)と[実装計画](docs/superpowers/plans/2026-10-25-dsinc-american.md)を作成し、Opus（実モデルclaude-opus-5-5）のレビュー3回と文書是正を完了した。最終APPROVE、残存Critical/Important 0、任意Minor 2。承認後、論文の印刷値（Table 3(b)のEuropean、Table 4のEEP・N=200）を照合対象に追加した（gateを厳しくする方向、Opus再レビューなし）。[レビュー記録](docs/superpowers/reviews/2026-10-25-dsinc-american-opus.md)。対象はHeston版の監査と定数係数3/2モデルの数値再現。2026-10-25時点の依頼範囲は計画・レビューまでで、実装と本計算は未着手だった。本編の完了状態とRB-F04本研究の保留は維持する。2026-10-26：実装計画を、テストのコードと実測値を含む8タスクの完全版に書き直した。計画のための試算で、設計のままでは止まる・判定できない点が5つ見つかり、設計からの逸脱D-1〜D-5（境界の多重交差、FDのx水準、参照値の定義、境界照合用のFD、条件付きジョブ）として提案した。実行方法はsubagent-driven。実装開始（branch `claude/dsinc-american`）。D-1〜D-5は2026-10-26に承認（改訂版のOpus再レビューなし）。Task 1〜6（Task 6は6aと6bに分割）の実装とレビューが終わり、DSINCのテストは133件（types 33、baseline 17、spectral 22、reference 11、american 18、gates 14、runner 18）。実行中に決めたこと：伝播行列の1e-200未満の成分は0にする（出力は変わらず、S2のT=1は76秒）、boundsは満期ごとに価格を出した147点すべてで検査する、境界gateは記録した根の残差も検査する、freezeはpilotのソースhashに結びつける。2026-10-26にTask 7のpilotを実行した（run root `_data/johnhull/DSINC/pilot-20261026T104703Z/`）。42件を298秒で走らせ、okが41件、pricing_failureが1件。7つの検査のうち6つは通った：paper_matchは7点の最大差3.4e-7、S0と独立FD参照の差は4.04e-6、境界gateはcoverage 1.0・最大の外れ1.03セル・FDの移動1セル、crossing_lowerは0、mainの必須50件の見積もりは合計886秒、1件あたり最大148秒（spectral-S2-base-T1.0）。落ちたのは`mandatory_jobs_ok`で、S0のdomain_expand（T=0.5）が`pricing_failure`になった：t=0.495の最初のステップで、拡張した分散格子の上端5節点（v=3.2〜4.0）の行使境界がx*<−0.3となり、root_widthsの最大幅0.3の外に出て`missing_sign_change`になる。同じ設定の再実行でも同じ失敗になり、root_widthsを0.5まで広げた作業用の再計算（リポジトリは変更していない）では完走して、S0の基準との価格差は3主spotで最大2.2e-10だった。計画どおりTask 7で止め、freezeはしていない（止まった位置・値・hashは`stop.json`に残した）。閾値と予算は変えていない。pilotの検査項目ではないが、S0のT=1のboundsはAmerican≥payoffが−2.36e-5（S=0.8、許容2e-5）で不合格だった。2026-10-27にユーザーが次の2点を承認し、計画に逸脱D-6・D-7として記録して実装した（Task 7R）。D-6は根を探す幅に予備の0.5を足す：`SpectralConfig.root_widths`の既定値を(0.1, 0.2, 0.3, 0.5)にする。幅は小さい順に試し、符号変化が見つかった節点はそこで確定するので、0.5が効くのは0.3までで`missing_sign_change`になる節点だけで、他の節点の結果は変わらない。D-7は上下界（許容2e-5）を通らない段は採用しない：`gates.select_level`にkeyword-onlyの`bounds`を足し、mainの`evaluate`が各満期でS0・S1のbase jobが価格を出した147点すべての合否を渡す。価格を出していない段はFalse、条件付きジョブの判定も同じ規則で作る。T=1ではS0が−2.36e-5で外れ、S1（Task 5の実測で−8.3e-6）が候補になる。T=.5でS0、T=1でS1を採用した場合の必須と条件付きの見積もり合計は約1733秒で、予算1800秒に収まる。D-6・D-7でも閾値と予算は変えていない。Task 7Rの後はgates 15、runner 19で、DSINCのテストは135件（types 33、baseline 17、spectral 22、reference 11、american 18、gates 15、runner 19）。2026-10-27（UTC 2026-10-26 23:53〜23:58）にTask 7のpilotをやり直した（新しいrun root `_data/johnhull/DSINC/pilot-20261026T235315Z/`。ソースのhashが変わったため、2026-10-26のpilotからはfreezeできなかった）。42件を307秒で走らせ、42件すべてok（必須32件、任意のHeston 10件）。7つの検査はすべて通り、`all_pass`はtrueになった。`mandatory_jobs_ok`は、前回落ちたS0のdomain_expand（T=0.5）がokになって通った（S0の基準との価格差は3主spotで最大2.2e-10）。paper_match（7点の最大差3.4e-7）、S0と独立FD参照の差（4.04e-6）、境界gate（coverage 1.0、最大の外れ1.03セル、FDの移動1セル）、crossing_lower（0）は前回と同じ値だった。mainの必須50件の見積もりは合計913秒、1件あたり最大153秒（spectral-S2-base-T1.0）で、予算1800秒・180秒に収まる（前回は886秒と148秒）。閾値と予算は変えていない。S0のT=1のboundsは前回と同じ−2.36e-5（S=0.8）で、pilotの検査項目ではなくD-7で扱う。T=.5でS0、T=1でS1を採用した場合の必須と条件付きの見積もり合計は、この見積もりでは約1776秒（予算1800秒）になる。続けて`run.py freeze`でmainのprotocolをfreezeし（`johnhull/research/DSINC/freeze_manifest.json`、manifest_sha256 `d3685d179da77af2abb2d935ce26d050d27d5e5b26cf5a7ad07901438f809d37`）、`pilot_summary.json`を同じディレクトリに複製した。`run.py replay`は`{"match": true, "differences": []}`だった。Task 7は完了。続けて2026-10-27にmain（Task 8のStep 1）を実行した（run root `_data/johnhull/DSINC/main-20261027T001446Z/`、19,848,472 bytes）。88件を、jobのwall合計781.8秒で走らせ、ok 63件、`not_run_condition` 23件、`pricing_failure` 2件で、error・timeout・memory_exceeded・nonfinite・not_run_budgetは0件。必須50件はすべてok（実測479秒、見積もり913秒）、最長のjobは78.1秒（spectral-S2-base-T1.0）、最大のRSSは688 MiB。mainの結果に対する`run.py replay`は`{"match": true, "differences": []}`だった。paper_matchはpass（7点の最大差3.4e-7）。T=.5はS0を採用し（参照との最大差4.04e-6）、境界gateもpass（coverage 1.0、最大の外れ1.03セル、mask 0件、窓内の多重交差0）。T=1は採用段がない（`not_achieved`）：S0は上下界のAmerican−payoffが−2.36e-5（S=0.8、許容2e-5）でD-7により不採用、S1は感度11本のうち`crossing_lower`（満期の3段前、59節点が`wrong_orientation`）と`time_x2`（t=.5375、1節点が`ambiguous_contact`）の2件が`pricing_failure`になり、感度のgateを判定できない（残り9本は最大2.11e-6）。見積もりは「T=1でS1を採用する」場合を想定していたので、この結果は見込みと違った。`reproduction_label`は`constrained`。規則・閾値・コードは変えておらず、再実行もしていない。成果は`johnhull/research/DSINC/results/`（`results.json` 768,324 bytesと境界の配列4本）、`figures/`の3枚、READMEの「結果」で、MODEL_INDEXのDSINC 3行のVerificationも更新した。全体の検証（Task 8のStep 5、コミット`3cae9b85`の時点）：`pytest -q johnhull/hullkit/tests johnhull/report/tests`は7877 passed・6 skipped・3 deselected（447秒）。deselectは`test_rbf04_light.py`のRB-F04の3件で、gitignoredな`reference.npz`がmainのcheckoutにしかなく、worktreeでは落ちるため。この枝の前の基準は7719 passed・6 skipped。ruff checkは`All checks passed!`、ruff format --checkはDSINCの15ファイルで変更0件、`git diff --check main...HEAD`は空白の警告なし。2026-10-27に独立レビュー（opus、Task 8のStep 6）を受けた。判定はWith fixes（致命的な指摘0件、重要3件、軽微14件）で、凍結ファイルの変更も再計算も要らなかった。指摘は最終修正のコミット（`Record the DSINC independent review and fix the cost figure order`）で直すか記録した。直したのは、費用の図でFDのx格子の線がbase→1921→481→961の順に結ばれていた誤り（`plot.py`でFDのx格子の順とspectralの段の順を明示し、細分の図の行もprotocolの順にした。テストを足して3枚のPNGを描き直した）、READMEの説明不足2点（T=1が未達になる理由：S1が[640,1280]のパネルを12点で積分すること。T=.5の上下界のpassが分散格子の位置と時間刻みに依存し、余裕が0.46e-5であること）、小さな文書の不一致である。指摘への対応、修正しない既知の項目、T=1への道は[REVIEW.md](research/DSINC/REVIEW.md)に記録した。修正後の検証：DSINCのテストは138件（types 33、baseline 17、spectral 22、reference 11、american 18、gates 15、runner 22）、`test_model_index.py`と`test_docstrings.py`は933件、`pytest -q johnhull/hullkit/tests johnhull/report/tests`は7880 passed・6 skipped・3 deselected（442.75秒。deselectは上と同じRB-F04の3件）、ruff checkとruff format --checkは変更したPythonファイル2本（`plot.py`と`test_dsinc_runner.py`）で問題なし、`git diff --check main...HEAD`は空白の警告なし。2026-10-27にユーザーは、T=1を`constrained`のまま確定し、D-8（S1の1パネルの点数を増やし、pilot→freeze→mainをやり直す案）は後で別の作業として扱うと決めた。同日mainへローカルでmergeした（fast-forward、未push）。

**プロジェクトの状態（2026-10-17、ユーザー確認）：完了。** Hull 11e全37章・306節、Beyond Hull（vol13–28）、研究RB-F07・RB-F05（3本）・RB-F08・RB-F06・RB-F04 v1が完了しmain統合済み。RB-F04動的ヘッジは軽量版（問い1）のみ完了し、本研究（問い2・3、2商品ヘッジ、NN）はユーザー判断で保留。`make test`全通過・release gate PASS。`research_profiles.json` の候補や多曲線リスク・増分XVAは未承認の候補で、完了条件に含めない。

| 層 | 状態 | 詳細 |
|---|---|---|
| Hull 11e 全37章 | 全306節accepted・未評価0 | [生成台帳](docs/SECTION_LEDGER.md)。原典入力不足・表示差は各節の宣言範囲と制限に保持 |
| P0–P7の計算・教材・受入 | 統合構成で完了 | 開発`9dd53804`と受入`cef7cea1`を合流。P4最新レビュー修正、private BGM/businessモデル、P8、研究v1を保持 |
| P8監査の是正 | 完了 | [P8状態](docs/P8_STATUS.md)。P8時点の33節D1・両保管庫復元・影響画面の記録を保持し、統合時に全306節native artifactsを検査 |
| 統合検証 | 全体suite・数値・台帳PASS | 全体run 6,640 passed・索引2件FAIL・6 skipped、索引修正764件と導線/render検査16件がPASS。重複を除く6,650 passed・6 skipped（hullkit + report + deep_hedge_price）。変更Python300ファイルruff/format PASS。影響4便の数値検査、Ch1の37値/40状態、最終45節のfresh画面検査PASS |
| 配布生成 | 通常`make hull-report`で全補足教材を再生成 | Ch1・Ch2–25・Ch29–37の補足教材を生成し、入口から全34章への到達を確認。Ch1の古いBookキャッシュは同一入力の受入済み出力から復元 |
| main反映 | 独立レビュー修正・main反映・root同期完了 | 実測結果・判断・反映結果は[最終統合記録](docs/FINAL_INTEGRATION_2026-10-08.md)。rootの未公開履歴・別プロジェクト変更・受入worktreeを保持 |
| Beyond Hull（vol13–28） | 完了 | A1–A4、A5–A8 G8 release、vol26/27/28 |
| 研究track #1 | RB-F07 v1完了 | [研究資料](research/RB-F07/README.md)。private単一曲線・解析Jacobian・随伴リスク、独立レビュー済み。v2/v3は別承認 |
| 研究track #2 | RB-F05 digital v1・離散バリアv1完了 | [離散研究](research/RB-F05/discrete/README.md)／[独立レビュー](research/RB-F05/discrete/REVIEW.md)。主6fits、fresh独立PDE200点・実MC116比較、32計時/会計と100loadの再検査、artifact-only3図実行/目視を完了。関連3suiteは7104 PASS/6 skip（366.24秒）。DMLは全seedでprice-only改善、強Hermiteには精度で劣るため教材保持・標準高速器不採用。main統合済み。09b8c1af統合後のrelease gateと主成果/計時・会計の再検査PASS |
| 統合研究 | quote DML v1完了・main統合済み | [結果](research/RB-F07/quote_dml/README.md)／[独立レビュー](research/RB-F07/quote_dml/REVIEW.md)。30NN＋4ridge、fresh独立再計算、310計時、288費用対照、最終23,498,066 bytesの両保管庫復元、artifact-only3図実行/目視・最終レビューを完了。`a25345e1`をmainへfast-forward統合後、関連3suiteを全再実行し6919 PASS/6 skip（334.02秒）、`verify_release.py --require-tracked` PASS。教材保持・標準器昇格不採用 |
| 研究track #3 | RB-F04 v1完了・main統合済み | [研究状態](research/RB-F04/README.md)。Fourier/支持域・固定月次の共通乱数経路・独立PDE/積分・paired集計を実装。初期8192 pathsではAsian差−0.00487、SE0.02163、失敗0。包括収束pilot・独立レビューを完了し、129×161点の面と精度予算を主実験前に固定。3seed主比較196608 paths・fresh再計算・193MBの両復元・3図を完了。Asian差0.003673/paired SE0.004387で未識別。独立レビューapproved・関連3suite7316 PASS/6 skip・ruff/format PASS。c4430dfaをmainへfast-forward統合/push。branch/mainのtracked releaseとmainの保管庫復元・原始配列checkerもPASS |
| 研究track #4 | RB-F08 GBM v1完了・main統合済み | [研究結果](research/RB-F08/README.md)／[独立レビュー](research/RB-F08/REVIEW.md)。全9levelの固定pilot・全条件/181729seedのfreeze、主3072run/18RQMCcell・105groups fresh・22MB両復元semantic・artifact-only4図を完了。3εでEuler比速度改善を支持、exact/CVが速いため標準高速器不採用。Student95%実測coverage89.1–95.7%。独立28,990比較PASS、関連3suite7616 PASS/6 skip・16Python ruff/format PASS。255f4a61をmainへfast-forward統合/pushし、mainのtracked release・保管庫復元/原始配列checkerもPASS。Heston月次Asianは未実装の専用revision |
| 研究track #5 | RB-F06 v1完了・main統合済み | [結果](research/RB-F06/README.md)／[レビュー](research/RB-F06/REVIEW.md)。条件/金融source固定後に102dataset/4398calls、全saved/fresh・両保管庫復元・3図を完了。独立最終レビューapproved・重要0。元全3suite7742 PASS/2 FAIL/6 skipのfixture2件を修正し関係56件/root索引込み777件PASS、重複なし7744 PASS/6 skip。12Python ruff/format PASS。3e919eedをmainへfast-forward統合/push。branch/main tracked release・mainの23MB復元/102dataset数値checker PASS。exact SABR・大域識別・保証被覆・joint価格包絡は未認定 |
| 研究track #6 | RB-F05短期/0DTE v1完了・main統合済み | [結果](research/RB-F05/short_maturity/RESULTS.md)／[最終受入](research/RB-F05/short_maturity/validation.json)。正式84×3 pilot・source10/N1048576固定後、640教師/6fits/336点・追加12条件180推定枠・全費用・両復元・実3図を完了。独立最終208checks PASS・Critical/Important0、関連3suite7998PASS/6skip、19Pythonruff/format・tracked release PASS。Delta-DML全3seed誤差改善、NN raw/safe全fit固定精度未達・不採用、Hermite336/336PASS。da1d1f3eをmainへfast-forward統合、mainで3配列の保管庫復元・pilot/640教師/6fits/336点/fresh180slotの数値検査・tracked release PASS。別project48変更を保持 |
| 次の研究 | 動的モデル横断ヘッジ（RB-F04）：保留（2026-10-17、ユーザー判断） | Tasks1–4のコード・レビューとTask5パイロットの実装はbranch `codex/rbf04-storage-codec` に保存（GitHubにもpush済み）。重い計算は再開を決めるまで実行しない。10-09の作業データ（約115 GiB）は消失し、再開時に再計算する。残りのGit管理外データは `_data/johnhull/RB-F04/storage-codec-worktree/`。詳細はbranch側の `ROADMAP.md` と[設計](research/RB-F04/dynamic_hedging/README.md)。**軽量版（問い1、株のみのデルタヘッジ）は2026-10-17に完了**：[結果](research/RB-F04/light/README.md)。同じボラ面でアジアン価格の差は識別できない（0.004±0.011）が、t=0のデルタはHeston分散固定0.614・最小分散0.537・局所ボラ0.518。週次ヘッジのsdはHestonの世界で最小分散0.988＜局所ボラ1.024＜分散固定1.209、局所ボラの世界で局所ボラ0.702≈最小分散0.716。合成データ・約50秒・結果21 KBのみ保存 |
| 実装前の準備 | 完了 | 下調べ292/292節・65/65出典・設計/再確認9本。準備時点の件数で製品受入と区別 |

`done`・`accepted`・PASSは宣言した計算・再現性・integrationの範囲を示し、市場性能の承認ではない。
教材改善（2026-10-10）：vol18–25全8巻の説明拡充を完了。各巻の導入・用語と数式・計算手順・33図の読み方・練習問題を `teaching_notes.json` に保存し、NotebookとBookへ反映した。説明を実装・reference配列と照合し、vol18–28の全11Notebook再実行検査、関連16 tests、ruff/format、release gateをPASS。Bookを全ページ再生成し、8巻の数式と33図・横はみ出しなしをブラウザ確認した。数式表示の既存MathJaxをローカル同梱し、重複読込を防止、本編2ページでも数式表示を確認。全体buildの従来診断154件（WARNING153・ERROR1）は旧設定との比較で完全一致し、追加8巻の診断は0件。計算・reference成果物、研究ロードマップと本編受入件数は変更していない。
説明拡充（2026-10-18。実行は Sol、merge 前の独立検証は Claude）：Hull本編37章を章ごとに読むガイドをBookに足す。§7の1〜3は推奨どおり決定。T0とT1は完了した。パイロット（Ch13・Ch8）はbranch `codex/reading-guide` にあり、未統合。修正 8e3cbe9d は、Claudeの[再検証](docs/READING_GUIDE_REVIEW_2026-10-18.md)（2026-10-18）で受け取れると判断された（任意の指摘7件）。ユーザーはパイロットを読み、この形で進めると決めた（2026-10-18、「とにかく章の発展、ストーリーを大事にして」）。計画にストーリーの規則を足し、訳語はBook本体に揃える（[訳語の決定](docs/READING_GUIDE_TERMS_2026-10-18.md)）。T2は用語集・モデル地図・パイロットの改訂。モデル地図は `MODEL_INDEX.md` の全モデルを載せる対話的な図にし、一般的なストーリーにはHull以外の出典も使う。T3（2026-10-19、ユーザー）では、既存notebookの描画と準備のコードをBookのページから消し（ソースには残す）、「ギリシャ文字」を「グリークス」に直す。T2は作業branchで実装・著者検査を完了し、Claudeの独立検証とユーザー確認待ち。T3は影響測定までで停止する。既存notebook・補足教材・台帳は変えない。[計画](docs/READING_GUIDE_PLAN_2026-10-18.md)。
ウェブアプリ（2026-10-18 設計、ユーザー承認。2026-10-19 実装計画。未着手）：Book・補足教材・計算機（最初は二項木）をブラウザで使えるようにする。今は本人だけ（Cloudflare Pages＋Access）、将来公開。計算は Pyodide で hullkit をそのまま動かす。実装は Sol（読むガイドの修正の後）、merge 前の独立検証は Claude。[設計](docs/superpowers/specs/2026-10-18-hull-web-app-design.md)・[実装計画](docs/superpowers/plans/2026-10-19-hull-web-app.md)。
共有ランタイムの一括検査（2026-10-17、ユーザー承認）：MathJax同梱で `book/_config.yml`・`book/_ext/book_runtime.py`・`book/_static` が変わり、全節の受入記録が固定したハッシュと一致しなくなっていた（`make test` で9件失敗）。Book設定・拡張・静的アセット・portal CSSを全節共通の「共有ランタイム」とし、節ごとの記録では比較せず `docs/validation/shared-runtime.json` で一括検査する方式へ変更した（[証跡方針](docs/EVIDENCE_POLICY.md)）。過去の記録ファイルは書き換えていない。検査：Book全ページ再ビルド成功・警告154件（10-10と同数）、全31ページで数式2,832個がローカルのMathJax 3.2.2で描画・エラー/外部通信0、release gate PASS、台帳検査PASS。各節の画面の再撮影はしていない。受入件数（全306節）は不変。
§33.2のstrike/date/MC規約、§36.4の会計/ESO条件不足による原典未再現値は保持する。
fast-v1の補足HTMLを受入対象とし、全Book本文・別幅・全節画像・両保管庫復元を統合時に再実施したとは主張しない。

追加照合（2026-10-09、F04）：本編artifact gateは基点main e803e00bでも既存の依存指紋69件がFAIL。研究worktreeの追加89件はGit管理外Book HTMLの欠如。本編source/証跡/台帳は不変で、F04の完了を全306節の新しい全面再受入PASSとは扱わない。[比較記録](research/RB-F04/validation.json)。

## 完了までの計画（2026-09-27 策定）

**更新ルール：** 節の受入、段階の着手・完了、判断事項の決定、計画の変更があったら、作業したエージェント
（Claude・Codex・Sol ほか誰でも）が**同じコミットで**この節と上の「現在地」を更新する。
件数は `docs/SECTION_LEDGER.md` の生成値に合わせ、手で数えない。規約は `AGENTS.md`／`CLAUDE.md` の「ROADMAP の更新」。

ユーザー指定（2026-10-03）：各ターンの最終応答の末尾に、P0–P8の全体ロードマップと現在の作業を表示する。

最終統合（2026-10-08）：集約開発`9dd53804`と正式受入`cef7cea1`を合流し、P4 `00d8a651`・P8 `ce801e48`・RB-F07/F05 v1と補完2モデルを保持。全306節native artifactsと統合suiteを確認。過去の受入記録を保持し、変更した入力・表示に関わる証跡だけ実測から更新した。

研究計画（2026-10-09）：[較正込みquote DMLの設計](docs/superpowers/specs/2026-10-09-calibrated-quote-dml-design.md)と[実施計画](docs/superpowers/plans/2026-10-09-calibrated-quote-dml.md)を作成後、本人の「研究ロードマップを完遂せよ」に従い実装へ移行。quote DMLを先に実施し、従来の離散バリア→F04→F08→F06と統合研究の後続候補も保持する。本編の受入件数は変えない。全研究の完了は下の研究ロードマップと成果・独立レビュー・採否の証拠で判定する。

**完了の定義：** (1) 節別台帳306項目がacceptedまたはout_of_scope、(2) P8の監査是正・判断が完了、(3) 統合構成の検証・配布生成・独立レビュー・main反映を確認。本編(1)(2)と統合検証・独立レビュー修正・main反映を完了し、反映結果を[最終統合記録](docs/FINAL_INTEGRATION_2026-10-08.md)で確認する。

読むガイドの次の判断（2026-10-19）：T2の用語集・モデル地図・改訂2章とT3見積もりをClaudeが独立検証し、ユーザーが確認する。それまではT3・B1へ進まない。B1後も読後確認で停止し、B2–B6は便ごとの独立検証を受ける。mainへの統合・pushは別承認。[読むガイドの現在地](docs/READING_GUIDE_STATUS.md)。

### 段階

「定性」は計算対象がない節の数（`docs/SECTION_AUDIT_2026-09-14.md` §1.2 の分類）。
「未評価」は再監査していないという意味で、実装がないという判定ではない
（監査時点で計算対象 243 節のうち code 107・nb 54 節には何らかの計算がある）。

| 段階 | 範囲 | 台帳項目 | 統合構成の受入 | うち定性 | 状態・制限 |
|---|---|---:|---:|---:|---|
| P0 | §26.9–§27.4（M1–M13） | 13 | 13 | 0 | 完了 |
| P1 | §27.5–§27.8（M14–M17） | 4 | 4 | 0 | 完了 |
| P2 | §26.1–§26.8（M18–M25） | 8 | 8 | 0 | 完了 |
| P3 | 金利（Ch28–34） | 37 | 37 | 3 | 完了。§33.2 caller条件のBGM検証と、原典flexicap等の未再現を区別 |
| P4 | オプション（Ch10–21） | 112 | 112 | 19 | 完了。最新P4レビュー修正を保持し、影響数値証跡を更新 |
| P5 | リスク・信用（Ch22–25） | 36 | 36 | 4 | 完了。原系列不足・印刷差・合成入力・静的モデルの範囲を保持 |
| P6 | 基礎（Ch1–9） | 80 | 80 | 31 | 完了。Ch1 D3、Ch2–9 fast-v1。分類と原典差は[P6状態](docs/P6_STATUS.md) |
| P7 | Ch35–37 | 16 | 16 | 6 | 完了。§36.4 caller会計条件と原著未再現値、§35.4/§36.5の原典差を保持 |
| P8 | 監査の残り | — | — | — | 完了。[P8状態](docs/P8_STATUS.md) |
| **計** | | **306** | **306（100%）** | **63** | **未評価0。本編・統合・main反映完了** |

### 先に決めること

| # | 事項 | 現状と影響 | 状態 |
|---|---|---|---|
| D1 | 再検査の証跡の増え方 | 1 マイルストーンの約 13MB の大半は、受入済みの全節を撮り直した再検査画像（節自身の証跡は §27.3 で 916KB、§27.4 で 472KB）。再検査量は受入済みの節数に比例して増えた（M7 7.7MB → M13 13.0MB）。この方式のまま 306 節まで進めると、証跡は合計**約 45GB**になる（実測の傾向からの外挿）。決定：依存の変わった節を再描画し、不変の実体を保持した参照とする（[D1方針](docs/EVIDENCE_POLICY.md)） | **M15 で本運用**（下の「節単位の品質確認」） |
| D2 | 節ごとの notebook 検査の規約 | 次の節が同じ巻に入ると、前の節の検査が HEAD で FAIL していた（[レビュー F1](docs/SECTION_27_3_27_4_FEEDBACK_2026-09-27.md)）。M14 で、現行 HEAD 用の `verify_accepted_vol06_notebook.py` が各節を受入 commit と照合する方式に変更 | M14 で対応済み |
| D3 | ペースと受入の軽量化 | 従来の概算は5〜10か月。現行台帳では説明とrenderedが必須で、画面検査を省略できない。[準備案](docs/prep/design/D3_LIGHT_ACCEPTANCE.md)は定性節のN/Aに理由を付け、buildと画面検査を章内で共有する。旧監査の定性63節は今回の混在分類と同一ではない | **2026-10-03本人承認済み（PR #11反映案）。2026-10-04、章末まとめ受入で運用する指示** |

### D1-preflight（M15 の前提）

[証跡方針](docs/EVIDENCE_POLICY.md) の順に、依存指紋と画像参照・保存復元器、
既存検証器の互換対応、1節での全再描画との比較、変更伝播と欠損・破損の負のテストを行う。
2コピーからの復元と既存 gate が通るまで、過去の証跡や台帳の参照を移さない。
数値・意味・release 検査と受入件数は変えず、D3 の軽量化は別判断とする。
[実装計画](docs/prep/design/D1_PREFLIGHT_PLAN.md)に依存指紋、旧形式互換、全再描画との比較、負の検査、復元の順序を具体化した。計画作成はpreflightのPASSではない。

| 段階 | 内容 | 状態 |
|---|---|---|
| 1 | 不変 blob の保存・復元器（`scripts/evidence_store.py`）と保管庫の実接続 | **完了（2026-09-28）**。C: `%USERPROFILE%\ProjectArtifacts\projects`（primary）と F: `F:\ProjectArtifacts\projects-backup`（mirror）を作成。§27.3 の画像2枚を両方に保存し、それぞれ別に復元してバイト一致。path traversal・欠損・1 byte 破損・切詰め・既存ファイル衝突・symlink 逸脱の拒否をテスト（47件） |
| 2 | 依存指紋と v2 record、台帳検査の互換対応 | **完了（2026-09-28）**。`scripts/evidence_fingerprint.py`（節スライス・Book の section・portal の図カード・ページ資産・hullkit の import 閉包・データ・検証器・環境）と `scripts/evidence_dependencies.json`（§27.3 を宣言）。§27.3 の notebook スライスの指紋は M12・M13・M14 の3 commit で同一（ファイル全体のハッシュは毎回変化）。`scripts/evidence_record.py` の schema 2 記録（redrawn / reused、再利用は redrawn の基準へ直接参照し連鎖を拒否）を `verify_section_ledger.py` が検査。schema 1 の既存記録は従来どおり（実台帳は通常・`--check-artifacts` とも PASS） |
| 3 | §27.3 で全再描画と基準再利用を比較 | **完了（2026-09-28）**。`scripts/d1_preflight_compare.py` が既存の検証器を書き換えずに（宣言した見出し番号2か所の置換のみ、`scripts/run_browser_verifier.cjs`）overlay の root で実行し、既存の証跡には書き込まない。A（全再描画）: 16 状態の数値・配置検査と pytest 14 件が PASS、画像 16 枚・413,577 B を C:/F: に保存し各コピーから復元一致。B（基準再利用）: 同じ 16 状態・同じ検査が PASS、新規保存 0 B、A の画像へ直接参照し両コピーから復元・閲覧できた。新しい撮影は 16/16 が A・M14 再検査・受入時の画像とバイト一致。実行時の Chromium 145.0.7632.6・MathJax 3.2.2・実フォント（Liberation Sans と Droid Sans Fallback。fc-match の Noto Sans とは異なる）も記録し、再利用の条件にした。記録は `docs/validation/d1-preflight/section-27-3/` |
| 4 | 変更伝播の負の対照 | **完了（2026-09-28）**。`scripts/d1_preflight_negative.py` が実際の §27.3 の入力を overlay 上でだけ書き換えて判定（プロジェクトには書き込まない）。17 件すべて期待どおり：§27.3 の前に節を足す（notebook の id・実行番号・図の UUID、Book の自動 id、portal のカード）→ 再利用可・検証器 PASS。本文1文字・portal の値・参照データ・共有 CSS・Book のテーマ JS・plotly.js・hullkit のソース・fc-match のフォント・正規化の版・未宣言の節・未構築のページ → 再描画。値と参照データの変更では既存の検証器も FAIL（例 `ivf_local values 0[0]: 32.82 != 32.32`）。実行時の Chromium・MathJax JS・実フォントの変化、C: の blob 欠損、F: の 1 byte 破損 → 再利用を拒否。途中で overlay が節ディレクトリ内の差し替えを無視するバグを負の対照が検出し、修正した |
| 5 | 小群の保管・既存 gate・統合記録 | **完了（2026-09-28）**。[実証記録](docs/validation/d1-preflight/README.md)に §27.3 の16画像・413,577 bytesの2コピー復元、再利用時の新規保存0、負の対照17件、全体 pytest 2,995 passed / 6 skipped、台帳の source / artifact 検査、release・独立数値検証の PASS を記録。Book は初回生成後の全ページ再ビルドで既存ハッシュに一致 |

保管庫は環境変数 `PROJECTS_ARTIFACT_STORE`・`PROJECTS_ARTIFACT_MIRROR` で渡す（WSL では `/mnt/c/Users/<user>/ProjectArtifacts/projects`・`/mnt/f/ProjectArtifacts/projects-backup`）。未設定・未接続・marker なしは明示的なエラーで、空のフォルダーを自動作成しない。

### 本編の外の研究・拡張（本編の完了条件に含めない）

DSINC（2026-10-25、新規計画）：設計・実装計画のOpusレビューと是正は完了（最終APPROVE）。2026-10-26に計画を完全版へ改訂。実装開始（branch `claude/dsinc-american`）。D-1〜D-5は2026-10-26に、D-6・D-7は2026-10-27に承認。入力型→Heston監査→固定周波数European→独立3/2 FD→American境界→判定とrunner→pilot・freeze（判断点）→mainの8タスクを、subagent-drivenで進める。Task 1〜6と、D-6・D-7の実装（Task 7R）は完了。2026-10-26のTask 7のpilotは、7つの検査のうち`mandatory_jobs_ok`だけが落ち（S0のdomain_expand、T=0.5が`missing_sign_change`で`pricing_failure`）、計画どおり停止してfreezeしていない。閾値と予算は変えていない。経過と値は上の「現在地」とrun rootの`stop.json`。止まった原因は根を探す幅の上限で、2026-10-27に承認されたD-6（幅に予備の0.5）で解き、D-7（上下界を通らない段は採用しない）も足した。2026-10-27にpilotをやり直して7つの検査がすべて通り（42件すべてok、307秒）、mainのprotocolをfreezeした（Task 7は完了。値は上の「現在地」）。2026-10-27にmainを実行した（88件、jobのwall合計781.8秒。ok 63、`not_run_condition` 23、`pricing_failure` 2）。paper_matchはpass、T=.5はS0を採用して独立検証も通り、T=1は採用段がない（S0は上下界、S1は感度2本のjobの失敗）。`reproduction_label`は`constrained`。成果とREADMEの結果を書き出した（Task 8のStep 2〜5と7）。独立レビュー（Step 6）は2026-10-27に受け、判定はWith fixesで、指摘は直すか記録した（[REVIEW.md](research/DSINC/REVIEW.md)）。2026-10-27にユーザーは、T=1を`constrained`のまま確定し、D-8（S1の1パネルの点数を増やし、pilot→freeze→mainをやり直す案）は後で別の作業として扱うと決め、同日mainへローカルでmergeした（未push）。[実装計画](docs/superpowers/plans/2026-10-25-dsinc-american.md)。spectral文献照合と独立検証を分け、採用段での感度と予算をfreezeする。市場データ・SABR・本編サイトへの組込みはv1範囲外で、従来の研究完了条件には追加しない。

[研究バックログ計画](docs/superpowers/plans/2026-09-27-research-backlog.md)（2026-09-27）は、
外部の[提案書](docs/RESEARCH_HANDOFF_2026-09-27.md)にある 94 件を次の4つに振り分けた：
本編に畳む（RB-F02→P1、RB-F03→P3、R11・§19.14・RB-H16→P4）、章の受入後のコラム、研究トラック（同時1本）、johnhull の外。
研究トラック #1 は RB-F07。研究の置き場は `research/<RB-ID>/`、計算は hullkit の非公開モジュールに決定した（2026-09-27 本人承認。公開 API 昇格は別承認）。
2026-10-09に[較正込み市場クオートGreeksのDML](docs/superpowers/specs/2026-10-09-calibrated-quote-dml-design.md)を推奨し、[実施計画](docs/superpowers/plans/2026-10-09-calibrated-quote-dml.md)を作成。続く完遂指示を受け、`research/RB-F07/quote_dml/` のprivate実験から着手した。既存F07/F05 v1と従来の後続研究を保持する。
説明拡充（2026-10-18）：[章ごとに読むガイド](docs/READING_GUIDE_PLAN_2026-10-18.md)。T0 影響の実測 → T1 パイロット（Ch13・Ch8、完了・未統合）→ T2 用語集・モデル地図・章どうしのつながり・パイロットの改訂 → T3 既存notebookの表示の整理 → B1–B6。§7 はすべて決定済み（2026-10-18〜19）。T2 の後（T3 の影響の見積もりを含む）と B1 の後は、ユーザーの確認で止める。受入件数は変えない。
T0の基準FAILを区別した実測とT1の修正・指定検査の記録は[提出物・計測・検証](docs/READING_GUIDE_STATUS.md)に保持する。2026-10-19にmain a115b2cbを取り込みT2に着手。T3は影響見積もりのみ、T3・B1以降の実装は今回行わない。

### 研究ロードマップの実行（2026-10-09）

目標は「研究ロードマップを完遂せよ」。quote DMLだけを完了して全研究完了とはしない。
各研究は設計・独立参照・テスト・成果配列・artifact-only教材・独立レビュー・採否記録で完了を確認する。NNの勝利や速度向上は必須条件ではない。

| 順 | 研究 | 完了を示す主な証拠 | 現在の状態 |
|---|---|---|---|
| 既存 | RB-F07 v1 / RB-F05 digital v1 | 保存済み研究成果・再計算・レビュー・採否 | 完了。F05全体の完了とは区別 |
| 1 | F07＋F05 quote DML | 34 fits、310計時/288原価、fresh数値/改変検査、最終両復元・3図・独立最終レビュー | 完了・main統合済み。H1改善・H2優位不支持、rate-only残余改善/spot・混合悪化、全面速度優位なし。教材保持、標準器へ昇格しない。統合後6919 tests PASS/6 skip・release PASS |
| 2 | RB-F05離散バリア | 監視契約、独立離散参照、教師bias/SE、学習比較・総費用・3図・レビュー・採否 | v1完了・main統合済み。[結果](research/RB-F05/discrete/README.md)／[独立レビュー](research/RB-F05/discrete/REVIEW.md)。主6fits・fresh MC/PDE200点（最大price差1.54e-4/Delta3.12e-5）・32計時/費用/100load再検査・3図を完了。関連3suite7104 PASS/6 skip。DML全seed改善、Hermiteの精度/準備費用を理由に標準高速器は不採用。158,401,006 bytesのpilot両復元済み。0DTE/roughの完了とは区別 |
| 3 | RB-F04モデル比較 | Heston→Dupire、vanilla再価格/収束、月次12観測Asian・二時点差、paired SE・3図・レビュー | v1完了・main統合済み。[研究状態](research/RB-F04/README.md)。private面/行支持端・月次経路・独立PDE/積分・paired比集計を追加。初期8192 pathsを保存し、包括pilot/独立レビュー/条件固定は完了。主3seed/3図/採否・fresh/両復元は完了。独立最終レビューapproved・関連3suite7316 PASS/6 skip。c4430dfaをmain統合/push、branch/mainのtracked release・mainの原始配列checker/復元もPASS |
| 4 | RB-F08 MLMC / RQMC CI | GBM Euler粗細結合、bias/sampling、費用、独立scramble被覆率・4図・レビュー | GBM v1完了・main統合済み。[結果](research/RB-F08/README.md)／[レビュー](research/RB-F08/REVIEW.md)。主3072run/18×512cell・105freshgroups・22MB両復元・4図・独立28,990比較PASS。Euler比速度3/3条件支持、exact/CVが速いため標準高速器不採用。Student95%実測coverage89.1–95.7%。関連3suite7616 PASS/6 skip、16Python ruff/format PASS。255f4a61をmain統合/pushし、mainのrelease・保存数値checkerもPASS。Heston Asian次revisionの完了とは区別 |
| 5 | RB-F06識別可能性 | 固定β Hagan inverse-map、全fit・scaled J/profile・失敗/原価・3図・レビュー | v1完了・main統合済み。[結果](research/RB-F06/README.md)／[検証](research/RB-F06/validation.json)。102dataset/918 unrestricted＋3480profile。全4398独立IV/Black・918J・870slice・代表10SLSQP・32noise/12fresh・両23MB復元を完了。教材保持。弱方向と未探索gap/元分母を保持し、一般exact SABR・大域識別・保証被覆は承認しない。3e919eedをmain統合/push、branch/main release・main保存数値checker/保管庫復元PASS |
| 後続 | RB-F05短期/0DTE | 短期契約・calendar・教師分散/共通乱数・独立参照・比較・採否 | v1完了・main統合済み。[結果](research/RB-F05/short_maturity/RESULTS.md)／[最終review](research/RB-F05/short_maturity/REVIEW.json)。640教師・6fits/336点、追加12条件180推定枠・全費用・両復元・3図。最終独立208checks/重要0、3suite7998PASS/6skip、19Pythonruff/format・tracked releasePASS。DML改善は支持、NN標準採用不可、Hermite336/336PASS。Bates/PIDE/rough・実商品calendarは別範囲 |
| 後続 | 同一較正条件の動的モデル横断ヘッジ | 市場生成/評価/方策を分離、自己資金・CF・費用を持つ共通P&L実験・レビュー | [正式設計](research/RB-F04/dynamic_hedging/DESIGN.md)・[実施計画](docs/superpowers/plans/2026-10-09-dynamic-cross-model-hedging.md)・独立数学review完了。CM2-LN発散/relative-risk判定を修正し、fixed-grid4次24条件再計算PASS。主月次12/全44cell/12fits、raw失敗/全費用を固定候補化。金融source/正式pilot/main未実施 |
| 後続 | 多曲線統合risk / P&L | date/fixing/曲線間依存・quote units・商品横断risk/P&L・独立比較 | 未設計 |
| 後続 | 増分XVA＋IM・資本 | 既存増分CVA再利用、担保/IM/資本規約・比較・レビュー・採否 | 未設計 |

F07 v2/v3、rough/inverse NN等は設計に記載された条件付き拡張として保持する。必要な具体的計画・判断を残し、未実装を完了と数えない。
execution/cross-impact、LLM、利用権未確認の実データは既存計画のjohnhull範囲外。章別コラムと外部案件はバックログRB-5/RB-6で扱い、研究完遂のために無条件で94件全てを実装するという意味にはしない。
**実装再開は、johnhull に必要な保管庫と作業分離が整った時点**とし、ワークスペース全工程の完了は待たない。
M15 は D1-preflight の完了後に実施し、2026-09-28 に受入。M16（§27.7）も同日に受入。M17（§27.8）は2026-09-29 に受入し、P1 を完了した（RB-F02 の推定経路と評価経路の分離を含む。上界の実装は拡張のまま）。M18（§26.1 Packages）で P2 に入り、M19（§26.2 永久アメリカン）も同日に受入。M20（§26.3 非標準アメリカン）は2026-09-30に受入。M21（§26.4 ギャップ）とM22（§26.5 フォワード・スタート）、M23（§26.6 Cliquet）、M24（§26.7 Compound）は2026-10-01に受入。M25（§26.8 Chooser）は2026-10-03に受入しP2を完了。M26（§28.1 市場リスクの価格）は同日受入・main統合済み。M27（§28.2 複数状態変数）も同日に受入しP3は2/37、独立最終レビューと修正後検証、main統合/push済み。M28（§28.3）は2026-10-04受入、P3 3/37。独立最終レビューI1修正済み、main統合/push済み。M29（§28.4）は受入、P3 4/37、独立レビューCritical0/Important0、Minor3記録。main統合・push済み。M30 §28.5はmain統合/push済み、P3 5/37。本人の2026-10-04指示で§28.6以降はロジック先行、章末まとめ受入。ロジック36/37をcodex/p3-logicへpush済み、§33.2は原典入力不足で保留。Ch28の§28.6–28.8をD3共通設定ツールで受入しP3 8/37、受入を保留しP4（Ch10–21）のロジックを先行する。RB-F07 v1・RB-F05 digital v1は2026-10-07に実装・独立検証・レビューを完了しmainへ反映。[準備文書](docs/prep/README.md)は292節・65出典・設計等9本を完成し、構造検査と独立レビューを終えた。出典は支持23件・部分確認42件で、性能の独立再現とは区別する。
金利編は [P3設計](docs/prep/design/P3_DESIGN.md)でHW/BKの本文範囲と独立参照の条件を整理した。R11の原典成績は利息・割引を除外する規約で再現でき、現行の資金繰り計算を誤りとみなして置換しない。

ウェブアプリ（2026-10-18 設計）：[設計](docs/superpowers/specs/2026-10-18-hull-web-app-design.md)・[実装計画](docs/superpowers/plans/2026-10-19-hull-web-app.md)（2026-10-19、13 タスク）。W0 試作と実測（タスク1〜5）→ W1 二項木の計算機とサイトの組み立て（タスク6〜11）→ W2 非公開の配信（タスク12〜13。Access を先にかけてから中身を配信）→ W3 以降は別計画（ガイド統合後の再配信・計算機の追加・一般公開の判断）。止める所：W0 の報告のあと、branch を merge する前の Claude の検証。

## 可視化 & 深掘り(A1–A4) — 完了 (2026-06-14)

全5巻(13–17)が build スクリプト生成・nbconvert 実行済み・book/portal 登録済み。
hullkit に 10 新モジュール(sde/heston/fourier/sabr/mc_advanced/fd_advanced/aad/xva/copula/plotly_viz)、
当時のポータル **38 図/7 テーマ**(`make hull-report`)、Jupyter Book 20 ページ(`make hull-book`)。全テスト緑。
追加可視化(深掘り外の既存 hullkit 関数): ガンマ曲面・ストップロス vs デルタ・二項木格子・GARCH(クラスタリング/期間構造)・Merton 構造模型・分散投資・イールドカーブ・債券コンベクシティ・スワップ par・バリア・アジアン。

Hull の射程の先(同じクオンツ系で Hull が浅い領域)を深掘りしつつ、既存 + 新規の全コンテンツを
インタラクティブ可視化する取り組み。すべて johnhull 内で完結。

- **可視化基盤**: `hullkit.plotly_viz`(既存の bsm/trees/hedging/risk/credit をラップする `plotly_*` ビルダー)。
- **HTML/ポータル**: `johnhull/report`(jinja2 + plotly, オフライン自己完結) → `make hull-report`。
  `johnhull/book`(全ボリュームを束ねる Jupyter Book) → `make hull-book`。

| # | Volume | テーマ(Hull の先) | Status |
|---|--------|------|--------|
| P1 | 既存全14ノートの可視化 | `plotly_viz` 6 図 + ポータル疎通(offline test 緑) | done |
| 13 | `volumes/13_stochastic_calculus` | A1 確率解析(伊藤・Girsanov・Feynman-Kac) | **done**(30セル・実行済・book登録) |
| 14 | `volumes/14_stoch_vol_fourier` | A2 確率ボラ & Fourier(Heston/SABR/COS) | **done**(35セル・実行済・book登録) |
| 15 | `volumes/15_advanced_numerics` | A3 高度な数値(分散減少/QMC/LSM/CN/AAD) | **done**(22セル・実行済・book登録) |
| 16 | `volumes/16_xva_credit` | A4 XVA/信用(EE/PFE/CVA/コピュラ) | **done**(22セル・実行済・book登録) |
| 17 | `volumes/17_capstone` | Heston×Fourier → Greeks → CVA 一気通貫 | **done**(18セル・実行済・book登録) |

## Hull の先 A5–A8 — G8 release 完了 (2026-07-18)

Design: `docs/superpowers/specs/2026-07-18-johnhull-beyond-hull-a5-design.md`

G0 decision: financial teachers and hard validation belong to torch-free `hullkit`;
the Phase 2 PyTorch engine and checkpoints belong to `deep_hedge_price`; teaching,
book, and portal integration belong to `johnhull`. Projects exchange only versioned
JSON+NPZ reference artifacts. Phase 1 and Phase 2 config/checkpoint namespaces are
separate. No production dependency was added for G0/G1 core implementation.

| Gate | # | Volume / contract | Status |
|---|---:|---|---|
| G0 | — | owner / dependency / artifact contract | done |
| G1 | 18 | `volumes/18_ml_surrogates` | done |
| G2 | 19 | `volumes/19_inverse_surfaces` | done |
| G3 | 20 | `volumes/20_surface_dynamics` | done |
| G4 | 21 | `volumes/21_spx_vix` | done |
| G4 | 22 | `volumes/22_zero_dte` | done |
| G5 | 23 | `volumes/23_rfr_post_libor` | done |
| G6 | 24 | `volumes/24_crypto_market_structure` | done |
| G7 | 25 | `volumes/25_climate_energy` | done |
| G8 | — | full integration and tracked release | **done** |

表の `done` は巻別実装、integration gate、G8 tracked release の完了を表す。
各巻に validation report、fingerprinted JSON/NPZ、artifact-only notebook、book
symlinkがあり、各巻の `integration_and_reproducibility` gate は PASS。これは
**model performance の承認ではない**。`release_manifest.json` の現行契約は portal
**204 図/12 テーマ**。監査第4便82図＋M2–M25共有4図×24節＋M26–M30共有4図×5節＋Ch28章末共有6図（2026-10-05）。
Jupyter Book は `book/_toc.yml` の root + 30 entries = 31 ページで、ページ数自体は
manifest の契約値ではなく `book_name` の掲載のみが検証される。G8 で fresh artifact/notebook/
report/book/test/lint を再検証し、最終結果と model risk を `johnhull/VALIDATION.md`
に固定した。strict tracked gate と専用 branch への remote push も完了し、その branch は
`main` へ merge 済み（release 履歴は `VALIDATION.md` の Release decision 表）。
research track は既定無効・core gate 非依存のままとする。

## Inflation-linked rates and JGBi — Phase 1–7 (2026-07-19)

Design plan: `docs/superpowers/plans/2026-07-19-johnhull-inflation-jgbi.md`

| Volume | Path | Topic | Status |
|---:|---|---|---|
| 26 | `volumes/26_inflation_jgbi` | inflation-linked rates and JGBi (beyond Hull ch.25) | done |

| Phase | Scope | Status |
|---:|---|---|
| 1 | Shared nominal/real curve helpers | done |
| 2 | Hull–White 1F curve fit, exact transition, bond option, Jamshidian swaption | done |
| 3 | CPI lag/interpolation/rebasing, deterministic seasonality, ZCIS, YoY | done |
| 4 | JGBi tenth-day reference index, rounding, cash flow, settlement, real yield | done |
| 5 | Jarrow–Yildirim nominal/real numeraires and payment-forward measures | done |
| 6 | JGBi redemption-only deflation floor, analytic/MC value and risk | done |
| 7 | `volumes/26_inflation_jgbi` reproducible artifact-only notebook | done |

Phase 7 の `done` は synthetic-offline の integration/reproducibility gate を表し、
市場較正、production valuation、model performance の承認ではない。Portal（`rates_swaps`
テーマの `inflation_curves`・`inflation_swaps`・`jgbi_floor`・`jgbi_bei` 4 図）、
Jupyter Book 登録、full tracked release への収録はいずれも完了した。

## Advanced VaR/ES risk desk — Phase 1–6 (2026-07-20)

Design plan: `docs/superpowers/plans/2026-07-20-johnhull-27-risk-desk.md`

| Volume | Path | Topic | Status |
|---:|---|---|---|
| 27 | `volumes/27_risk_desk` | advanced daily VaR/ES risk desk (beyond Hull ch.22) | done |

| Phase | Scope | Status |
|---:|---|---|
| 1 | VaR backtesting: Kupiec POF, Christoffersen ind/CC, quantified Basel traffic light | done |
| 2 | Filtered historical simulation and EVT/GPD peaks-over-threshold tail VaR/ES | done |
| 3 | Euler risk decomposition: marginal/component/incremental VaR and simulation ES | done |
| 4 | P&L explain: factor exposures, delta-gamma-vega attribution, limits, desk report | done |
| 5 | `volumes/27_risk_desk` reference, `_volume27` acceptance, artifact-only notebook | done |
| 6 | Portal `risk_management` page, Jupyter Book page, full tracked release | done |

Phase 5 の `done` は synthetic-offline の integration/reproducibility gate（`_volume27`
の 14 恒等式チェックと byte 再現性）を表し、市場較正・model performance の承認ではない。
恒等式チェックは当初 11 個で、2026-07-20 の review-fix 運用で
`christoffersen_pvalue_matches_recomputation` と `cross_asset_factor_mapping` を追加した。
Phase 6 の portal 図（`var_traffic_light`・`fhs_vs_hs_coverage`・`gpd_tail_fit`・
`risk_allocation_bars`）、`risk_management` book page、Jupyter Book 登録、full tracked
release はすべて完了した（commit 691877f, 63f83ce）。

FRTB IMA（liquidity-horizon ES 集約、stressed ES scaling、NMRF、P&L attribution
eligibility test、IMA/SA 資本比較）は **vol 29 候補**として scope 外に記録する。

## vol 28 — 信用デスク（Hull Ch.24–25 の節単位の完全実装、2026-09-14）

Design: `docs/superpowers/specs/2026-09-14-johnhull-vol28-credit-desk-design.md`

| # | Volume | 内容 | Status |
|---|--------|------|--------|
| 28 | `volumes/28_credit_desk` | 24.4 債券/CDS ブートストラップ、24.7 ネッティング・担保・式 (24.5)、24.9 CreditMetrics、25.2 CDS レッグ/MTM/バイナリ、25.4 固定クーポン、25.5 フォワード/オプション、25.6+25.10 k-th-to-default、25.10 合成 CDO と コンパウンド/ベース相関、25.11 double-t・不均質再帰 | done |

vol 09 の設計書（2026-06-08）で「md/conceptual only」とした項目のうち、Hull 本文に数値例が
あるものをすべて hullkit（`credit_curve` / `cds` / `credit_portfolio` / `credit_metrics` / `xva` 追加分）
に実装し、印刷値に固定した。KMV EDF、ランダム回収率・ファクター負荷、implied copula、
動的モデルはコードを持たず、vol 28 notebook の「本巻で実装しない節」に Hull の説明と本巻の実装との
関係を置いた。`done` は integration・恒等式・再現性・教科書ピンの PASS を表し、
市場較正の承認ではない。

## 全節監査と是正 — 第 1〜5 便完了（2026-09-14〜25）

監査: `docs/SECTION_AUDIT_2026-09-14.md`（初回監査は §0–§10、修正の経緯は §11–§11.4、ID 別の現状は §12）。
レビュー: `docs/SECTION_AUDIT_2026-09-14_FEEDBACK.md`（初回レビューは `bd278948` の履歴）。実行記録: `VALIDATION.md`。

Hull GE 版の全 306 節と vol 13–28 を棚卸しし、実物で確認した欠陥 11 件（D1–D11）から順に直した。
各便とも、全ゲート PASS を確認してから `main` へ fast-forward し、push した。

| 便 | 終点 commit | 範囲 | hullkit+report tests | Status |
|---|---|---|---:|---|
| 1 | `90e903ea` | D1–D8・D10・D11（ゼロ曲線、期中スワップ評価、vol 22 のイベント分散、vol 21 の Greek 指標、vol 23 の Hagan グリッド、vol 26 のヘッジ分解、HJM/BGM の RMSE、ノート出力の照合、Ch.13 の GE 値、vol 28 の範囲外モデル） | 917 | done |
| 2 | `8485cc29` | vol 23–25・27・28 の acceptance を配列から再計算（tamper テスト）、Hull の印刷値ピン 71 件、文書の一括修正、R5・R9・R10 | 1055 | done |
| 3 | `83905890` | vol 18–22・26 の再計算化（tamper 契約を全 11 巻へ）、§4 の関数追加（現金配当・Black 近似、BL 密度、エキゾチックの put 側、分散スワップ、利回りの凸性調整）、BB-03・07・10・17、D9（core ノートの出力をコミットし静的 book に図を出す） | 1252 | done |
| 4 | `735197a6` | 進捗レビュー F1–F5（退化入力は FAIL 記録、core ノート出力の本文照合、vol 21 計測の来歴）、vol 18–28 の図の日本語フォント（字形欠落の警告 233 件）、文書の現状整理 | 1286 | done |
| 5 | `7d04851e` | vol 26 の保存値依存 3 項目を配列からの再計算へ（改竄テスト 8 件、reference 配列 7 本追加。監査文書 §11.4） | 2630（`johnhull/tests` を含む） | done |
| 6 | P8 2026-10-07 | R1–R4・R6・R11、保存値依存5項目、監査§7判断、影響教材・証跡・リリース（[P8状態](docs/P8_STATUS.md)） | 4466 passed・6 skipped | done |

`done` は各便の integration・恒等式・再現性・印刷値ピンの PASS を表し、節単位の完全性や
model performance の承認ではない（deep_hedge_price の 206 tests も各便で PASS）。

到達点（第 4 便、2026-09-15、`735197a6`）:

- acceptance は vol 18–28 の 11 巻・118 チェックを、コミット済み配列から再計算する。
  選んだ改変が該当チェックと宣言した依存チェックだけを落とすことを tamper テストで固定。
- Jupyter Book は vol 01–16 と ir_models のコミット済み出力を表示する（ipympl は PNG、
  vol 13–16 は plotly.js 埋め込み）。コミット済み出力の本文は新規実行と照合する。
- vol 21 の timing には、計測したときの generator digest と環境が残る。

残り（`docs/SECTION_AUDIT_2026-09-14.md` §12・§7）:

| 区分 | 内容 |
|---|---|
| 保存値依存 | P8で残り5項目（vol18・19・21・22）を原始データ／実行時情報から再計算し、改変・欠損を検出。vol26の3項目は第5便で対応済み |
| 節カバレッジ | mainの[節別台帳](docs/SECTION_LEDGER.md)は33受入・273未評価。別受入branch `cef7cea1` は306/306 accepted・未評価0。最終判定は各branchの受入ノートと統合記録を参照。mainへの統合は未実施 |
| P8監査対応 | R1–R4の計算・評価接続を修正、R6の説明訂正、R11のP4対応を照合。全検証PASS。fee-aware研究・R11教材は後続へ。[P8状態](docs/P8_STATUS.md) |
| 後続の節 | P3–P7の開発ロジックと、別受入branchの補完2モデル・全306節受入を合流し、最新レビュー修正/P8との整合を検証してmainへ反映する。§33.2／§36.4の原典未再現値は保持。深掘り研究は本編外バックログ |
| 判断事項（§7） | P8で11件の採用方針を記録。既定seed／API／オフライン契約を維持、大物教材は章受入、FRTB新巻／研究・ライセンスデータ／旧ノート再編は後続。[P8状態](docs/P8_STATUS.md) |
| ゲートの限界 | core は PNG と Plotly の中身を、frontier は stderr と図を比べない（字形欠落の警告とローカルパスだけをテストで検出） |

## 節単位の品質確認 — M1–M33（2026-09-15〜2026-10-05）

[台帳](docs/SECTION_LEDGER.md) ／ [更新手順](docs/SECTION_LEDGER_GUIDE.md) ／
[実装計画](docs/superpowers/plans/2026-09-15-section-ledger-m1.md)。

M1は、原典outline由来の299節・7付録を台帳に登録し、要求・証跡・集計の整合性を検査する段階。
「未評価」は内容の再監査をしていないという状態で、実装がないという判定ではない。
M1のPASSは台帳と保存証跡の整合性を表し、数値モデルの再検証や全節の完成判定ではない
（M1と§26.9の試行は`ab825e03`、[M1記録](docs/validation/section-ledger-m1/validation.json)）。

M2–M30は節単位で、原典の要求抽出 → 独立参照 → API → 教材・共有図 →
Book/portal両面2幅の実画面 → 受入ノート、の順で受け入れた。M31以降は本人指示に従い
private計算を先行し、D3の共通設定ツールで説明とrenderedを含む5軸を章末にまとめて受け入れる。数値・レビュー指摘と対応・
既受入節の再検査記録は各受入ノートが正本で、下表は1行要約に留める。

| 段階 | 節 | 状態 |
|---|---|---|
| M1 | 全306項目のinventory、§26.9 B01–B09の要求と証跡、検査CLI、生成台帳 | 検証完了 |
| M2 | §26.10（D01–D06） | 受入。[受入ノート](docs/SECTION_26_10_ACCEPTANCE_2026-09-15.md) |
| M3 | §26.11（L01–L06） | 受入。最終ブランチレビュー承認。[受入ノート](docs/SECTION_26_11_ACCEPTANCE_2026-09-16.md) |
| M4 | §26.12（S01–S06、CRR N1024で42価格） | 受入。Task1–3独立レビュー承認。[受入ノート](docs/SECTION_26_12_ACCEPTANCE_2026-09-16.md) |
| M5 | §26.13 Asian | 受入。独立レビューP2 6件・P3 1件に対応（F1–F7）、**再レビューは利用者判断で省略**。[受入ノート](docs/SECTION_26_13_ACCEPTANCE_2026-09-16.md)・[レビュー](docs/SECTION_26_13_FEEDBACK_2026-09-16.md) |
| M6 | §26.14 Exchange options（pp.627–628） | 受入。独立24価格、早期行使は同一格子で分離。[受入ノート](docs/SECTION_26_14_ACCEPTANCE_2026-09-17.md) |
| M7 | §26.15 Basket options（pp.628–629） | 受入。独立72価格、近似誤差の範囲を明示。[受入ノート](docs/SECTION_26_15_ACCEPTANCE_2026-09-19.md) |
| M8 | §26.16 Volatility and variance swaps（pp.629–632） | 受入。Example 26.4/26.5を再現、独立レビュー2本＋再レビュー。[受入ノート](docs/SECTION_26_16_ACCEPTANCE_2026-09-25.md)・[指摘と対応](docs/SECTION_26_16_FEEDBACK_2026-09-25.md) |
| M9 | §26.17 Static options replication（pp.632–634） | 受入。Table 26.1と3/18/100点を独立再計算。[受入ノート](docs/SECTION_26_17_ACCEPTANCE_2026-09-25.md) |
| M10 | §27.1 Alternatives to BSM（pp.641–646） | 受入。CEV・Merton・VG、Table 27.1とFigure 27.1。[受入ノート](docs/SECTION_27_1_ACCEPTANCE_2026-09-25.md) |
| M11 | §27.2 Stochastic volatility models（pp.646–649） | 受入。式27.1・Hull–White混合公式・Heston COS・SABRを独立参照で照合。[受入ノート](docs/SECTION_27_2_ACCEPTANCE_2026-09-26.md) |
| M12 | §27.3 The IVF Model（pp.649–650） | 受入。式27.4を独立解析式33点・後退PDE9価格・二時点paired MCで照合。[受入ノート](docs/SECTION_27_3_ACCEPTANCE_2026-09-27.md)・[レビュー](docs/SECTION_27_3_27_4_FEEDBACK_2026-09-27.md)（P3 2件） |
| M13 | §27.4 Convertible Bonds（pp.650–653） | 受入。Example 27.1／Figure 27.2の10節点、コール後再転換、信用・回収・利払いを照合。[受入ノート](docs/SECTION_27_4_ACCEPTANCE_2026-09-27.md)・[レビュー](docs/SECTION_27_3_27_4_FEEDBACK_2026-09-27.md)（Example 27.1 を独立に再計算して一致） |
| M14 | §27.5 Path-Dependent Derivatives（pp.653–656） | 受入。Figure 27.3のX/Y/Z、20段・60段の欧州型/米国型4価格、独立全経路列挙を照合。[受入ノート](docs/SECTION_27_5_ACCEPTANCE_2026-09-27.md) |
| M15 | §27.6 Barrier Options（pp.656–658） | 受入。素朴な二項・三項、内側・外側バリアと補間、バリア上のノード（Figures 27.4–27.5）を解析値・PDE・前向き格子で照合。D1 の本運用初回。[受入ノート](docs/SECTION_27_6_ACCEPTANCE_2026-09-28.md)・[レビュー](docs/SECTION_27_6_REVIEW_2026-09-28.md) |
| M16 | §27.7 Options on Two Correlated Assets（pp.658–661） | 受入。変数変換・Rubinstein の非矩形ツリー・確率の調整（Tables 27.2–27.3）を Stulz・Margrabe の式、1次元に帰着した米国型、前向き格子で照合。[受入ノート](docs/SECTION_27_7_ACCEPTANCE_2026-09-28.md)・[レビュー](docs/SECTION_27_7_REVIEW_2026-09-28.md) |
| M17 | §27.8 Monte Carlo Simulation and American Options（pp.660–665） | 受入。最小二乗法と行使境界のパラメータ化（Tables 27.4–27.7）を原典の8経路で再現し、推定と評価の分離による偏りを数値積分の厳密値と比較。P1 完了。[受入ノート](docs/SECTION_27_8_ACCEPTANCE_2026-09-29.md)・[レビュー](docs/SECTION_27_8_REVIEW_2026-09-28.md) |
| M18 | §26.1 Packages（pp.614–615） | 受入。レンジ先渡しのゼロコスト条件（§17.2 の K2=1.3414・p(1.30)=0.0273）、後払いとブレークフォワード、費用ゼロでも違うリスク（買う側）を独立参照（求積・二分法・モンテカルロ）で照合。P2 の初回。[受入ノート](docs/SECTION_26_1_ACCEPTANCE_2026-09-29.md)・[レビュー](docs/SECTION_26_1_REVIEW_2026-09-29.md) |
| M19 | §26.2 Perpetual American options（pp.615–616） | 受入。コール・プットの初回到達価値、行使境界、価値一致と滑らかな接続、$q=0$ のコール極限を独立参照と有限満期CRRで照合。P2 の2節目。[受入ノート](docs/SECTION_26_2_ACCEPTANCE_2026-09-29.md)・[レビュー](docs/SECTION_26_2_REVIEW_2026-09-29.md) |
| M20 | §26.3 Nonstandard American options（p.616） | 受入。行使可能日・ロックアウト・可変行使価格・7年ワラントの契約例を独立全経路計算とCRR後退帰納で照合。原典に印刷価格はなく、価格例は合成市場。P2 の3節目。[受入ノート](docs/SECTION_26_3_ACCEPTANCE_2026-09-30.md)・[レビュー](docs/SECTION_26_3_REVIEW_2026-09-30.md) |
| M21 | §26.4 Gap options（p.617） | 受入。符号付き給付・トリガーと決済額・バニラ＋現金バイナリ分解を独立求積で照合。Example26.1の3436・1896ドル、約45%減、保険会社支出と契約者手取りを分離。P2の4節目。[受入ノート](docs/SECTION_26_4_ACCEPTANCE_2026-10-01.md)・[レビュー](docs/SECTION_26_4_REVIEW_2026-10-01.md) |
| M22 | §26.5 Forward start options（p.618） | 受入。ATM欧州型の二時点契約・一次同次性・配当調整、期間固定/満期固定を独立求積36例とMC3例で照合。P2の5節目。[受入ノート](docs/SECTION_26_5_ACCEPTANCE_2026-10-01.md)・[レビュー](docs/SECTION_26_5_REVIEW_2026-10-01.md) |
| M23 | §26.6 Cliquet options（p.618） | 受入。単純ATM call/put列と各期支払を独立求積60例・多時点MC4例で照合、制約型はMC診断。P2の6節目。[受入ノート](docs/SECTION_26_6_ACCEPTANCE_2026-10-01.md)・[レビュー](docs/SECTION_26_6_REVIEW_2026-10-01.md) |
| M24 | §26.7 Compound options（pp.618–619） | 受入。欧州型4契約、臨界株価と内側put根なし領域、独立条件付き求積104例・MC4例。独立レビューI1修正・M1保留、全体検査PASS。P2の7節目。[受入ノート](docs/SECTION_26_7_ACCEPTANCE_2026-10-01.md)・[レビュー](docs/SECTION_26_7_REVIEW_2026-10-01.md) |
| M25 | §26.8 Chooser options（pp.619–620） | 受入。配当調整複製・選択/決済時点・端点、独立求積64例・MC4例・16表示状態。独立レビューI1修正・M1保留、全体検査PASS。P2完了。[受入ノート](docs/SECTION_26_8_ACCEPTANCE_2026-10-03.md)・[レビュー](docs/SECTION_26_8_REVIEW_2026-10-03.md) |
| M26 | §28.1 The Market Price of Risk（pp.671–674） | 受入。単因子signed係数・局所portfolio・印刷値・P→Q、独立12市場/6power/4MC・16表示状態・25D1。全suiteと独立最終レビューを完了。[受入ノート](docs/SECTION_28_1_ACCEPTANCE_2026-10-03.md)・[レビュー](docs/SECTION_28_1_REVIEW_2026-10-03.md) |
| M27 | §28.2 Several State Variables（pp.674–675） | 受入/main統合済み。[受入](docs/SECTION_28_2_ACCEPTANCE_2026-10-03.md)・[レビュー](docs/SECTION_28_2_REVIEW_2026-10-03.md) |
| M28 | §28.3 Martingales（pp.675–676） | 受入。条件付き定義/signed Itô/同一給付Q・G価格、9条件付きMC/旧235保持/16状態/27D1。[受入](docs/SECTION_28_3_ACCEPTANCE_2026-10-04.md)・[レビュー](docs/SECTION_28_3_REVIEW_2026-10-04.md) |
| M29 | §28.4 Alternative Choices for the Numeraire（pp.676–679） | 受入。HW Q状態/同一給付Q・T/支払・annuity、63独立fixture/旧246保持/16状態/28D1。[受入](docs/SECTION_28_4_ACCEPTANCE_2026-10-04.md)・[レビュー](docs/SECTION_28_4_REVIEW_2026-10-04.md) |
| M30 | §28.5 Extension to Several Factors（pp.679–680） | 受入/main統合push済み。MF01–06/11市場132状態/旧257/16状態/29D1。Important1を4回帰RED→GREENで修正、Minor2保留。[受入](docs/SECTION_28_5_ACCEPTANCE_2026-10-04.md)・[レビュー](docs/SECTION_28_5_REVIEW_2026-10-04.md) |
| M31 | §28.6 Black’s Model Revisited（pp.680–681） | Ch28まとめで正式受入・main統合済み。独立7市場42価格・zero-hit importance検証済み |
| 以降 | Ch29–37残45節の受入 | 全306節accepted。別受入branch `cef7cea1`の成果と最新開発修正/P8を合流し、main統合・検証済み。§33.2/§36.4の補完と原典未再現値の区別は保持。[最終統合記録](docs/FINAL_INTEGRATION_2026-10-08.md) |

統合前の記録（2026-10-08）：当時のmainの正式台帳はaccepted33/unreviewed273、別受入branch `cef7cea1` はaccepted306/unreviewed0。P0–P7の台帳受入と開発側P8監査是正は完了。§33.2/§36.4は別受入branchでprivateモデルを補完し、原典未再現値は保持。受入成果・最新レビュー修正/P8の合流とmain統合・配布は未完了。研究の次はRB-F05離散バリア。
各段階で、共有ソースを変えたときは既受入節の個別テストと両画面を再検査し、台帳の現行証跡へ接続している。

受入を通じて決まった進め方と、残している制限:

- §28.1のM1保留：MC検証図がゼロ始まりの価格棒のため、微小な推定差/95%区間を比較しにくい。数値は正しい。差分図/拡大パネルは将来対応。[レビュー](docs/SECTION_28_1_REVIEW_2026-10-03.md)。
- §26.8のM1保留：空batchと不正な有限市場条件の組でValueErrorにならず空配列を返す。価格の誤返却はない。[レビュー](docs/SECTION_26_8_REVIEW_2026-10-03.md)。

- 既存のhullkit実装や説明なしのコードセルは受入の根拠にしない。NumPy/SciPyだけの独立参照を先に作り、既存実装はその誤差を測ってから教材に載せる（M5・M8）。
- 早期行使プレミアムは閉形式ではなく、同じ格子で行使判定を外した価格と比べて測る。閉形式と比べると離散化誤差が混ざる（M6）。
- 再検査のスクリーンショット差分は、文字のアンチエイリアスやmodebarツールチップと図の中身の変化を分けて判定する。前者ならコミット済み画像を戻す（M6b）。
- 適用域の制限：§26.11の価格APIは$|r-q|<10^{-8}$に未対応（教材に適用域として明示）、§26.12のlookbackは$r=q$を欠測表示、putは原典外の独立拡張。
- M5は修正後の状態を第三者が確認していない受入である。
- 固定シードの1回の実行で偶然成り立つ統計的な主張は「この実行では」と書き、理論から導ける主張（新しい経路での評価は期待値で厳密値以下など）を別に検査する。同じ経路で評価した方策どうしはペア差で比べる（M17）。
- 不等号の向きは、単調性と境界の値から導いて検査する。§26.1 の独立レビューで、$c(K_2)=p(K_1)>p(F)=c(F)$（$c$ は行使価格の減少関数なので $K_2<F$ になる向き）が本文に残っていた。正しい式があり逆向きの式がないことを本文の検査にした（M18）。
- D1 driver は `--records-dir docs/validation/d1-recheck` を必ず付ける。既定の `docs/validation/d1-preflight` に書かれると記録の置き場所が変わるので、付け忘れたら移してやり直す（M18）。
- Book の html ハッシュは build の履歴に依存する。M17 のコミットを新しい worktree で作り直した Book は、M17 の記録が持つ `06_numerical.html`・`10_exotics.html` のハッシュと一致せず、`verify_section_ledger.py --check-artifacts` は M17 の時点でも新規 build では通らなかった。M18 は §27.1–§27.8 の `notebook_check` を現行の統合記録（`section-26-1/m18-check.json`）へ付け替えて通した（原因の特定は未了）。
- 節ごとの notebook 検査は受入時点の基点との比較として保持する。現行HEADでは `verify_accepted_vol06_notebook.py --check` が§27.1–§27.7の自節セルを各受入commitと比較し、共有図と巻全体を再実行する（§27.7 はM17で追加）。M17の§27.8は直前M16基点の節外保持検査を持つ。M18の§26.1は直前M17基点`811b1792`に対する vol10 の節外125セルの保持検査を持つ（vol10 は §4.8 の追加のみ）。後続節の追加時に現行HEAD用検査の対象を増やす（[レビュー F1 対応](docs/SECTION_27_3_27_4_FEEDBACK_2026-09-27.md)）。

- §28.4 Minor3保留：portal案内の状態不一致、δ≈1e−12年で金利の桁落ち、a*h=1e16でsampler X分散消失。通常教材fixtureへの影響なし。[レビュー](docs/SECTION_28_4_REVIEW_2026-10-04.md)。

- §28.5 Minor2保留：独立条件付き求積の自動判定接続、missing-RN変異の追加。現在の数値は正しい。Importantの再署名MCガードは4回帰RED→lesson20GREENで修正。[レビュー](docs/SECTION_28_5_REVIEW_2026-10-04.md)。
