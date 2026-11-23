"""Repeat local ASR on selected, hash-verified excerpts without changing saved results."""

import hashlib
import math
import os
import subprocess
from pathlib import Path
from stat import S_ISREG
from tempfile import TemporaryDirectory

import numpy as np

from .engine import (
    MAX_SECONDS,
    RATE,
    _decode,
    _float_audio,
    _load_asr,
    _probe,
    _recognize,
    _reconcile_cut,
)


def _clip(pcm, start, end, variant):
    samples = pcm[start:end]
    if variant != "denoise":
        return _float_audio(samples)
    # afftdn buffers two 12.5 ms hops. Flush its tail and trim that latency.
    delay = 2 * (RATE // 80)
    filters = [
        f"apad=pad_len={delay}",
        "highpass=f=65",
        "afftdn=nr=6:nf=-45",
        f"atrim=start_sample={delay}:end_sample={len(samples) + delay}",
    ]
    result = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-f",
            "s16le",
            "-ar",
            str(RATE),
            "-ac",
            "1",
            "-i",
            "pipe:0",
            "-af",
            ",".join(filters),
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "-f",
            "f32le",
            "pipe:1",
        ],
        input=samples.tobytes(),
        capture_output=True,
    )
    if result.returncode or not result.stdout:
        raise ValueError("指定した範囲の音声をデコードできません。")
    return np.frombuffer(result.stdout, dtype="<f4")


def _alternative(pcm, bounds, variant, model_name, model, language):
    start, end = bounds
    rows = []

    def emit(groups):
        for group in groups:
            if group:
                text = "".join(w[2] for w in group).strip()
                if text:
                    rows.append({"start": group[0][0], "end": group[-1][1], "text": text})

    # Keep individual decodes bounded even for older, unusually long segments.
    # Context words on adjacent excerpts are reconciled in original coordinates.
    previous = []
    for left in range(start, end, 28 * RATE):
        right = min(left + 28 * RATE, end)
        lo, hi = max(start, left - RATE // 2), min(end, right + RATE // 2)
        clip = _clip(pcm, lo, hi, variant)
        stop = min(hi, lo + len(clip))
        current = []
        for group in _recognize(model, clip, language):
            words = []
            for word in group:
                a = min(stop, max(lo, lo + round(word[0] * RATE)))
                b = min(stop, max(a, lo + round(word[1] * RATE)))
                words.append((a / RATE, b / RATE, word[2]))
            current.append(words)
        _reconcile_cut(previous, current, left / RATE, 0.5)
        emit(previous)
        previous = current
    emit(previous)
    rows.sort(key=lambda r: (r["start"], r["end"]))
    return {
        "model": model_name,
        "variant": variant,
        "start": start / RATE,
        "end": end / RATE,
        "segments": rows,
    }


def add_alternatives(bundle, source, models_dir, models, variants, device):
    """Hash a private snapshot, then use only its decoded sample axis for all candidates."""
    if not source.is_file():
        raise ValueError("元の録音に通常のファイルを指定してください。")
    with TemporaryDirectory(prefix=".review-", dir=models_dir.parent) as temp:
        folder = Path(temp)
        snapshot = folder / "source"
        with source.open("rb") as src, snapshot.open("x+b") as dest:
            info = os.fstat(src.fileno())
            # Reserve headroom for three two-hour PCM tracks within the 30 GiB workspace limit.
            if not S_ISREG(info.st_mode) or not 0 < info.st_size <= 29 * 1024**3:
                raise ValueError("元の録音は29 GiB以内の空でないファイルを指定してください。")
            remaining = info.st_size
            while remaining:
                block = src.read(min(1024 * 1024, remaining))
                if not block:
                    break
                dest.write(block)
                remaining -= len(block)
            if remaining or src.read(1):
                raise ValueError("音声の照合中に元ファイルの長さが変わりました。")
            dest.seek(0)
            if hashlib.file_digest(dest, "sha256").hexdigest() != bundle.get("sha256"):
                raise ValueError("元の録音とSHA-256が一致しません。")
        if bundle["items"]:
            _recognize_items(bundle, snapshot, models_dir, models, variants, device)


def _recognize_items(bundle, snapshot, models_dir, models, variants, device):
    track = _probe(snapshot)
    variants = list(
        dict.fromkeys(
            "raw" if v in {"left", "right"} and track.channels != 2 else v for v in variants
        )
    )
    duration = bundle["duration"]
    if not math.isfinite(duration) or not 0 < duration <= MAX_SECONDS:
        raise ValueError("保存された録音の長さが不正です。")
    for item in bundle["items"]:
        target = item["segment"]
        if not 0 <= target["start"] < target["end"] <= duration:
            raise ValueError("保存された発言の開始または終了時刻が不正です。")
        item["alternatives"] = []
    # Seeking the container is not the recording time axis when a:0 starts late.
    # The ordinary engine's mono decoder defines that axis, including AAC padding.
    indexes = {"left": 0, "right": 1}
    tracks = {
        index: _decode(snapshot, snapshot.parent / f"track-{index}.pcm", index, track)
        for index in dict.fromkeys(indexes.get(v) for v in variants)
    }
    for model_name in dict.fromkeys(models):
        model = _load_asr(models_dir, model_name, device)
        for item in bundle["items"]:
            target = item["segment"]
            for variant in variants:
                pcm = tracks[indexes.get(variant)]
                margin = 1 if variant == "short" else 4
                start = max(0, round((target["start"] - margin) * RATE))
                end = min(len(pcm), round(duration * RATE), round((target["end"] + margin) * RATE))
                if end <= start:
                    raise ValueError("保存された発言の時刻に対応する音声がありません。")
                item["alternatives"].append(
                    _alternative(pcm, (start, end), variant, model_name, model, bundle["language"])
                )
        del model  # Release VRAM before loading the second model.
