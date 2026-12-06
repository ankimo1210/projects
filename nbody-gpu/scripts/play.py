"""The galaxy playground: fly around an N-body simulation and change it as it runs."""

from __future__ import annotations

import argparse
import sys

from viz.gl_env import prefer_discrete_gpu


def main() -> int:
    from nbody.presets import DEFAULT_N, DEFAULT_PRESET, N_CHOICES, PRESETS

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--preset", choices=list(PRESETS), default=DEFAULT_PRESET)
    p.add_argument("-n", "--n-particles", type=int, choices=N_CHOICES, default=DEFAULT_N)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--frames", type=int, default=None, help="Close after this many frames.")
    args = p.parse_args()

    prefer_discrete_gpu()  # before anything creates an OpenGL context
    from vispy import app

    app.use_app("pyqt6")
    app.create()
    from PyQt6.QtWidgets import QApplication

    from viz.session import Session
    from viz.window import PlayWindow

    QApplication.setStyle("Fusion")  # the one style that follows the window's dark palette
    window = PlayWindow(Session(args.preset, args.n_particles, args.seed), max_frames=args.frames)
    window.show()
    window.start()
    return QApplication.instance().exec()


if __name__ == "__main__":
    sys.exit(main())
