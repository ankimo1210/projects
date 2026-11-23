import hashlib
from pathlib import Path

import pytest


def test_corrupt_download_keeps_the_last_model(tmp_path):
    from audio_transcriber.models import download

    origin = tmp_path / "download.bin"
    origin.write_bytes(b"incomplete new model")
    target = tmp_path / "model.bin"
    target.write_bytes(b"working previous model")
    expected = hashlib.sha256(b"complete new model").hexdigest()
    with pytest.raises(ValueError, match="SHA-256"):
        download(origin.as_uri(), target, expected)
    assert target.read_bytes() == b"working previous model"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["download.bin", "model.bin"]


def test_verified_model_works_again_without_network(tmp_path):
    from audio_transcriber.models import download

    origin = tmp_path / "release"
    origin.write_bytes(b"weights")
    target = tmp_path / "nested" / "model.bin"
    digest = hashlib.sha256(b"weights").hexdigest()
    download(origin.as_uri(), target, digest)
    origin.unlink()
    download(origin.as_uri(), target, digest)
    assert target.read_bytes() == b"weights"


def test_setup_and_server_share_the_canonical_data_directory(monkeypatch, tmp_path):
    from audio_transcriber.cli import data_root

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("AUDIO_TRANSCRIBER_DATA", raising=False)
    root = Path(__file__).resolve().parents[2]
    assert data_root() == root / "_data" / "audio-transcriber"
    monkeypatch.setenv("AUDIO_TRANSCRIBER_DATA", str(tmp_path / "custom"))
    assert data_root() == tmp_path / "custom"
