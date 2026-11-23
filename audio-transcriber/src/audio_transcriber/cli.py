"""Command-line entry point for preparing weights and opening the local server."""

import argparse
import os
import subprocess
import sys
import sysconfig
from pathlib import Path

from .models import MODELS, setup

DEFAULT_MODEL = "turbo"
DEFAULT_PORT = 8765


def data_root() -> Path:
    if configured := os.environ.get("AUDIO_TRANSCRIBER_DATA"):
        return Path(configured).expanduser().resolve()
    for parent in Path(__file__).resolve().parents:
        if (parent / ".git").exists():
            git = subprocess.run(
                [
                    "git",
                    "-C",
                    str(parent),
                    "rev-parse",
                    "--path-format=absolute",
                    "--git-common-dir",
                ],
                capture_output=True,
                text=True,
            )
            repo = Path(git.stdout.strip()).parent if git.returncode == 0 else parent
            return repo / "_data" / "audio-transcriber"
    return Path.home() / ".local" / "share" / "audio-transcriber"


def cuda_libraries() -> None:
    if not sys.platform.startswith("linux"):
        return
    base = Path(sysconfig.get_paths()["purelib"]) / "nvidia"
    current = [d for d in os.environ.get("LD_LIBRARY_PATH", "").split(":") if d]
    extra = [
        str(p)
        for n in ("cublas", "cudnn")
        if (p := base / n / "lib").is_dir() and str(p) not in current
    ]
    if extra:
        env = {**os.environ, "LD_LIBRARY_PATH": ":".join(extra + current)}
        os.execve(
            sys.executable, [sys.executable, "-m", "audio_transcriber.cli", *sys.argv[1:]], env
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="録音を話者ごとに文字起こしします。")
    cmd = parser.add_subparsers(dest="command", required=True)
    prep = cmd.add_parser("setup", help="公開モデルを取得して検証")
    prep.add_argument("--model", choices=MODELS, action="append")
    serve = cmd.add_parser("serve", help="ローカル画面を起動")
    serve.add_argument("--model", choices=MODELS, default=DEFAULT_MODEL)
    serve.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    data = data_root()
    if args.command == "setup":
        setup(data / "models", args.model or [DEFAULT_MODEL])
        return
    if args.device != "cpu":
        cuda_libraries()
    import uvicorn

    from .web import create_app

    app = create_app(data, args.model, args.device)
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
