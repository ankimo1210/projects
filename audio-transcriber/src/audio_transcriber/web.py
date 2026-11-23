"""Loopback API and Japanese recording editor."""

import asyncio
import hashlib
import unicodedata
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict
from starlette.requests import ClientDisconnect

from .jobs import Jobs, read_json, write_json
from .review import ReviewConflictError, ReviewPatch, apply_text_changes, review_bundle

STATIC = Path(__file__).with_name("static")


class Rename(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str


class SegmentEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    speaker: str | None = None
    new_name: str | None = None
    review: bool | None = None


def name_value(name, limit):
    name = name.strip()
    if not 0 < len(name) <= limit or any(
        unicodedata.category(c) in {"Cc", "Cs", "Zl", "Zp"} for c in name
    ):
        raise HTTPException(422, "改行を含まない名前を入力してください。")
    return name


def timestamp(seconds, subtitle):
    hours, rest = divmod(round(seconds * 1000), 3600000)
    minutes, rest = divmod(rest, 60000)
    secs, millis = divmod(rest, 1000)
    stamp = f"{hours:02}:{minutes:02}:{secs:02}"
    return f"{stamp},{millis:03}" if subtitle else stamp


def create_app(data: Path, model: str, device: str):
    jobs = Jobs(data, model, device)

    @asynccontextmanager
    async def lifespan(app):
        jobs.start()
        try:
            yield
        finally:
            await jobs.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local_request(request: Request, call_next):
        host = request.headers.get("host", "").lower()
        origin = request.headers.get("origin")
        try:
            localhost = request.url.hostname in {"localhost", "127.0.0.1", "::1"}
        except ValueError:
            localhost = False
        if not localhost or (origin and origin.lower() != f"{request.url.scheme}://{host}"):
            return PlainTextResponse("ローカル画面から開いてください。", status_code=403)
        if (
            request.method not in {"GET", "HEAD"}
            and request.headers.get("sec-fetch-site") == "cross-site"
        ):
            return PlainTextResponse("ローカル画面から操作してください。", status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; media-src 'self' blob:; object-src 'none'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    def existing(key):
        if key not in jobs.items:
            raise HTTPException(404, "録音が見つかりません。")
        return jobs.items[key]

    def completed(key):
        if existing(key)["status"] != "complete":
            raise HTTPException(409, "文字起こしの完了をお待ちください。")
        return read_json(jobs.records / key / "result.json")

    def save_edit(key, result):
        write_json(jobs.records / key / "result.json", result)
        return jobs.items[key] | result

    @app.get("/")
    async def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/api/recordings")
    async def history():
        return sorted(jobs.items.values(), key=lambda item: item["created"], reverse=True)

    @app.post("/api/recordings", status_code=202)
    async def submit(
        request: Request,
        filename: str,
        language: Literal["auto", "en", "ja", "zh"] = "auto",
        channels: Literal["mixed", "separate"] = "mixed",
        speaker_count: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None,
    ):
        filename = name_value(filename, 255)
        suffix = Path(filename).suffix.lower()
        if "/" in filename or "\\" in filename or suffix not in {".wav", ".mp3", ".m4a"}:
            raise HTTPException(422, "WAV・MP3・M4A のファイルを選んでください。")
        if jobs.active is not None:
            raise HTTPException(409, "別の録音を処理中です。完了後に開始してください。")
        key = jobs.create(
            filename, language, channels, speaker_count if channels == "mixed" else None
        )
        folder = jobs.work / key
        source = folder / ("source" + suffix)
        try:
            folder.mkdir(mode=0o700)
            digest = hashlib.sha256()
            with source.open("xb") as stream:
                async for chunk in request.stream():
                    if chunk:
                        digest.update(chunk)
                        await asyncio.to_thread(stream.write, chunk)
                if not stream.tell():
                    raise HTTPException(422, "空のファイルです。")
            jobs.update(key, status="processing", stage="音声の準備", sha256=digest.hexdigest())
            jobs.task = asyncio.create_task(jobs.run(key, source))
        except (Exception, asyncio.CancelledError) as exc:
            jobs.finish(key, "failed", "失敗", error="録音の読み込みに失敗しました。")
            if isinstance(exc, ClientDisconnect):
                raise HTTPException(400, "読み込みが中断されました。") from exc
            raise
        return jobs.items[key]

    @app.get("/api/recordings/{key}")
    async def recording(key: str):
        existing(key)
        return jobs.detail(key)

    @app.post("/api/recordings/{key}/verify", status_code=204)
    async def verify(key: str, request: Request):
        item = existing(key)
        digest = hashlib.sha256()
        async for chunk in request.stream():
            digest.update(chunk)
        if digest.hexdigest() != item.get("sha256"):
            raise HTTPException(
                409, "元の録音と内容が異なります。同じファイルを選び直してください。"
            )
        return Response(status_code=204)

    @app.patch("/api/recordings/{key}/speakers/{speaker}")
    async def rename(key: str, speaker: str, edit: Rename):
        item = completed(key)
        if speaker not in item["speakers"]:
            raise HTTPException(404, "話者が見つかりません。")
        item["speakers"][speaker] = name_value(edit.name, 80)
        return save_edit(key, item)

    @app.patch("/api/recordings/{key}/segments/{segment_id}")
    async def reassign(key: str, segment_id: int, edit: SegmentEdit):
        item = completed(key)
        segment = next((s for s in item["segments"] if s["id"] == segment_id), None)
        if segment is None:
            raise HTTPException(404, "発言が見つかりません。")
        speakers = item["speakers"]
        speaker = edit.speaker
        if edit.new_name is not None:
            if speaker is not None:
                raise HTTPException(422, "追加する話者か、登録済みの話者を選んでください。")
            index = 0
            while f"s{index}" in speakers:
                index += 1
            speaker = f"s{index}"
            speakers[speaker] = name_value(edit.new_name, 80)
        if speaker is not None:
            if speaker not in speakers:
                raise HTTPException(422, "登録済みの話者を選んでください。")
            segment["speaker"] = speaker
        if edit.review is not None:
            segment["review"] = edit.review
        if speaker is None and edit.review is None:
            raise HTTPException(422, "変更内容を指定してください。")
        return save_edit(key, item)

    @app.get("/api/recordings/{key}/review")
    async def download_review(key: str):
        item = completed(key)
        record = jobs.items[key] | item
        filename = quote(f"{Path(record['filename']).stem}-review.json", safe="")
        return JSONResponse(
            review_bundle(record),
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
        )

    @app.patch("/api/recordings/{key}/review")
    async def apply_review(key: str, patch: ReviewPatch):
        item = completed(key)
        if patch.recording_id != key:
            raise HTTPException(409, "別の録音用の補正案です。")
        try:
            apply_text_changes(item, patch.changes)
        except ReviewConflictError as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return save_edit(key, item)

    @app.get("/api/recordings/{key}/export/{kind}")
    async def export(key: str, kind: Literal["txt", "srt"]):
        item = completed(key)
        lines = []
        subtitle = kind == "srt"
        visible = (seg for seg in item["segments"] if seg["text"].strip())
        for n, seg in enumerate(visible, 1):
            start = timestamp(seg["start"], subtitle)
            name = item["speakers"][seg["speaker"]]
            if subtitle:
                end = timestamp(seg["end"], True)
                lines.append(f"{n}\n{start} --> {end}\n{name}：{seg['text']}\n")
            else:
                lines.append(f"{start}  {name}  {seg['text']}")
        filename = quote(f"{Path(jobs.items[key]['filename']).stem}.{kind}", safe="")
        return PlainTextResponse(
            "\n".join(lines) + ("\n" if lines else ""),
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
        )

    return app
