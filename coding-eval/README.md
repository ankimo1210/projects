# coding-eval

Terminal-Bench 4.0（TB4）のソフトウェア課題 18 件を Claude Code・Codex のサブスク経由で解かせ、モデル・推論設定ごとの正解率と API 換算費用を図と表にする実行器。目標・完了条件・進捗は [STATUS](docs/STATUS.md)。

## テスト

workspace のメンバーではなく**単独の uv プロジェクト**（独自の `uv.lock` と `.venv`）。ルートの `uv sync --all-packages` では入らない。リポジトリのルートから次を実行する（`make test-extra` にも入っている）。

```bash
cd coding-eval
env -u VIRTUAL_ENV uv run --extra dev pytest tests -q
```

`tests/conftest.py` が `MSWEA_GLOBAL_CONFIG_DIR` を一時ディレクトリに向けるので、テスト中の `import minisweagent` はホームの `~/.config/mini-swe-agent` を作らない。

ローカルのログイン名が所有者欄に残っていないか追加で調べるには、テスト時に `CODING_EVAL_SCAN_LOCAL_LOGIN=1` を指定する。

## Docker

Harbor のコンテナ試験には起動済みの Docker Engine が必要。`CODING_EVAL_DOCKER=1` を設定すると、合成の hello タスクを使う統合試験を実行できる。
