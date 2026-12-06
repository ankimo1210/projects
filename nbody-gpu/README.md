# nbody-gpu

`nbody-gpu` は、GPU で加速した重力 N 体シミュレーションとリアルタイム 3D 可視化のプロジェクトです。力の計算は CuPy RawKernel によるカスタム CUDA C カーネル（Numba 不使用）、可視化は VisPy + PyQt6 で行います。Phase 0–2 が完了しています。

## 主な機能

- **直接法 O(N²) カーネル**（`nbody/forces.py`）— タイルベースの共有メモリ実装。現在の本番用デフォルト。
- **Barnes–Hut 法**（`nbody/forces_bh.py`）— 30-bit Morton コード + Z-order ソート、Karras (2012) 並列 radix tree による LBVH 構築、ボトムアップの質量・重心・BBox 伝播の上での木探索。正しく動作するが、この GPU では N が大きい場合にのみ直接法より有利。
- **Leapfrog 積分器**（kick–drift–kick、シンプレクティック）。
- **初期条件**: Plummer 球、二体円軌道。単位系は \(G=1\) の無次元（Plummer スケール \(a=1\)、全質量 \(M=1\)）。特異点回避のためソフトニング \(\varepsilon\) を \(r^2\) に加算。
- **リアルタイム 3D ビューア**（VisPy SceneCanvas + Markers）。エネルギー診断付き（O(N²) 計算のため N ≤ 8192 のときのみ既定で有効）。
- **ベンチマークスクリプト**（直接法 vs Barnes–Hut）。

RTX 5080 での実測（2026-05、詳細は `CLAUDE.md`）: 直接法は N=65,536 で 3.4 ms/step と N ≲ 10⁵ では Barnes–Hut を圧倒し、クロスオーバーは N ≥ 26 万程度の大規模側でのみ発生します。

## 遊ぶ（銀河の遊び場）

`scripts/play.py` を起動すると、2 つの銀河の衝突が写真のような見た目で始まります。
飛び回りながら、質量・時間刻み・粒子数などを動かして、その場で反応を見られます。

```bash
cd /home/kazumasa/projects/nbody-gpu
uv run --no-sync python scripts/play.py                      # 銀河の衝突、65,536 体
uv run --no-sync python scripts/play.py --preset spiral      # 単独の渦巻銀河
uv run --no-sync python scripts/play.py -n 262144            # 粒子数の上限
```

オプション：`--preset {collision,spiral,infall,plummer,collapse}`、`-n`（1,024〜262,144 の 2 のべき）、
`--seed`、`--frames K`（K フレームで自動終了）。

### 配置

| キー | 配置 | 中身 |
|---|---|---|
| 1 | 銀河の衝突（既定） | 同じ銀河 2 つが放物線軌道で接近する。t≈26 で最接近、尾と橋が伸び、t≈165 で合体する |
| 2 | 渦巻銀河 | 円盤・バルジ・暗黒物質ハローの銀河 1 つ。2〜4 周回で渦状腕、その後は中心に棒が育つ |
| 3 | 小さな銀河の落下 | 質量 1/10 の銀河が、傾いた束縛軌道で大きい銀河に落ちる |
| 4 | 球状の星団 | Plummer 球（釣り合った星団） |
| 5 | 冷たい崩壊 | 止まった一様な球が自分の重力で潰れる |

時刻の単位は無次元です。既定の速さ（4 歩/フレーム、dt=0.01）では 1 秒で約 1.6 進みます。

### キーとマウス

| キー | 動き |
|---|---|
| Tab | カメラの切り替え：周回 ⇔ 飛行（視点は保たれる） |
| P / N / B | 再生・停止 / 1 歩進める / 逆再生 |
| Backspace | リセット（同じ配置を作り直す。スライダーの値は保つ） |
| 1〜5 | 配置を選ぶ |
| R | 視点を配置の既定に戻す |
| G | 見た目の切り替え：写真 ⇔ くっきり（星の粒） |
| H | パネルと HUD を隠す / 出す |
| （最小化） | ウィンドウが画面に出ていない間、計算は止まる。戻すと続きから動く |
| V | 鑑賞モード（パネルと HUD を隠し、ゆっくり自動で回る。何かキーを押すかクリックで解除） |
| F12 | 画像を保存 |

- 周回：ドラッグで回転、ホイールでズーム、Shift+ドラッグで平行移動。
- 飛行：W/S 前後、A/D 左右、F/C 上下、I/K/J/L 向き、Q/E ロール、Space ブレーキ、ドラッグで向き。

### 見た目の切り替え

パネルの「見た目」（または G キー）で描き方を選びます。

- **写真**（既定）：淡い光、にじみ、塵の減光で、写真のように描きます。
- **くっきり（星の粒）**：星を 1 粒ずつ小さな点で描きます。淡い光と塵は描かず、遠くの星も近くの星も
  同じ明るさです。明るい星と暗い星の差は約 5 倍に縮めてあるので、暗い星も全部見えます。
  渦状腕や尾が、粒の集まりとして見えます。

### スライダー

スライダー、ボタン、選択欄にマウスを載せると、その項目の意味が出ます。

| 項目 | 意味 | 効くとき |
|---|---|---|
| 時間刻み dt | 1 歩で進む時間。大きいと速いが粗い | 次のフレーム |
| 速さ（歩/フレーム） | 1 フレームで進める歩数。計算が 50 ms を超えると途中で打ち切る | 次のフレーム |
| 重力の強さ G | 0 で重力なし | 次のフレーム |
| ソフトニング ε | 近づきすぎた粒子の力を弱める長さ | 次のフレーム |
| 減衰 | 毎歩、速度に掛ける倍率（1 で減衰なし） | 次のフレーム |
| 質量 ○○ × | 銀河や成分ごとの質量の倍率（重なる項目は掛け算） | 次のフレーム |
| 広がり・初速 | 初期状態の位置・速度の倍率 | リセットしたとき |
| 露出・にじみ・塵の濃さ・星形成域の明るさ | 絵の調整。物理には影響しない | 次のフレーム |

［既定値に戻す］はスライダーだけを戻し、粒子は作り直しません。配置を選び直すと、全部のスライダーが
その配置の既定値になります。パネルの上でホイールを回しても値は変わりません（パネルが上下に動くだけ）。
エネルギーのずれは 4,096 体以下のときだけ HUD に出ます。位置が非有限になると自動で止まり、HUD に知らせが出ます（リセットで復帰）。

### 粒子数と速さ（RTX 5080、WSL2 + WSLg、ビュー 1140×900、2026-11-26）

| 条件 | FPS |
|---|---|
| 衝突、65,536 体、4 歩/フレーム（既定） | 39 |
| 衝突、262,144 体、1 歩/フレーム（上限） | 17 |
| 渦巻、65,536 体、銀河の中からの視点 | 37 |

測り方は `scripts/measure_fps.py --play`。WSL2 では、何も設定しないと描画がソフトウェア描画になります。
`viz.gl_env.prefer_discrete_gpu()` が NVIDIA を選ぶ環境変数を入れます（`play.py` は自動で呼びます）。

### 画像

- 画面の［画像を保存］か F12：`$NBODY_DATA_DIR/snapshots/play_<日時>.png`。
  `NBODY_DATA_DIR` が無ければ、リポジトリ直下の `_data/nbody-gpu/`（Git の外）。
- 決まった場面を保存する：`uv run --no-sync python scripts/snapshot.py --scene face`
  （`face`・`tilt`・`edge`・`inside`・`pericenter`・`merged`）。`--style crisp` で「くっきり」の絵。

### 物理についての注意

- **粒子 1 個は星 1 個ではありません。** 銀河の質量を数万個の粒子に分けた代表点です。
  粒子に大きさは無く、近づきすぎたときの力はソフトニング ε でなまらせています。ぶつかることは扱いません。
- **塵と星形成域は見た目用の粒子です。** 円盤の質量の 1 割を持ち、重力だけで動きます。
  本物のガスのように圧縮されたり冷えたりしないので、渦状腕に沿った細い塵の筋は出ません。
  星形成域の明るさは、周りの見た目用の粒子の混み具合で決めています。
- **色と明るさは粒子ごとに最初に決めた値です。** 星の進化は扱いません。
  淡い光は、見えないほど暗い多数の星の代わりに、粒子ごとの広い光を重ねて作っています。
- 塵の減光は、視線上の塵の量から計算します（星と塵が混ざっているとみなす式と、手前にあるとみなす式）。
  奥行きの前後関係は見ていません。
- 銀河の作り方は Hernquist (1993), ApJS 86, 389 の考え方（指数円盤、Hernquist 分布のバルジとハロー、
  Jeans 方程式と周転円近似による速度分散）に沿っています。論文の本文とは照合できておらず、
  式は標準的なものを使い、回転曲線・Toomre の Q・数周回の安定をテストで確かめています。
  脱出速度を超える速度の扱いは、分散が保たれるように変えてあります。

## 動作要件

- **NVIDIA GPU + ドライバが必須**（CuPy が CUDA デバイスを要求。macOS 非対応）。
- CUDA 12.x（依存パッケージは `cupy-cuda12x>=14.0`）。Blackwell 世代（RTX 5080, sm_120 / CC 12.0）では RawKernel の JIT コンパイルに sm_120 対応の nvrtc（CUDA 12.8 系）が必要。
- Python 3.12 以上。
- GUI 表示環境（開発環境は WSL2 + WSLg で動作確認済み）。

## 技術スタック

| 層 | 技術 |
|---|---|
| 数値計算 | CuPy（RawKernel: カスタム CUDA C カーネル）、NumPy、SciPy |
| 可視化 | VisPy + PyQt6、imageio |
| 開発 | Python 3.12+ / uv workspace、pytest、ruff |

## セットアップと実行

本プロジェクトは `/home/kazumasa/projects` の uv workspace のメンバーです（ルート共有 `.venv`、初回のみ workspace ルートで同期）。

```bash
cd /home/kazumasa/projects && make install   # = uv sync --all-packages（初回のみ）
```

`nbody-gpu/` 以下からコマンドを実行します（workspace の `.venv` が自動検出されます）。

```bash
cd /home/kazumasa/projects/nbody-gpu

# 環境チェック（CUDA / CuPy RawKernel / VisPy）
uv run --no-sync python scripts/check_env.py

# インタラクティブデモ（Plummer 球の自己重力緩和、q キーで終了）
uv run --no-sync python scripts/run_demo.py
uv run --no-sync python scripts/run_demo.py -n 32768 --no-energy   # 大 N の例

# 直接法 vs Barnes–Hut ベンチマーク
uv run --no-sync python scripts/bench.py
```

`run_demo.py` の主なオプション: `-n/--n-particles`（既定 8192）、`--dt`（1e-3）、`--eps`（2e-2）、`--steps-per-frame`（4）、`--point-size`、`--no-energy`、`--seed`。

## プロジェクト構成

```text
src/nbody/
  forces.py             # CuPy RawKernel: タイルベース O(N²)（本番用）
  forces_bh.py          # LBVH 上の Barnes-Hut 探索
  integrator.py         # leapfrog (kick-drift-kick)
  initial_conditions.py # Plummer 球、二体円軌道、一様球
  simulation.py         # Simulation クラス（デバイス側状態、質量の倍率、減衰、逆再生）
  profiles.py           # Hernquist 分布と指数円盤の式と標本
  galaxy.py             # 円盤 + バルジ + ハローの銀河を釣り合いで作る
  appearance.py         # 星ごとの色と明るさ
  density.py            # 混み具合（格子で数える）
  presets.py            # 5 つの配置
  octree/
    morton.py           # 30-bit Morton コード + Z-order ソート
    lbvh.py             # Karras 2012 並列 radix tree
    multipole.py        # 質量 / 重心 / BBox のボトムアップ伝播
src/viz/
  renderer.py           # （従来のデモ）VisPy SceneCanvas + Markers
  stars_visual.py       # （従来のデモ）星のカスタム Visual
  app.py                # （従来のデモ）シミュレーション <-> 描画ループ
  session.py            # 遊びの状態：一時停止、作り直し、スライダーの値（画面なし）
  params.py             # スライダーの範囲と換算（画面なし）
  galaxy_visual.py      # 色つきの点の Visual
  photo_math.py         # 描画の式（NumPy の参照実装）
  postprocess.py        # HDR、塵の減光、にじみ、階調の圧縮
  galaxy_canvas.py      # 3D ビュー（配列を渡すと描く）
  play_canvas.py        # 3D ビュー（session を進めて描く）
  camera.py             # 周回と飛行のカメラ
  panel.py              # 操作パネル
  window.py             # ウィンドウ、キー、フレームのループ
  gl_env.py             # WSL2 で NVIDIA を描画に使う設定
  paths.py              # 画像の保存先
scripts/
  check_env.py          # CUDA / CuPy / VisPy 動作確認
  play.py               # 銀河の遊び場の入口
  snapshot.py           # 決まった場面の画像を保存
  measure_fps.py        # フレームの内訳を測る
  run_demo.py           # 従来のデモの入口
  bench.py              # 直接法 vs BH ベンチマーク
tests/                  # Kepler、エネルギー保存、Morton、LBVH、multipole、BH、銀河、配置、session、描画
```

## テスト

```bash
cd /home/kazumasa/projects/nbody-gpu
uv run --no-sync pytest                       # 185 passed, 66 skipped（GPU 必須）
NBODY_GUI_TESTS=1 uv run --no-sync pytest     # ウィンドウを開くテストも含めて全部
```

ウィンドウを開くテスト（描画の画素、パネル、キー）は、小さなウィンドウが何度か開閉します。

workspace ルートからは `uv run --no-sync pytest nbody-gpu/tests -q` でも実行できます。テストは二体円軌道の Kepler 周期、エネルギー保存、Morton 順序、LBVH 構造、多重極伝播、直接法と Barnes–Hut の一致（差分テスト）を検証します。

アルゴリズム実装の進め方（参照実装 → 解析解での検証 → 性質テスト → 差分テスト → 最適化は最後）は `CLAUDE.md` の Algorithm Implementation Protocol を参照してください。
