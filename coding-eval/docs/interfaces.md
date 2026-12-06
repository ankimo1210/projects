# 評価ハーネスのインターフェース

## 0.1 固定した CLI

Claude Code 2.1.317 と Codex CLI 0.164.0 を対象にする。実行時は `config/run.toml` で指定した実行ファイルを使う。実際にインストールした場所が異なる場合はこの設定を変更する。

## 1. mini-swe-agent

### 1.2 bash ツール

ツール名、説明と引数スキーマは固定したパッケージから読み込む。モデルのコマンドは MCP のブリッジ経由でタスク環境に渡す。

### 1.3 プロンプト

システム・インスタンスのテンプレートはインストール済みの mini-swe-agent から実行時に取得する。`tests/test_mini_prompts.py` は同じリリースのレンダリング結果、固定した SHA-256、変数の差し替えを確認する。[mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent)

### 1.4 コマンド

制限時間、エラー、提出を判定する条件は固定したパッケージに合わせる。テストで短い成功例、失敗例、タイムアウトを比較する。

## 2. MCP

MCP サーバーが公開するツールはタスク環境の bash のみ。CLI のイベント列とは別の接続で、実行結果を呼び出し元に返す。

## 3. Harbor

Harbor がタスク環境と検証処理を管理する。通常の回帰試験はローカルの代替 CLI と一時ディレクトリを使用する。[Harbor](https://github.com/laude-institute/harbor)

## 4. Claude Code

起動時のモデル・ツール一覧を確認する。同一メッセージの複数のブロックをまとめ、暫定的な出力と確定した使用量を区別する。タイムアウトや使用上限は終了イベントから分類する。[Claude Code](https://code.claude.com/docs/en/cli-reference)

## 5. Codex CLI

標準出力ではターン単位の終了を、ロールアウトでは呼び出しごとの使用量を読む。再開したスレッドでは累計のトークン数を個々の呼び出しへ二重計上しない。[Codex CLI](https://developers.openai.com/codex/cli/)

## 6. 料金と集計

API 換算費用は `config/prices.toml` の版付き単価と呼び出しごとの使用量から計算する。

## 7. 実行環境

CLI に専用の作業ディレクトリと設定ディレクトリを渡す。単体試験の起動経路は代替 CLI で検証する。

## 8. テスト用イベント

以下の区分はイベント例の種類を表す。サンプルの識別子・割当使用率・契約欄はテスト専用の値を使う。

| ファイル | ケース | 例の種類 | CLI | 検証対象 |
|---|---|---|---|---|
| claude_stream/tool_calls.jsonl | tool_calls | synthetic | Claude Code 2.1.317 | イベントの読み取り |
| claude_stream/no_tool_call.jsonl | no_tool_call | synthetic | Claude Code 2.1.317 | イベントの読み取り |
| claude_stream/partial_messages.jsonl | partial_messages | synthetic | Claude Code 2.1.317 | イベントの読み取り |
| claude_stream/partial_tool_calls.jsonl | partial_tool_calls | synthetic | Claude Code 2.1.317 | イベントの読み取り |
| claude_stream/quota_probe.jsonl | quota_probe | synthetic | Claude Code 2.1.317 | イベントの読み取り |
| claude_stream/resume_thinking.jsonl | resume_thinking | synthetic | Claude Code 2.1.317 | イベントの読み取り |
| claude_stream/opus_tool_calls.jsonl | opus_tool_calls | synthetic | Claude Code 2.1.317 | イベントの読み取り |
| claude_stream/mcp_timeout_max_turns.jsonl | mcp_timeout_max_turns | synthetic | Claude Code 2.1.317 | イベントの読み取り |
| claude_stream/mcp_idle_timeout_max_turns.jsonl | mcp_idle_timeout_max_turns | synthetic | Claude Code 2.1.317 | イベントの読み取り |
| claude_stream/long_tool_call_heartbeat.jsonl | long_tool_call_heartbeat | synthetic | Claude Code 2.1.317 | イベントの読み取り |
| claude_stream/invalid_model.jsonl | invalid_model | synthetic | Claude Code 2.1.317 | イベントの読み取り |
| codex_stream/tool_calls.jsonl | tool_calls | synthetic | Codex 0.164.0 | イベントの読み取り |
| codex_stream/no_tool_call.jsonl | no_tool_call | synthetic | Codex 0.164.0 | イベントの読み取り |
| codex_stream/sol_tool_calls.jsonl | sol_tool_calls | synthetic | Codex 0.164.0 | イベントの読み取り |
| codex_stream/resume.jsonl | resume | synthetic | Codex 0.164.0 | イベントの読み取り |
| codex_stream/rollout_tool_calls.jsonl | rollout_tool_calls | synthetic | Codex 0.164.0 | イベントの読み取り |
| codex_stream/rollout_resume.jsonl | rollout_resume | synthetic | Codex 0.164.0 | イベントの読み取り |
| codex_stream/mcp_tool_timeout.jsonl | mcp_tool_timeout | synthetic | Codex 0.164.0 | イベントの読み取り |
| codex_stream/error_http500.jsonl | error_http500 | synthetic | Codex 0.164.0 | イベントの読み取り |
| codex_stream/error_usage_limit.jsonl | error_usage_limit | synthetic | Codex 0.164.0 | イベントの読み取り |
| codex_stream/error_stream_failed.jsonl | error_stream_failed | synthetic | Codex 0.164.0 | イベントの読み取り |
