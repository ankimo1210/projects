# 花吹雪

ドームの客席から、舞台の前縁、花道の中央、先端の送風口で花吹雪が重なる様子を試せるローカルシミュレーターです。[index.html](index.html) をブラウザーで開くと、花びらが舞った状態から始まります。サーバーやインストールは不要です。

## 操作

| 操作 | 効果 |
|---|---|
| ステージ前 | 舞台前縁の5か所から、花びらを客席側へ扇状に放出します。 |
| 送風口 | 花道先端で足元の花びらを巻き上げます。他の放出口から流れてきた花びらも、近づくと同じ風に乗ります。 |
| 中央の放出口 | 初期位置は花道の中ほどです。「中央の放出位置」で舞台側から先端まで移せます。 |
| 花びらの量・送風の強さ | 稼働中の発生源から新しく出る枚数と、送風口が作る上昇流の強さを調整します。 |
| 一斉に舞わせる（B） | 有効な発生源からまとまった花びらを足します。一時停止中は再生も始まります。 |
| 再生・一時停止（Space）／最初から再生 | 同じ瞬間で動きを止めるか、設定を保ったまま花びらのない舞台からやり直せます。 |
| 客席ビュー・配置図 | 同じ花びらを客席から、または真上から確認できます。「発生位置」で目印を切り替えられます。 |

放出口を切っても空中の花びらはそのまま漂い、やがて落ちます。OS の「視差効果を減らす」などの設定が有効な場合は静止状態で開きます。

## 実装と確認

発生位置、速度、空気抵抗、重力、空気の揺らぎを3次元の座標で更新し、Canvas に描画します。送風口の近くでは回転と上昇が重なり、その上では流れが広がります。舞台寸法と風量は演出の見え方を試すための相対設定です。客席ビューの背景は組み込みの画像生成ツールで制作した静止画で、舞う花びらはすべて実行時に描いています。

このディレクトリで `node --test` を実行すると、発生源の独立性、旋回と巻き上げ、位置変更、停止と上限を確認できます。`node standalone.mjs` は、画像とコードをまとめた [花吹雪.html](../_data/stage-petal-sim/花吹雪.html) を生成します。別の端末にコピーするときはこの1ファイルで動作します。

<details>
<summary>背景画像の生成指示（arena.webp）</summary>

Create a cinematic wide 16:9 realistic concert photograph, a clean background plate for a Japanese dome concert stage petal simulation, from elevated arena seats several rows up and to the left, looking obliquely across the runway toward the main stage. The right half at medium distance holds an expansive angular multi-panel LED stage set with a gorgeous luminous blush-pink cherry blossom tree rooted on-screen against soft lilac and peach, fine branches visible, screen artwork only. Main stage front edge is about two thirds down the composition, extending from just left of center toward the far right; a narrow straight stage runway with two thin pink-lit edges projects diagonally toward a broad low satellite platform in the lower-left, ending roughly one fifth from the left, four fifths down. Crowd silhouettes, small diffuse pink audience penlights low down. A few tiny indistinct performers for scale, no recognizable people. Matte dark indigo domed ceiling with curved ribs above, concert truss lights confined to high background, theatrical violet haze and gentle magenta and cool white beams, cinematic contrast with deep navy shadows and restrained highlight bloom. Middle band of open darker air above the runway for compositing small airborne particles. Wide photographic lens, crisp architecture, fine editorial live music photograph, immersive, no camera frame or graphics. The air is completely clear of petals, confetti, floating specks and sparkles. No lettering, no logos, no signage, no watermarks, no giant foreground tower blocking the view. Landscape.

</details>
