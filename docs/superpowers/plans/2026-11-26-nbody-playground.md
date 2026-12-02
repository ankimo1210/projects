# 銀河の N 体サンドボックス（nbody-gpu）実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `nbody-gpu` を、写真のような銀河を 3D で飛び回り、実行中にパラメータを変えて遊べるデスクトップアプリにする。

**Architecture:** 物理（`src/nbody`）・遊びの状態（`src/viz/session.py`、画面の部品を import しない）・画面（Qt のウィンドウに VisPy の画面とスライダーのパネル）の 3 層に分ける。銀河は Hernquist (1993) の方法で円盤・バルジ・粒子のハロー・見た目用の粒子を生成し、既存の直接法カーネルと leapfrog で動かす。描画は HDR の画面に星を重ね、塵で減光し、にじみと階調の圧縮をかける。既存の `run_demo.py` の経路（`renderer.py`・`app.py`・`stars_visual.py`）には手を入れない。

**Tech Stack:** Python 3.12、CuPy 14（RawKernel）、NumPy、SciPy、VisPy 0.16.2、PyQt6 6.11、imageio、pytest。新しい依存は足さない。

**Spec:** `docs/superpowers/specs/2026-11-26-nbody-playground-design.md`（以下「設計書」）。各タスクの実装者は、自分のタスクが参照する設計書の節を読むこと。

## Global Constraints

- 本番の依存を増やさない（`PyQt6`・`vispy`・`scipy`・`imageio`・`cupy-cuda12x` は宣言済み）。増やしたくなったら止めてユーザーに確認する。
- 既存のテスト 21 本を変更せずに通す。`scripts/run_demo.py` を動くままに保つ。`Simulation.from_host(pos, vel, mass, dt, eps, G)` と `step(n)` は今の呼び方で同じ結果を返す。
- リポジトリは公開。データファイルを置かない。初期配置はコードで生成する。NVIDIA のサンプルのコードとデータ、銀河の写真を写さない。
- 単位系は G=1 の無次元。力の計算は直接法（`nbody.forces.compute_acceleration`）だけを使う。Barnes–Hut は使わない。
- `nbody-gpu/AGENTS.md` の Algorithm Implementation Protocol に従う（文献の構造に合わせる → 解析解のある小さな場合 → 性質のテスト → 最適化は最後）。
- コード・識別子・コミットメッセージは英語。文書（README、STATUS）は日本語。行の長さは 100（ruff）。
- 画面を出す実行は、決まったフレーム数で自動終了するものだけを作り手が起動してよい。起動の前にユーザーに一言伝える。
- 生成物（画像、計測結果の生データ、試し描きのコード）は Git の外の `/home/kazumasa/projects/_data/nbody-gpu/` に置く。worktree の中に置かない。
- push しない。コミットはタスクごとに作業ブランチへ行う。

### 作業場所と実行の決まり

- 作業は worktree で行う：`/home/kazumasa/projects/.claude/worktrees/nbody-galaxy`、ブランチ `feat/nbody-galaxy-playground`、起点は `main`（`superpowers:using-git-worktrees` で作る）。以下 `$WT` と書く。
- 共有の `.venv` は `nbody` を本体側（`/home/kazumasa/projects/nbody-gpu/src`）から読み込む。**worktree のコードを動かすには、必ず `PYTHONPATH` を先頭に付ける。** 以下の `$PY` はこの意味で使う：

```bash
export WT=/home/kazumasa/projects/.claude/worktrees/nbody-galaxy
export PY="env PYTHONPATH=$WT/nbody-gpu/src NBODY_DATA_DIR=/home/kazumasa/projects/_data/nbody-gpu /home/kazumasa/projects/.venv/bin/python"
cd $WT/nbody-gpu
$PY -c "import nbody; print(nbody.__file__)"   # $WT の下を指すこと
$PY -m pytest tests -q                           # テスト
```

- 画面が要るテストは `@pytest.mark.gui` を付け、環境変数 `NBODY_GUI_TESTS=1` のときだけ走らせる（無ければスキップ）。ルートの `make test` でウィンドウが開かないようにするため。

## 止めて報告する関門

| 関門 | タスク | 止める条件 |
|---|---|---|
| G0 | 2 | HDR の画面が使えない、または塗りが遅くて設計書 §8 の目安に届かない |
| G1 | 6 | 単独の銀河が設計書 §6.4 の目安（公転 5 周で半質量半径 ±20%、厚み 0.2 倍以下）に届かない。または塵の帯が 2 周保たない |
| G2 | 7 | 単独の銀河の画像（正面・真横）をユーザーに見せ、可否を聞く |
| G3 | 14 | 5 場面の画像をユーザーに見せ、可否を聞く |

関門では、分かったこと・代替案・おすすめを `docs/STATUS.md` に書き、ユーザーの返事を待つ。

## Review Focus

設計書が暗に求めているが、どのタスクのテストも当初は触れていなかった入力。対応するテストを下の各タスクに足してある。

1. **スライダーを引きずると、1 秒に数十回の変更が来る。** 変更のたびに加速度を計算し直すと固まる。1 フレームに 1 回で済むこと（タスク 3 の `test_recompute_coalesced`）。
2. **小さい N で成分が数個しか割り当たらない。** 全配置が N=1,024 で非有限なし、長さがちょうど N になること（タスク 8 の `test_all_presets_small_n`）。
3. **ウィンドウを極端に小さくする・最小化する。** 描画先の大きさが 0 になっても落ちないこと（タスク 13 の `test_resize_to_zero`）。
4. **パネルのスライダーをクリックした後のキー操作。** 矢印キーや Space がスライダーやボタンに奪われず、3D ビューに届くこと（タスク 11 の `test_keys_reach_view_after_slider_click`）。
5. **粒子数や配置を何度も切り替える。** 古い配列が GPU に残り続けてメモリが尽きないこと（タスク 9 の `test_repeated_rebuild_memory_bounded`）。

## ファイルの構成

```text
nbody-gpu/
  src/nbody/
    simulation.py          # 変更：グループ、質量の倍率、減衰、負の dt、加速度の計算し直し
    initial_conditions.py  # 変更：uniform_sphere を追加
    profiles.py            # 新規：Hernquist 球と指数円盤の位置の標本化、解析的な累積質量
    galaxy.py              # 新規：GalaxyParams、build_galaxy（速度の割り当てを含む）
    appearance.py          # 新規：星ごとの色と明るさ
    presets.py             # 新規：InitialState、Preset、PRESETS
    density.py             # 新規：見た目用の粒子の混み具合（GPU）
    __init__.py            # 変更：公開する名前を追加
  src/viz/
    __init__.py            # 変更：遅延 import にする（session を読んでも vispy が入らない）
    session.py             # 新規：遊びの状態と操作
    params.py              # 新規：ParamSpec とスライダー位置の換算
    panel.py               # 新規：Qt のパネル
    window.py              # 新規：Qt のウィンドウ、キー
    galaxy_canvas.py       # 新規：VisPy の画面、HUD、フレームのループ
    galaxy_visual.py       # 新規：星ごとの色と明るさを持つ点の Visual
    camera.py              # 新規：周回と飛行の切り替え、なめらかな動き、鑑賞モード
    photo_math.py          # 新規：減光と階調の圧縮の式（NumPy の基準実装）
    postprocess.py         # 新規：描画の段（HDR、塵、にじみ、階調の圧縮）
    renderer.py, app.py, stars_visual.py   # 触らない
  scripts/
    play.py                # 新規：遊ぶ画面の入口
    measure_fps.py         # 新規：計測（自動終了）
    snapshot.py            # 新規：決まった場面の画像を保存（自動終了）
    run_demo.py            # 触らない
  tests/                   # 各タスクで追加
  docs/STATUS.md           # 新規：進捗の正本、計測結果、手で確かめる一覧
```

---

## M0 計測と試し描き

### Task 1: 作業場所、基準、計測

**Files:**
- Create: `nbody-gpu/scripts/measure_fps.py`, `nbody-gpu/docs/STATUS.md`
- Modify: `nbody-gpu/pyproject.toml`（`[tool.pytest.ini_options]` に `markers = ["gui: needs a display; runs only with NBODY_GUI_TESTS=1"]`）
- Create: `nbody-gpu/tests/conftest.py`（`gui` の印が付いたテストを `NBODY_GUI_TESTS != "1"` のときスキップ）

**Interfaces:**
- Produces: `docs/STATUS.md` の「計測」節に `DEFAULT_N` と `MAX_N` の値。タスク 8・9 がこの値を使う。

- [ ] **Step 1:** worktree を作り、上の「実行の決まり」の 3 行を実行して `nbody.__file__` が `$WT` の下を指すことを確かめる。
- [ ] **Step 2:** `$PY -m pytest tests -q` を実行する。期待：`21 passed`。違えば止めて報告する（基準が崩れている）。
- [ ] **Step 3:** `scripts/measure_fps.py` を書く。引数は `-n`、`--steps-per-frame`（既定 1）、`--frames`（既定 300）、`--no-draw`。Plummer 球を既存の `NBodyCanvas` で回し、`--frames` で自動終了する。1 フレームを次の 4 区間に分けて平均の ms を測り、JSON を 1 行で標準出力に出す：`step_ms`（`cp.cuda.Stream.null.synchronize()` で同期して測る）、`copy_ms`（`cp.asnumpy`）、`upload_ms`（`set_data`）、`frame_ms`（タイマーの間隔）。キーは `{"n", "steps_per_frame", "step_ms", "copy_ms", "upload_ms", "frame_ms", "fps"}`。
- [ ] **Step 4:** ユーザーに一言伝えてから、N = 2048, 16384, 65536, 131072, 262144 で実行する（`--steps-per-frame 1`）。`--no-draw` でも同じ N を測る。
- [ ] **Step 5:** `docs/STATUS.md` を作る。節は「目標と完成の条件」「段階の一覧（M0〜M7、済・今・未）」「計測」「関門の記録」「手で確かめる一覧」「更新日」。計測の表と、何がフレームレートを決めているかの結論を書く。`frame_ms` が `step_ms + copy_ms + upload_ms` よりはっきり大きければ、垂直同期かタイマーが律速である。
- [ ] **Step 6:** `DEFAULT_N` と `MAX_N` を決めて STATUS に書く。規則：`DEFAULT_N` は「4 歩/フレームの計算が 16 ms 以内」に収まる最大の 2 のべき（上限 65,536）。`MAX_N` は「1 歩/フレームで 10 FPS 以上」になる最大の 2 のべき（上限 262,144）。
- [ ] **Step 7:** コミット（`chore(nbody-gpu): add FPS measurement script and status doc`）。

### Task 2: 見た目の試し描き（使い捨て）— 関門 G0

**Files:**
- Create（Git の外）: `/home/kazumasa/projects/_data/nbody-gpu/spike/look_spike.py` と出力画像
- Modify: `nbody-gpu/docs/STATUS.md`（「関門の記録」に G0 の結果）

**Interfaces:**
- Produces: STATUS の「G0」に次の 3 つの決定。タスク 13 がこれに従う。
  - `hdr`: `true`/`false`（浮動小数の描画先が使えるか）
  - `mechanism`: 描画の段をどう組むか（下の候補から動いたもの）
  - `render_scale`: 描画先の解像度の倍率（1.0 か 0.5）

- [ ] **Step 1:** 動かない銀河の点群を NumPy で作る（指数円盤に対数らせんの濃淡を付けた 6 万点、中心の球 1 万点、らせんに沿う塵の点 1 万点）。物理は要らない。
- [ ] **Step 2:** 描画の段を、動く仕組みが見つかるまで次の順に試す。(a) `SceneCanvas` の `push_fbo` / `pop_fbo` で `gloo.FrameBuffer`（色は `Texture2D(internalformat="rgba16f")`）に Visual を描き、全画面の四角形で合成する。(b) `on_draw` を自前にして、`gloo.Program` で点を描く（カメラの行列は `view.scene.transform` から取る）。(c) `rgba16f` が使えなければ `rgba32f`、それも無理なら 8 ビット。
- [ ] **Step 3:** 設計書 §6.6 の段 1〜6（星、塵の量、減光、にじみ、階調の圧縮）を最小限でつなぎ、正面と真横の画像を `_data/nbody-gpu/spike/` に保存する。
- [ ] **Step 4:** 1200×800 と全画面で、カメラが外・中心の近くの 2 か所について描画の ms を測る（300 フレームで自動終了）。
- [ ] **Step 5:** STATUS に G0 の決定と数字を書く。`hdr=false`、または描画だけで 16 ms を超える場合は**止めてユーザーに報告する**（代替：8 ビットで明るさを抑える、`render_scale=0.5`）。問題なければ画像の場所をユーザーに伝えて先へ進む。
- [ ] **Step 6:** コミット（STATUS だけ。`docs(nbody-gpu): record look spike result`）。試し描きのコードはコミットしない。

---

## M1 物理の土台

### Task 3: `Simulation` にグループ・倍率・減衰・逆再生を足す

設計書 §6.3「変更の意味」、§6.7。

**Files:**
- Modify: `nbody-gpu/src/nbody/simulation.py`
- Test: `nbody-gpu/tests/test_simulation_controls.py`

**Interfaces:**
- Produces（`Simulation` に追加）:
  - フィールド `group: cp.ndarray`（`(N,)` uint8）、`base_mass: cp.ndarray`（`(N,)` float32）、`damping: float = 1.0`
  - `from_host(pos, vel, mass, dt, eps=1e-2, G=1.0, group=None, damping=1.0)`（`group=None` は全員 0）
  - `set_params(*, dt: float | None = None, eps: float | None = None, G: float | None = None, damping: float | None = None) -> None`
  - `set_group_scale(scales: Sequence[float]) -> None`（長さは `int(group.max()) + 1` 以上。`mass = base_mass * scales[group]`）
  - `is_finite() -> bool`（位置がすべて有限なら真）
  - `step(n_steps=1)`：先頭で「加速度が古い」印があれば計算し直す。負の `dt` を受け付ける。`damping != 1.0` なら歩の最後に `vel *= damping`。

- [ ] **Step 1: 落ちるテストを書く**（`cupy_available` のフィクスチャは `tests/test_kepler.py` と同じ形で `conftest.py` に移す）

```python
def test_existing_call_unchanged(cupy_available):
    # 旧来の呼び方と、group・damping を既定で渡した結果がビット一致する
    pos, vel, mass = plummer_sphere(n=512, seed=1)
    a = Simulation.from_host(pos, vel, mass, dt=1e-3, eps=2e-2); a.step(50)
    b = Simulation.from_host(pos, vel, mass, dt=1e-3, eps=2e-2,
                             group=np.zeros(512, np.uint8), damping=1.0); b.step(50)
    assert np.array_equal(a.positions_host(), b.positions_host())

def test_time_reversal_two_body(cupy_available):
    pos, vel, mass = two_body_circular()
    sim = Simulation.from_host(pos, vel, mass, dt=1e-3, eps=1e-3)
    sim.step(1000); sim.set_params(dt=-1e-3); sim.step(1000)
    assert np.linalg.norm(sim.positions_host() - pos) < 1e-2   # 軌道半径の 1%（実測して締めてよい）
    assert abs(sim.t) < 1e-9

@pytest.mark.parametrize("change", ["mass", "G", "eps"])
def test_param_change_matches_fresh_sim(cupy_available, change):
    # 途中で変えて 1 歩 == その値で作り直した Simulation の 1 歩（同じ pos・vel から）
    ...  # mass は set_group_scale([1.0, 3.0])、G は 2.0、eps は 0.1。np.allclose(rtol=0, atol=1e-6)

def test_recompute_coalesced(cupy_available, monkeypatch):
    # set_group_scale を 100 回呼んでから step(1)：compute_acceleration は 2 回だけ（計算し直し 1 + leapfrog 1）
    ...

def test_damping_reduces_kinetic_energy(cupy_available): ...   # damping=0.99、100 歩で KE が減る
def test_is_finite_detects_nan(cupy_available): ...            # sim.pos[0, 0] = cp.nan → False
def test_group_scale_zero_gives_zero_mass(cupy_available): ... # scales=[0.0] → sim.mass.sum() == 0、step しても有限
```

- [ ] **Step 2:** `$PY -m pytest tests/test_simulation_controls.py -q` → 失敗（`set_params` などが無い）。
- [ ] **Step 3:** 実装する。`@dataclass` に `group`・`base_mass`・`damping`・`_acc_dirty` を既定値つきで足し、`__post_init__` で `None` を埋める。`test_recompute_coalesced` が数えられるよう、`simulation.py` はモジュールの `compute_acceleration` を名前で呼ぶ。
- [ ] **Step 4:** `$PY -m pytest tests -q` → 既存 21 本と新しいテストが全部通る。
- [ ] **Step 5:** コミット（`feat(nbody-gpu): add groups, mass scales, damping and time reversal to Simulation`）。

---

## M2 銀河

参照：Hernquist (1993), "N-body realizations of compound galaxies", ApJS 86, 389。タスク 4〜6 の実装者は、始める前に原論文（ADS で公開）の §2 を読み、下の式と食い違いがあれば論文に合わせ、食い違いを STATUS に書く。下の式は計画を書いた側の記憶による。

### Task 4: 成分の位置の標本化

**Files:**
- Create: `nbody-gpu/src/nbody/profiles.py`
- Modify: `nbody-gpu/src/nbody/initial_conditions.py`（`uniform_sphere`）
- Test: `nbody-gpu/tests/test_profiles.py`

**Interfaces:**
- Produces:
  - `hernquist_enclosed_mass(r: np.ndarray, mass: float, scale: float) -> np.ndarray`（`M r² / (r + a)²`）
  - `sample_hernquist(n: int, scale: float, r_max: float, rng: np.random.Generator) -> np.ndarray`（`(n, 3)` float64、`r ≤ r_max`）
  - `exp_disk_enclosed_mass(R: np.ndarray, mass: float, scale_length: float) -> np.ndarray`（`M [1 − (1 + R/Rd) e^{−R/Rd}]`）
  - `sample_exp_disk(n: int, scale_length: float, scale_height: float, r_max: float, rng) -> np.ndarray`（面密度 `∝ e^{−R/Rd}`、厚みは `sech²(z/z0)`、`R ≤ r_max`）
  - `uniform_sphere(n: int, total_mass: float = 1.0, radius: float = 1.0, seed: int | None = 0) -> tuple[np.ndarray, np.ndarray, np.ndarray]`（速度はゼロ、`plummer_sphere` と同じ戻り値の形）

- [ ] **Step 1: 落ちるテストを書く**。n=200,000、種は固定。
  - `test_hernquist_cumulative_mass`：半径 `a × [0.5, 1, 2, 5]` での標本の累積の割合が、切り詰めを考慮した式の値と ±0.01 で合う。
  - `test_exp_disk_cumulative_mass`：`Rd × [0.5, 1, 2, 4]` で同様に ±0.01。
  - `test_exp_disk_vertical_rms`：`z` の二乗平均平方根が `z0 × π/√12`（sech² の値、≈0.9069 z0）と 2% 以内で合う。
  - `test_truncation_respected`：全点が `r_max` 以内。
  - `test_uniform_sphere`：全点が半径の内側、半径 `0.5 R` の内側の割合が 0.125 ± 0.01、速度がゼロ、質量の合計が `total_mass`。
- [ ] **Step 2:** 実行して失敗を確かめる。
- [ ] **Step 3:** 実装する。逆関数法を使う：Hernquist は `r = a √u / (1 − √u)`（`u` は切り詰めた範囲の一様乱数）、円盤の `R` は形状 2 のガンマ分布、`z = z0 · atanh(2u − 1)`。
- [ ] **Step 4:** 実行して通ることを確かめる。
- [ ] **Step 5:** コミット（`feat(nbody-gpu): add Hernquist and exponential-disk samplers`）。

### Task 5: 球の成分の速度（バルジ、ハロー）

**Files:**
- Create: `nbody-gpu/src/nbody/galaxy.py`
- Test: `nbody-gpu/tests/test_galaxy_spheroid.py`

**Interfaces:**
- Consumes: タスク 4 の `sample_hernquist`。
- Produces:
  - `KIND_DISK, KIND_BULGE, KIND_HALO, KIND_DUST, KIND_SF = 0, 1, 2, 3, 4`
  - `jeans_sigma_r(r: np.ndarray, rho: Callable[[np.ndarray], np.ndarray], enclosed_mass: Callable[[np.ndarray], np.ndarray], r_max: float) -> np.ndarray`
    等方な球の半径方向の速度分散 `σ_r(r)`。`σ_r²(r) = (1/ρ(r)) ∫_r^{r_max} ρ(s) G M(<s) / s² ds`。`enclosed_mass` は**全成分の合計**（球対称に平均したもの）を渡す。
  - `sample_isotropic_velocities(r: np.ndarray, sigma_r: np.ndarray, v_esc: np.ndarray, rng) -> np.ndarray`（各成分を正規分布で引き、速さが `0.95 v_esc` を超えたものは引き直す）

- [ ] **Step 1: 落ちるテストを書く**
  - `test_jeans_matches_hernquist_analytic`：単独の Hernquist 球（M=1, a=1）で、`r = [0.1, 0.5, 1, 3]` の `σ_r²` が解析解と 2% 以内で合う。解析解は Hernquist (1990) の式 (10)。テストには式を自分で書かず、`ρ` と `M(<r)` の解析式を細かい格子で数値積分した値（`scipy.integrate.quad`、上限 ∞）を正解にする。`r_max=1e4` で切り詰めの影響を消す。
  - `test_isolated_hernquist_sphere_is_stable`（GPU）：N=8,192、M=1、a=1、`r_max=20`、eps=0.05、dt=0.01 で 2,000 歩。半質量半径の変化が 10% 以内、ビリアル比 `2T/|U|` が 0.9〜1.1。
- [ ] **Step 2:** 実行して失敗を確かめる。
- [ ] **Step 3:** 実装する。積分は対数の格子（256 点以上）で累積台形則、粒子の半径へは補間する。
- [ ] **Step 4:** 実行して通ることを確かめる。許容が足りなければ、理由（切り詰め、ソフトニング）を調べて STATUS に書いてから数字を直す。
- [ ] **Step 5:** コミット（`feat(nbody-gpu): add Jeans-equation velocities for spheroidal components`）。

### Task 6: 円盤の速度と銀河の組み立て — 関門 G1

設計書 §6.4。

**Files:**
- Modify: `nbody-gpu/src/nbody/galaxy.py`
- Test: `nbody-gpu/tests/test_galaxy.py`

**Interfaces:**
- Consumes: タスク 3 の `Simulation`、タスク 4・5 の関数、`nbody.forces.compute_acceleration`。
- Produces:

```python
@dataclass(frozen=True)
class GalaxyParams:
    disk_mass: float = 1.0
    disk_scale_length: float = 1.0      # Rd。長さの単位になる
    disk_scale_height: float = 0.1      # z0
    bulge_mass: float = 0.3
    bulge_scale: float = 0.2
    halo_mass: float = 6.0
    halo_scale: float = 4.0
    tracer_mass_fraction: float = 0.1   # 円盤の質量のうち、塵＋星形成域に回す割合
    tracer_coldness: float = 0.3        # 見た目用の粒子の厚みと速度のばらつきに掛ける倍率
    toomre_q: float = 1.5
    q_reference_radius: float = 2.5     # Rd の倍数。ここで Q = toomre_q にそろえる
    disk_r_max: float = 6.0             # Rd の倍数
    bulge_r_max: float = 10.0           # bulge_scale の倍数
    halo_r_max: float = 10.0            # halo_scale の倍数
    frac_disk: float = 0.40
    frac_bulge: float = 0.10
    frac_halo: float = 0.35
    frac_dust: float = 0.10             # frac_sf は残り（0.05）
    eps: float = 0.05                   # 回転の速さを求めるときのソフトニング

@dataclass
class GalaxyModel:
    pos: np.ndarray    # (N, 3) float32
    vel: np.ndarray    # (N, 3) float32
    mass: np.ndarray   # (N,) float32
    kind: np.ndarray   # (N,) uint8、KIND_*

def component_counts(n: int, params: GalaxyParams) -> dict[int, int]   # 合計がちょうど n。各成分は 1 以上
def build_galaxy(n: int, params: GalaxyParams = GalaxyParams(), seed: int = 0) -> GalaxyModel
def half_mass_radius(pos: np.ndarray, mass: np.ndarray) -> float       # 円筒半径で測る（円盤用）
```

`build_galaxy` の手順（署名とテストからは決まらないので書く）：

1. `component_counts` で数を決め、成分ごとに位置を標本化する。見た目用の粒子（塵、星形成域）は円盤と同じ `Rd`、厚みは `z0 × tracer_coldness`。質量は成分の質量を粒子数で割る（塵と星形成域は `disk_mass × tracer_mass_fraction` を数に比例して分け、その分だけ星の円盤の質量を減らす）。
2. 全粒子の球半径から、球対称に平均した累積質量 `M(<r)` を作る（半径で並べて累積）。バルジとハローの速度をタスク 5 の関数で決める。
3. 円盤（と見た目用の粒子）の位置での加速度を、全粒子を相手に `compute_acceleration(pos, mass, eps=params.eps)` で求める。半径方向の成分から `v_c²(R) = R · |a_R|` を半径の区間（等数分割、40 区間）で平均し、なめらかにする。
4. `Ω = v_c / R`、`κ² = R dΩ²/dR + 4Ω²`（区間の値を数値微分）。
5. `σ_R(R) ∝ exp(−R / 2Rd)`。比例定数は、`R = q_reference_radius × Rd` で `Q = σ_R κ / (3.36 G Σ) = toomre_q` になるように決める。中心付近は `R → √(R² + (Rd/4)²)` に置き換えて発散を防ぐ。
6. `σ_z² = π G Σ(R) z0`、`σ_φ² = σ_R² κ² / (4Ω²)`。
7. 平均の回転の速さ（非対称ドリフト）：`v̄_φ² = v_c² + σ_R² (1 − κ²/(4Ω²) − 2R/Rd)`。負になったら 0 にする。
8. 速度を引く：`v_R ~ N(0, σ_R)`、`v_φ ~ N(v̄_φ, σ_φ)`、`v_z ~ N(0, σ_z)`。見た目用の粒子は `σ` に `tracer_coldness` を掛け、`v̄_φ` は同じ式で計算し直す。
9. 重心の位置と運動量をゼロにそろえ、float32 で返す。

- [ ] **Step 1: 落ちるテストを書く**
  - `test_component_counts_sum_exact`：`n ∈ {64, 1000, 1024, 16384, 65536}` で合計がちょうど `n`、全成分が 1 以上。
  - `test_build_galaxy_shapes_and_finite`：N=4,096。形、dtype、非有限なし、`kind` が 0〜4、同じ種で `np.array_equal`、重心と運動量の大きさが `1e-4` 未満。
  - `test_total_mass_independent_of_n`：N=4,096 と 16,384 で質量の合計が 0.1% 以内で一致。
  - `test_tracers_are_thinner_and_colder`：塵の `z` の二乗平均平方根が円盤の星の 0.5 倍未満。
  - `test_isolated_disk_stays_a_disk`（GPU、N=16,384、`slow` の印）：dt=0.01、eps=0.05 で、円盤の星の半質量半径での公転 5 周ぶん進める（周期は `2πR/v_c` から求める）。1 周ごとに記録し、半質量半径が初期値の ±20%、`z` の二乗平均平方根が半質量半径の 0.2 倍以下。
- [ ] **Step 2:** 実行して失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** 実行する。`test_isolated_disk_stays_a_disk` が落ちたら、まず `halo_scale`・`toomre_q`・`eps`・粒子の配分を調整する（調整した値と理由を STATUS に書く）。
- [ ] **Step 5（関門 G1）:** `DEFAULT_N` でも同じ安定のテストを 1 回実行し、結果を STATUS に書く。あわせて、塵の粒子の面密度の方位方向のむら（半径 1〜3 Rd の環を 36 等分した数のばらつき ÷ 平均）を 1 周ごとに記録する。**安定の目安に届かない、または塵のむらが 2 周以内にポアソン雑音の水準まで落ちる場合は、止めてユーザーに報告する。**
- [ ] **Step 6:** コミット（`feat(nbody-gpu): build disk-bulge-halo galaxies after Hernquist 1993`）。

### Task 7: 星の色と明るさ、色つきの描画、画像の保存 — 関門 G2

設計書 §6.6「星の光」。この時点の描画は 8 ビットの加算合成でよい（段の本実装はタスク 13）。

**Files:**
- Create: `nbody-gpu/src/nbody/appearance.py`, `nbody-gpu/src/viz/galaxy_visual.py`, `nbody-gpu/scripts/snapshot.py`
- Modify: `nbody-gpu/src/viz/__init__.py`（モジュールの `__getattr__` で `run_simulation`・`NBodyCanvas` を遅延 import）
- Test: `nbody-gpu/tests/test_appearance.py`, `nbody-gpu/tests/test_viz_imports.py`

**Interfaces:**
- Consumes: `GalaxyModel`、`KIND_*`。
- Produces:
  - `assign_appearance(kind: np.ndarray, pos: np.ndarray, disk_scale_length: float, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]`
    戻り値は `color`（`(N, 3)` float32、線形 RGB、各成分 0〜1）と `luminosity`（`(N,)` float32、0 以上）。
    規則：バルジは黄〜橙。円盤は内側ほど黄色く外側ほど青白い（`R/Rd` で補間）＋星ごとのばらつき。明るさはべき分布（暗い星が大多数、上位 1% が合計の光の 3 割以上）。ハローは明るさ 0。塵は明るさ 0。星形成域は色がピンク `(1.0, 0.35, 0.55)` と青白 `(0.7, 0.8, 1.0)` の 2 種類を半々。
  - `GalaxyVisual`（`vispy.visuals.Visual`）と `Galaxy = create_visual_node(GalaxyVisual)`：
    `set_positions(pos: np.ndarray) -> None`（毎フレーム）、`set_appearance(color: np.ndarray, luminosity: np.ndarray, visible: np.ndarray) -> None`（作り直しのときだけ）、`set_exposure(x: float)`、`set_base_size(px: float)`。点の大きさは明るさの平方根に比例させ、上下限で切る。
  - `scripts/snapshot.py --scene {face,edge,pericenter,merged,inside} [-n N] [--out PATH]`：場面ごとの配置・進める歩数・カメラを内部の表で持ち、進めてから 1 枚保存して自動終了する。既定の保存先は `$NBODY_DATA_DIR/snapshots/<scene>.png`（変数が無ければ `<リポジトリのルート>/_data/nbody-gpu/snapshots/`）。このタスクでは `face` と `edge` だけ実装する（残りはタスク 8 と 14）。

- [ ] **Step 1: 落ちるテストを書く**
  - `test_appearance_ranges`：色が 0〜1、明るさが 0 以上で有限、ハローと塵の明るさが 0。
  - `test_bulge_warmer_than_outer_disk`：バルジの平均の `R − B` が、`R > 3 Rd` の円盤の星の平均の `R − B` より大きい。
  - `test_luminosity_is_top_heavy`：円盤の星で、明るさの上位 1% の合計が全体の 30% 以上。
  - `test_viz_session_import_is_headless`：別プロセスで `import viz` を実行し、`"vispy" not in sys.modules` かつ `"PyQt6" not in sys.modules`。さらに `from viz import run_simulation` が今までどおり成功する。
- [ ] **Step 2:** 実行して失敗を確かめる。
- [ ] **Step 3:** 実装する。`GalaxyVisual` は `stars_visual.py` を手本に新しく書く（既存のファイルは変えない）。
- [ ] **Step 4:** テストを通す。`$PY scripts/run_demo.py -n 2048` が今までどおり起動することを 1 回確かめる（ユーザーに一言伝えてから。`q` で閉じる）。
- [ ] **Step 5（関門 G2）:** `snapshot.py --scene face` と `--scene edge` を実行し、画像の場所をユーザーに伝えて可否を聞く。直す点があれば `GalaxyParams` か `assign_appearance` を調整してやり直す。結果を STATUS に書く。
- [ ] **Step 6:** コミット（`feat(nbody-gpu): add per-star appearance, coloured visual and snapshot tool`）。

---

## M3 配置

### Task 8: 5 つの配置

設計書 §6.5。

**Files:**
- Create: `nbody-gpu/src/nbody/presets.py`
- Modify: `nbody-gpu/src/nbody/__init__.py`（`build_galaxy`, `GalaxyParams`, `PRESETS`, `DEFAULT_PRESET`, `InitialState` を公開）、`nbody-gpu/scripts/snapshot.py`（`pericenter`・`merged` の場面）
- Test: `nbody-gpu/tests/test_presets.py`

**Interfaces:**
- Consumes: `build_galaxy`、`assign_appearance`、`plummer_sphere`、`uniform_sphere`。
- Produces:

```python
@dataclass(frozen=True)
class MassSlider:
    label: str                 # 画面に出す日本語の名前
    groups: tuple[int, ...]

@dataclass
class InitialState:
    pos: np.ndarray; vel: np.ndarray; mass: np.ndarray   # float32
    group: np.ndarray          # (N,) uint8
    kind: np.ndarray           # (N,) uint8、KIND_*
    color: np.ndarray          # (N, 3) float32
    luminosity: np.ndarray     # (N,) float32

@dataclass(frozen=True)
class Preset:
    key: str; label: str
    group_labels: tuple[str, ...]
    mass_sliders: tuple[MassSlider, ...]
    dt: float; eps: float; steps_per_frame: int
    camera_distance: float
    build: Callable[[int, float, float, int], InitialState]   # (n, spread, vscale, seed)

PRESETS: dict[str, Preset]      # 挿入順が数字キー 1〜5 の順
DEFAULT_PRESET = "collision"
N_CHOICES: tuple[int, ...]      # 1024 から MAX_N までの 2 のべき
DEFAULT_N: int                  # タスク 1 で決めた値
```

配置の中身（キー、グループ、スライダー）：

| key | グループ（番号順） | スライダー（名前 → グループ） |
|---|---|---|
| `collision` | A円盤, Aバルジ, Aハロー, B円盤, Bバルジ, Bハロー | 銀河A→(0,1,2)、銀河B→(3,4,5)、暗黒物質→(2,5)、バルジ→(1,4) |
| `spiral` | 円盤, バルジ, ハロー | 円盤→(0,)、バルジ→(1,)、暗黒物質→(2,) |
| `infall` | 大円盤, 大バルジ, 大ハロー, 小円盤, 小バルジ, 小ハロー | 大きい銀河→(0,1,2)、小さい銀河→(3,4,5)、暗黒物質→(2,5) |
| `plummer` | 星 | 星→(0,) |
| `collapse` | 星 | 星→(0,) |

- 見た目用の粒子（塵、星形成域）は、その銀河の円盤のグループに入れる。
- `collision`：同じ銀河 2 つ（粒子は半分ずつ）。二体の放物線軌道（全質量を点とみなして計算）に置く。最接近距離は `4 Rd`、初期の距離は `30 Rd`。銀河 A は軌道面と同じ向きに回る円盤、銀河 B は 60° 傾ける。
- `infall`：小さい銀河は質量と粒子数が 1/10、長さは `10^{-1/3}` 倍。大きい銀河の円盤面から 30° 傾いた軌道で、最接近距離 `2 Rd`、初期の距離 `15 Rd`、束縛軌道（離心率 0.7）。
- `plummer` と `collapse`：`kind` は全員 `KIND_DISK`、色は白っぽい星の色、明るさは `assign_appearance` と同じべき分布。
- `spread` は位置に、`vscale` は速度に掛ける（重心をそろえた後）。
- 既定値の出発点：銀河の 3 配置は `dt=0.01, eps=0.05, steps_per_frame=4, camera_distance=25`（`spiral` は 12）。`plummer` は今の `run_demo.py` と同じ `dt=1e-3, eps=2e-2, steps_per_frame=4, camera_distance=6`。`collapse` は `dt=2e-3, eps=5e-2`。

- [ ] **Step 1: 落ちるテストを書く**
  - `test_all_presets_small_n`：全配置 × `n ∈ {1024, 16384}`。全配列の長さがちょうど `n`、非有限なし、`group.max() < len(group_labels)`、スライダーのグループ番号が範囲内、重心と運動量が `1e-3` 未満。
  - `test_presets_deterministic`：同じ `(n, spread, vscale, seed)` で `np.array_equal`。種を変えると変わる。
  - `test_total_mass_independent_of_n`：全配置で N=1,024 と 16,384 の質量の合計が 1% 以内。
  - `test_spread_and_vscale`：`spread=2.0` で位置の二乗平均平方根が 2 倍、`vscale=0.5` で速度が半分。
  - `test_collision_orbit_is_parabolic`：2 つの銀河の重心を点とみなした軌道エネルギーが、ポテンシャルの大きさの 2% 未満。
  - `test_collision_reaches_pericenter`（GPU、N=16,384、`slow`）：2 つのバルジの重心の距離の最小値が `2 Rd`〜`8 Rd` に入る。
  - `test_preset_order`：`list(PRESETS) == ["collision", "spiral", "infall", "plummer", "collapse"]`。
- [ ] **Step 2:** 実行して失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** テストを通す。
- [ ] **Step 5:** `snapshot.py` に `pericenter`（最接近の直後）と `merged`（合体の後）を足す。進める歩数は、バルジの距離を追って決める（最小になった時点から周期の 1/4 後、2 回目の最接近から十分後）。画像を保存し、尾が伸びているかを自分で見て STATUS に書く。
- [ ] **Step 6:** コミット（`feat(nbody-gpu): add galaxy collision, spiral, infall and cluster presets`）。

---

## M4 ウィンドウとパネル

### Task 9: 遊びの状態（画面なし）

設計書 §6.3「やり直しの 3 つの動き」「重い設定のとき」、§6.7 の発散。

**Files:**
- Create: `nbody-gpu/src/viz/session.py`, `nbody-gpu/src/viz/params.py`
- Test: `nbody-gpu/tests/test_session.py`, `nbody-gpu/tests/test_params.py`

**Interfaces:**
- Consumes: `Simulation`（タスク 3）、`PRESETS`・`DEFAULT_PRESET`・`DEFAULT_N`・`InitialState`（タスク 8）。
- Produces:

```python
class Session:
    def __init__(self, preset_key: str = DEFAULT_PRESET, n: int = DEFAULT_N, seed: int = 0) -> None
    # 読み取り用の状態
    preset: Preset; state: InitialState; sim: Simulation
    n: int; seed: int
    paused: bool; direction: int          # +1 / -1
    dt: float; eps: float; G: float; damping: float; steps_per_frame: int
    spread: float; vscale: float
    mass_scales: list[float]              # preset.mass_sliders と同じ長さ
    diverged: bool
    last_steps: int                       # 直前の tick で実際に進めた歩数
    generation: int                       # 作り直すたびに 1 増える（描画側が色を送り直す合図）
    param_epoch: int                      # dt・eps・G・damping・質量の倍率・向きが変わるたびに 1 増える
    # 操作
    def tick(self, budget_s: float = 0.05) -> int
    def step_once(self) -> None
    def toggle_pause(self) -> None
    def reverse(self) -> None
    def reset(self) -> None
    def set_n(self, n: int) -> None
    def set_preset(self, key: str) -> None
    def set_seed(self, seed: int) -> None                  # 種を変えて作り直す（スライダーは保つ）
    def restore_defaults(self) -> None
    def set_param(self, name: str, value: float) -> None   # "dt" "eps" "G" "damping" "steps_per_frame" "spread" "vscale"
    def set_mass_scale(self, index: int, value: float) -> None
```

  - `tick`：一時停止中か発散中は 0 を返す。そうでなければ最大 `steps_per_frame` 歩進める。1 歩ごとに `cp.cuda.Stream.null.synchronize()` で同期して経過時間を測り、`budget_s` を超えたら打ち切る（最低 1 歩は進める）。最後に 1 回 `sim.is_finite()` を調べ、偽なら `diverged = True`、`paused = True`。
  - `sim.dt` は常に `direction * dt`。
  - グループごとの倍率は、そのグループに掛かるスライダーの値の積。
  - `reset` と `set_n`：同じ配置・同じ種で作り直す。スライダーの値（`dt`〜`vscale`、`mass_scales`）は保つ。`sim.t = 0`、`direction = +1`、`diverged = False`、`paused` は保つ（発散で止まっていた場合は、発散の前の値に戻す）。
  - `set_preset`：全部のスライダーを新しい配置の既定値にする（`G=1, damping=1, spread=1, vscale=1`、`mass_scales` は全部 1）。`n` と `seed` は保つ。
  - `restore_defaults`：作り直さずにスライダーを既定値に戻す。
  - 作り直しのとき、古い `Simulation` と配列への参照を捨ててから `cp.get_default_memory_pool().free_all_blocks()` を呼ぶ。

```python
@dataclass(frozen=True)
class ParamSpec:
    name: str; label: str
    lo: float; hi: float
    scale: Literal["log", "linear", "int"]
    live: bool                 # False はリセットで反映
SLIDER_STEPS = 1000
def param_specs(preset: Preset) -> list[ParamSpec]
def to_slider(value: float, spec: ParamSpec) -> int        # 0..SLIDER_STEPS
def from_slider(position: int, spec: ParamSpec) -> float
```

  - `param_specs` の範囲は設計書 §6.3 の表：`dt` と `eps` は配置の既定値の 1/10〜10 倍（対数）、`steps_per_frame` は 1〜32（整数）、`G` は 0〜4、`damping` は 0.9〜1.0、`spread` と `vscale` は 0.25〜4（対数、`live=False`）。質量の倍率（0〜10、線形）はパネルが `preset.mass_sliders` から別に作る。

- [ ] **Step 1: 落ちるテストを書く**（N=1,024、配置は `plummer` を主に使う）
  - `test_pause_stops_time`、`test_step_once_advances_exactly_one`（`sim.t` が `dt` だけ増える）。
  - `test_reverse_flips_sign`：`reverse()` 後の `tick` で `sim.t` が減る。
  - `test_reset_keeps_sliders_and_restores_state`：`dt` と質量の倍率を変えて進め、`reset()`。位置が作り直した初期状態と一致、`dt` と倍率は変えた値のまま、`sim.t == 0`、`direction == 1`。
  - `test_set_preset_resets_sliders`、`test_restore_defaults_does_not_rebuild`（`generation` が変わらない）。
  - `test_set_n_changes_length_and_generation`、`test_set_seed_changes_state_keeps_sliders`。
  - `test_param_epoch_increments`：`set_param("dt", …)`・`set_mass_scale`・`reverse` で増え、`toggle_pause` と `tick` では増えない。
  - `test_overlapping_sliders_multiply`（`collision`）：暗黒物質=2、銀河A=3 → グループ 2（Aハロー）の質量が 6 倍、グループ 5 は 2 倍、グループ 0 は 3 倍。
  - `test_tick_respects_budget`：`steps_per_frame=32`、`budget_s=0.0` → 戻り値が 1。
  - `test_nan_auto_pauses_and_reset_recovers`：`session.sim.pos[0, 0] = cp.nan` → `tick()` 後に `diverged and paused`、次の `tick()` は 0。`reset()` 後は `diverged` が偽で、`tick()` が進む。
  - `test_repeated_rebuild_memory_bounded`：`set_n` を 1,024 と 16,384 の間で 20 往復。`cp.get_default_memory_pool().used_bytes()` が 1 往復目の後の値の 1.5 倍を超えない。
  - `test_slider_roundtrip`：全 `ParamSpec` で `from_slider(to_slider(v))` が `v` と 1% 以内（整数は一致）、端の位置が `lo`・`hi` に一致。`G` の位置 0 がちょうど 0.0。
- [ ] **Step 2:** 実行して失敗を確かめる。
- [ ] **Step 3:** 実装する。`session.py` と `params.py` は `vispy` も `PyQt6` も import しない。
- [ ] **Step 4:** テストを通す。タスク 7 の `test_viz_session_import_is_headless` に `import viz.session, viz.params` を足し、通ることを確かめる。
- [ ] **Step 5:** コミット（`feat(nbody-gpu): add headless play session and parameter specs`）。

### Task 10: ウィンドウ、パネル、入口

設計書 §6.1。

**Files:**
- Create: `nbody-gpu/src/viz/galaxy_canvas.py`, `nbody-gpu/src/viz/panel.py`, `nbody-gpu/src/viz/window.py`, `nbody-gpu/scripts/play.py`
- Test: `nbody-gpu/tests/test_window_gui.py`（`gui` の印）

**Interfaces:**
- Consumes: `Session`、`param_specs`・`to_slider`・`from_slider`、`Galaxy`（タスク 7）。
- Produces:
  - `GalaxyCanvas(session: Session, max_frames: int | None = None)`：`scene.SceneCanvas` を持つ。属性 `canvas`、`view`、`galaxy`。メソッド `frame() -> None`（`session.tick()` → 位置を送る → `generation` が変わっていたら色と明るさを送り直す → HUD を更新）、`native`（Qt に埋め込むウィジェット）。`max_frames` に達したらアプリを終了する（テストと計測用）。
  - HUD の文字列：`N=… t=… FPS=… dt=… 歩/フレーム=<実際>/<設定> [周回|飛行]`。発散中は「計算が発散しました。リセットしてください」を出す。
  - エネルギーの表示は `session.n <= 8192` のときだけ、60 フレームに 1 回（今の `NBodyCanvas` と同じ）。
    基準の値は `session.generation` か `session.param_epoch` が変わったら取り直す（設計書 §6.3）。
  - `ControlPanel(session: Session, parent=None)`（`QWidget`）：設計書 §6.1 の並び。メソッド `refresh() -> None`（`session` から全部の値と、配置ごとの質量のスライダーを作り直す）。シグナル `rebuilt`（配置・N・リセットで作り直した後に出す）。
  - `PlayWindow(session: Session, max_frames: int | None = None)`（`QMainWindow`）：左に `GalaxyCanvas.native`、右に `QDockWidget` に入れた `ControlPanel`。
  - `scripts/play.py [--preset KEY] [-n N] [--seed S] [--frames K]`。

- 規則：
  - スライダーは `valueChanged` で `session` の値を書き換えるだけにする（計算はしない）。重い仕事は次の `frame()` で 1 回だけ起きる。
  - `live=False` の項目は「リセットで反映」の見出しの下に置く。
  - 粒子数は `N_CHOICES` のコンボボックス。選ぶと `session.set_n` を呼び、`rebuilt` を出す。
  - ボタン：［再生/停止］［1歩］［逆再生］［リセット］［既定値に戻す］（`restore_defaults` の後に `refresh`）［別の乱数で作り直す］（`set_seed(session.seed + 1)`）。
  - 各スライダーの右に現在値を出す（対数の項目は有効数字 2 桁の指数表記）。
  - パネルの中のウィジェットは全部 `Qt.FocusPolicy.NoFocus` にする（キーを 3D ビューに届かせるため。Review Focus 4）。

- [ ] **Step 1: 落ちるテストを書く**（`gui`。`PlayWindow(Session("plummer", 1024), max_frames=…)` を作る）
  - `test_window_runs_frames`：30 フレーム回して例外なく終了し、`session.sim.t > 0`。
  - `test_slider_changes_session`：`dt` のスライダーを端へ動かすと `session.dt` が `ParamSpec.hi` と 1% 以内。
  - `test_preset_switch_rebuilds_mass_sliders`：配置を `collision` に変えると質量のスライダーが 4 本、`plummer` に戻すと 1 本。
  - `test_n_combo_rebuilds`：N を 4,096 に変えて 5 フレーム回しても落ちず、`session.n == 4096`。
  - `test_pause_button_and_step_button`、`test_restore_defaults_button_refreshes_sliders`。
  - `test_energy_baseline_resets_on_param_change`：N=1,024 で `dt` を変えた次のエネルギー表示の `ΔE/E` が 0 から始まる。
- [ ] **Step 2:** `NBODY_GUI_TESTS=1 $PY -m pytest tests/test_window_gui.py -q` → 失敗を確かめる（ユーザーに一言伝えてから）。
- [ ] **Step 3:** 実装する。`vispy.app.use_app("pyqt6")` を `QApplication` を作る前に呼ぶ。フレームのタイマーは `QTimer(0)`（タスク 1 の計測で垂直同期が律速と分かっていれば、その結論に合わせる）。
- [ ] **Step 4:** GUI のテストを通す。`$PY -m pytest tests -q`（GUI なし）も通す。
- [ ] **Step 5:** `$PY scripts/play.py --frames 600` を起動し、スライダーが次のフレームから効くことを目で 1 回確かめる。気づいた点を STATUS の「手で確かめる一覧」に書く。
- [ ] **Step 6:** コミット（`feat(nbody-gpu): add Qt play window with live parameter panel`）。

---

## M5 カメラ

### Task 11: 周回と飛行、キー、鑑賞モード

設計書 §6.2、§6.6「眺めるための操作」。

**Files:**
- Create: `nbody-gpu/src/viz/camera.py`
- Modify: `nbody-gpu/src/viz/galaxy_canvas.py`, `nbody-gpu/src/viz/window.py`
- Test: `nbody-gpu/tests/test_camera.py`（画面なしの部分）、`nbody-gpu/tests/test_window_gui.py`（追加、`gui`）

**Interfaces:**
- Produces:
  - `class CameraRig`：`__init__(self, view, distance: float)`、`mode: Literal["orbit", "fly"]`、`toggle_mode() -> None`、`reset_view(distance: float) -> None`、`update(dt_s: float) -> None`（毎フレーム呼ぶ。なめらかな減速と自動の回転を進める）、`cinematic: bool`（真のとき、周回のカメラがゆっくり自動で回る。角速度は 1 周 90 秒）。
  - 画面なしで試せる純粋な関数：`fly_pose_from_orbit(center, distance, rotation) -> tuple[np.ndarray, Quaternion]` と `orbit_pose_from_fly(position, rotation, distance) -> tuple[np.ndarray, Quaternion]`（切り替えで視点が飛ばないための換算）、`ease(current: float, target: float, dt_s: float, half_life_s: float = 0.15) -> float`。

- キー（`PlayWindow` が受ける。飛行中に `FlyCamera` が使うキー W/A/S/D/F/C/I/J/K/L/Q/E/Space/矢印とは重ねない）：

| キー | 動き |
|---|---|
| Tab | 周回 ⇔ 飛行 |
| P | 再生 / 停止 |
| N | 1 歩進める |
| B | 逆再生の切り替え |
| R | 視点を配置の既定に戻す |
| Backspace | リセット |
| 1〜5 | 配置を選ぶ |
| H | パネルと HUD を隠す / 出す |
| V | 鑑賞モード（パネルと HUD を隠し、自動で回る。何かキーを押すかマウスを押すと解除） |
| F12 | 画像を保存（実装はタスク 13） |
| Esc | 鑑賞モードの解除。それ以外では何もしない（VisPy の既定の「Esc で閉じる」を切る） |

- `ControlPanel.rebuilt` を受けたとき、配置が変わっていたら `reset_view(preset.camera_distance)` を呼ぶ（リセットと N の変更では視点を保つ）。
- 飛行の速さは `preset.camera_distance` に比例させる（1 秒で `camera_distance / 4` 進むあたりを出発点に、触って調整）。

- [ ] **Step 1: 落ちるテストを書く**
  - `test_orbit_fly_roundtrip`：`orbit_pose_from_fly(*fly_pose_from_orbit(c, d, q), d)` が元の `(c, q)` と `1e-5` で一致。
  - `test_fly_pose_looks_at_center`：換算した位置から中心への向きが、カメラの前方と一致。
  - `test_ease_converges`：`half_life_s` 後に差が半分（±1%）。`dt_s` を 2 分割して 2 回呼んでも同じ結果（フレームレートによらない）。
  - `gui`：`test_tab_toggles_camera_class`（`ArcballCamera` ⇔ `FlyCamera`）、`test_key_p_toggles_pause`、`test_number_key_selects_preset`、`test_keys_reach_view_after_slider_click`（スライダーをクリックした後に P を送ると `session.paused` が変わる）、`test_cinematic_hides_panel_and_any_key_exits`。
- [ ] **Step 2:** 実行して失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** テストを通す。
- [ ] **Step 5:** `scripts/play.py --preset spiral` で、飛行に切り替えて円盤を通り抜けられることを 1 回確かめる（ユーザーに一言伝えてから）。`snapshot.py` に `inside`（銀河の中を飛んでいる途中の視点）を足す。
- [ ] **Step 6:** コミット（`feat(nbody-gpu): add orbit/fly camera rig, key bindings and cinematic mode`）。

---

## M6 写真の見た目

### Task 12: 式の基準実装と、粒子の混み具合

設計書 §6.6「描画の段」の 3・4・6。

**Files:**
- Create: `nbody-gpu/src/viz/photo_math.py`, `nbody-gpu/src/nbody/density.py`
- Test: `nbody-gpu/tests/test_photo_math.py`, `nbody-gpu/tests/test_density.py`

**Interfaces:**
- Produces（`photo_math.py`、NumPy だけ。シェーダーはこの式と一致させる）:
  - `EXTINCTION_RGB = (1.0, 1.33, 1.76)`（赤を 1 とした減光の比。青ほど強い）
  - `extinction(emission: np.ndarray, tau: np.ndarray, strength: float) -> np.ndarray`：`emission * exp(-strength * tau[..., None] * EXTINCTION_RGB)`
  - `tonemap(hdr: np.ndarray, exposure: float) -> np.ndarray`：`(1 - exp(-exposure * hdr)) ** (1 / 2.2)`、結果は 0〜1
  - `bloom_weight(hdr: np.ndarray, threshold: float) -> np.ndarray`：輝度（`0.2126 R + 0.7152 G + 0.0722 B`）が `threshold` を超えた分だけを残す。`hdr * max(L - threshold, 0) / max(L, 1e-6)`
- Produces（`density.py`）:
  - `local_count(pos: cp.ndarray, sel: cp.ndarray, cell: float) -> cp.ndarray`：`sel`（`(N,)` bool）で選んだ粒子について、同じ立方体の升（一辺 `cell`）に入っている選ばれた粒子の数を返す（`(n_sel,)` float32）。範囲を決めず、升の整数座標を 1 つの int64 にまとめて `cp.unique(return_inverse=True, return_counts=True)` で数える。
  - `sf_brightness(count: cp.ndarray, reference: float, exponent: float = 1.5, max_boost: float = 8.0) -> cp.ndarray`：`clip((count / reference) ** exponent, 0, max_boost)`。`reference` は作り直した直後の `count` の中央値。

- [ ] **Step 1: 落ちるテストを書く**
  - `test_no_dust_no_extinction`（`tau=0` で入力と一致）、`test_extinction_reddens`（白い光で `tau=1, strength=1` → `R > G > B`、値は式どおり）、`test_extinction_monotone_in_strength`。
  - `test_tonemap_range_and_monotone`（0 → 0、大きい値 → 1 に近づく、露出を上げると明るくなる）、`test_tonemap_preserves_gradient_in_core`：HDR の値 5 と 50 が、`exposure=0.2` で 0.02 以上違う値になる（中心が白い円に潰れないことの式での確認）。
  - `test_bloom_weight_zero_below_threshold`。
  - `test_local_count_known_grid`：升の中心に 3 個、別の升に 1 個、選ばれていない粒子を同じ升に 5 個 → `[3, 3, 3, 1]`。負の座標でも正しい。
  - `test_sf_brightness_reference_is_one`、`test_sf_brightness_clipped`。
- [ ] **Step 2:** 実行して失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** テストを通す。
- [ ] **Step 5:** コミット（`feat(nbody-gpu): add photographic reference math and tracer density`）。

### Task 13: 描画の段の本実装、見た目のスライダー、画像の保存

設計書 §6.6。タスク 2（G0）の決定（`hdr`・`mechanism`・`render_scale`）に従う。

**Files:**
- Create: `nbody-gpu/src/viz/postprocess.py`
- Modify: `nbody-gpu/src/viz/galaxy_visual.py`, `nbody-gpu/src/viz/galaxy_canvas.py`, `nbody-gpu/src/viz/panel.py`, `nbody-gpu/src/viz/window.py`, `nbody-gpu/scripts/snapshot.py`
- Test: `nbody-gpu/tests/test_postprocess_gui.py`（`gui`）

**Interfaces:**
- Consumes: `photo_math`、`local_count`・`sf_brightness`、`InitialState.kind`、`Session.generation`。
- Produces:
  - `@dataclass class LookSettings`：`exposure: float = 1.0`、`bloom: float = 0.6`、`dust: float = 1.0`、`star_formation: float = 1.0`、`background: bool = True`、`show_dark_matter: bool = False`、`mode: Literal["photo", "speed"] = "photo"`。`GalaxyCanvas.look` に置く。
  - `class PhotoPipeline`：`__init__(self, canvas, size: tuple[int, int], hdr: bool, render_scale: float)`、`resize(size) -> None`、`render(draw_stars: Callable[[], None], draw_dust: Callable[[], None], look: LookSettings) -> None`、`read_pixels() -> np.ndarray`（`(H, W, 3)` uint8、画面に出たものと同じ）。
  - `GalaxyCanvas.save_image(path: Path | None = None) -> Path`（既定は `$NBODY_DATA_DIR/snapshots/play_<YYYYmmdd_HHMMSS>.png`。フォルダーが無ければ作る。失敗したら例外を投げず、HUD に理由を出して `None` を返す）。
  - パネルに「見た目」の節：露出（0.1〜10、対数）、にじみ（0〜2）、塵の濃さ（0〜4）、星形成域の明るさ（0〜4）、色（写真 / 速さ）、背景の星、暗黒物質、［画像を保存］、［鑑賞モード］。

- 段の内容（式は `photo_math` と一致させる）：
  1. 星（バルジ、円盤、星形成域、チェックがあればハロー）を、`色 × 明るさ` の加算で HDR の描画先に描く。
  2. 塵の粒子を、やわらかい大きめの点として 1 チャンネルの描画先に加算で描く（`tau`）。
  3. 合成：`extinction(星, tau, look.dust)`。
  4. 星形成域の明るさは、10 フレームに 1 回 `local_count`（`sel` は塵＋星形成域、`cell = 0.25 × Rd`）と `sf_brightness` で更新し、`look.star_formation` を掛ける。銀河でない配置（見た目用の粒子が 0 個）では何もしない。
  5. にじみ：`bloom_weight`（しきい値 1.0）→ 半分ずつ 4 段に縮めてぼかす → `look.bloom` を掛けて足す。
  6. `tonemap(…, look.exposure)` で画面へ。
  7. 背景の星：作り直しによらず固定の種で、大きな球面上に 4,000 点。塵の減光は受けない。
- `mode="speed"` のときは段 2〜4 を飛ばし、速さで色を付ける（色の範囲は `generation` が変わるたびに 5〜99 パーセンタイルで取り直す）。
- 描画先の大きさは `画面の大きさ × render_scale`。幅か高さが 0 のときは `render` が何もしない。

- [ ] **Step 1: 落ちるテストを書く**（`gui`。64×64 の小さい画面、点は数個）
  - `test_pipeline_matches_reference_no_dust`：画面の中央に明るさの分かっている星 1 個、塵なし、にじみ 0。中央の画素が `tonemap` の値と ±2/255 で一致。
  - `test_dust_darkens_and_reddens`：同じ星の前に塵を置く。中央の画素が暗くなり、`R/B` の比が上がる。`look.dust=0` で塵なしと一致。
  - `test_exposure_brightens`、`test_bloom_spreads_light`（にじみを上げると、星から 8 画素離れた画素が明るくなる）。
  - `test_core_not_clipped`：同じ場所に星を 200 個重ねても、中心と 3 画素外側の画素の値が違う（白い円に潰れない）。`hdr=false` の代替を採った場合は、この項目を STATUS に「未達」と書く。
  - `test_resize_to_zero`：`resize((0, 0))` の後に `render` を呼んでも例外が出ない。元の大きさに戻すと描ける。
  - `test_save_image_creates_file_and_dir`、`test_save_image_unwritable_reports`（書けない場所を渡すと `None` が返り、HUD に理由が出る）。
  - `test_speed_mode_range_refreshes_on_rebuild`。
- [ ] **Step 2:** 実行して失敗を確かめる（ユーザーに一言伝えてから）。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** GUI のテストと、GUI なしの全テストを通す。
- [ ] **Step 5:** `snapshot.py` を `PhotoPipeline` 経由に切り替え、`read_pixels` で保存する。
- [ ] **Step 6:** コミット（`feat(nbody-gpu): add HDR photographic pipeline with dust, bloom and tone mapping`）。

### Task 14: 5 場面の確認と性能 — 関門 G3

**Files:**
- Modify: `nbody-gpu/scripts/measure_fps.py`（`--play` で `PlayWindow` を測る。`--preset`、`--scene inside` を受ける）、`nbody-gpu/docs/STATUS.md`

- [ ] **Step 1:** `snapshot.py` を 5 場面（`face`, `edge`, `pericenter`, `merged`, `inside`）で実行する（`DEFAULT_N`、ユーザーに一言伝えてから）。
- [ ] **Step 2:** `measure_fps.py --play` で測る：(a) `collision`・`DEFAULT_N`・既定の速さ、(b) `collision`・`MAX_N`・1 歩/フレーム、(c) `spiral`・`DEFAULT_N`・`inside` の視点。目安は (a) と (c) が 30 FPS 以上、(b) が 10 FPS 以上。届かなければ、点の大きさの上限、`render_scale`、にじみの段数の順に調整し、変えた値を STATUS に書く。
- [ ] **Step 3（関門 G3）:** 5 枚の場所と計測結果をユーザーに伝え、可否を聞く。手本は M51（正面）、NGC 891（真横）、アンテナ銀河（衝突）。直す点が出たら、該当のタスク（7・12・13）の範囲で直してこのタスクをやり直す。
- [ ] **Step 4:** 結果を STATUS に書いてコミット（`docs(nbody-gpu): record look review and performance`）。

---

## M7 仕上げ

### Task 15: 文書、手で確かめる一覧、全体の確認

**Files:**
- Modify: `nbody-gpu/README.md`, `nbody-gpu/AGENTS.md`, `nbody-gpu/docs/STATUS.md`、ルートの `README.md`（nbody-gpu の行の説明が古くなっていれば 1 行直す）

- [ ] **Step 1:** README に「遊ぶ」節を足す：起動の方法（`uv run --no-sync python scripts/play.py`）、配置の一覧、キーの表、スライダーの意味、粒子数の上限と計測値、画像の保存先。物理の注意も書く：粒子 1 個は星 1 個ではない、塵と星形成域は重力だけで動く見た目用の粒子で本物のガスとは違う、参照した文献。
- [ ] **Step 2:** `AGENTS.md` の Layout を新しいファイルに合わせ、「GUI のテストは `NBODY_GUI_TESTS=1`」「worktree では `PYTHONPATH` を付ける」を足す。
- [ ] **Step 3:** STATUS の「手で確かめる一覧」を埋める（設計書 §7：全スライダー、全配置、N の切り替え、カメラの切り替え、逆再生、やり直しの 3 つの動き、渦状腕が見えるか、衝突で尾が伸びるか、画像の保存、鑑賞モード）。作り手が自分で確かめられる項目は確かめて印を付け、残りをユーザーに渡す。
- [ ] **Step 4:** 全体の確認。期待する結果を STATUS に実測で書く。

```bash
$PY -m pytest tests -q                      # 既存 21 本＋新規が全部通る
NBODY_GUI_TESTS=1 $PY -m pytest tests -q    # GUI を含めて全部通る
cd $WT && /home/kazumasa/projects/.venv/bin/ruff check nbody-gpu && /home/kazumasa/projects/.venv/bin/ruff format --check nbody-gpu
$PY scripts/run_demo.py -n 2048             # 今までどおり起動する（q で閉じる）
```

- [ ] **Step 5:** 設計書 §3.2「失敗とみなすこと」を 1 行ずつ読み、どれにも当たらないことを STATUS に書く（当たるものがあれば直す）。
- [ ] **Step 6:** コミット（`docs(nbody-gpu): document the galaxy playground`）。main への統合の方法は、`superpowers:finishing-a-development-branch` でユーザーに聞く。push はしない。
