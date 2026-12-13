# 広域地図の観測データ

太陽を原点にし、赤道座標（J2000）の赤経・赤緯と距離から天体の三次元位置を求める。観測点は以下のカタログを2026年12月8日に抽出したもの。ブラウザは同梱した数値だけを読み込む。恒星の単位は光年、銀河とクエーサーの単位は百万光年。

| 画面の点 | 同梱数 | 抽出条件と距離 |
| --- | ---: | --- |
| 恒星 | 1,400 | Hipparcos。可視等級7以下、年周視差2ミリ秒角以上、視差と標準誤差の比5以上。距離［光年］は 3261.56378 ÷ 視差［ミリ秒角］。条件を満たす40光年以内の90件をすべて含む。[ESA Hipparcos, VizieR I/239/hip_main](https://vizier.cfa.harvard.edu/viz-bin/VizieR?-source=I/239/hip_main) |
| 銀河 | 2,304 | 2MASS Redshift Survey（2MRS）。カタログの視線速度が 1,500〜24,000 km/s の範囲。速度を 70 km/s/Mpc で割り、百万光年へ換算した近似距離。固有速度の影響は近傍ほど大きい。[Huchra et al. 2012, VizieR J/ApJS/199/26/table3](https://vizier.cfa.harvard.edu/viz-bin/VizieR?-source=J/ApJS/199/26/table3) |
| クエーサー | 1,024 | SDSS DR16Q。QSO フラグが1、分光ファイバー番号1〜6、赤方偏移 0.05〜6.5 の範囲から抽出。赤方偏移を現在の共動距離に換算する。[SDSS DR16Q](https://www.sdss4.org/dr17/algorithms/qso_catalog/) · [Lyke et al. 2020, VizieR VII/289/dr16q](https://vizier.cfa.harvard.edu/viz-bin/VizieR?-source=VII/289/dr16q) |

40光年以内の恒星を除き、各表の対象ID（HIP、2MASSのID、SDSS名）の先頭に `solar-atlas-v1:` を付け、SHA-256の昇順で必要数を選んだ。取得順に依存しない。縮小や拡大で見える点の数は変わる。明るさの選別、銀河面の遮蔽、SDSSの観測範囲が分布に現れる。点が少ない領域にも天体は存在する。

クエーサーの距離は、平坦な宇宙を仮定してハッブル定数 70 km/s/Mpc、物質密度パラメーター 0.3、宇宙定数の密度パラメーター 0.7 を使い、視線方向の共動距離を数値積分した。1 Mpc は約326.16万光年。カタログ中の遠方天体が放った光は過去のもの。[Hogg, Distance measures in cosmology](https://arxiv.org/abs/astro-ph/9905116)

## 名前付き天体

15か所の目印には別途、SIMBADの赤道座標を使用した。プロキシマ・ケンタウリ、バーナード星、シリウス、ベガ、プレアデス星団の距離はSIMBADの視差から換算。他の目印は以下の概数を採用した。おとめ座銀河団の目印は中心部の銀河M87に置いた。[CDS SIMBAD](https://simbad.cfa.harvard.edu/simbad/)

- 野鴨星団は6,200光年、ヘルクレス座球状星団は2万5,000光年。[NASA M11](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-messier-catalog/messier-11/) · [NASA M13](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-messier-catalog/messier-13/)
- 大マゼラン雲は16万3,000光年、小マゼラン雲は19万6,000光年、M87は5,480万光年。[NASA Ames](https://www.nasa.gov/space-science-and-astrobiology-at-ames/interesting-fact-of-the-month-current/interesting-fact-of-the-month-2019/)
- アンドロメダ銀河は250万光年、さんかく座銀河は300万光年。[NASA M31](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-messier-catalog/messier-31/) · [NASA M33](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-messier-catalog/messier-33/)
- ケンタウルス座Aは1,100万光年、M81は1,160万光年、かみのけ座銀河団は3億光年。[NASA Caldwell 77](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-caldwell-catalog/caldwell-77/) · [NASA M81](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-messier-catalog/messier-81/) · [NASA かみのけ座銀河団](https://science.nasa.gov/asset/hubble/coma-cluster-full-mosaic/)

## 模式表示

オールトの雲は存在が推定されており、画面の粒は想定される領域の広がりを表す。天の川の渦巻きや、最も広い視野の球面も模式図。球面には、地球から今日観測できる範囲の目安として、半径約465億光年という参考値を採用した。宇宙全体の大きさは分かっていない。[NASA Oort Cloud](https://science.nasa.gov/solar-system/oort-cloud/) · [ベルリン・フンボルト大学の宇宙論講義](https://people.physik.hu-berlin.de/~fjeger/Cosmolect1-12.pdf#page=28) · [Open University, The observable universe](https://www.open.edu/openlearn/mod/oucontent/view.php?id=140372&section=_unit5.4)
