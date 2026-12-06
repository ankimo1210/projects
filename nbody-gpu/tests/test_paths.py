"""Where generated files go (always outside Git)."""

from __future__ import annotations

from pathlib import Path

from viz.paths import data_dir, snapshot_path


def test_data_dir_follows_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("NBODY_DATA_DIR", str(tmp_path / "elsewhere"))
    assert data_dir() == tmp_path / "elsewhere"


def test_data_dir_defaults_to_repository_data_folder(monkeypatch):
    monkeypatch.delenv("NBODY_DATA_DIR", raising=False)
    d = data_dir()
    assert d.parts[-2:] == ("_data", "nbody-gpu")
    assert (d.parents[1] / "nbody-gpu" / "pyproject.toml").exists()  # sibling of the project


def test_snapshot_path_is_timestamped_png(monkeypatch, tmp_path):
    monkeypatch.setenv("NBODY_DATA_DIR", str(tmp_path))
    p = snapshot_path("play")
    assert p.parent == Path(tmp_path) / "snapshots"
    assert p.name.startswith("play_") and p.suffix == ".png"
    assert len(p.stem) == len("play_20261126_203000")
