# 発言の再認識と本文補正 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans. Steps use checkbox syntax.

**Goal:** 要確認の発言に音声認識候補と前後の発言を添え、利用者が採用した本文の補正を時刻付きで反映する。

**Architecture:** 既存の録音結果を出発点に、候補を選んでローカルのコマンドで元音声を再認識する。Codexは候補と前後の発言から語句の補正案を作る。既存の結果画面で選んだ案を一括保存し、各発言の元の認識文を確認して戻せるようにする。

**Tech Stack:** Python、FastAPI、FFmpeg、faster-whisper、既存の日本語ブラウザー画面。

**Spec:** 2026-11-23にチャットで合意した「要確認の再認識、語句単位の補正、元の認識文を保持」。初版の設計は `docs/superpowers/specs/2026-11-23-audio-transcriber-design.md`。

## 共通制約

- 録音1件の話者ID・時刻・発言IDを使う。英・日・普、最長2時間、既存の録音・TXT・SRTに対応。
- 推定は `［推定 …］` で本文に残す。発言全体を除外する場合も元の認識文と時刻を保持。
- 録音はローカルで照合・認識する。追加の実行時依存は導入しない。録音と補正案は作業データとしてGitの外に置く。

## 確認項目

以前の録音、元音源のハッシュ違い、別録音の案、表示中に原文が変わった案、重複IDと全件原子的な保存、除外時のSRT連番と復元をテストする。

## 1. 補正のデータ

- [x] `test_review.py` で数値・話者・認識の要確認抽出、前後の発言、選択範囲、古い案の拒否、除外と復元を失敗から確認する。
- [x] `review.py` の `review_bundle(recording, *, segment_ids=None, start=None, end=None, limit=None)` と `apply_text_changes(result, changes)` を実装する。案は録音ID、発言ID、現在の本文、置換、根拠を持つ。
- [x] Pythonテストを実行する。

## 2. 音声の照合

- [x] `review` の認識候補の時刻、元録音とハッシュの照合、弱い認識を要確認候補に残す経路をテストする。
- [x] `cli.py` と `review_audio.py` に発言ID・秒数・モデル・音声処理条件を選ぶローカル再認識を実装する。
- [x] WAVと録音26のM4Aで、範囲指定、候補、元時刻を確認する。

## 3. 選択した本文補正

- [x] ブラウザーの補正案読み込み、選択した案だけ保存、元の認識文の表示・復元をテストする。
- [x] 画面と既存サービスに補正案用のGET/PATCHを追加する。TXT・SRTは採用済み本文を読み、除外した発言を飛ばす。
- [x] PythonとChromeの回帰テスト、ビルド、範囲を絞った独立レビューを実行する。

## 4. 実録音

- [x] 録音26の候補を抽出し、冒頭と重要箇所を複数条件で試す。証拠が一致した語句を直し、推定には印を残す。
- [x] 解析結果と字幕に修正を反映し、保存・復元、元の時刻・話者・発言ID、先頭と末尾を照合する。
- [x] READMEと進捗資料を更新する。修正前後と検証の範囲をチャットに示す。
