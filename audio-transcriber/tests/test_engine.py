import json
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from audio_transcriber import engine


def wav(path, samples, rate=16000):
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(samples.shape[1] if samples.ndim == 2 else 1)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes(samples.astype("<i2").tobytes())
    return path


def run(tmp_path, path, mode="mixed", language="auto"):
    return engine.analyze(
        path, tmp_path / "work", language, mode, lambda *_: None, tmp_path, "turbo", "cpu"
    )


def test_digital_silence_does_not_require_weights(tmp_path):
    path = wav(tmp_path / "silence.wav", np.zeros(32000))
    result = run(tmp_path, path)
    assert result["duration"] == 2
    assert result["segments"] == []
    assert result["speakers"] == {}
    assert not list((tmp_path / "work").rglob("*.pcm"))


def test_duration_limit_counts_decoded_samples_and_cleans_up(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "MAX_SECONDS", 2)
    path = wav(tmp_path / "too-long.wav", np.zeros(32001))
    with pytest.raises(ValueError, match="2時間"):
        run(tmp_path, path)
    assert not list((tmp_path / "work").rglob("*.pcm"))
    path = wav(tmp_path / "at-limit.wav", np.zeros(32000))
    assert run(tmp_path, path)["duration"] == 2.0


def test_no_audio(tmp_path):
    path = tmp_path / "empty.wav"
    path.write_text("no audio")
    with pytest.raises(ValueError, match="音声"):
        run(tmp_path, path)


@pytest.mark.parametrize("extension", ["m4a", "mp3"])
def test_compressed_audio_is_resampled_and_measured_in_seconds(tmp_path, extension):
    source = wav(tmp_path / "source.wav", np.zeros(44100), rate=44100)
    encoded = tmp_path / f"recording.{extension}"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(source), str(encoded)], check=True)
    result = run(tmp_path, encoded)
    # AAC priming and final frame padding depend on the container and encoder.
    assert result["duration"] == pytest.approx(1, abs=0.025)
    assert result["segments"] == []


@pytest.mark.parametrize("duration,accepted", [(2.0, True), (2.01, False)])
def test_m4a_track_duration_distinguishes_aac_padding_from_real_excess(
    tmp_path, monkeypatch, duration, accepted
):
    monkeypatch.setattr(engine, "MAX_SECONDS", 2)
    source = wav(tmp_path / "input.wav", np.zeros(round(44100 * duration)), rate=44100)
    encoded = tmp_path / "input.m4a"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(source), str(encoded)], check=True)
    if accepted:
        assert run(tmp_path, encoded)["duration"] == 2.0
    else:
        with pytest.raises(ValueError, match="2時間"):
            run(tmp_path, encoded)


def test_understated_aac_duration_still_bounds_real_decoded_sample_count(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "MAX_SECONDS", 2)
    source = wav(tmp_path / "input.wav", np.zeros(44100 * 8), rate=44100)
    encoded = tmp_path / "input.m4a"
    real_run = subprocess.run
    real_run(["ffmpeg", "-v", "error", "-i", str(source), str(encoded)], check=True)
    byte_counts = []

    def run_with_understated_metadata(args, **kwargs):
        result = real_run(args, **kwargs)
        if args[0] == "ffprobe":
            metadata = json.loads(result.stdout)
            metadata["streams"][0]["duration_ts"] = 88200
            result.stdout = json.dumps(metadata).encode()
        elif args[0] == "ffmpeg":
            byte_counts.append(Path(args[-1]).stat().st_size)
        return result

    monkeypatch.setattr(engine.subprocess, "run", run_with_understated_metadata)
    with pytest.raises(ValueError, match="2時間"):
        run(tmp_path, encoded)
    assert len(byte_counts) == 1
    assert 64000 < byte_counts[0] < 66000


def test_word_assignment_preserves_short_overlapping_unknown_and_returning_speakers():
    turns = [
        engine.Turn(0, 2.2, "s0"),
        engine.Turn(1.9, 2.55, "s1"),
        engine.Turn(2.8, 3.3, "s2"),
        engine.Turn(4.0, 5.0, "s0"),
    ]
    words = [
        (0.0, 0.5, "Hello"),
        (0.6, 1.0, " again"),
        (1.95, 2.3, "はい"),
        (2.3, 2.5, "。"),
        (2.9, 3.1, " 好"),
        (3.5, 3.7, "?"),
        (4.1, 4.6, " OK"),
    ]
    rows = engine._assign(words, turns)
    assert [(r["speaker"], r["text"], r["review"]) for r in rows] == [
        ("s0", "Hello again", False),
        ("s1", "はい。", True),
        ("s2", "好", False),
        ("unknown", "?", True),
        ("s0", "OK", False),
    ]


def test_separate_channels_preserve_each_voice_and_original_times(tmp_path, monkeypatch):
    samples = np.zeros((16000 * 23, 2), dtype=np.int16)
    samples[8000:16000, 1] = -1000
    samples[16000 * 21 : 16000 * 22, 0] = 1000
    path = wav(tmp_path / "voices.wav", samples)
    monkeypatch.setattr(engine, "_load_asr", lambda *_: object())

    def recognize(_model, clip, language):
        assert language == "ja"
        voiced = np.flatnonzero(clip)
        yield [(voiced[0] / 16000, (voiced[-1] + 1) / 16000, "はい")]

    monkeypatch.setattr(engine, "_recognize", recognize)
    result = run(tmp_path, path, "separate", "ja")
    assert result["speakers"] == {"s1": "話者B", "s0": "話者A"}
    assert [(r["start"], r["end"], r["speaker"], r["review"]) for r in result["segments"]] == [
        (0.5, 1.0, "s1", False),
        (21.0, 22.0, "s0", False),
    ]
    assert len({r["id"] for r in result["segments"]}) == 2


def test_separate_channels_flag_only_overlapping_speakers(tmp_path, monkeypatch):
    samples = np.zeros((16000 * 4, 2), dtype=np.int16)
    samples[8000:32000, 0] = 1000
    samples[24000:48000, 1] = -1000
    samples[48000:56000, 0] = 1000
    path = wav(tmp_path / "voices.wav", samples)
    monkeypatch.setattr(engine, "_load_asr", lambda *_: object())

    def recognize(_model, clip, _language):
        voiced = np.flatnonzero(clip)
        yield [(voiced[0] / 16000, (voiced[-1] + 1) / 16000, "はい")]

    monkeypatch.setattr(engine, "_recognize", recognize)
    result = run(tmp_path, path, "separate")
    assert [(r["start"], r["end"], r["speaker"], r["review"]) for r in result["segments"]] == [
        (0.5, 2.0, "s0", True),
        (1.5, 3.0, "s1", True),
        (3, 3.5, "s0", False),
    ]


def test_mixed_stereo_uses_global_clusters_across_omitted_silence(tmp_path, monkeypatch):
    samples = np.zeros((16000 * 33, 2), dtype=np.int16)
    samples[16000:32000, 1] = 4000
    samples[16000 * 31 : 16000 * 32, 0] = 4000
    path = wav(tmp_path / "mixed.wav", samples)
    monkeypatch.setattr(engine, "_load_asr", lambda *_: object())

    def diarize(compact, models, progress):
        assert len(compact) < 6 * 16000
        voiced = np.flatnonzero(compact)
        splits = np.split(voiced, np.where(np.diff(voiced) > 1)[0] + 1)
        return [engine.Turn(v[0] / 16000, (v[-1] + 1) / 16000, 17) for v in splits]

    def recognize(_model, clip, language):
        voiced = np.flatnonzero(clip)
        yield [(voiced[0] / 16000, (voiced[-1] + 1) / 16000, "hey")]

    monkeypatch.setattr(engine, "_diarize", diarize)
    monkeypatch.setattr(engine, "_recognize", recognize)
    result = run(tmp_path, path)
    assert result["speakers"] == {"s0": "話者A"}
    assert [(r["start"], r["end"], r["speaker"]) for r in result["segments"]] == [
        (1.0, 2.0, "s0"),
        (31.0, 32.0, "s0"),
    ]


@pytest.mark.parametrize("second_hears_word", [True, False])
def test_word_straddling_asr_cut_occurs_once_even_if_timestamps_drift(
    monkeypatch, second_hears_word
):
    samples = np.full(8 * 16000, 500, dtype=np.int16)
    samples[0] = 1000
    turns = [engine.Turn(0, 4, "s0"), engine.Turn(4, 8, "s1")]

    def recognize(_model, clip, _language):
        if clip[0] > 0.02:
            # In the first case both windows claim the word. In the second
            # only the first window hears it and its midpoint falls beyond the cut.
            yield [(3.86 if second_hears_word else 3.99, 4.04, " Thanks")]
        else:
            if second_hears_word:
                yield [(0.17, 0.37, " thanks.")]
            yield [(1, 2, "Bye")]

    monkeypatch.setattr(engine, "_recognize", recognize)
    rows = engine._transcribe(samples, [(0, len(samples))], turns, "auto", None, lambda _: None)
    text = " ".join(r["text"].lower() for r in rows)
    assert text.count("thanks") == 1
    assert text.count("bye") == 1


@pytest.mark.parametrize(
    "left,right,expected",
    [
        ([(3.99, 4.08, "yes")], [(4.01, 4.20, "absolutely")], ["yes", "absolutely"]),
        ([(3.82, 3.92, "no")], [(3.93, 4.03, "no")], ["no"]),
        ([(3.82, 3.92, "no"), (3.94, 4.04, "no")], [(3.94, 4.05, "no")], ["no", "no"]),
        ([(3.87, 3.98, "no")], [(3.99, 4.12, "no")], ["no", "no"]),
    ],
)
def test_boundary_keeps_distinct_words_and_repetition(left, right, expected):
    left, right = [left], [right]
    engine._reconcile_cut(left, right, 4.0)
    assert [word[2] for sentence in left + right for word in sentence] == expected


@pytest.mark.parametrize("count", [1, 3])
def test_known_mixed_speaker_count_reaches_clustering_and_respects_foreground(
    tmp_path, monkeypatch, count
):
    import sherpa_onnx

    source = wav(tmp_path / "mixed.wav", np.full(5 * engine.RATE, 1000))
    (tmp_path / "segmentation.onnx").touch()
    (tmp_path / "embedding.onnx").touch()
    observed = []

    def offline(config):
        observed.append(config.clustering.num_clusters)
        turns = [engine.Turn(i + 0.1, i + 0.9, i) for i in range(config.clustering.num_clusters)]
        return SimpleNamespace(
            process=lambda *a, **kw: SimpleNamespace(sort_by_start_time=lambda: turns)
        )

    monkeypatch.setattr(sherpa_onnx, "OfflineSpeakerDiarization", offline)
    monkeypatch.setattr(engine, "_load_asr", lambda *_: object())
    monkeypatch.setattr(engine, "_recognize", lambda *_: [])
    result = engine.analyze(
        source,
        tmp_path / "work",
        "en",
        "mixed",
        lambda *_: None,
        tmp_path,
        "turbo",
        "cpu",
        speaker_count=count,
    )
    assert observed == [count]
    assert result["speaker_count"] == count
    assert list(result["speakers"]) == [f"s{i}" for i in range(count)]

    monkeypatch.setattr(
        engine, "_recognize", lambda *_: [[(0.2, 0.4, "hello"), (3.5, 3.8, "noise")]]
    )
    if count == 1:
        rows = engine.analyze(
            source,
            tmp_path / "work",
            "en",
            "mixed",
            lambda *_: None,
            tmp_path,
            "turbo",
            "cpu",
            speaker_count=1,
        )["segments"]
        assert [(r["speaker"], r["review"]) for r in rows] == [("s0", False), ("unknown", True)]


@pytest.mark.parametrize("count", [0, -1, True, 2.5])
def test_invalid_mixed_speaker_count_is_rejected(tmp_path, count):
    with pytest.raises(ValueError, match="人数"):
        engine.analyze(
            tmp_path / "unused",
            tmp_path,
            "ja",
            "mixed",
            lambda *_: None,
            tmp_path,
            "turbo",
            "cpu",
            speaker_count=count,
        )


def test_fixed_language_shares_asr_context_across_short_turns_and_pauses(monkeypatch):
    samples = np.zeros(48 * engine.RATE, dtype=np.int16)
    turns = []
    for i in range(20):
        start = 6400 + i * 38400
        end = start + 14400
        samples[start:end] = 1000 + i
        turns.append(engine.Turn(start / engine.RATE, end / engine.RATE, f"s{i % 2}"))
    clip_lengths = []

    def recognize(_asr, clip, language):
        assert language == "ja"
        clip_lengths.append(len(clip) / engine.RATE)
        for amplitude in sorted(np.unique(clip[clip != 0])):
            frames = np.flatnonzero(clip == amplitude)
            yield [
                (
                    frames[0] / engine.RATE,
                    (frames[-1] + 1) / engine.RATE,
                    str(round(amplitude * 32768)),
                )
            ]

    monkeypatch.setattr(engine, "_recognize", recognize)
    rows = engine._transcribe(
        samples, engine._active_ranges(samples), turns, "ja", None, lambda _: None
    )
    assert len(clip_lengths) == 2
    assert all(16 <= length <= 29 for length in clip_lengths)
    assert [(r["text"], r["start"], r["end"], r["speaker"]) for r in rows] == [
        (str(1000 + i), t.start, t.end, t.speaker) for i, t in enumerate(turns)
    ]


def test_fixed_language_prefers_quiet_near_cap_and_skips_distant_silence(monkeypatch):
    samples = np.full(123 * engine.RATE, 1000, dtype=np.int16)
    samples[25 * engine.RATE : 26 * engine.RATE] = 0
    samples[40 * engine.RATE : 120 * engine.RATE] = 0
    slices = []

    def recognize(_asr, clip, _language):
        slices.append(clip)
        return []

    monkeypatch.setattr(engine, "_recognize", recognize)
    engine._transcribe(samples, engine._active_ranges(samples), [], "zh", None, lambda _: None)
    assert len(slices) == 3
    # The first cut sits inside the second of genuine silence with real context.
    assert 25 < len(slices[0]) / engine.RATE <= 26.5
    assert sum(map(len, slices)) < 47 * engine.RATE


def test_fixed_language_cuts_in_silence_between_loud_and_quiet_voices():
    samples = np.full(40 * engine.RATE, 1500, dtype=np.int16)
    samples[20 * engine.RATE :] = 30
    samples[int(20.2 * engine.RATE) : int(21.4 * engine.RATE)] = 0
    windows = list(engine._fixed_language_windows(samples, 0, len(samples)))
    assert 20.2 < windows[0][1] / engine.RATE < 21.4


def test_known_count_uses_clustering_on_one_model_window_and_clips_padding(tmp_path, monkeypatch):
    import sherpa_onnx

    (tmp_path / "segmentation.onnx").touch()
    (tmp_path / "embedding.onnx").touch()

    def process(samples, callback):
        # The native single-window path returns segmentation slots before clustering.
        if len(samples) <= 10 * engine.RATE:
            rows = [engine.Turn(i, i + 0.5, i) for i in range(3)]
        else:
            rows = [engine.Turn(1, 2, 0), engine.Turn(8, 10.2, 1), engine.Turn(10, 10.5, 2)]
        return SimpleNamespace(sort_by_start_time=lambda: rows)

    monkeypatch.setattr(
        sherpa_onnx, "OfflineSpeakerDiarization", lambda config: SimpleNamespace(process=process)
    )
    actual = engine._diarize(
        np.ones(160000, np.float32), tmp_path, lambda *_: None, speaker_count=2
    )
    assert actual == [engine.Turn(1, 2, 0), engine.Turn(8, 10, 1)]


def test_native_excess_cannot_silently_assign_extra_labels(tmp_path, monkeypatch):
    import sherpa_onnx

    (tmp_path / "segmentation.onnx").touch()
    (tmp_path / "embedding.onnx").touch()
    rows = [engine.Turn(i, i + 0.5, i) for i in range(3)]
    monkeypatch.setattr(
        sherpa_onnx,
        "OfflineSpeakerDiarization",
        lambda config: SimpleNamespace(
            process=lambda *a, **k: SimpleNamespace(sort_by_start_time=lambda: rows)
        ),
    )
    with pytest.raises(ValueError, match="2人"):
        engine._diarize(np.ones(200000, np.float32), tmp_path, lambda *_: None, speaker_count=2)


def test_fewer_distinguishable_speakers_are_explained_without_extra_roles(tmp_path, monkeypatch):
    source = wav(tmp_path / "short.wav", np.full(8000, 1000))
    monkeypatch.setattr(engine, "_diarize", lambda *a, **kw: [engine.Turn(0.1, 0.4, 5)])
    monkeypatch.setattr(engine, "_load_asr", lambda *_: object())
    monkeypatch.setattr(engine, "_recognize", lambda *_: [[(0.1, 0.3, "yes")]])
    result = engine.analyze(
        source, tmp_path / "work", "en", "mixed", lambda *_: None, tmp_path, "turbo", "cpu", 3
    )
    assert result["speakers"] == {"s0": "話者A"}
    assert "3人" in result["speaker_count_note"] and "1人" in result["speaker_count_note"]
