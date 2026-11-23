import hashlib
import io
import json
import time
import wave
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient


def server(data):
    from audio_transcriber.web import create_app

    return TestClient(create_app(data, "turbo", "cpu"), base_url="http://localhost")


def silence():
    dest = io.BytesIO()
    with wave.open(dest, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        wav.writeframes(bytes(32000))
    return dest.getvalue()


def submit(client, body):
    response = client.post("/api/recordings", params={"filename": "会議.wav"}, content=body)
    assert response.status_code == 202, response.text
    return "/api/recordings/" + response.json()["id"]


def finished(client, url):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        item = client.get(url).json()
        assert 0 <= item["progress"] <= 1
        if item["status"] not in {"processing", "uploading"}:
            return item
        time.sleep(0.03)
    pytest.fail("録音が終了しませんでした")


def test_real_silent_audio_saves_result_and_stream_verification(tmp_path):
    audio = silence()
    with server(tmp_path) as client:
        url = submit(client, audio)
        data = finished(client, url)
        assert data["status"] == "complete", data
        assert data["duration"] == 1 and data["segments"] == []
        assert data["sha256"] == hashlib.sha256(audio).hexdigest()
        assert not list((tmp_path / "work").iterdir())
    with server(tmp_path) as client:
        assert client.get("/api/recordings").json()[0]["filename"] == "会議.wav"
        assert client.get(url).json()["language"] == "auto"
        assert client.post(url + "/verify", content=audio).status_code == 204
        assert client.post(url + "/verify", content=audio[:-1] + b"x").status_code == 409
        assert not list((tmp_path / "work").iterdir())


def test_failure_releases_slot_and_audio(tmp_path):
    with server(tmp_path) as client:
        failed = finished(client, submit(client, b"invalid"))
        assert failed["status"] == "failed" and failed["error"]
        assert not list((tmp_path / "work").iterdir())
        assert finished(client, submit(client, silence()))["status"] == "complete"


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({}, None),
        ({"speaker_count": 3}, 3),
        ({"channels": "separate", "speaker_count": 3}, None),
    ],
)
def test_speaker_count_reaches_engine_and_survives_reopening(tmp_path, params, expected):
    with server(tmp_path) as client:
        response = client.post(
            "/api/recordings", params={"filename": "会議.wav", **params}, content=silence()
        )
        assert response.status_code == 202
        meta = response.json()
        assert meta["speaker_count"] == expected
        url = "/api/recordings/" + meta["id"]
        assert finished(client, url)["status"] == "complete"
        result = tmp_path / "recordings" / meta["id"] / "result.json"
        assert json.loads(result.read_text())["speaker_count"] == expected
    with server(tmp_path) as client:
        assert client.get(url).json()["speaker_count"] == expected


def archive(data, status="complete"):
    key = uuid4().hex
    folder = data / "recordings" / key
    folder.mkdir(parents=True)
    meta = dict(
        id=key,
        filename="会議.wav",
        status=status,
        created="2026-11-23T01:00:00Z",
        language="auto",
        channels="mixed",
        progress=0,
        stage="音声の準備",
    )
    (folder / "metadata.json").write_text(json.dumps(meta))
    if status == "complete":
        result = dict(
            analysis_revision=7,
            duration=7200,
            speakers={"s0": "話者A", "s1": "話者B"},
            model="turbo",
            segments=[
                dict(id=1, start=2, end=4, speaker="s0", text="Hello.", review=True),
                dict(id=2, start=7199.125, end=7200, speaker="s0", text="再見。", review=False),
            ],
        )
        (folder / "result.json").write_text(json.dumps(result))
    return "/api/recordings/" + key


def test_edit_scopes_unknown_assignment_and_exports_survive_restart(tmp_path):
    url, other = archive(tmp_path), archive(tmp_path)
    with server(tmp_path) as client:
        result = client.patch(url + "/speakers/s0", json={"name": "佐藤"})
        assert result.json()["speakers"]["s0"] == "佐藤"
        changed = client.patch(url + "/segments/1", json={"new_name": "李", "review": False}).json()
        key = changed["segments"][0]["speaker"]
        assert changed["speakers"][key] == "李" and not changed["segments"][0]["review"]
        assert changed["segments"][1]["speaker"] == "s0"
        assert client.patch(url + "/segments/1", json={"speaker": "missing"}).status_code == 422
        assert client.patch(url + "/segments/9", json={"speaker": "s0"}).status_code == 404
        assert client.patch(url + "/segments/1", json={"speaker": "s1"}).status_code == 200
        assert client.patch(url + "/speakers/s0", json={"name": "A\nB"}).status_code == 422
    with server(tmp_path) as client:
        assert client.get(other).json()["speakers"]["s0"] == "話者A"
        assert client.get(url).json()["analysis_revision"] == 7
        txt = client.get(url + "/export/txt")
        assert "話者B" in txt.text and "01:59:59" in txt.text and "佐藤" in txt.text
        srt = client.get(url + "/export/srt")
        assert "01:59:59,125 --> 02:00:00,000\n佐藤" in srt.text
        assert "attachment" in srt.headers["content-disposition"]


def test_recovery_preserves_completed_and_cleans_only_managed_work(tmp_path):
    complete = archive(tmp_path)
    abandoned = archive(tmp_path, "processing")
    for url in [complete, abandoned]:
        scratch = tmp_path / "work" / url.rsplit("/", 1)[-1]
        scratch.mkdir(parents=True)
        (scratch / "audio.pcm").write_bytes(b"audio")
    unrelated = tmp_path / "work" / "my-files"
    unrelated.mkdir()
    with server(tmp_path) as client:
        assert client.get(abandoned).json()["status"] == "interrupted"
        assert client.get(complete).json()["segments"][1]["text"] == "再見。"
        assert list((tmp_path / "work").iterdir()) == [unrelated]


def test_invalid_or_cross_origin_requests_never_create_recordings(tmp_path):
    with server(tmp_path) as client:
        path = "/api/recordings?filename=a.wav"
        assert client.post(path, headers={"origin": "http://elsewhere.example"}).status_code == 403
        assert (
            client.get("/api/recordings", headers={"host": "elsewhere.example"}).status_code == 403
        )
        for params in (
            {"filename": "../escape.wav"},
            {"filename": "a.exe"},
            {"filename": "a.wav", "language": "xx"},
            {"filename": "a.wav", "channels": "stereo"},
            *({"filename": "a.wav", "speaker_count": n} for n in ("0", "-2", "2.5", "2147483648")),
        ):
            assert client.post("/api/recordings", params=params).status_code == 422
        assert client.get("/api/recordings").json() == []
        assert client.get("/api/recordings/models").status_code == 404


def test_active_upload_is_visible_and_excludes_another_job(tmp_path):
    # ASGI's in-process HTTP client buffers a sync iterator before calling the app.
    # Use an async client so the server is already reading when the next request arrives.
    import asyncio

    import httpx
    from audio_transcriber.web import create_app

    async def exercise():
        app = create_app(tmp_path, "turbo", "cpu")
        entered, release = asyncio.Event(), asyncio.Event()

        async def chunks():
            yield silence()
            entered.set()
            await release.wait()

        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://localhost"
            ) as client:
                first = asyncio.create_task(
                    client.post("/api/recordings?filename=a.wav", content=chunks())
                )
                await asyncio.wait_for(entered.wait(), timeout=5)
                try:
                    assert (await client.get("/api/recordings")).json()[0]["status"] == "uploading"
                    second = await client.post("/api/recordings?filename=b.wav", content=silence())
                    assert second.status_code == 409
                finally:
                    release.set()
                    assert (await first).status_code == 202

    asyncio.run(exercise())


def test_failed_first_metadata_write_keeps_history_and_next_submission_usable(
    tmp_path, monkeypatch
):
    from audio_transcriber import jobs

    archived = archive(tmp_path)
    with server(tmp_path) as client:

        def disk_full(path, item):
            raise OSError("No space left on device")

        with monkeypatch.context() as patched:
            patched.setattr(jobs, "write_json", disk_full)
            with pytest.raises(OSError, match="No space left on device"):
                client.post("/api/recordings?filename=lost.wav", content=silence())
        history = client.get("/api/recordings")
        assert history.status_code == 200
        assert [item["id"] for item in history.json()] == [archived.rsplit("/", 1)[1]]
        assert finished(client, submit(client, silence()))["status"] == "complete"


def test_committed_result_survives_failed_completion_metadata_and_restart(tmp_path, monkeypatch):
    from audio_transcriber import jobs

    write = jobs.write_json
    with server(tmp_path) as client:

        def fail_completion(path, item):
            if path.name == "metadata.json" and item.get("status") == "complete":
                raise OSError("No space left on device")
            write(path, item)

        with monkeypatch.context() as patched:
            patched.setattr(jobs, "write_json", fail_completion)
            url = submit(client, silence())
            item = finished(client, url)
            assert item["status"] == "complete" and item["duration"] == 1
    # Older servers could mark already committed results as failed.
    metadata = tmp_path / "recordings" / item["id"] / "metadata.json"
    metadata.write_text(
        json.dumps(json.loads(metadata.read_text()) | {"status": "failed", "error": "disk full"})
    )
    with server(tmp_path) as client:
        restored = client.get(url).json()
        assert restored["status"] == "complete" and restored["duration"] == 1
        assert "error" not in restored
        assert client.get(url + "/export/srt").status_code == 200


def test_review_download_and_atomic_patch_reject_wrong_or_stale_proposals(tmp_path):
    url = archive(tmp_path)
    key = url.rsplit("/", 1)[1]
    changes = [
        {"id": 1, "before": "Hello.", "text": "Hello!", "reason": "原音を確認"},
        {"id": 2, "before": "旧本文", "text": "再見", "reason": "原音を確認"},
    ]
    with server(tmp_path) as client:
        download = client.get(url + "/review")
        assert download.status_code == 200
        assert "attachment" in download.headers["Content-Disposition"]
        bundle = download.json()
        assert bundle["recording_id"] == key
        assert bundle["items"][0]["segment"]["id"] == 1
        for recording_id in (uuid4().hex, key):
            response = client.patch(
                url + "/review", json={"recording_id": recording_id, "changes": changes}
            )
            assert response.status_code == 409
        assert client.get(url).json()["segments"][0]["text"] == "Hello."
        assert client.get("/api/recordings/missing/review").status_code == 404
        assert (
            client.patch(
                url + "/review",
                json={"recording_id": key, "changes": [{**changes[0], "reason": ""}]},
            ).status_code
            == 422
        )


def test_review_exclusions_reindex_exports_and_restore_original_after_restart(tmp_path):
    url = archive(tmp_path)
    key = url.rsplit("/", 1)[1]
    drop = {"id": 1, "before": "Hello.", "text": "", "reason": "無音区間の誤認識"}
    with server(tmp_path) as client:
        response = client.patch(url + "/review", json={"recording_id": key, "changes": [drop]})
        assert response.status_code == 200
        first = response.json()["segments"][0]
        assert first["text"] == "" and first["recognized_text"] == "Hello."
        assert first["speaker"] == "s0" and first["start"] == 2
        srt = client.get(url + "/export/srt").text
        assert srt.startswith("1\n01:59:59,125") and "Hello." not in srt
        txt = client.get(url + "/export/txt").text
        assert len(txt.splitlines()) == 1 and "再見。" in txt
    with server(tmp_path) as client:
        restore = {**drop, "before": "", "text": "Hello.", "reason": "元の認識文に戻す"}
        response = client.patch(url + "/review", json={"recording_id": key, "changes": [restore]})
        first = response.json()["segments"][0]
        assert first["id"] == 1 and first["text"] == "Hello." and "text_correction" not in first
        assert "2\n01:59:59,125" in client.get(url + "/export/srt").text


def test_review_can_restore_a_legacy_transcript_verbatim(tmp_path):
    url = archive(tmp_path)
    key = url.rsplit("/", 1)[1]
    path = tmp_path / "recordings" / key / "result.json"
    record = json.loads(path.read_text())
    original = "旧版の原文\n" + "あ" * 6001
    record["segments"][0]["text"] = original
    path.write_text(json.dumps(record))
    with server(tmp_path) as client:
        change = {"id": 1, "before": original, "text": "短い本文", "reason": "聞き取りを確認"}
        assert (
            client.patch(
                url + "/review", json={"recording_id": key, "changes": [change]}
            ).status_code
            == 200
        )
        restore = {"id": 1, "before": "短い本文", "restore": True, "reason": "元の認識文に戻す"}
        response = client.patch(url + "/review", json={"recording_id": key, "changes": [restore]})
        assert response.status_code == 200
        row = client.get(url).json()["segments"][0]
        assert row["text"] == original and "text_correction" not in row
