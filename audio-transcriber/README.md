# 録音ノート

英語・日本語・中国語（普通話）の録音をPC内で処理し、時刻・話者・原文を並べるツール。WAV、MP3、M4Aの最長2時間に対応する。WindowsのブラウザーからUbuntu WSLの推論エンジンを使う。

録音ごとの作業は[標準文字起こし手順](docs/transcription-workflow.md)に沿って進める。

## 起動

WSLのリポジトリルートで初回にライブラリとモデルを準備する。音声の読み込みにはFFmpegとFFprobeを使用する。GPUで動かすにはCUDA 12用のcuBLASとcuDNN 9をWSLから読み込めることが必要。CPUで始める場合は下の起動コマンドを `uv run --no-sync audio-transcriber serve --device cpu` にする。[faster-whisperのGPU動作要件](https://github.com/SYSTRAN/faster-whisper#gpu)

```bash
cd /home/kazumasa/projects
uv sync --package audio-transcriber --inexact
uv run --no-sync audio-transcriber setup --model turbo
uv run --no-sync audio-transcriber serve
```

Windowsで [録音ノートを開く](http://localhost:8765/)。初回セットアップは公開配布元の重みを取得しSHA-256を検証する。準備後は音声認識・話者分析ともローカルで動作する。Ubuntu WSLとRTX 5080で検証した。

日本語中心の会話などで別モデルを使うには以下を実行する。初期モデルの選び方と精度の実測値は[検証記録](docs/STATUS.md)にまとめた。

```bash
uv run --no-sync audio-transcriber setup --model large-v3
uv run --no-sync audio-transcriber serve --model large-v3
```

## 録音を使う

1. ファイルを選んで言語を指定する。録音全体が日本語と分かっている場合は「日本語」、発言ごとに言語が変わる場合は「自動（多言語）」を選ぶ。
2. ボイスメモや会議室のステレオ録音は「通常の録音」を使う。参加人数が分かる場合は「話者数」に入力する。空欄では人数も自動推定する。各チャンネルに別々の参加者を収録したファイルは「参加者別チャンネル」を選ぶ。
3. 処理後、発言の時刻を押すとその位置から原音を再生する。話者名の編集は録音全体に反映される。発言が別の人に付いた場合はその発言だけ話者を変更できる。「要確認のみ」で重なりや割り当てが曖昧な箇所を絞り込める。
4. TXT・SRTで書き出す。録音一覧から結果を開き直し、音声も聞きたい場合は元ファイルを再選択する。内容のハッシュで元録音との一致を確認する。

作業用音声はジョブ終了時に削除する。結果とモデルはメインチェックアウトの `_data/audio-transcriber/` に保存される。`AUDIO_TRANSCRIBER_DATA` で保存先を指定できる。端末で Ctrl+C を押すとサーバーが終了する。

## 聞き取りを見直す

録音を開いて「本文の補正」から「確認用JSONを書き出す」を押す。話者の重なり、認識の不確かさ、数値などを含む発言と、近くの発言が時刻付きで入る。録音IDは `recording_id`、各発言番号は `items[].segment.id`。

元音声の候補も必要なら、同じ作業環境のCodexまたはWSLから対象発言を再認識する。次の録音IDと発言IDは例。

```bash
uv run --no-sync audio-transcriber review 0123456789abcdef0123456789abcdef \
  --audio "./元の録音.m4a" --segment 4 --segment 15 \
  --model large-v3 --model turbo --variant raw --variant short > 照合候補.json
```

発言IDを個別指定せず自動で探す場合は、`--start`・`--end` に元録音からの秒数を指定できる。既定の上限は24件で、JSONにその範囲の候補総数と選んだ件数を記録する。`--audio` を指定すると元録音とのSHA-256照合を行う。音声処理条件は前後4秒を加えた `raw`、前後1秒の `short`、軽い雑音低減の `denoise`、ステレオの `left`・`right` から選ぶ。照合済みのコピーと16 kHz PCMは作業領域に一時保存し、音声認識は対象区間だけを行う。

補正案は下の形式で作り、画面から読み込む。前後の発言から補った語は本文中に `［推定 …］` と記し、理由に根拠を書く。`before` には現在の本文をそのまま入れる。不要な発言を丸ごと除外するときは `text` を空文字にする。

```json
{
  "recording_id": "0123456789abcdef0123456789abcdef",
  "changes": [
    {"id": 4, "before": "イベント契約があります", "text": "いろんな契約があります", "reason": "前後を含む再認識の候補が一致"}
  ]
}
```

案を読み込むと補正前後と理由が表示され、チェックした項目だけが保存される。元の認識文は各発言から開いて戻せる。時刻・話者名は既存の録音の情報を表示し、TXT・SRTには採用した本文が入る。

## 検証

```bash
uv run --no-sync pytest -q audio-transcriber/tests
uv run --no-sync ruff check audio-transcriber
```

時刻の境界、AACの末尾パディング、別チャンネルの同時発話、話者の訂正、元音声の照合、中断後の保存状態をテストする。評価用音源やモデルを含むデータはGitの外に置く。

モデルの配布元は [faster-whisper](https://github.com/SYSTRAN/faster-whisper)、[Whisper turbo](https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo)、[Whisper large-v3](https://huggingface.co/Systran/faster-whisper-large-v3)、[sherpa-onnxの話者推定モデル](https://k2-fsa.github.io/sherpa/onnx/speaker-diarization/models.html)。
