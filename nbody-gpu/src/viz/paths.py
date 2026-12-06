"""Where generated files (pictures, measurements) go: always outside Git."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path


def data_dir() -> Path:
    """$NBODY_DATA_DIR, or <repository root>/_data/nbody-gpu when it is not set."""
    configured = os.environ.get("NBODY_DATA_DIR")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[3] / "_data" / "nbody-gpu"


def snapshot_path(prefix: str) -> Path:
    """A fresh PNG path such as <data dir>/snapshots/play_20261126_203000.png."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return data_dir() / "snapshots" / f"{prefix}_{stamp}.png"
