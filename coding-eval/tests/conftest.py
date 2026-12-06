"""Test setup shared by every test module.

mini-swe-agent reads MSWEA_GLOBAL_CONFIG_DIR once, when `minisweagent` is first imported: it
creates that directory (default ~/.config/mini-swe-agent) and loads <dir>/.env into os.environ.
Point it at a throwaway directory before anything can import it, so that the tests never write
to or read from the real home directory. Production code points it at the project's state
directory instead (coding_eval.mini_prompts does so when it is first imported).

The `socket_path` fixture gives the tests that run a Unix socket a path short enough for it: the
socket address is limited to 108 bytes, which pytest's tmp_path can exceed.
"""

import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

_MSWEA_CONFIG_DIR = tempfile.mkdtemp(prefix="coding-eval-mswea-")
os.environ["MSWEA_GLOBAL_CONFIG_DIR"] = _MSWEA_CONFIG_DIR


def pytest_unconfigure(config) -> None:
    shutil.rmtree(_MSWEA_CONFIG_DIR, ignore_errors=True)


@pytest.fixture
def socket_path() -> Iterator[Path]:
    """A path for a Unix socket that is short enough for the 108-byte address limit."""
    directory = Path(tempfile.mkdtemp(prefix="ce-"))
    yield directory / "bridge.sock"
    shutil.rmtree(directory, ignore_errors=True)
