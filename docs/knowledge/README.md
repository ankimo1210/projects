# 共通の知識・作業ノート

このリポジトリ全体で再利用する環境設定、手順、トラブル解決記録を置く。
プロジェクト固有の内容は各プロジェクトの README / `docs/`、
重要な判断理由は [`../decisions/`](../decisions/) を使う。

保存先の方針は [ADR 0003](../decisions/0003-keep-knowledge-in-repository.md) を参照。
ノートは必要なときに読み、秘密情報や勤務先・顧客の機密は保存しない。

- [WSL Ubuntu の仮想ディスク圧縮（2026-09-16）](2026-09-16-wsl-vhdx-compaction.md)
- [Windows のネットワーク状態を記録する（2026-09-27）](2026-09-27-network-monitor.md) — [詳細監視](network-monitor.ps1)・[1秒 ping](network-ping-monitor.ps1) の用途・実行・読み方
- [Windows PC の基準構成（2026-10-03）](2026-10-03-windows-pc-baseline.md) — 本体・モニター・周辺機器・主要ソフトウェア・WSL・メモリ帯域
- [Windows PC の性能測定（2026-10-03）](2026-10-03-windows-pc-performance.md) — CPU・メモリ・GPU・SSD・小ファイル・通信・Windows / WSL 呼び出しの実測、生データ、再測定手順
- [GPU の負荷と温度（2026-10-03）](2026-10-03-gpu-thermal.md) — 低・中・高負荷と冷却の6分間の推移、電力・ファン・制限フラグ、CPU温度の未取得事項
- [Codex 利用上限の API 料金相当額（2026-10-09）](2026-10-09-codex-usage-api-equivalent.md) — サブスクの実測ログによる30日換算、区間検証、推定の条件と再測定
- [写真アーカイブ](photo-archive/README.md) — Windows の写真保存を F: へ集約する仕組み・テスト・[進捗](photo-archive/STATUS.md)
- [ディスク容量の整理（2026-10-11）](2026-10-11-disk-cleanup.md) — 整理候補・退避と削除の結果・保護した作業・WSL圧縮が残る理由
- [Claude 利用上限の API 料金相当額（2026-10-17）](2026-10-17-claude-usage-api-equivalent.md) — Max 5x の5時間枠・週枠の実測換算、使用率ログと[集計スクリプト](claude-usage/)、推定の条件と再測定
- [yfinance の日本株・業種 ETF のデータの誤り（2026-10-19）](2026-10-19-yfinance-japan-data-errors.md) — NEXT FUNDS の配当の日付のずれ・1629.T の分割と価格の誤り・8303 の配当・分割の日の配当・行と営業日の欠けと、その見つけ方と直し方
- [Windows の GPU 応答停止と画面崩れ（2026-10-28）](2026-10-28-windows-gpu-timeout.md) — NVIDIA の LiveKernelEvent 141、ドライバー 621.01（10-25 導入）の既知の不具合と戻し先、WSL からの調べ方、再起動後の確認手順、写真バックアップのエラー調査の引継ぎ
- [OpenAI と Anthropic API の検証と引き継ぎ（2026-11-01）](2026-11-01-openai-anthropic-api-handoff.md) — API の疎通・検索付き CPI 調査、残高照会の権限エラー、API と管理画面の確認結果の区別
- [Claude Code で Fable にレビューを依頼する（2026-11-11）](2026-11-11-fable-review.md) — Opus と同じ引き継ぎ文書を使う Fable 5.2 のレビュー手順と `high` の指定
- [WSL から Gemini を呼ぶ（2026-12-02）](2026-12-02-gemini-agy-wsl.md) — `agy` の非対話実行、Google ログイン、Bash のエイリアス
- [数式の多い教科書の英日翻訳とPDF化（2026-12-04）](2026-12-04-technical-book-translation-pdf.md) — OCRの原画照合、式番号を保つ組版、対訳版と日本語読書版の軽量化・検証
- [Mac のディスク容量の整理（2026-12-19）](2026-12-19-mac-disk-cleanup.md) — 実施結果と解放量・退避したもの・書き換えられた履歴への追従・miniforge 更新で venv が壊れる原因・残りの候補
