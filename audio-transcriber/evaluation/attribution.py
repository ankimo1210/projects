"""Count verbatim recognized turns whose assigned speaker disagrees with AMI annotations."""

import argparse
import json
from pathlib import Path

from audio_transcriber.engine import analyze
from compare import units


def run(root, subset):
    folder = root / "validation" / subset
    gold = json.loads((folder / "gold.json").read_text())
    words = json.loads((folder / "words.json").read_text())
    mapping = json.loads((folder / "diarization.json").read_text())["0.93"]["mapping"]
    result = analyze(
        folder / "meeting.wav",
        folder,
        "auto",
        "mixed",
        lambda *_: None,
        root / "models",
        "turbo",
        "cuda",
    )
    exact = wrong = unknown = 0
    for row in result["segments"]:
        hyp = units(row["text"], "en")
        if not hyp:
            continue
        candidates = []
        for letter, person in gold["agents"].items():
            context = [
                w
                for a, b, who, w in words
                if who == letter and row["start"] - 0.75 <= (a + b) / 2 <= row["end"] + 0.75
            ]
            tokens = units(" ".join(context), "en")
            if any(tokens[i : i + len(hyp)] == hyp for i in range(len(tokens) - len(hyp) + 1)):
                candidates.append(person)
        if len(candidates) != 1:
            continue
        exact += 1
        predicted = mapping.get(row["speaker"])
        unknown += predicted is None
        wrong += predicted is not None and predicted != candidates[0]
    summary = dict(
        rows=len(result["segments"]),
        uniquely_verbatim=exact,
        wrong_speaker=wrong,
        unmapped_or_unknown=unknown,
    )
    (folder / "attribution.json").write_text(json.dumps(summary, indent=2))
    print(subset, summary, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("subset", choices=["ami", "ami-holdout"])
    args = parser.parse_args()
    run(args.root, args.subset)
