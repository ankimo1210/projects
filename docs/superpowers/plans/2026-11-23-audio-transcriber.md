# ローカル文字起こしツール実装計画

設計・完了条件は [初版設計](../specs/2026-11-23-audio-transcriber-design.md) に従う。実行は superpowers:subagent-driven-development の手順を用いる。

**目的**　英語・日本語・普通話の最長2時間の録音をPC内で処理し、原音と照合しながら話者付きの原文を保存できるようにする。

**構成**　WSLの単一uv環境、FastAPI・Uvicorn、FFmpeg、faster-whisper、sherpa-onnx、静的HTML/JS。処理、保存・HTTP、画面を別ファイルにする。モデル比較には本番で使用する推論処理を使う。

## Global Constraints

7200秒を含む入力、16 kHzの処理音声、1ジョブずつのローカル実行。音源・重みはメインチェックアウトの `_data/audio-transcriber/`、コード・小さい検証記録だけをGitで管理する。英語・日本語・普通話への固定と多言語自動、録音ごとの話者名、発言ごとの再割当、TXT・SRTに対応する。

## Review Focus

境界にまたがる発話の脱落、無音と同時発話、参加者別チャンネルと一般ステレオの混同、2時間末尾の時刻、失敗や再起動の後に編集済み結果が壊れないことを確認する。

### Task 1: 音声処理と話者割り当て

主なファイルは `audio-transcriber/src/audio_transcriber/engine.py` と `test_engine.py`。モデル設定・配布は隣の `models.py` から利用する。

- [x] 短い相づち・同時発話・話者再登場・無音・時間上限・独立チャンネルをテストにし、欠けている動作を確認する。
- [x] `analyze(source: Path, work: Path, language: str, channels: str, progress: Callable, models: Path, model: str, device: str) -> dict` を実装する。自動言語は `auto`、録音方式は `mixed` / `separate`。戻り値は `duration`（秒）、`speakers`（IDから表示名）、`segments`（id/start/end/speaker/text/review）、`model`。話者不明IDは `unknown`。進捗関数は日本語の工程名、0〜1の割合を取る。
- [x] 同じ話者IDを録音全体で再利用し、発声の途切れを優先して認識を分割。無音の短絡と末尾の時刻を実測する。

### Task 2: ジョブ・保存とブラウザー

主なファイルは `audio-transcriber/src/audio_transcriber/web.py`、`static/`、`test_web.py`。Task 1 の `analyze` を1件ずつ実行する。

- [x] 受付・失敗・再起動・録音単位の改名と発言再割当・TXT/SRTをテストし、Windowsから開く日本語の操作画面を実装する。
- [x] 音声を逐次受信し、作業コピーを片付ける。結果のディスク保存と再訪、元ファイルの再選択、発言時刻への移動、同時発話の確認に対応する。
- [x] モデルなしでも動く機能テストとブラウザーで、受付から訂正・再生・書き出しまでを検証する。

### Task 3: モデル比較・配布・実機検証

主なファイルは `models.py`、`cli.py`、`audio-transcriber/pyproject.toml`、`README.md` と `docs/STATUS.md`。ルートにはメンバー・テスト・索引の登録だけを加える。

- [x] 公開配布元から版を固定して重みを取得し、共有GPU環境で起動確認。収録音声の出典・選び方・参照文を記録する。
- [x] 同じ英・日・中の人声でturboとlarge-v3の認識誤りを数え、混在音声と発言者別の正解で取り違えを点検する。評価条件を明示して初期値を選ぶ。
- [x] 実モデル入りの7200秒入力を処理し、冒頭・中盤・末尾を特定できるか、所要時間とメモリ・ディスク使用量を記録する。UI、pytest、ruffを確認し、起動方法を記載する。
