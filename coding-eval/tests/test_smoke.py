"""Smoke tests: the package skeleton, its pinned dependencies, and the test isolation."""

import os
from pathlib import Path


def test_package_imports() -> None:
    import coding_eval

    assert coding_eval.__version__ == "0.1.0"

    import harbor
    import mcp
    import minisweagent


def test_mini_swe_agent_global_config_is_redirected() -> None:
    redirected = os.environ.get("MSWEA_GLOBAL_CONFIG_DIR")
    assert redirected, "tests/conftest.py must set MSWEA_GLOBAL_CONFIG_DIR before the first import"

    import minisweagent

    assert minisweagent.global_config_dir == Path(redirected)
