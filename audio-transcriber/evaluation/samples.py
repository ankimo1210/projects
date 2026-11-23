"""Fetch a small, deterministic set of public human recordings for local evaluation."""

import csv
import hashlib
import io
import json
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

FLEURS = "https://huggingface.co/datasets/google/fleurs/resolve/70bb2e84b976b7e960aa89f1c648e09c59f894dd/data"
CS = "https://huggingface.co/datasets/byan/cs-fleurs/resolve/0cdbf166c5517ae4b6eb1c54248522eedec53017/read/test"


def record(folder, key, lang, text, audio):
    path = folder / f"{key}.wav"
    path.write_bytes(audio)
    return {
        "file": path.name,
        "group": lang,
        "text": text,
        "sha256": hashlib.sha256(audio).hexdigest(),
    }


def fleurs(folder, locale, lang):
    with urlopen(f"{FLEURS}/{locale}/test.tsv", timeout=60) as response:
        rows = {r[1]: r for r in csv.reader(io.StringIO(response.read().decode()), delimiter="\t")}
    seen = set()
    samples = []
    with urlopen(f"{FLEURS}/{locale}/audio/test.tar.gz", timeout=90) as response:
        with tarfile.open(fileobj=response, mode="r|gz") as archive:
            for member in archive:
                filename = Path(member.name).name
                if not member.isfile() or filename not in rows:
                    continue
                entry = rows[filename]
                if entry[0] in seen:
                    continue
                seen.add(entry[0])
                audio = archive.extractfile(member).read()
                samples.append(record(folder, f"{lang}-{filename[:-4]}", lang, entry[2], audio))
                if len(samples) == 6:
                    break
    if len(samples) != 6:
        raise ValueError(f"Insufficient test samples for {locale}")
    return samples


def switches(folder):
    with urlopen(f"{CS}/metadata.jsonl", timeout=60) as response:
        examples = [json.loads(line) for line in response]
    samples = []
    for language in ("jpn-eng", "cmn-eng"):
        # One example per sentence. The Japanese read subset has a single speaker.
        cap = max(2, 4 // len({r["speaker"] for r in examples if r["language"] == language}))
        seen, counts = set(), {}
        for item in examples:
            if item["language"] != language:
                continue
            speaker = item["speaker"]
            sentence = item["id"].rsplit("_", 1)[0]
            if sentence in seen or counts.get(speaker, 0) >= cap:
                continue
            with urlopen(f"{CS}/{item['file_name']}", timeout=60) as response:
                samples.append(record(folder, item["id"], language, item["text"], response.read()))
            seen.add(sentence)
            counts[speaker] = counts.get(speaker, 0) + 1
            if len(seen) == 4:
                break
        if len(seen) != 4:
            raise ValueError(f"Insufficient code-switched samples for {language}")
    return samples


def main(folder):
    folder.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [
            pool.submit(fleurs, folder, locale, lang)
            for locale, lang in (("en_us", "en"), ("ja_jp", "ja"), ("cmn_hans_cn", "zh"))
        ]
        jobs.append(pool.submit(switches, folder))
        rows = [row for job in jobs for row in job.result()]
    (folder / "samples.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2))
    print(f"Prepared {len(rows)} recordings.")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
