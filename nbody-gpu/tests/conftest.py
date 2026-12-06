"""Shared fixtures and the opt-in switch for tests that open a window."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def pytest_configure(config):
    # Registered here as well as in pyproject.toml: a run from the workspace
    # root uses the root configuration, which has --strict-markers.
    config.addinivalue_line("markers", "gui: needs a display; runs only with NBODY_GUI_TESTS=1")
    config.addinivalue_line("markers", "slow: long GPU run")


def pytest_collection_modifyitems(config, items):
    if os.environ.get("NBODY_GUI_TESTS") == "1":
        return
    skip_gui = pytest.mark.skip(reason="opens a window; set NBODY_GUI_TESTS=1 to run")
    for item in items:
        # this hook sees every test of the session; touch only this project's
        if HERE in Path(item.path).resolve().parents and item.get_closest_marker("gui"):
            item.add_marker(skip_gui)


@pytest.fixture(scope="session")
def cupy_available():
    try:
        import cupy

        _ = cupy.arange(1)
        return True
    except Exception:
        pytest.skip("CuPy/CUDA not available")
