"""Compare the shipping ASR pipeline with identical inputs and fixed normalization."""

import argparse
import json
import re
import tempfile
import time
import unicodedata
from collections import defaultdict
from pathlib import Path

from audio_transcriber.engine import (
    RATE,
    Turn,
    _active_ranges,
    _decode,
    _load_asr,
    _probe,
    _transcribe,
)


def units(text, group):
    text = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    if group == "en":
        return re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)*", text)
    if group in {"ja", "zh"}:
        return [ch for ch in text if ch.isalnum()]
    return re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)*|[^\W\d_a-z]", text)


def distance(a, b):
    previous = list(range(len(b) + 1))
    for i, left in enumerate(a, 1):
        current = [i]
        for j, right in enumerate(b, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (left != right)))
        previous = current
    return previous[-1]


def compare(root, name):
    folder = root / "validation" / "speech"
    samples = json.loads((folder / "samples.json").read_text())
    model = _load_asr(root / "models", name, "cuda")
    scores = defaultdict(lambda: {"clips": 0, "errors": 0, "reference_units": 0})
    results = []
    started = time.monotonic()
    with tempfile.TemporaryDirectory(dir=folder) as work:
        for sample in samples:
            path = folder / sample["file"]
            pcm = _decode(path, Path(work) / "mono.pcm", None, _probe(path))
            turns = [Turn(0.0, len(pcm) / RATE, "s0")]
            rows = _transcribe(pcm, _active_ranges(pcm), turns, "auto", model, lambda _: None)
            hypothesis = " ".join(row["text"] for row in rows)
            group = sample["group"]
            reference = units(sample["text"], group)
            errors = distance(reference, units(hypothesis, group))
            scores[group]["clips"] += 1
            scores[group]["errors"] += errors
            scores[group]["reference_units"] += len(reference)
            results.append(dict(file=path.name, group=group, prediction=hypothesis, errors=errors))
            del pcm
    result = {
        "model": name,
        "seconds": round(time.monotonic() - started, 2),
        "scores": dict(scores),
        "results": results,
    }
    (folder / f"comparison-{name}.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2)
    )
    print(name, result["seconds"], dict(scores), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("models", nargs="+", choices=["turbo", "large-v3"])
    args = parser.parse_args()
    for candidate in args.models:
        compare(args.data, candidate)
