"""Evaluate speaker time on two AMI meetings, with speaker-independent ID matching."""

import argparse
import io
import itertools
import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from urllib.request import urlopen
from xml.etree import ElementTree

import numpy as np

SHARD = "https://huggingface.co/datasets/diarizers-community/ami/resolve/8cdaae2eaf968f3b000b6eb1204ab9b8db006ed0/sdm/test-00000-of-00003.parquet"
MANUAL = "https://groups.inf.ed.ac.uk/ami/AMICorpusAnnotations/ami_public_manual_1.6.2.zip"
START, END = 60, 180


def prepare(root):
    import pyarrow.parquet as pq

    root.mkdir(parents=True, exist_ok=True)
    with urlopen(MANUAL, timeout=90) as response:
        manual = zipfile.ZipFile(io.BytesIO(response.read()))
    with tempfile.TemporaryFile(dir=root) as tmp, urlopen(SHARD, timeout=90) as response:
        shutil.copyfileobj(response, tmp, 1024 * 1024)
        tmp.seek(0)
        batches = pq.ParquetFile(tmp).iter_batches(batch_size=1)
        for name in ("ami", "ami-holdout"):
            out = root / name
            out.mkdir(exist_ok=True)
            row = next(batches).to_pylist()[0]
            audio = row["audio"]
            meeting = re.search(r"[A-Z]{2}\d{4}[a-z]?", audio["path"])[0]
            with tempfile.NamedTemporaryFile(dir=out) as full:
                full.write(audio["bytes"])
                full.flush()
                subprocess.run(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-v",
                        "error",
                        "-y",
                        "-ss",
                        str(START),
                        "-i",
                        full.name,
                        "-t",
                        str(END - START),
                        "-ar",
                        "16000",
                        "-ac",
                        "1",
                        str(out / "meeting.wav"),
                    ],
                    check=True,
                )
            turns = [
                [max(0, a - START), min(b, END) - START, s]
                for a, b, s in zip(
                    row["timestamps_start"], row["timestamps_end"], row["speakers"], strict=True
                )
                if b > START and a < END
            ]
            meta = next(n for n in manual.namelist() if n.endswith("/meetings.xml"))
            meeting_node = next(
                n
                for n in ElementTree.fromstring(manual.read(meta)).iter()
                if n.get("observation") == meeting
            )
            agents = {
                c.get("nxt_agent"): c.get("global_name") for c in meeting_node if c.get("nxt_agent")
            }
            words = []
            for member in manual.namelist():
                filename = Path(member).name
                if (
                    "/words/" not in "/" + member
                    or not filename.startswith(meeting + ".")
                    or not filename.endswith("words.xml")
                ):
                    continue
                who = filename.split(".")[1]
                for el in ElementTree.fromstring(manual.read(member)):
                    if (
                        el.tag.split("}")[-1] != "w"
                        or not el.text
                        or "starttime" not in el.attrib
                        or "endtime" not in el.attrib
                    ):
                        continue
                    a, b = float(el.attrib["starttime"]), float(el.attrib["endtime"])
                    if START <= (a + b) / 2 < END:
                        words.append([round(a - START, 3), round(b - START, 3), who, el.text])
            gold = {
                "meeting": meeting,
                "start": START,
                "end": END,
                "turns": turns,
                "agents": agents,
            }
            (out / "gold.json").write_text(json.dumps(gold))
            (out / "words.json").write_text(json.dumps(sorted(words), ensure_ascii=False))
            print(name, meeting, len(turns), "turns,", len(words), "words", flush=True)
    manual.close()


def error_rate(ref, hyp):
    # DER without a collar; overlap counts once per active reference speaker.
    refs = sorted({r[2] for r in ref})
    hyps = sorted({r[2] for r in hyp})
    boundaries = sorted({t for rows in (ref, hyp) for a, b, _ in rows for t in (a, b)})
    co = np.zeros((len(refs), len(hyps)))
    miss = false = total = paired = 0
    for a, b in itertools.pairwise(boundaries):
        mid, dur = (a + b) / 2, b - a
        truth = {s for x, y, s in ref if x <= mid < y}
        pred = {s for x, y, s in hyp if x <= mid < y}
        total += len(truth) * dur
        miss += max(0, len(truth) - len(pred)) * dur
        false += max(0, len(pred) - len(truth)) * dur
        paired += min(len(truth), len(pred)) * dur
        for r in truth:
            for h in pred:
                co[refs.index(r), hyps.index(h)] += dur
    # AMI has four reference speakers. Dynamic programming bounds complexity
    # even when the detector splits one participant into many clusters.
    states = {0: (0.0, {})}
    for j, h in enumerate(hyps):
        new = states.copy()
        for mask, (score, mapping) in states.items():
            for i, r in enumerate(refs):
                key = mask | (1 << i)
                if key == mask:
                    continue
                value = score + co[i, j]
                if value > new.get(key, (-1, {}))[0]:
                    new[key] = value, {**mapping, h: r}
        states = new
    correct, mapping = max(states.values(), key=lambda v: v[0])
    confusion = max(0, paired - correct)
    return {
        "reference_speakers": len(refs),
        "detected": len(hyps),
        "speaker_seconds": total,
        "der_percent": 100 * (miss + false + confusion) / total,
        "miss": miss,
        "false_alarm": false,
        "confusion": confusion,
        "mapping": mapping,
    }


def diarization(folder, models, thresholds):
    from unittest.mock import patch

    import sherpa_onnx as so
    from audio_transcriber.engine import _active_ranges, _decode, _probe, _recording_turns

    gold = json.loads((folder / "gold.json").read_text())
    original = so.FastClusteringConfig
    results = {}
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        audio = folder / "meeting.wav"
        pcm = _decode(audio, Path(temp) / "mono.pcm", None, _probe(audio))
        for threshold in thresholds:

            def with_threshold(*args, value=threshold, **kwargs):
                return original(*args, **(kwargs | {"threshold": value}))

            with patch.object(so, "FastClusteringConfig", with_threshold):
                turns = _recording_turns(pcm, _active_ranges(pcm), models, lambda *_: None, {})
            score = error_rate(gold["turns"], [(t.start, t.end, t.speaker) for t in turns])
            results[str(threshold)] = score
            print(
                folder.name,
                threshold,
                score["detected"],
                round(score["der_percent"], 2),
                flush=True,
            )
    (folder / "diarization.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("action", choices=["prepare", "ami", "ami-holdout"])
    parser.add_argument("thresholds", nargs="*", type=float)
    args = parser.parse_args()
    validation = args.data / "validation"
    if args.action == "prepare":
        prepare(validation)
    else:
        diarization(validation / args.action, args.data / "models", args.thresholds)
