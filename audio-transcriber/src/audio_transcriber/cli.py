"""Command-line entry point for preparing weights and opening the local server."""

import argparse
import json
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


def _review(args, data):
    from .jobs import read_json, valid_id
    from .review import review_bundle

    if not valid_id(args.recording_id):
        raise ValueError("録音IDを確認してください。")
    folder = data / "recordings" / args.recording_id
    if folder.is_symlink() or not (folder / "metadata.json").is_file():
        raise ValueError("録音が見つかりません。")
    metadata = read_json(folder / "metadata.json")
    if metadata.get("id") != args.recording_id or metadata.get("status") != "complete":
        raise ValueError("文字起こしが完了した録音を指定してください。")
    if not args.audio and (args.variant or args.model):
        raise ValueError("再認識の条件を指定する場合は --audio で元の録音を指定してください。")
    recording = read_json(folder / "result.json") | metadata
    limit = 24 if args.limit is None and not args.segment else args.limit
    bundle = review_bundle(
        recording, segment_ids=args.segment, start=args.start, end=args.end, limit=limit
    )
    if args.audio:
        from .review_audio import add_alternatives

        models = args.model or [bundle["model"]]
        if any(name not in MODELS for name in models):
            raise ValueError("再認識するモデルを --model で指定してください。")
        add_alternatives(
            bundle, args.audio, data / "models", models, args.variant or ["raw"], args.device
        )
    else:
        for item in bundle["items"]:
            item["alternatives"] = []
    return bundle


def main() -> None:
    parser = argparse.ArgumentParser(description="録音を話者ごとに文字起こしします。")
    cmd = parser.add_subparsers(dest="command", required=True)
    prep = cmd.add_parser("setup", help="公開モデルを取得して検証")
    prep.add_argument("--model", choices=MODELS, action="append")
    serve = cmd.add_parser("serve", help="ローカル画面を起動")
    serve.add_argument("--model", choices=MODELS, default=DEFAULT_MODEL)
    serve.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    review = cmd.add_parser("review", help="発言と前後の文脈、元録音を使った再認識候補をJSONで表示")
    review.add_argument("recording_id", metavar="RECORDING_ID")
    review.add_argument("--audio", type=Path, help="再認識する元の録音")
    review.add_argument(
        "--segment", type=int, action="append", metavar="ID", help="対象の発言ID（複数指定可）"
    )
    review.add_argument("--start", type=float, metavar="SECONDS")
    review.add_argument("--end", type=float, metavar="SECONDS")
    review.add_argument("--limit", type=int, metavar="N", help="候補件数（自動抽出の既定は24件）")
    review.add_argument(
        "--model", choices=MODELS, action="append", help="再認識モデル（複数指定可）"
    )
    review.add_argument(
        "--variant",
        choices=("raw", "short", "denoise", "left", "right"),
        action="append",
        help="音声処理条件（複数指定可）",
    )
    review.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    args = parser.parse_args()
    data = data_root()
    if args.command == "setup":
        setup(data / "models", args.model or [DEFAULT_MODEL])
        return
    if args.command == "review":
        if args.audio and args.device != "cpu":
            cuda_libraries()
        try:
            print(json.dumps(_review(args, data), ensure_ascii=False, allow_nan=False))
        except (OSError, ValueError, RuntimeError) as exc:
            parser.error(str(exc))
        return
    if args.device != "cpu":
        cuda_libraries()
    import uvicorn

    from .web import create_app

    app = create_app(data, args.model, args.device)
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
