"""Subprocess entry point. Native inference may hold its Python interpreter's GIL."""

import ctypes
import os
import signal
import sys
from pathlib import Path

from .jobs import write_json


def main():
    parent, source, scratch, language, channels, models, model, device, *count = sys.argv[1:]
    # The supported server platform is WSL Linux. Release GPU/model resources
    # even if its parent is killed before the normal lifespan shutdown runs.
    if ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != int(parent):
        return 1
    folder = Path(scratch)
    try:
        from .engine import analyze

        last = None

        def progress(stage, fraction):
            nonlocal last
            value = min(99, max(0, int(100 * fraction)))
            current = (stage, value)
            if current != last:
                write_json(folder / "progress.json", {"stage": stage, "progress": value / 100})
                last = current

        result = analyze(
            Path(source),
            folder,
            language,
            channels,
            progress,
            Path(models),
            model,
            device,
            int(count[0]) if count else None,
        )
        write_json(folder / "result.json", result)
        return 0
    except Exception as exc:
        write_json(folder / "error.json", {"error": str(exc) or "音声処理に失敗しました。"})
        return 1


if __name__ == "__main__":
    sys.exit(main())
