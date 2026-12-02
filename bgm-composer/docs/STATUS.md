# BGM作曲CLIの進捗

2026-11-24。日本語の一文から90秒の歌なしカフェBGMを実機で生成した。初回の試聴で「悪くないけどジャズっぽくない」という感想があり、スウィングを狙った2曲を追加した。ピアノトリオについては、さらに実演30秒の有無だけを変えた2つの音源を聴き比べられる。[30秒の比較音源](../../_data/bgm-composer/2026-11-24-rainy-cafe-reference/compare-30s.mp3)・[初回のMP3](../../_data/bgm-composer/2026-11-24-rainy-cafe-baseline/rainy-cafe.mp3)

| 工程 | 状態 |
|---|---|
| 手元のGPUで90秒の音源を作る | 完了。標準Turbo、シード20261124、1回目の出力。 |
| 日本語の指示からWAVと生成条件を保存する | 試作済み。入力範囲、空の指示、不正なシード、既存ファイルの保護を確認した。 |
| カフェBGMとしての試聴 | ピアノトリオの比較試聴が完了。実演30秒を参照したBへの感想は「おー格段に良くなった」。今後のカフェジャズの比較には、このBを使う。 |
| 他の用途・尺の評価 | ゲーム探索・ナレーション用途と60・120秒を含む受入試験は今後の工程。途中の展開に関する細かな指定はその後に扱う。 |

## 実演を参照したピアノトリオの比較

「アフターアワーズ・トリオ」の文章、シード642811、モデル、8ステップ、90秒を固定した。Aは前回のピアノトリオ。BはJazzSAMBAの同時録音「Bye Bye Blackbird」の2分20秒から2分50秒を音色の見本に渡した。公開の演奏記録でピアノはJacob Nguyen、ベースはSebastian Stade、ドラムはJace Hosto。この30秒はピアノソロで3人だけが演奏している。元の48 kHz FLACから切り出し、音量とテンポは元のままにした。[データセットと利用条件](https://zenodo.org/records/22943963)・[参照箇所と出典](../../_data/bgm-composer/2026-11-24-rainy-cafe-reference/reference/source.json)

前回と同じAを再生成してWAVのSHA-256が一致した。Bも独立した2回の生成で同じWAVになり、Aとは異なる。比較用のMP3は両方とも−17.8 LUFS。短い比較では各曲の20〜35秒を使い、前半15秒にA、後半15秒にBを入れた。それぞれの15秒を単独で測定しても−17.8 LUFSだった。[A・文章のみ](../../_data/bgm-composer/2026-11-24-rainy-cafe-swing/round-2/club-piano/club-piano.mp3)・[B・実演を参照](../../_data/bgm-composer/2026-11-24-rainy-cafe-reference/with-reference/with-reference.mp3)・[再生成の照合](../../_data/bgm-composer/2026-11-24-rainy-cafe-reference/replays.json)

音源ごとに63 Hz〜16 kHzを8帯域に分け、音が鳴っている各区間で帯域ごとのエネルギー比を求めた。参照録音との平均絶対差はAの8.70 dBからBの5.44 dBに縮まり、特に4 kHz以上の成分が増えた。音色のバランスを比べた指標で、スウィングや奏者同士の間合いは試聴の評価項目とする。両WAVとも48 kHzステレオ・90秒、クリッピングは0サンプル。[音声検証と指標の定義](../../_data/bgm-composer/2026-11-24-rainy-cafe-reference/audio-checks.json)

RTX 5080でのBの生成は14.75秒（推論9.81秒）。Windows全体のCPUは平均18.3%・最大28.2%、RAMは最大47.90 GiB。GPU全体のVRAMは最大6.77 GiB、PyTorch割り当ては最大4.79 GiB、生成プロセスの最大RSSは7.82 GiBだった。[PC負荷の実測](../../_data/bgm-composer/2026-11-24-rainy-cafe-reference/resources.json)

## スウィングを指定した改訂版

同じACE-Step 1.5 Turboで英語の演奏指示と2つのシードを試し、90秒の候補を4曲生成した。選んだ2曲は同じシード642811で、4拍を歩くベースと裏拍のアクセントを共通に指定した。試聴用MP3の音量は初回と同じ−17.8 LUFSにそろえた。

| 試聴用MP3 | 演奏の指示 | 生成時間 | Windows CPU平均／最大 | Windows RAM最大 | GPU全体のVRAM最大 |
|---|---|---:|---:|---:|---:|
| [深夜のテナー・スウィング](../../_data/bgm-composer/2026-11-24-rainy-cafe-swing/round-2/late-tenor/late-tenor.mp3) | テナーがブルース調のテーマから短い即興フレーズに移り、ピアノは伴奏する。 | 12.6秒 | 17.8%／28.3% | 43.75 GiB | 6.55 GiB |
| [アフターアワーズ・トリオ](../../_data/bgm-composer/2026-11-24-rainy-cafe-swing/round-2/club-piano/club-piano.mp3) | ピアノがブルーノートと跳ねたフレーズを弾き、ベースとブラシドラムが刻む。 | 13.2秒 | 15.9%／21.7% | 43.25 GiB | 6.55 GiB |

生成時間は起動からWAV保存後の終了まで。両曲とも48 kHzステレオのWAVで90.000秒、クリッピングは0サンプル。YAMNetで調べた各188区間のうち、歌声・話し声・ハミングが0.5以上の区間は0だった。候補4曲でサックスの平均スコアが最も高いテイクと、ピアノの平均スコアが最も高いテイクを選んだ。スウィングの聴こえ方は試聴時に評価する。[4曲の指示とPC負荷の実測値](../../_data/bgm-composer/2026-11-24-rainy-cafe-swing/resources-and-checks.json)

## 初回の実機の結果

48 kHz・16 bit・ステレオのWAVを読み戻し、4,320,000フレーム、90.000秒を確認した。ラウドネスは−17.8 LUFS、トゥルーピークは−1.0 dBTP、フルスケールに達したサンプルは0。最後の4.7秒は100 msごとのRMSが−50 dBFS未満だった。[音声の測定値](../../_data/bgm-composer/2026-11-24-rainy-cafe-baseline/audio-checks.json)

YAMNetで全曲を重複する188区間に分けて確認した。歌声・話し声・ハミングのスコアが0.5以上の区間は0。楽器の平均スコアはピアノが最も高く、ウッドベースは弱かった。曲調や個別楽器の聴こえ方は試聴で評価する。[音声分類の内訳](../../_data/bgm-composer/2026-11-24-rainy-cafe-baseline/audio-tags.json)・[YAMNetの説明](https://github.com/tensorflow/models/tree/master/research/audioset/yamnet)

Windows全体とWSL・RTX 5080を1秒間隔で計測した。ここでの準備時間は取得・依存準備・検証・重み変換の実行区間を合算し、並行した時間を1回だけ数えたもの。[負荷の推移](../../_data/bgm-composer/2026-11-24-rainy-cafe-baseline/resources.png)・[集計値と測定方法](../../_data/bgm-composer/2026-11-24-rainy-cafe-baseline/resources.json)

| 指標 | 初回準備 | 1曲の生成 |
|---|---:|---:|
| 実行時間 | 101.4秒 | 29.5秒（音声の推論24.6秒） |
| Windows CPU平均／最大 | 15.0%／26.9% | 11.9%／18.9% |
| Windows RAM最大 | 49.30 GiB | 49.42 GiB |
| GPU使用率最大 | 2% | 92% |
| GPU全体のVRAM最大 | 1.37 GiB | 6.46 GiB |

生成直前の10秒平均はWindows RAM 41.33 GiB、VRAM 1.36 GiB。生成プロセスの最大RSSは7.82 GiB、PyTorchのGPUメモリ割り当てピークは4.32 GiB。変換後のディスク実測は12.04 GiB、変換用に取得した重みの重複分を整理した後は約6.22 GiB。[Windows計測ログ](../../_data/bgm-composer/2026-11-24-rainy-cafe-baseline/windows-resources.csv)・[WSL・GPU計測ログ](../../_data/bgm-composer/2026-11-24-rainy-cafe-baseline/wsl-gpu-resources.csv)
