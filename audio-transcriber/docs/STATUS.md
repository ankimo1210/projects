# 初版の検証

2026-11-23。Ubuntu WSL、RTX 5080、16 GiB VRAM。最長2時間の録音をPC内で文字起こしし、話者名・個別発言の割り当てを原音と照合して訂正できることを目標とした。

| 工程 | 状態と証拠 |
|---|---|
| 音声認識 | 実モデル2種を同じ公開人声音源26本で比較 |
| 話者分析 | 独立した2つの会議抜粋で人数と話者時間誤り率を測定 |
| 画面・保存 | 実ブラウザーで改名、1発言の訂正、再訪、音源照合、時刻再生を確認。実モデルを通した入力からTXT・SRTを書き出せた |
| 最長入力 | 7200秒ちょうどのWAVで発言4箇所を取得。戻ってきた話者のラベルも一致 |
| 長い自然会話 | 日本語の約1時間の録音で末尾まで認識。参加人数を指定し、同じ録音内の声を追加照合した結果をTXT・SRT・ブラウザーで確認 |

## 文字起こし

英語・日本語・普通話はFLEURSテスト音声を各6本選んだ。各言語の固定版アーカイブの先頭から重複文を除いた。文内で言語が変わる例はCS-FLEURSの人が読んだテスト音声から事前に選んだ日英4本・中英4本。英語は単語、日本語・普通話は文字、文内混在は英単語と日中文字を単位に編集距離を計算し、正解の単位数で割った。表記はNFKCと英字小文字にそろえ、句読点を除いた。単一話者チャンネルとして音声認識を比較し、言語は全件自動。出典は [Google FLEURS](https://huggingface.co/datasets/google/fleurs) と [CS-FLEURS](https://huggingface.co/datasets/byan/cs-fleurs)。

| 音声 | 正解の単位数 | turboの誤り | large-v3の誤り |
|---|---:|---:|---:|
| 英語 | 123語 | 8（6.5%） | 6（4.9%） |
| 日本語 | 271文字 | 22（8.1%） | 19（7.0%） |
| 普通話 | 224文字 | 14（6.3%） | 8（3.6%） |
| 日本語＋英語 | 169単位 | 73（43.2%） | 119（70.4%） |
| 普通話＋英語 | 97単位 | 6（6.2%） | 4（4.1%） |

初期値は `turbo`。日本語と英語が短く切り替わると、英語をカタカナに変えたり、日本語を英字で綴ったりする誤りがあった。日英4本は同じ読み手で、数値はこの小標本に限られる。3つの単一言語群では `large-v3` の誤りが少なかったため、単一言語中心の録音ではこちらを選べる。26本の認識処理は重みを読み込んだ後で13.9秒／23.1秒。長い会議の処理時間は発話密度、話者分析、マシンの負荷でも変わる。

言語を固定したときは小休止や話者交替の前後を合わせ、通常は20〜28秒の文脈で認識する。公開英語4発話・40.54秒をつないだ比較では、同じturboで認識区間が8区間から2区間へ、参照88語に対する編集誤りは8語から5語へ減った。自動言語では発言単位の言語切替を検出する短い区間を使う。

## 話者の割り当て

AMIの離れたマイク1本に収録された英語会議で、別々の会議の60〜180秒を測定した。DER（話者時間誤り率）は、発話の見逃し・誤検出・話者の取り違えの合計を正解の話者秒数で割った値。重なりも含め、境界の猶予は0秒。話者IDは正解と1対1に対応付けた。出典は [AMIの音声と話者区間](https://huggingface.co/datasets/diarizers-community/ami) と [AMIの人手アノテーション](https://groups.inf.ed.ac.uk/ami/corpus/annotation.shtml)。

| 会議抜粋 | 正解人数 | 初期しきい値0.50 | 採用しきい値0.93 |
|---|---:|---|---|
| EN2002b（調整用） | 4 | 13人、DER 58.6% | 6人、DER 33.0% |
| TS3003a（設定決定後の確認用） | 2 | 10人、DER 67.6% | 2人、DER 16.7% |

本文が前後0.75秒の範囲で正解の1人の連続した発言と一致した行に限ると、EN2002bは27行中11行該当し、別の人への割り当て3行、対応できないIDまたは話者不明4行。TS3003aは20行中4行該当し、いずれも話者が一致した。発話が重なる箇所と短い相づちは、原音と画面の「要確認」で確認できる。会議全体の自動ラベル数は推定値。 約1時間の自然会話では同じ人に多数のラベルが付いた。通常の録音は既知の参加人数も指定できる。少ない発声量で指定人数を区別できないときは、検出人数を結果画面に表示する。人数が合っていても区間ごとの取り違えは起こる。この長い録音には録音内の声を別途照合した。人手の正解書き起こし・話者区間はなく、WER・CER・DERは算出していない。

## 長尺入力と再現

2時間のPCMに公開録音の英・日・中・英を開始約2秒、24秒、3600秒、7189秒へ配置。3人をA・B・C・Aと識別し、最後の発言終了は7197.9秒だった。無音が大半のこの試験は12.9秒、ピークRSSは約2.45 GiB。想定ディスクは8 GiB以内、実測はモデル約4.5 GiB、公開評価の保持データ約28 MiB。密な自然会話の2時間にこの速度を外挿しない。

再実行はWSLのリポジトリルートで行う。外部から取得するのは公開評価用音声とモデルだけ。取得した音声・参照文・ハッシュ・結果はローカルのデータディレクトリに置く。

```bash
uv sync --package audio-transcriber --extra evaluation --inexact
uv run --no-sync audio-transcriber setup --model turbo --model large-v3
DATA=_data/audio-transcriber
EVAL=audio-transcriber/evaluation
PYLIB=$(.venv/bin/python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
export LD_LIBRARY_PATH="$PYLIB/nvidia/cublas/lib:$PYLIB/nvidia/cudnn/lib:${LD_LIBRARY_PATH:-}"
.venv/bin/python "$EVAL/samples.py" "$DATA/validation/speech"
.venv/bin/python "$EVAL/compare.py" "$DATA" turbo large-v3
.venv/bin/python "$EVAL/meeting.py" "$DATA" prepare
.venv/bin/python "$EVAL/meeting.py" "$DATA" ami 0.5 0.7 0.8 0.85 0.9 0.93 0.95 1.0
.venv/bin/python "$EVAL/meeting.py" "$DATA" ami-holdout 0.5 0.93
.venv/bin/python "$EVAL/attribution.py" "$DATA" ami
.venv/bin/python "$EVAL/attribution.py" "$DATA" ami-holdout
.venv/bin/python "$EVAL/long_check.py" "$DATA"
```
