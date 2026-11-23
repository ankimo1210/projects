"""One inference process at a time, with durable recording metadata and disposable audio."""

import asyncio
import fcntl
import json
import logging
import os
import re
import shutil
import signal
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .models import MODELS


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, obj):
    temp = path.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8") as stream:
        json.dump(obj, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    temp.replace(path)


def valid_id(key):
    return bool(re.fullmatch("[0-9a-f]{32}", key))


class Jobs:
    def __init__(self, data: Path, model: str, device: str):
        self.data = data.resolve()
        self.work = self.data / "work"
        self.records = self.data / "recordings"
        self.model, self.device = model, device
        self.items = {}
        self.active = None
        self.task = None

    def start(self):
        self.data.mkdir(parents=True, exist_ok=True)
        self.lock = (self.data / ".server.lock").open("a")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self.lock.close()
            raise RuntimeError("同じ保存先で別のサーバーが起動しています。") from exc
        try:
            self.records.mkdir(exist_ok=True)
            self.work.mkdir(exist_ok=True)
            for folder in self.records.iterdir():
                if not valid_id(folder.name) or folder.is_symlink() or not folder.is_dir():
                    continue
                path = folder / "metadata.json"
                if not path.is_file():
                    continue  # A crash can precede the first atomic metadata write.
                item = read_json(path)
                self.items[folder.name] = item
                if item["status"] != "complete" and (folder / "result.json").is_file():
                    self.mark_complete(folder.name)
                elif item["status"] in {"uploading", "processing"}:
                    self.update(
                        folder.name,
                        status="interrupted",
                        stage="中断",
                        error="処理が中断されました。元の録音を選んで再実行してください。",
                    )
            for folder in self.work.iterdir():
                if valid_id(folder.name) and folder.is_dir() and not folder.is_symlink():
                    shutil.rmtree(folder)
        except BaseException:
            self.lock.close()
            raise

    async def close(self):
        try:
            if self.task:
                self.task.cancel()
                try:
                    await self.task
                except asyncio.CancelledError:
                    pass
        finally:
            self.lock.close()

    def create(self, filename, language, channels, speaker_count=None):
        key = uuid4().hex
        folder = self.records / key
        folder.mkdir(mode=0o700)
        self.update(
            key,
            id=key,
            filename=filename,
            language=language,
            channels=channels,
            speaker_count=speaker_count,
            created=datetime.now(UTC).isoformat(),
            status="uploading",
            stage="読み込み中",
            progress=0,
            model=self.model,
            model_revision=MODELS[self.model][1],
        )
        self.active = key
        return key

    def update(self, key, **changes):
        item = self.items.get(key, {}) | changes
        write_json(self.records / key / "metadata.json", item)
        self.items[key] = item

    def mark_complete(self, key):
        # The atomically committed result is authoritative even if the
        # redundant history summary cannot be rewritten until the next start.
        item = self.items[key] | {"status": "complete", "progress": 1, "stage": "完了"}
        item.pop("error", None)
        self.items[key] = item
        try:
            write_json(self.records / key / "metadata.json", item)
        except OSError:
            logging.getLogger(__name__).exception("Could not update completed recording summary")

    def detail(self, key):
        item = self.items[key]
        if item["status"] == "complete":
            return item | read_json(self.records / key / "result.json")
        if item["status"] == "processing":
            path = self.work / key / "progress.json"
            if path.is_file():
                return item | read_json(path)
        return item

    def finish(self, key, status, stage, **changes):
        scratch = self.work / key
        try:
            if scratch.exists():
                shutil.rmtree(scratch)
            if status == "complete":
                self.mark_complete(key)
            else:
                self.update(key, status=status, stage=stage, **changes)
        finally:
            self.active = None

    async def run(self, key, source):
        item = self.items[key]
        scratch = self.work / key
        process = None
        count = item.get("speaker_count")
        count_arg = [] if count is None else [str(count)]
        try:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "audio_transcriber.worker",
                str(os.getpid()),
                str(source),
                str(scratch),
                item["language"],
                item["channels"],
                str(self.data / "models"),
                self.model,
                self.device,
                *count_arg,
                start_new_session=True,
            )
            code = await process.wait()
            result = scratch / "result.json"
            if code == 0 and result.is_file():
                result.replace(self.records / key / "result.json")
                self.finish(key, "complete", "完了")
            else:
                error = scratch / "error.json"
                message = (
                    read_json(error)["error"] if error.is_file() else "音声処理が異常終了しました。"
                )
                self.finish(key, "failed", "失敗", error=message)
        except asyncio.CancelledError:
            if process and process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await process.wait()
            self.finish(key, "interrupted", "中断", error="処理が中断されました。")
            raise
        except Exception as exc:
            self.finish(key, "failed", "失敗", error=str(exc))
