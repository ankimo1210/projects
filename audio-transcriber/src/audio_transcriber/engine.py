"""Local ASR and recording-wide speaker diarization, in source-recording seconds."""

import json
import subprocess
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

RATE = 16_000
MAX_SECONDS = 7_200
_INPUT = ["-protocol_whitelist", "file,pipe", "-format_whitelist", "wav,mp3,mov"]


@dataclass(frozen=True)
class Turn:
    start: float
    end: float
    speaker: str | int


@dataclass(frozen=True)
class AudioTrack:
    channels: int
    presented_samples: int | None = None
    padding_samples: int = 0


def _probe(source):
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            *_INPUT,
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=channels,codec_name,profile,duration_ts,time_base,sample_rate",
            "-of",
            "json",
            str(source.resolve()),
        ],
        capture_output=True,
    )
    streams = json.loads(probe.stdout or b"{}").get("streams", [])
    if probe.returncode or not streams or not streams[0].get("channels"):
        raise ValueError("WAV・MP3・M4A の音声を読み取れません。")
    stream = streams[0]
    channels = int(stream["channels"])
    if stream.get("codec_name") == "aac" and stream.get("duration_ts"):
        duration = int(stream["duration_ts"]) * Fraction(stream["time_base"])
        rate = int(stream["sample_rate"])
        if 0 < duration <= MAX_SECONDS and rate >= 7350:
            # AAC ends on a complete frame, even when the MP4 presentation ends
            # partway through it. HE-AAC doubles the frame's output sample count.
            frame = 2048 if stream.get("profile", "").startswith("HE-AAC") else 1024
            return AudioTrack(channels, round(duration * RATE), ceil(frame * RATE / rate) + 1)
    return AudioTrack(channels)


def _decode(source, target, channel, track):
    # A bounded extra AAC frame permits checking the actual decoded count
    # against the presentation duration. Never trim to an unverified declaration.
    sample_limit = MAX_SECONDS * RATE
    decode_limit = sample_limit + track.padding_samples + 1
    filters = [] if channel is None else [f"pan=mono|c0=c{channel}"]
    filters.extend([f"aresample={RATE}", f"atrim=end_sample={decode_limit}"])
    result = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            *_INPUT,
            "-i",
            str(source.resolve()),
            "-map",
            "0:a:0",
            "-af",
            ",".join(filters),
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "-f",
            "s16le",
            "-y",
            str(target),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if result.returncode or not target.stat().st_size:
        raise ValueError("音声のデコードに失敗しました。")
    count = target.stat().st_size // 2
    if track.presented_samples and 0 <= count - track.presented_samples <= track.padding_samples:
        count = track.presented_samples
    if count > sample_limit:
        raise ValueError("録音は2時間以内にしてください。")
    return np.memmap(target, dtype="<i2", mode="r", shape=(count,))


def _active_ranges(samples):
    """Keep all nonzero frames with padding, scanning the memory map in small blocks."""
    frame = RATE // 20
    full = len(samples) // frame * frame
    flags = np.zeros((len(samples) + frame - 1) // frame, dtype=bool)
    block = 60 * RATE
    for start in range(0, full, block):
        end = min(start + block, full)
        flags[start // frame : end // frame] = samples[start:end].reshape(-1, frame).any(axis=1)
    if full < len(samples):
        flags[-1] = samples[full:].any()
    active = np.flatnonzero(flags)
    if not len(active):
        return []
    padding = 6 * frame
    groups = np.split(active, np.flatnonzero(np.diff(active) > 13) + 1)
    return [
        (max(0, int(g[0]) * frame - padding), min(len(samples), (int(g[-1]) + 1) * frame + padding))
        for g in groups
    ]


def _float_audio(samples):
    return np.multiply(samples, 1 / 32768, dtype=np.float32)


def _diarize(compact, models, progress, speaker_count: int | None = None):
    import sherpa_onnx as so

    segmentation = models / "segmentation.onnx"
    embedding = models / "embedding.onnx"
    if not segmentation.is_file() or not embedding.is_file():
        raise FileNotFoundError("話者分析モデルを準備してください。")
    config = so.OfflineSpeakerDiarizationConfig(
        segmentation=so.OfflineSpeakerSegmentationModelConfig(
            pyannote=so.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(segmentation)),
            num_threads=4,
            provider="cpu",
        ),
        embedding=so.SpeakerEmbeddingExtractorConfig(
            model=str(embedding), num_threads=4, provider="cpu"
        ),
        clustering=so.FastClusteringConfig(
            num_clusters=-1 if speaker_count is None else speaker_count, threshold=0.93
        ),
        min_duration_on=0.10,
        min_duration_off=0.20,
    )
    if not config.validate():
        raise ValueError("話者分析モデルを読み込めません。")
    diarizer = so.OfflineSpeakerDiarization(config)
    last_percent = -1

    def update(done, total):
        nonlocal last_percent
        percent = int(100 * done / max(total, 1))
        if percent > last_percent:
            progress("話者の分析", 0.05 + 0.34 * min(1.0, percent / 100))
            last_percent = percent
        return 0

    duration = len(compact) / RATE
    if speaker_count is not None and len(compact) <= 10 * RATE:
        # The pinned pyannote model's single 10 s window bypasses native
        # clustering. One more sample invokes the recording-level clusterer.
        compact = np.pad(compact, (0, 10 * RATE + 1 - len(compact)))
    result = diarizer.process(compact, callback=update)
    turns = []
    for t in result.sort_by_start_time():
        start, end = max(0.0, float(t.start)), min(duration, float(t.end))
        if start < end:
            turns.append(Turn(start, end, int(t.speaker)))
    if speaker_count is not None and len({t.speaker for t in turns}) > speaker_count:
        raise ValueError(
            f"話者を指定の{speaker_count}人以内に区別できませんでした。"
            "人数を確認するか、自動推定で再試行してください。"
        )
    return turns


def _speaker_name(index):
    letters = ""
    index += 1
    while index:
        index, digit = divmod(index - 1, 26)
        letters = chr(65 + digit) + letters
    return "話者" + letters


def _recording_turns(samples, ranges, models, progress, speakers, speaker_count: int | None = None):
    offsets = [0]
    for start, end in ranges:
        offsets.append(offsets[-1] + end - start)
    compact = np.empty(offsets[-1], dtype=np.float32)
    for offset, (start, end) in zip(offsets, ranges, strict=False):
        np.multiply(samples[start:end], 1 / 32768, out=compact[offset : offset + end - start])
    options = {} if speaker_count is None else {"speaker_count": speaker_count}
    turns = _diarize(compact, models, progress, **options)
    ids = {}
    restored = []
    for turn in sorted(turns, key=lambda t: (t.start, t.end, t.speaker)):
        left, right = max(0, round(turn.start * RATE)), min(offsets[-1], round(turn.end * RATE))
        for i in range(bisect_right(offsets, left) - 1, bisect_left(offsets, right)):
            start, end = ranges[i]
            local_start = start + max(0, left - offsets[i])
            local_end = min(end, start + right - offsets[i])
            if local_start < local_end:
                if turn.speaker not in ids:
                    key = f"s{len(ids)}"
                    speakers[key] = _speaker_name(len(ids))
                    ids[turn.speaker] = key
                restored.append(Turn(local_start / RATE, local_end / RATE, ids[turn.speaker]))
    return sorted(restored, key=lambda t: t.start)


def _load_asr(models, model, device):
    import ctranslate2
    from faster_whisper import WhisperModel

    folder = models / model
    if not (folder / "tokenizer.json").is_file():
        raise FileNotFoundError("文字起こしモデルと tokenizer.json を準備してください。")
    if device == "auto":
        device = "cuda" if ctranslate2.get_cuda_device_count() else "cpu"
    return WhisperModel(
        str(folder.resolve()),
        device=device,
        compute_type="float16" if device == "cuda" else "int8",
        local_files_only=True,
        cpu_threads=4,
    )


def _recognize(model, clip, language):
    segments, _ = model.transcribe(
        clip,
        task="transcribe",
        language=None if language == "auto" else language,
        multilingual=language == "auto",
        word_timestamps=True,
        condition_on_previous_text=False,
        vad_filter=True,
        vad_parameters={"min_speech_duration_ms": 80, "speech_pad_ms": 250},
    )
    for segment in segments:
        weak_segment = segment.avg_logprob < -1.0 or segment.no_speech_prob >= 0.6
        if segment.words:
            yield [
                (w.start, w.end, w.word, weak_segment or w.probability < 0.4) for w in segment.words
            ]
        elif segment.text.strip():
            yield [(segment.start, segment.end, segment.text, weak_segment)]


def _assign(words, turns):
    rows = []
    for word in words:
        start, end, text = word[:3]
        overlaps = defaultdict(float)
        clipped = []
        simultaneous = False
        for t in turns:
            if t.start >= end:
                break
            left, right = max(start, t.start), min(end, t.end)
            if right > left:
                overlaps[t.speaker] += right - left
                if any(other != t.speaker and prev_end > left for other, prev_end in clipped):
                    simultaneous = True
                clipped.append((t.speaker, right))
        if overlaps:
            scores = sorted(overlaps, key=overlaps.get, reverse=True)
            speaker = scores[0]
            top = overlaps[speaker]
            review = simultaneous or top < (end - start) * 0.5
            if len(scores) > 1 and overlaps[scores[1]] >= 0.75 * top:
                review = True
        else:
            speaker, review = "unknown", True
        if rows and rows[-1]["speaker"] == speaker and start - rows[-1]["end"] < 1.0:
            rows[-1]["text"] += text
            rows[-1]["end"] = max(end, rows[-1]["end"])
            rows[-1]["review"] |= review
        else:
            rows.append(dict(start=start, end=end, speaker=speaker, text=text, review=review))
        if len(word) > 3 and word[3]:
            rows[-1]["recognition_uncertain"] = True
    for row in rows:
        row["text"] = row["text"].strip()
    return [r for r in rows if r["text"]]


def _windows(samples, start, end, turns):
    """Use pauses and speaker changes for local language detection, then cap ASR windows."""
    cuts = {start, end}
    # Measure 20 ms frames in blocks so a continuous two-hour input stays bounded.
    frame = RATE // 50
    full = start + (end - start) // frame * frame
    quiet = np.empty((full - start) // frame, dtype=bool)
    for lo in range(start, full, 60 * RATE):
        hi = min(full, lo + 60 * RATE)
        frames = samples[lo:hi].astype(np.float32).reshape(-1, frame)
        quiet[(lo - start) // frame : (hi - start) // frame] = (
            np.mean(frames * frames, axis=1) < 65**2
        )
    edges = np.flatnonzero(np.diff(quiet, prepend=False, append=False))
    for a, b in zip(edges[::2], edges[1::2], strict=True):
        if a and b < len(quiet) and b - a >= 25:
            cuts.add(start + (int(a) + int(b)) // 2 * frame)
    for prev, curr in pairwise(turns):
        if prev.speaker != curr.speaker and prev.end <= curr.start:
            cut = round((prev.end + curr.start) / 2 * RATE)
            if start < cut < end:
                cuts.add(cut)
    first = start
    for last in sorted(cuts - {start}):
        # Keep brief responses; only coalesce nearly identical cut points.
        if last < end and last - first < RATE // 4:
            continue
        while last - first > 28 * RATE:
            # Find the quietest 20 ms in the last three seconds before the cap.
            lo = first + 25 * RATE
            frames = samples[lo : lo + 3 * RATE].astype(np.float32).reshape(-1, frame)
            split = lo + int(np.argmin(np.mean(frames * frames, axis=1))) * frame + frame // 2
            yield first, split
            first = split
        yield first, last
        first = last


def _fixed_language_ranges(ranges):
    """Restore short pauses from the original audio so ASR can hear consecutive turns."""
    merged = []
    for start, end in ranges:
        if merged and start - merged[-1][1] <= 3 * RATE:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def _fixed_language_windows(samples, start, end):
    frame = RATE // 50
    while end - start > 28 * RATE:
        lo = start + 20 * RATE
        hi = min(start + 28 * RATE, end - 4 * RATE)
        audio = samples[lo : lo + (hi - lo) // frame * frame].astype(np.float32)
        power = np.mean(audio.reshape(-1, frame) ** 2, axis=1)
        # A faint participant can sit well below the absolute silence threshold.
        # Compare against the local noise floor before treating a pause as a cut.
        quiet_power = min(65**2, 1 + 2 * float(np.quantile(power, 0.1)))
        edges = np.flatnonzero(np.diff(power < quiet_power, prepend=False, append=False))
        pauses = [(a, b) for a, b in zip(edges[::2], edges[1::2], strict=True) if b - a >= 5]
        target = 4 * RATE // frame  # 24 seconds relative to the beginning of this window
        if pauses:
            a, b = min(pauses, key=lambda p: (p[0] - p[1], abs(sum(p) / 2 - target)))
            index = (int(a) + int(b)) // 2
        else:
            # With no clear pause, minimize 100 ms energy. The two ASR passes
            # share acoustic context so a word spanning this point remains audible.
            energy = np.convolve(power, np.ones(5), mode="valid")
            low = np.flatnonzero(energy == energy.min()) + 2
            index = int(low[np.argmin(abs(low - target))])
        cut = lo + index * frame
        yield start, cut
        start = cut
    yield start, end


def _reconcile_cut(previous, current, cut, context=0.25):
    """Resolve competing transcriptions in the context shared across the cut."""

    def candidates(groups):
        found = []
        for i, group in enumerate(groups):
            for j, word in enumerate(group):
                start, end, text = word[:3]
                if end > cut - context and start < cut + context:
                    token = "".join(c for c in text.casefold() if c.isalnum()) or text.strip()
                    found.append(((i, j), start, end, token))
        return found

    pairs = []
    right = candidates(current)
    for i, a, b, token in candidates(previous):
        for j, c, d, other in right:
            if token != other:
                continue
            overlap = min(b, d) - max(a, c)
            separate_owners = (a + b) / 2 < cut <= (c + d) / 2
            if overlap <= 0 and (overlap < -0.025 or separate_owners):
                continue
            keep_left = min(b, cut) - a >= d - max(c, cut)
            pairs.append((-overlap, abs((a + b) - (c + d)), i, j, keep_left))
    # Pair each observation at most once, preferring actual temporal overlap.
    # Two repetitions in either window therefore remain two in the transcript.
    matched_left, matched_right = set(), set()
    drop_left, drop_right = set(), set()
    for _, _, i, j, keep_left in sorted(pairs):
        if i in matched_left or j in matched_right:
            continue
        matched_left.add(i)
        matched_right.add(j)
        if keep_left:
            drop_right.add(j)
        else:
            drop_left.add(i)
    for groups, dropped in ((previous, drop_left), (current, drop_right)):
        for i, group in enumerate(groups):
            group[:] = [word for j, word in enumerate(group) if (i, j) not in dropped]


def _transcribe(samples, ranges, turns, language, asr, progress):
    rows = []
    # Turns can overlap. Prefix maximum end times allow a word window to find
    # the active turns without scanning the entire recording for every word.
    starts = [t.start for t in turns]
    ends = np.maximum.accumulate([t.end for t in turns])

    def relevant(lo, hi):
        return turns[bisect_right(ends, lo / RATE) : bisect_left(starts, hi / RATE)]

    def emit(groups):
        for group in groups:
            if group:
                nearby = relevant(round(group[0][0] * RATE), round(group[-1][1] * RATE))
                rows.extend(_assign(group, nearby))

    fixed_language = language != "auto"
    context = RATE // 2 if fixed_language else RATE // 4
    if fixed_language:
        ranges = _fixed_language_ranges(ranges)
    for start, end in ranges:
        previous = []
        windows = (
            _fixed_language_windows(samples, start, end)
            if fixed_language
            else _windows(samples, start, end, relevant(start, end))
        )
        for left, right in windows:
            lo, hi = max(start, left - context), min(end, right + context)
            clip = _float_audio(samples[lo:hi])
            current = []
            for words in _recognize(asr, clip, language):
                group = []
                for word in words:
                    begin, finish = word[:2]
                    a = min(hi, max(lo, lo + round(begin * RATE)))
                    b = min(hi, max(a, lo + round(finish * RATE)))
                    if a == b:
                        a, b = max(lo, a - RATE // 100), min(hi, b + RATE // 100)
                    group.append((a / RATE, b / RATE, *word[2:]))
                current.append(group)
            _reconcile_cut(previous, current, left / RATE, context / RATE)
            emit(previous)
            previous = current
            progress(right / len(samples))
        emit(previous)
    return rows


def analyze(
    source: Path,
    work: Path,
    language: str,
    channels: str,
    progress: Callable,
    models: Path,
    model: str,
    device: str,
    speaker_count: int | None = None,
) -> dict:
    """Transcribe one local file. All model paths are below the supplied models directory."""
    if language not in {"auto", "en", "ja", "zh"} or channels not in {"mixed", "separate"}:
        raise ValueError("言語または録音方式が不正です。")
    if model not in {"large-v3", "turbo"} or device not in {"cpu", "cuda", "auto"}:
        raise ValueError("認識モデルまたは実行デバイスが不正です。")
    if channels == "separate":
        speaker_count = None
    if speaker_count is not None and (
        type(speaker_count) is not int or not 1 <= speaker_count <= 2**31 - 1
    ):
        raise ValueError("話者人数は正の整数で指定してください。")
    progress("音声の準備", 0.0)
    track = _probe(source)
    tracks = range(track.channels) if channels == "separate" else [None]
    work.mkdir(parents=True, exist_ok=True)
    speakers = {}
    segments = []
    duration = 0.0
    asr = None
    with TemporaryDirectory(dir=work) as temp:
        for n, channel in enumerate(tracks):
            samples = _decode(source, Path(temp) / "audio.pcm", channel, track)
            duration = len(samples) / RATE
            ranges = _active_ranges(samples)
            if not ranges:
                continue
            if channel is None:
                progress("話者の分析", 0.05)
                options = {} if speaker_count is None else {"speaker_count": speaker_count}
                turns = _recording_turns(samples, ranges, models, progress, speakers, **options)
            else:
                key = f"s{channel}"
                speakers[key] = _speaker_name(channel)
                turns = [Turn(0, duration, key)]
            if asr is None:
                asr = _load_asr(models, model, device)

            def notify(fraction, track=n):
                progress("文字起こし", 0.4 + 0.59 * (track + fraction) / len(tracks))

            notify(0)
            segments.extend(_transcribe(samples, ranges, turns, language, asr, notify))
            del samples
    segments.sort(key=lambda r: (r["start"], r["end"], r["speaker"]))
    if channels == "separate":
        active = []
        for row in segments:
            active = [earlier for earlier in active if earlier["end"] > row["start"]]
            for earlier in active:
                if earlier["speaker"] != row["speaker"]:
                    row["review"] = earlier["review"] = True
            active.append(row)
    for i, row in enumerate(segments, start=1):
        row["id"] = i
        if row["speaker"] == "unknown":
            speakers["unknown"] = "話者不明"
    progress("完了", 1.0)
    result = dict(
        duration=duration,
        speakers=speakers,
        segments=segments,
        model=model,
        speaker_count=speaker_count,
    )
    detected = len(speakers.keys() - {"unknown"})
    if speaker_count is not None and detected < speaker_count:
        result["speaker_count_note"] = (
            f"指定は{speaker_count}人です。録音の発話から区別できたのは{detected}人です。"
            "発話が短い場合や声が似ている場合は、複数人を区別できないことがあります。"
        )
    return result
