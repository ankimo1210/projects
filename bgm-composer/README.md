# BGM Composer

日本語の指示と曲の長さを受け取り、ACE-Step 1.5 Turboでインスト曲を作るローカルの試作コマンド。1回で48 kHzのステレオWAVを1曲生成する。[初回の音源と実測結果](docs/STATUS.md)

## 使い方

WSL Ubuntuのワークスペースルートで、初回の試作に使ったモデルと推論環境をそのまま使える。次のコマンドで、同じ条件の音源を別の出力先に生成できる。

```bash
_data/bgm-composer/runtime/venv/bin/python bgm-composer/generate.py \
  "雨の日のカフェに合う、静かで落ち着いたアコースティックジャズ。温かいピアノとウッドベースのデュオ。ゆったりしたテンポの、歌なしのBGM。" \
  --seconds 90 --seed 20261124 \
  --model-dir _data/bgm-composer/models/ace-turbo-diffusers \
  --output-dir _data/bgm-composer/cafe-replay
```

`--seconds` は60〜120秒で既定は90秒。`--seed` を省略すると新しいシードを選ぶ。出力先には `music.wav` と `generation.json` を保存する。後者には生成条件、WAVのハッシュ、生成時間、プロセスの最大メモリ使用量が入る。

録音を音色の見本にするには、上のコマンドに `--reference-audio 見本.wav` を加える。48 kHzのモノラルまたはステレオに対応する。30秒の抜粋を渡すと全体を使い、長い録音では先頭・全体の3分の1の位置・末尾から各10秒を使う。メロディーと伴奏は引き続き文章から生成する。参照した録音のファイル名とSHA-256も生成条件に記録する。[実演を使った比較](docs/STATUS.md#実演を参照したピアノトリオの比較)

## 初回の構成

開発元の標準Turbo、テキストエンコーダー、波形デコーダーを用い、Diffusers公式スクリプトで重みの形式を変換した。プロンプトは日本語のまま渡し、歌詞欄には `[Instrumental]` を指定した。計算はBF16・8ステップ。GPUで使うモデルを順に載せ替え、最後の波形デコードには重なりのある分割処理を使う。[使用した重み](https://huggingface.co/ACE-Step/Ace-Step1.5/tree/19671f406d603126926c1b7e2adc169acbcade22)・[使用した公式変換スクリプト](https://github.com/huggingface/diffusers/blob/f23eedf6029aa52c6e578734afd9dc395a39c2d0/scripts/convert_ace_step_to_diffusers.py)

推論用のPython 3.12環境は共有ワークスペースのCUDA版PyTorch 2.11.0を読み込み、Diffusers 0.43.0、Transformers 5.24.0、Accelerate 1.16.0、SoundFile 0.14.0を使う。取得した入力ファイルのサイズとSHA-256は初回出力の `weights-manifest.json` に記録した。
