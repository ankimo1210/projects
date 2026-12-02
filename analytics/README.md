# analytics — 体験型インタラクティブ教科書シリーズ

数学・機械学習のトピックを「直感 → 図 → 最小限の数式 → 実装 → 実験 → 演習」の順で
学ぶ、Jupyter Book と独立 Web アプリによる教科書群。共通の流儀で揃えており、多くは uv workspace メンバー
(`differential_equation` は `ode-book` / `pde-book` の2サブパッケージがメンバー、`report` のみ
メンバー外)。

- 本文は日本語、コード・コメント・識別子は英語、**LaTeX 内に日本語を入れない**
- 乱数は seed 固定で再現可能・**実行時の外部ダウンロード依存なし**（合成fixtureまたは出所・hash付き同梱snapshot）
- Notebook は出力込みでコミット / 図ヘルパは純関数でテスト付き
- 可視化はライブカーネル不要の **クライアントサイド Plotly**(静的 HTML でも動くスライダー)

## 教材

| ディレクトリ | 内容 | Notebook |
|---|---|---|
| [`linear_algebra/`](linear_algebra/) | 線形代数の風景 — 空間・情報・変換の言語 | 13 |
| [`neural_net/`](neural_net/) | ニューラルネットの中身 — 関数近似から Transformer まで | 14 |
| [`bayesian/`](bayesian/) | ベイズ推定の体験 — 信念の更新装置としての統計 | 14 |
| [`fourier/`](fourier/) | フーリエ解析の風景 — 波・周波数・分解の言語 | 10 |
| [`laplace/`](laplace/) | ラプラス変換の風景 — 時間・複素周波数・システムの言語 | 12 |
| [`differential_equation/`](differential_equation/) | 微分方程式 — ODE / PDE の2分冊 + SDE インタラクティブ教科書（経路・分布、基本過程、生成作用素、後退方程式、Feynman–Kac、初到達を数値実験で学ぶ） | 21 (ODE 10 / PDE 11) + SDE 47章 |
| [`machine_learning/`](machine_learning/) | 機械学習の実践 — 正しく定式化し、検証し、解釈する | 14 |
| [`statistics/`](statistics/) | 統計的推測の風景 — 不確実性を測り、判断する言語（確率論 + 頻度論 + ベイズへの橋渡し。演習 54 問の解答つき） | 14 |
| [`quant_research/`](quant_research/) | Quant Research / Data Science — 原典60週を座学44週へ再定義した実践教科書（Stage 1–2E / B1–B11を実装） | 66 |

> Notebook 数は時点の目安(各教材は随時加筆)。

## ポータル

[Zeta Atlas — リーマンゼータ関数の可視化](zeta-atlas/index.html) では、格子が曲線に写る過程をブラウザーで再生できます。解析接続、級数の収束域、臨界帯と零点、角度の保存、導関数を前後比較できます。[操作と計算法](zeta-atlas/README.md)

数学の意味から学び直すための [数学の見方 — 入門から微積分・確率・離散数学・複素解析・最適化へ](math_foundations/README.md) を追加しています。ブラウザで読むHTMLを主画面にし、入門8章・微積分Ⅰ11章・線形代数への橋4章・線形代数本編10章・微分積分Ⅱ8章・確率の基礎10章・離散数学10章・複素解析入門・ベクトル解析・数値解析・最適化各10章（全101章）を、操作できる図と短い証明、コラム、演習でたどります。入口は `python3 analytics/math_foundations/build.py`（リポジトリルートから）で生成する `math_foundations/site/index.html` です。

| ディレクトリ | 内容 |
|---|---|
| [`report/`](report/) | **統合インタラクティブ HTML ポータル**。線形代数・NN・ベイズ・ラプラス・機械学習・統計の代表可視化をギャラリーに束ね、フーリエ・微分方程式(ODE/PDE)・Quant Research へもカード+教科書リンクで導線化。横断キャップストーンは 5 書の数値一致をテストで保証。オフライン自己完結。`make report` で生成。**SDE 本だけは静的 index.html を持たない(Next.js のサーバレンダリング)ため導線に載せていない** |

## ビルド

リポジトリ root から:

```bash
make books     # 各 Jupyter Book をビルド(<book>/book/_build/html/)
make report    # 統合ポータルをビルド(analytics/report/site/index.html、オフライン動作)
```

個別ビルド: `uv run jupyter-book build analytics/<book>/book/`
(`differential_equation` は `ode-book/` / `pde-book/`)。
`book/_build/` と `report/site/` はビルド成果物(gitignore)。

SDE 教材は独立 Web アプリとしてビルドする:

```bash
cd analytics/differential_equation/sde-book
npm ci && npm run build
```

## テスト

各教材の図・数値ヘルパには `tests/` がある。root から:

```bash
uv run pytest analytics/<book>/tests -q
```
