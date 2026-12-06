"""Visualisation package.

Names are imported on first use so that the modules without a window
(`viz.session`, `viz.params`, `viz.gl_env`) can be imported without loading
vispy or Qt.
"""

from __future__ import annotations

__all__ = ["run_simulation", "NBodyCanvas"]


def __getattr__(name: str):
    if name == "run_simulation":
        from .app import run_simulation

        return run_simulation
    if name == "NBodyCanvas":
        from .renderer import NBodyCanvas

        return NBodyCanvas
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
