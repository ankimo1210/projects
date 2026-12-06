"""The append-only ledger of model calls, finished runs and pauses.

It is the raw record the cost figures are computed from, so what it writes is never changed and
what it does not know is never filled in:

- `ledger/calls.jsonl` has one JSON line per model call (`CallRow`), `ledger/runs.jsonl` one per
  finished run attempt (`RunRow`) and `ledger/pauses.jsonl` one per pause of a run (`PauseRow`),
  all under the root given to `Ledger`. `ledger/probes.jsonl` holds the quota probes (R44a), whose
  model calls belong to no run.
- A line is written with one `write(2)` to a file opened for appending, then fsynced, so a crash
  loses at most the line being written. A file that ends in such a half line is read without it,
  and the next append starts on a new line instead of gluing its row to the fragment. When an
  append creates the file, the directory that holds it is fsynced as well, and so is the parent of
  every directory made on the way (`ledger/`, and any missing directory above it), so that no name
  on the path to the first row is lost with a power cut.
- The same model call can be written twice (a parser re-reading a log). `calls()` returns one row
  per (run_id, call_id): the first one written.
- A usage that was not reported is None in the row and stays None. It is never 0: a call is not
  free because its cost is unknown (section 11 of the design).
- Instants are stored in UTC and must be timezone-aware.
"""

import json
import logging
import os
from collections.abc import Callable, Iterator, Mapping
from dataclasses import asdict, dataclass, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from coding_eval.events import Usage

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CallRow:
    """One model call of a run. `usage` is None when the CLI did not give it."""

    run_id: str
    condition_id: str
    task: str
    seq: int  # position of the call within the run
    ts: datetime
    session_id: str | None
    call_id: str  # unique within the run
    request_id: str | None
    model: str | None
    stop_reason: str | None
    usage: Usage | None
    after_pause: bool  # the first call after the run was paused (its cache had expired)
    notes: tuple[str, ...] = ()  # how the usage was obtained: ModelCall.notes


@dataclass(frozen=True)
class RunRow:
    """One finished attempt of a run (a run id can have several attempts)."""

    run_id: str
    condition_id: str
    task: str
    attempt: int
    outcome: str
    reason: str | None
    steps: int
    active_sec: float  # elapsed time without the pauses
    paused_sec: float
    refusals: int
    submitted: bool
    started: datetime
    ended: datetime | None
    cli_version: str | None
    harbor_job: str | None
    detail: str | None = None  # the error behind `reason`, redacted (EpisodeResult.detail)


@dataclass(frozen=True)
class PauseRow:
    """One pause of a run: no model call was made from `started` until `ended`.

    The episode loop writes it when the pause is over (or cut short by the end of the run); the
    time between counts as paused, not as active time.
    """

    run_id: str
    started: datetime
    ended: datetime
    reason: str  # why the gate held the run, as it said when the pause began


class Ledger:
    """The ledger files under `root / "ledger"`. Nothing is created until the first append."""

    def __init__(self, root: Path | str) -> None:
        directory = Path(root) / "ledger"
        self.calls_path = directory / "calls.jsonl"
        self.runs_path = directory / "runs.jsonl"
        self.pauses_path = directory / "pauses.jsonl"
        self.probes_path = directory / "probes.jsonl"

    def append_call(self, row: CallRow) -> None:
        _append_line(self.calls_path, _dumps(_call_to_json(row)))

    def append_run(self, row: RunRow) -> None:
        _append_line(self.runs_path, _dumps(_run_to_json(row)))

    def append_pause(self, row: PauseRow) -> None:
        _append_line(self.pauses_path, _dumps(_pause_to_json(row)))

    def append_probe(self, record: Mapping[str, Any]) -> None:
        """One quota probe (R44a): its readings and its usage, which belong to no run.

        `record` is written as it is given (JSON values only), one line in `probes.jsonl`.
        """
        _append_line(self.probes_path, _dumps(dict(record)))

    def calls(self, run_id: str | None = None) -> list[CallRow]:
        """The calls in the order they were written, one per (run_id, call_id): the first written.

        With `run_id`, only the calls of that run. Raises ValueError for a complete line that is
        not a call row.
        """
        seen: set[tuple[str, str]] = set()
        rows: list[CallRow] = []
        for row in _read_rows(self.calls_path, _call_from_json):
            key = (row.run_id, row.call_id)
            if key in seen:
                continue
            seen.add(key)
            if run_id is None or row.run_id == run_id:
                rows.append(row)
        return rows

    def runs(self) -> list[RunRow]:
        """Every run row in the order it was written. Raises ValueError like `calls`."""
        return list(_read_rows(self.runs_path, _run_from_json))

    def pauses(self, run_id: str | None = None) -> list[PauseRow]:
        """The pause rows in the order they were written; with `run_id`, those of that run.

        Raises ValueError like `calls`.
        """
        rows = _read_rows(self.pauses_path, _pause_from_json)
        return [row for row in rows if run_id is None or row.run_id == run_id]


# --- writing ---------------------------------------------------------------------------------


def _dumps(raw: dict[str, Any]) -> str:
    # ASCII only (the default), so that no character of a text can be taken for a line end;
    # allow_nan=False, so that a figure JSON cannot hold is an error instead of a bad line
    return json.dumps(raw, separators=(",", ":"), allow_nan=False)


def _append_line(path: Path, line: str) -> None:
    data = line.encode("ascii") + b"\n"
    new_directories = _make_directories(path.parent)
    created = not path.exists()
    fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        size = os.fstat(fd).st_size
        if size and os.pread(fd, 1, size - 1) != b"\n":
            data = b"\n" + data  # the file ends in a half line from a crash: keep the row apart
        view = memoryview(data)
        while view:  # one write(2) in practice; a short write is continued
            view = view[os.write(fd, view) :]
        os.fsync(fd)
    finally:
        os.close(fd)
    # so that the names survive a crash too: the new file's entry in its directory, and the entry of
    # each directory made on the way in its parent (the first one that already existed, last)
    if created:
        _fsync_directory(path.parent)
    for directory in new_directories:
        _fsync_directory(directory.parent)


def _make_directories(directory: Path) -> list[Path]:
    """Create `directory` and what is missing above it; return what was missing, innermost first."""
    missing: list[Path] = []
    probe = directory
    while not probe.is_dir() and probe != probe.parent:
        missing.append(probe)
        probe = probe.parent
    directory.mkdir(parents=True, exist_ok=True)
    return missing


def _fsync_directory(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _time_to_json(value: datetime, name: str) -> str:
    if value.utcoffset() is None:
        raise ValueError(f"{name} must be a timezone-aware datetime, got a naive one: {value}")
    return value.astimezone(UTC).isoformat()


def _call_to_json(row: CallRow) -> dict[str, Any]:
    return {
        "run_id": row.run_id,
        "condition_id": row.condition_id,
        "task": row.task,
        "seq": row.seq,
        "ts": _time_to_json(row.ts, "ts"),
        "session_id": row.session_id,
        "call_id": row.call_id,
        "request_id": row.request_id,
        "model": row.model,
        "stop_reason": row.stop_reason,
        "usage": None if row.usage is None else asdict(row.usage),
        "after_pause": row.after_pause,
        "notes": list(row.notes),
    }


def _run_to_json(row: RunRow) -> dict[str, Any]:
    return {
        "run_id": row.run_id,
        "condition_id": row.condition_id,
        "task": row.task,
        "attempt": row.attempt,
        "outcome": row.outcome,
        "reason": row.reason,
        "steps": row.steps,
        "active_sec": row.active_sec,
        "paused_sec": row.paused_sec,
        "refusals": row.refusals,
        "submitted": row.submitted,
        "started": _time_to_json(row.started, "started"),
        "ended": None if row.ended is None else _time_to_json(row.ended, "ended"),
        "cli_version": row.cli_version,
        "harbor_job": row.harbor_job,
        "detail": row.detail,
    }


def _pause_to_json(row: PauseRow) -> dict[str, Any]:
    return {
        "run_id": row.run_id,
        "started": _time_to_json(row.started, "started"),
        "ended": _time_to_json(row.ended, "ended"),
        "reason": row.reason,
    }


# --- reading ---------------------------------------------------------------------------------


def _read_rows[T](path: Path, build: Callable[[dict[str, Any]], T]) -> Iterator[T]:
    """The rows of a ledger file, in order.

    A line that is not valid JSON is skipped, with a warning in the log: it is what a crash leaves
    (a proper prefix of a JSON object is never one). A line that is valid JSON and still not a row
    was not written by a crash, and is an error that names the file and the line.
    """
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return
    for number, raw in enumerate(data.split(b"\n"), start=1):
        if not raw.strip():
            continue
        try:
            value = json.loads(raw.decode("utf-8"))
        except ValueError:  # a half line; a UnicodeDecodeError is one too
            log.warning(
                "%s:%d: skipped a line that is not JSON (cut off by a crash?)", path, number
            )
            continue
        try:
            if not isinstance(value, dict):
                raise TypeError(f"a JSON {type(value).__name__}, not an object")
            row = build(value)
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError(f"{path}:{number}: not a ledger row ({type(e).__name__}: {e})") from e
        yield row


def _time_from_json(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError(f"timestamp without a timezone: {value!r}")
    return parsed


def _call_from_json(raw: dict[str, Any]) -> CallRow:
    usage = raw["usage"]
    return CallRow(
        run_id=raw["run_id"],
        condition_id=raw["condition_id"],
        task=raw["task"],
        seq=raw["seq"],
        ts=_time_from_json(raw["ts"]),
        session_id=raw["session_id"],
        call_id=raw["call_id"],
        request_id=raw["request_id"],
        model=raw["model"],
        stop_reason=raw["stop_reason"],
        usage=None if usage is None else Usage(**{f.name: usage[f.name] for f in fields(Usage)}),
        after_pause=raw["after_pause"],
        notes=tuple(raw.get("notes", ())),
    )


def _run_from_json(raw: dict[str, Any]) -> RunRow:
    ended = raw["ended"]
    return RunRow(
        run_id=raw["run_id"],
        condition_id=raw["condition_id"],
        task=raw["task"],
        attempt=raw["attempt"],
        outcome=raw["outcome"],
        reason=raw["reason"],
        steps=raw["steps"],
        active_sec=raw["active_sec"],
        paused_sec=raw["paused_sec"],
        refusals=raw["refusals"],
        submitted=raw["submitted"],
        started=_time_from_json(raw["started"]),
        ended=None if ended is None else _time_from_json(ended),
        cli_version=raw["cli_version"],
        harbor_job=raw["harbor_job"],
        detail=raw.get("detail"),  # rows written before the field existed have none
    )


def _pause_from_json(raw: dict[str, Any]) -> PauseRow:
    return PauseRow(
        run_id=raw["run_id"],
        started=_time_from_json(raw["started"]),
        ended=_time_from_json(raw["ended"]),
        reason=raw["reason"],
    )
