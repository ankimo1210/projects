"""Check a two-hour PCM file with known real utterances at widely separated times."""

import argparse
import json
import resource
import struct
import subprocess
import time
from pathlib import Path

from audio_transcriber.engine import RATE, analyze


def build(root):
    destination = root / "validation" / "long"
    destination.mkdir(parents=True, exist_ok=True)
    path = destination / "meeting-2h.wav"
    samples = root / "validation" / "speech"
    refs = json.loads((samples / "samples.json").read_text())
    size = 7200 * RATE * 2
    cues = []
    with path.open("wb") as out:
        out.write(
            struct.pack(
                "<4sI4s4sIHHIIHH4sI",
                b"RIFF",
                size + 36,
                b"WAVE",
                b"fmt ",
                16,
                1,
                1,
                RATE,
                2 * RATE,
                2,
                16,
                b"data",
                size,
            )
        )
        out.truncate(44 + size)
        for second, language in ((2, "en"), (24, "ja"), (3600, "zh"), (None, "en")):
            selected = next(row for row in refs if row["group"] == language)
            audio = subprocess.check_output(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-i",
                    str(samples / selected["file"]),
                    "-ar",
                    str(RATE),
                    "-ac",
                    "1",
                    "-f",
                    "s16le",
                    "-",
                ]
            )
            offset = (
                second * RATE if second is not None else size // 2 - RATE // 5 - len(audio) // 2
            )
            out.seek(44 + offset * 2)
            out.write(audio)
            cues.append((offset / RATE, (offset + len(audio) // 2) / RATE))
    return path, cues


def run(root, model):
    path, cues = build(root)
    before = time.monotonic()
    result = analyze(
        path, path.parent, "auto", "mixed", lambda *_: None, root / "models", model, "cuda"
    )
    elapsed = time.monotonic() - before
    turns = result["segments"]
    groups = [[s for s in turns if a <= (s["start"] + s["end"]) / 2 <= b] for a, b in cues]
    if result["duration"] != 7200 or not all(groups):
        raise RuntimeError("Missing speech or incorrect recording duration")
    dominant = [max(group, key=lambda s: s["end"] - s["start"])["speaker"] for group in groups]
    if dominant[0] != dominant[-1] or len(set(dominant[:3])) != 3:
        raise RuntimeError(f"Unexpected speaker assignments: {dominant}")
    summary = dict(
        duration=result["duration"],
        cues=len(cues),
        detected=len(result["speakers"]),
        dominant=dominant,
        final_segment_seconds=turns[-1]["end"],
        wall_seconds=round(elapsed, 2),
        peak_mib=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),
    )
    (path.parent / "summary.json").write_text(json.dumps(summary, indent=2))
    print(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--model", default="turbo", choices=["turbo", "large-v3"])
    args = parser.parse_args()
    run(args.data, args.model)
