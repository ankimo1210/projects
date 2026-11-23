"""Pinned local weights for the two ASR candidates and recording-wide diarization."""

import hashlib
import os
import tarfile
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
MODELS = {
    "turbo": (
        "dropbox-dash/faster-whisper-large-v3-turbo",
        "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf",
    ),
    "large-v3": ("Systran/faster-whisper-large-v3", "edaa852ec7e145841d8ffdb056a99866b5f0a478"),
}
FILES = {
    "turbo": {
        "config.json": "b0253ea6c0d3bea6b1e19e91a02acfd3b53f4467362efcb5a3e6b16c9b3a9b7e",
        "tokenizer.json": "297b13372ac43916285644fb9687add3cc62ee2a1adb60da3dc25cc94c1871fd",
        "model.bin": "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da",
    },
    "large-v3": {
        "config.json": "a9306624f5ec14270a014b647e5c316b6e03a662c369758d1b90697a7b0655b9",
        "tokenizer.json": "6d8cbd7cd0d8d5815e478dac67b85a26bbe77c1f5e0c6d76d1ce2abc0e5f21ca",
        "model.bin": "69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1",
    },
}
COMMON = {
    "preprocessor_config.json": "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711",
    "vocabulary.json": "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1",
}
SEGMENTATION = "sherpa-onnx-pyannote-segmentation-3-0"
EMBEDDING = "3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx"
SEGMENT_DIGEST = "220ad67ca923bef2fa91f2390c786097bf305bceb5e261d4af67b38e938e1079"
ARCHIVE_DIGEST = "24615ee884c897d9d2ba09bb4d30da6bb1b15e685065962db5b02e76e4996488"
EMBED_DIGEST = "f1ee61be04000b50392a63442e5dd9feaea7e81dddd494d3647cf1c3d88a1498"


def verified(path: Path, expected: str) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def download(url: str, target: Path, expected: str) -> None:
    if verified(target, expected):
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        partial = Path(stream.name)
    try:
        digest = hashlib.sha256()
        with urlopen(
            Request(url, headers={"User-Agent": "audio-transcriber/0.1"}), timeout=120
        ) as src:
            with partial.open("wb") as dest:
                while block := src.read(1024 * 1024):
                    digest.update(block)
                    dest.write(block)
        if digest.hexdigest() != expected:
            raise ValueError(f"{target.name} の SHA-256 が配布版と一致しません。")
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def setup(folder: Path, names: list[str]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in dict.fromkeys(names):
        repo, rev = MODELS[name]
        for filename, checksum in (COMMON | FILES[name]).items():
            print(f"{name} / {filename}", flush=True)
            download(
                f"https://huggingface.co/{repo}/resolve/{rev}/{filename}?download=true",
                folder / name / filename,
                checksum,
            )
    segment = folder / "segmentation.onnx"
    if not verified(segment, SEGMENT_DIGEST):
        with tempfile.TemporaryDirectory(dir=folder) as scratch:
            archive = Path(scratch) / "segmentation.tar.bz2"
            download(
                f"{RELEASES}/speaker-segmentation-models/{SEGMENTATION}.tar.bz2",
                archive,
                ARCHIVE_DIGEST,
            )
            with tarfile.open(archive) as bundle:
                with bundle.extractfile(f"{SEGMENTATION}/model.onnx") as source:
                    extracted = Path(scratch) / "model.onnx"
                    extracted.write_bytes(source.read())
            if not verified(extracted, SEGMENT_DIGEST):
                raise ValueError("話者モデルの SHA-256 が配布版と一致しません。")
            os.replace(extracted, segment)
    download(
        f"{RELEASES}/speaker-recongition-models/{EMBEDDING}",
        folder / "embedding.onnx",
        EMBED_DIGEST,
    )
    print("モデルの準備ができました。")
