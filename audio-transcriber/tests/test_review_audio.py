import hashlib
import json
import subprocess
import sys
import wave
from types import SimpleNamespace

import numpy as np
import pytest
from audio_transcriber import cli, engine


def stereo(tmp_path):
    rate = 16000
    source = tmp_path / "source.wav"
    samples = np.zeros((12 * rate, 2), dtype="<i2")
    samples[6 * rate : 7 * rate, 0] = 12000
    samples[9 * rate : 10 * rate, 1] = -8000
    with wave.open(str(source), "wb") as stream:
        stream.setparams((2, 2, rate, 0, "NONE", "not compressed"))
        stream.writeframes(samples.tobytes())
    return source


def bundle(source):
    return {
        "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "language": "en",
        "model": "turbo",
        "duration": 12.0,
        "items": [{"segment": {"id": 3, "start": 6.25, "end": 6.75, "text": "vote"}}],
    }


def test_verify_original_before_any_audio_processing(tmp_path, monkeypatch):
    from audio_transcriber import review_audio

    src = stereo(tmp_path)
    data = bundle(src)
    src.write_bytes(b"changed source")
    monkeypatch.setattr(review_audio, "_probe", lambda *_: pytest.fail("probe before verification"))
    monkeypatch.setattr(review_audio, "_load_asr", lambda *_: pytest.fail("loaded model"))
    with pytest.raises(ValueError, match="SHA-256"):
        review_audio.add_alternatives(data, src, tmp_path, ["turbo"], ["raw"], "cpu")


def test_source_replaced_after_hash_cannot_change_recognized_audio(tmp_path, monkeypatch):
    from audio_transcriber import review_audio

    src = stereo(tmp_path)
    data = bundle(src)
    models = tmp_path / "data" / "models"
    models.mkdir(parents=True)
    probe = review_audio._probe
    snapshots = []

    def replace_original(path):
        track = probe(path)
        snapshots.append(path)
        src.write_bytes(b"replaced before ffmpeg")
        return track

    monkeypatch.setattr(review_audio, "_probe", replace_original)
    monkeypatch.setattr(review_audio, "_load_asr", lambda *_: object())

    def recognize(_model, clip, _language):
        assert clip.max() > 0.1
        yield [(0, 0.1, "verified bytes")]

    monkeypatch.setattr(review_audio, "_recognize", recognize)
    review_audio.add_alternatives(data, src, models, ["turbo"], ["short"], "cpu")
    assert data["items"][0]["alternatives"][0]["segments"][0]["text"] == "verified bytes"
    (snapshot,) = snapshots
    assert snapshot.is_relative_to(models.parent)
    assert not snapshot.parent.exists()


def test_delayed_aac_stream_uses_saved_transcription_sample_axis(tmp_path, monkeypatch):
    from audio_transcriber import review_audio

    original = tmp_path / "original.wav"
    src = tmp_path / "delayed.m4a"
    pcm = np.zeros(12 * engine.RATE, dtype="<i2")
    pcm[96000:112000] = (12000 * np.sin(np.arange(16000) * 0.12)).astype("<i2")
    with wave.open(str(original), "wb") as out:
        out.setparams((1, 2, engine.RATE, 0, "NONE", "not compressed"))
        out.writeframes(pcm.tobytes())
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-itsoffset",
            "2",
            "-i",
            str(original),
            "-i",
            str(original),
            "-map",
            "0:a",
            "-map",
            "1:a",
            "-c:a",
            "aac",
            str(src),
        ],
        check=True,
    )
    saved = engine._decode(src, tmp_path / "saved.pcm", None, engine._probe(src))
    voiced = np.flatnonzero(abs(saved.astype(int)) > 6553.6)
    expected = (voiced[0] / 16000, (voiced[-1] + 1) / 16000)
    assert 6.0 < expected[0] < 6.1
    data = bundle(src)
    data["duration"] = len(saved) / 16000
    monkeypatch.setattr(review_audio, "_load_asr", lambda *_: object())

    def recognize(_model, clip, _language):
        active = np.flatnonzero(abs(clip) > 0.2)
        if active.size:
            yield [(active[0] / 16000, (active[-1] + 1) / 16000, "speech")]

    monkeypatch.setattr(review_audio, "_recognize", recognize)
    review_audio.add_alternatives(data, src, tmp_path, ["turbo"], ["short"], "cpu")
    recognized = data["items"][0]["alternatives"][0]["segments"]
    assert [(s["start"], s["end"]) for s in recognized] == [expected]


def test_denoised_audio_keeps_the_source_time_and_final_samples(tmp_path):
    from audio_transcriber.review_audio import _clip

    source = tmp_path / "impulses.wav"
    pcm = np.zeros(16000, dtype="<i2")
    pcm[[6400, 15920]] = 20000
    with wave.open(str(source), "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        out.writeframes(pcm.tobytes())
    samples = engine._decode(source, tmp_path / "impulses.pcm", None, engine._probe(source))
    filtered = _clip(samples, 3200, 16000, "denoise")
    assert len(filtered) == 12800
    assert np.argmax(abs(filtered[:6400])) == 3200
    assert np.argmax(abs(filtered[6400:])) == 6320


def test_long_mono_review_bounds_each_decode_and_keeps_boundary_words_once(tmp_path, monkeypatch):
    from audio_transcriber import review_audio

    src = tmp_path / "long.wav"
    pcm = np.zeros(72 * engine.RATE, dtype="<i2")
    for a, b in [(27.9, 28.1), (55.9, 56.1), (66.5, 67.0)]:
        pcm[round(a * engine.RATE) : round(b * engine.RATE)] = 2000
    with wave.open(str(src), "wb") as out:
        out.setparams((1, 2, engine.RATE, 0, "NONE", "not compressed"))
        out.writeframes(pcm.tobytes())
    data = bundle(src)
    data["duration"] = 72.0
    data["items"][0]["segment"].update(start=2.0, end=68.0)
    lengths = []

    def recognize(_asr, audio, _language):
        lengths.append(len(audio) / engine.RATE)
        active = np.flatnonzero(audio)
        for run in np.split(active, np.where(np.diff(active) > 1)[0] + 1):
            yield [(run[0] / engine.RATE, (run[-1] + 1) / engine.RATE, "yes")]

    monkeypatch.setattr(review_audio, "_recognize", recognize)
    monkeypatch.setattr(review_audio, "_load_asr", lambda *_: object())
    review_audio.add_alternatives(data, src, tmp_path, ["turbo"], ["left", "right"], "cpu")
    assert lengths == [28.5, 29.0, 16.5]
    (alternative,) = data["items"][0]["alternatives"]
    assert alternative["variant"] == "raw"
    assert [(s["start"], s["end"]) for s in alternative["segments"]] == [
        (27.9, 28.1),
        (55.9, 56.1),
        (66.5, 67.0),
    ]


def test_real_review_clips_keep_original_times_channels_and_model_identity(tmp_path, monkeypatch):
    from audio_transcriber import review_audio

    src = stereo(tmp_path)
    data = bundle(src)
    loaded = []

    def load(_root, name, device):
        loaded.append(name)
        return name

    def recognize(name, audio, language):
        assert language == "en"
        assert len(audio) <= 8.5 * engine.RATE
        voiced = np.flatnonzero(np.abs(audio) > 0.1)
        if voiced.size:
            gap = np.flatnonzero(np.diff(voiced) > 1) + 1
            for group in np.split(voiced, gap):
                yield [(group[0] / engine.RATE, (group[-1] + 1) / engine.RATE, name)]

    monkeypatch.setattr(review_audio, "_load_asr", load)
    monkeypatch.setattr(review_audio, "_recognize", recognize)
    review_audio.add_alternatives(
        data, src, tmp_path, ["turbo", "large-v3"], ["short", "left", "right"], "cpu"
    )
    assert loaded == ["turbo", "large-v3"]
    alternatives = data["items"][0]["alternatives"]
    assert [(a["model"], a["variant"]) for a in alternatives] == [
        (m, v) for m in ["turbo", "large-v3"] for v in ["short", "left", "right"]
    ]
    short, left, right = alternatives[:3]
    assert (short["start"], short["end"]) == (5.25, 7.75)
    assert (left["start"], left["end"]) == (2.25, 10.75)
    assert left["segments"] == [{"start": 6.0, "end": 7.0, "text": "turbo"}]
    assert right["segments"] == [{"start": 9.0, "end": 10.0, "text": "turbo"}]


@pytest.mark.parametrize("weak", ["word", "logprob", "no_speech", "strong"])
def test_model_uncertainty_flows_to_the_correct_attributed_text(weak):
    def segment(start, text, prob, score, no_speech):
        return SimpleNamespace(
            start=start,
            end=start + 0.4,
            text=text,
            avg_logprob=score,
            no_speech_prob=no_speech,
            words=[SimpleNamespace(start=start, end=start + 0.4, word=text, probability=prob)],
        )

    decoded = [
        segment(0.2, "first", 0.98, -0.2, 0.01),
        segment(
            0.8,
            "second",
            0.19 if weak == "word" else 0.98,
            -1.4 if weak == "logprob" else -0.2,
            0.8 if weak == "no_speech" else 0.01,
        ),
    ]
    model = SimpleNamespace(transcribe=lambda *a, **k: (decoded, None))
    pcm = np.full(32000, 2000, np.int16)
    rows = engine._transcribe(
        pcm,
        [(0, 32000)],
        [engine.Turn(0, 0.7, "s0"), engine.Turn(0.7, 2, "s1")],
        "en",
        model,
        lambda *_: None,
    )
    assert [(r["text"], r["speaker"], r["start"]) for r in rows] == [
        ("first", "s0", 0.2),
        ("second", "s1", 0.8),
    ]
    assert not rows[0].get("recognition_uncertain")
    assert bool(rows[1].get("recognition_uncertain")) == (weak != "strong")
    assert not rows[1]["review"]  # independent of speaker attribution


def test_review_cli_reads_only_completed_recording_and_prints_json(tmp_path, monkeypatch, capsys):
    key = "1" * 32
    source = stereo(tmp_path)
    folder = tmp_path / "recordings" / key
    folder.mkdir(parents=True)
    base = bundle(source)
    metadata = dict(
        id=key,
        filename=source.name,
        status="processing",
        sha256=base["sha256"],
        language="en",
        model="turbo",
    )
    result = dict(
        duration=12,
        speakers={"s0": "Person"},
        segments=[dict(id=3, start=6.25, end=6.75, speaker="s0", text="vote", review=True)],
    )
    (folder / "metadata.json").write_text(json.dumps(metadata))
    (folder / "result.json").write_text(json.dumps(result))
    monkeypatch.setenv("AUDIO_TRANSCRIBER_DATA", str(tmp_path))
    monkeypatch.setattr(
        sys, "argv", ["audio-transcriber", "review", key, "--segment", "3", "--device", "cpu"]
    )
    with pytest.raises(SystemExit):
        cli.main()
    assert not capsys.readouterr().out
    metadata["status"] = "complete"
    (folder / "metadata.json").write_text(json.dumps(metadata))
    cli.main()
    output = capsys.readouterr().out
    assert str(tmp_path) not in output
    assert json.loads(output)["items"][0]["segment"]["id"] == 3
    assert json.loads(output)["items"][0]["alternatives"] == []
    assert json.loads((folder / "result.json").read_text()) == result
