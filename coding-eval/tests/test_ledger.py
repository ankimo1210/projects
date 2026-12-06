"""Tests for the append-only ledger of model calls, runs and pauses (coding_eval.ledger).

The ledger is the raw record the cost figures are computed from: one JSON line per model call
(`ledger/calls.jsonl`), per finished run attempt (`ledger/runs.jsonl`) and per pause of a run
(`ledger/pauses.jsonl`), each flushed and fsynced as it is written, so that a crash loses at most
the line being written. A usage that was not reported stays None: it must never turn into 0 and so
into a free call.
"""

import json
import math
import os
import stat
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest
from coding_eval.events import Usage
from coding_eval.ledger import CallRow, Ledger, PauseRow, RunRow

JST = timezone(timedelta(hours=9), "JST")
T0 = datetime(2026, 11, 3, 12, 0, 0, 123456, tzinfo=UTC)
USAGE = Usage(
    input_uncached=2, cache_read=1831, cache_write_5m=0, cache_write_1h=115, output=95, reasoning=0
)


def call_row(**changes) -> CallRow:
    row = CallRow(
        run_id="run-1",
        condition_id="opus-5-5-high",
        task="bun-sourcemap-leak",
        seq=0,
        ts=T0,
        session_id="00000000-0000-4000-8000-000000000101",
        call_id="msg_1",
        request_id="req_1",
        model="claude-opus-5-5",
        stop_reason="tool_use",
        usage=USAGE,
        after_pause=False,
    )
    return replace(row, **changes)


def run_row(**changes) -> RunRow:
    row = RunRow(
        run_id="run-1",
        condition_id="opus-5-5-high",
        task="bun-sourcemap-leak",
        attempt=1,
        outcome="pass",
        reason=None,
        steps=37,
        active_sec=1234.5,
        paused_sec=600.0,
        refusals=0,
        submitted=True,
        started=T0,
        ended=T0 + timedelta(hours=1),
        cli_version="2.1.317",
        harbor_job="2026-11-03__21-00-00",
    )
    return replace(row, **changes)


def pause_row(**changes) -> PauseRow:
    row = PauseRow(
        run_id="run-1",
        started=T0,
        ended=T0 + timedelta(hours=2),
        reason="outside the night window 00:00-08:00 Asia/Tokyo",
    )
    return replace(row, **changes)


def lines_of(path) -> list[bytes]:
    return path.read_bytes().split(b"\n")[:-1]  # every line ends with "\n"


# --- where it writes -----------------------------------------------------------------------------


def test_ledger_writes_one_json_line_per_row_under_the_ledger_directory(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_call(call_row(call_id="a"))
    ledger.append_call(call_row(call_id="b", seq=1))
    ledger.append_run(run_row())
    calls = tmp_path / "ledger" / "calls.jsonl"
    runs = tmp_path / "ledger" / "runs.jsonl"
    assert (ledger.calls_path, ledger.runs_path) == (calls, runs)
    assert [json.loads(ln)["call_id"] for ln in lines_of(calls)] == ["a", "b"]
    assert [json.loads(ln)["run_id"] for ln in lines_of(runs)] == ["run-1"]


def test_ledger_accepts_a_str_root(tmp_path):
    ledger = Ledger(str(tmp_path))
    ledger.append_call(call_row())
    assert (tmp_path / "ledger" / "calls.jsonl").is_file()


def test_ledger_reading_does_not_create_anything(tmp_path):
    ledger = Ledger(tmp_path / "not-yet")
    assert ledger.calls() == []
    assert ledger.runs() == []
    assert ledger.pauses() == []
    assert not (tmp_path / "not-yet").exists()


# --- round trips ----------------------------------------------------------------------------------


def test_ledger_round_trips_a_call_row(tmp_path):
    ledger = Ledger(tmp_path)
    row = call_row(notes=("assumed_write", "no_partial_messages"), after_pause=True)
    ledger.append_call(row)
    assert ledger.calls() == [row]
    [read] = ledger.calls()
    assert read.usage == USAGE
    assert read.notes == ("assumed_write", "no_partial_messages")
    assert read.ts == T0 and read.ts.tzinfo is not None


def test_ledger_round_trips_a_run_row(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_run(run_row())
    ledger.append_run(run_row(attempt=2, outcome="invalid", reason="cli_error", submitted=False))
    assert ledger.runs() == [
        run_row(),
        run_row(attempt=2, outcome="invalid", reason="cli_error", submitted=False),
    ]


def test_ledger_round_trips_a_run_row_that_has_not_ended_and_has_no_versions(tmp_path):
    ledger = Ledger(tmp_path)
    row = run_row(ended=None, cli_version=None, harbor_job=None, reason="crashed")
    ledger.append_run(row)
    assert ledger.runs() == [row]


def test_ledger_round_trips_the_detail_of_a_run_row(tmp_path):
    ledger = Ledger(tmp_path)
    row = run_row(outcome="pending", reason="infra_error", detail="OSError: AF_UNIX path too long")
    ledger.append_run(row)
    assert ledger.runs() == [row]
    assert json.loads(lines_of(ledger.runs_path)[0])["detail"] == "OSError: AF_UNIX path too long"


def test_ledger_reads_a_run_row_written_before_it_had_a_detail(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_run(run_row())
    raw = json.loads(lines_of(ledger.runs_path)[0])
    del raw["detail"]
    ledger.runs_path.write_text(json.dumps(raw) + "\n")
    assert ledger.runs() == [run_row(detail=None)]


def test_ledger_writes_probes_to_their_own_file(tmp_path):
    ledger = Ledger(tmp_path)
    record = {"ts": T0.isoformat(), "provider": "anthropic", "usage": {"input_tokens": 380}}
    ledger.append_probe(record)
    assert ledger.probes_path == tmp_path / "ledger" / "probes.jsonl"
    assert [json.loads(line) for line in lines_of(ledger.probes_path)] == [record]
    assert not ledger.calls_path.exists() and not ledger.runs_path.exists()
    with pytest.raises(ValueError):  # a figure JSON cannot hold is refused, as for the rows
        ledger.append_probe({"cost": math.nan})


def test_ledger_writes_pauses_to_their_own_file_and_reads_them_back(tmp_path):
    ledger = Ledger(tmp_path)
    first = pause_row()
    second = pause_row(run_id="run-2", reason="anthropic weekly cap reached")
    ledger.append_pause(first)
    ledger.append_pause(second)
    ledger.append_pause(pause_row(started=T0 + timedelta(hours=3), ended=T0 + timedelta(hours=4)))
    assert ledger.pauses_path == tmp_path / "ledger" / "pauses.jsonl"
    assert not ledger.calls_path.exists() and not ledger.runs_path.exists()
    assert ledger.pauses()[:2] == [first, second]
    assert ledger.pauses("run-2") == [second]
    assert [p.started for p in ledger.pauses(run_id="run-1")] == [T0, T0 + timedelta(hours=3)]
    assert json.loads(lines_of(ledger.pauses_path)[0]) == {
        "run_id": "run-1",
        "started": "2026-11-03T12:00:00.123456+00:00",
        "ended": "2026-11-03T14:00:00.123456+00:00",
        "reason": "outside the night window 00:00-08:00 Asia/Tokyo",
    }


def test_ledger_stores_pause_instants_in_utc(tmp_path):
    ledger = Ledger(tmp_path)
    local = datetime(2026, 11, 3, 21, 0, 0, tzinfo=JST)  # 12:00 UTC
    ledger.append_pause(pause_row(started=local, ended=local + timedelta(minutes=30)))
    raw = json.loads(lines_of(ledger.pauses_path)[0])
    assert (raw["started"], raw["ended"]) == (
        "2026-11-03T12:00:00+00:00",
        "2026-11-03T12:30:00+00:00",
    )
    assert ledger.pauses()[0].started == local


def test_ledger_stores_instants_in_utc_and_reads_them_back_equal(tmp_path):
    ledger = Ledger(tmp_path)
    local = datetime(2026, 11, 3, 21, 0, 0, tzinfo=JST)  # the same instant as 12:00 UTC
    ledger.append_call(call_row(ts=local))
    assert json.loads(lines_of(ledger.calls_path)[0])["ts"] == "2026-11-03T12:00:00+00:00"
    assert ledger.calls()[0].ts == local


def test_ledger_missing_usage_stays_none(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_call(call_row(call_id="a", usage=None, notes=("no_partial_messages",)))
    unreported = Usage(5, 0, 0, 0, 7, None)  # no reasoning count reported
    ledger.append_call(call_row(call_id="b", seq=1, usage=unreported))
    first, second = ledger.calls()
    assert (
        first.usage is None
    )  # not Usage(0, 0, 0, 0, 0, 0): a call is not free because it is unknown
    assert second.usage == unreported
    assert second.usage.reasoning is None
    raw = [json.loads(ln) for ln in lines_of(ledger.calls_path)]
    assert raw[0]["usage"] is None
    assert raw[1]["usage"]["reasoning"] is None


def test_ledger_keeps_unusual_text_in_one_line(tmp_path):
    ledger = Ledger(tmp_path)
    row = call_row(task="課題   line\nbreak \u0085", model="<synthetic>")
    ledger.append_call(row)
    assert len(lines_of(ledger.calls_path)) == 1
    assert ledger.calls() == [row]


def test_ledger_ignores_fields_it_does_not_know_and_fills_a_missing_notes(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_call(call_row())
    raw = json.loads(lines_of(ledger.calls_path)[0])
    del raw["notes"]  # a row from before `notes` existed
    raw["added_later"] = {"x": 1}
    ledger.calls_path.write_text(json.dumps(raw) + "\n", encoding="utf-8")
    assert ledger.calls() == [call_row()]


# --- duplicates -----------------------------------------------------------------------------------


def test_ledger_calls_dedup_by_run_and_call_id(tmp_path):
    ledger = Ledger(tmp_path)
    first = call_row(seq=3)
    ledger.append_call(first)
    ledger.append_call(replace(first, seq=9, usage=None))  # the same call, written again
    ledger.append_call(call_row(run_id="run-2", seq=0))  # the same call id in another run
    ledger.append_call(call_row(call_id="msg_2", seq=4))
    assert [(r.run_id, r.call_id, r.seq) for r in ledger.calls()] == [
        ("run-1", "msg_1", 3),  # the first record of a call stands
        ("run-2", "msg_1", 0),
        ("run-1", "msg_2", 4),
    ]
    assert ledger.calls()[0].usage == USAGE


def test_ledger_calls_can_be_selected_by_run(tmp_path):
    ledger = Ledger(tmp_path)
    for run, call in [("run-1", "a"), ("run-2", "b"), ("run-1", "c"), ("run-1", "a")]:
        ledger.append_call(call_row(run_id=run, call_id=call))
    assert [r.call_id for r in ledger.calls("run-1")] == ["a", "c"]
    assert [r.call_id for r in ledger.calls(run_id="run-2")] == ["b"]
    assert ledger.calls("run-3") == []
    assert len(ledger.calls()) == 3


def test_ledger_runs_are_listed_as_appended(tmp_path):
    # one row per finished attempt: a run id can have several attempts, and a repeated row is a
    # later record, not a duplicate to be hidden
    ledger = Ledger(tmp_path)
    rows = [run_row(attempt=1), run_row(attempt=2), run_row(attempt=2)]
    for row in rows:
        ledger.append_run(row)
    assert ledger.runs() == rows


# --- crashes ---------------------------------------------------------------------------------------


def test_ledger_survives_truncated_last_line(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_call(call_row(call_id="a"))
    ledger.append_call(call_row(call_id="b", seq=1))
    whole = lines_of(ledger.calls_path)[1]
    with ledger.calls_path.open("ab") as f:
        f.write(whole[: len(whole) // 2])  # a third line, cut off, with no newline
    assert [r.call_id for r in ledger.calls()] == ["a", "b"]  # no exception; only that line is lost


def test_ledger_says_in_the_log_which_line_it_skipped(tmp_path, caplog):
    # a skipped line is a lost row: it is not dropped without a trace
    ledger = Ledger(tmp_path)
    ledger.append_call(call_row(call_id="a"))
    with ledger.calls_path.open("ab") as f:
        f.write(b'{"run_id": "run-1", "cond')
    with caplog.at_level("WARNING", logger="coding_eval.ledger"):
        assert [r.call_id for r in ledger.calls()] == ["a"]
    [record] = caplog.records
    assert "calls.jsonl:2" in record.getMessage()
    caplog.clear()
    with caplog.at_level("WARNING", logger="coding_eval.ledger"):
        Ledger(tmp_path / "other").calls()  # nothing to skip: nothing to say
    assert caplog.records == []


def test_ledger_survives_a_truncated_runs_line(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_run(run_row())
    with ledger.runs_path.open("ab") as f:
        f.write(b'{"run_id": "run-1", "condition_id": "x", "ta')
    assert ledger.runs() == [run_row()]


def test_ledger_survives_a_truncated_pauses_line_and_appends_after_it(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_pause(pause_row())
    with ledger.pauses_path.open("ab") as f:
        f.write(b'{"run_id": "run-1", "started": "2026-11-')  # the process died here
    ledger.append_pause(pause_row(run_id="run-2"))
    assert ledger.pauses() == [pause_row(), pause_row(run_id="run-2")]


def test_ledger_a_complete_pauses_line_that_is_not_a_row_is_an_error(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_pause(pause_row())
    with ledger.pauses_path.open("ab") as f:
        f.write(b'{"run_id": "run-1"}\n')
    with pytest.raises(ValueError, match=r"pauses\.jsonl:2"):
        ledger.pauses()


def test_ledger_a_line_cut_just_before_its_newline_is_still_a_row(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_call(call_row(call_id="a"))
    ledger.calls_path.write_bytes(ledger.calls_path.read_bytes()[:-1])  # lose only the "\n"
    assert [r.call_id for r in ledger.calls()] == ["a"]


def test_ledger_append_after_a_truncated_line_does_not_glue_the_new_row_to_it(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_call(call_row(call_id="a"))
    with ledger.calls_path.open("ab") as f:
        f.write(b'{"run_id": "run-1", "cond')  # the process died here
    ledger.append_call(call_row(call_id="b", seq=1))
    ledger.append_call(call_row(call_id="c", seq=2))
    assert [r.call_id for r in ledger.calls()] == ["a", "b", "c"]  # only the cut line is lost


def test_ledger_skips_blank_lines(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_call(call_row(call_id="a"))
    with ledger.calls_path.open("ab") as f:
        f.write(b"\n   \n\n")
    ledger.append_call(call_row(call_id="b", seq=1))
    assert [r.call_id for r in ledger.calls()] == ["a", "b"]


@pytest.mark.parametrize(
    "bad",
    [
        b'{"run_id": "run-1"}',  # a row that parses but lacks its fields
        b"[1, 2, 3]",
        b'"a string"',
        b"42",
        b"null",
    ],
)
def test_ledger_a_complete_line_that_is_not_a_row_is_an_error_naming_the_line(tmp_path, bad):
    # a cut-off line is never valid JSON (a proper prefix of an object is not an object), so a
    # line that parses and is still not a row was not written by a crash: it is not skipped
    ledger = Ledger(tmp_path)
    ledger.append_call(call_row(call_id="a"))
    with ledger.calls_path.open("ab") as f:
        f.write(bad + b"\n")
    with pytest.raises(ValueError, match=r"calls\.jsonl:2"):
        ledger.calls()


def test_ledger_a_row_with_a_naive_timestamp_on_disk_is_an_error(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_call(call_row())
    raw = json.loads(lines_of(ledger.calls_path)[0])
    raw["ts"] = "2026-11-03T12:00:00"
    ledger.calls_path.write_text(json.dumps(raw) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"calls\.jsonl:1"):
        ledger.calls()


# --- durability ------------------------------------------------------------------------------------


def test_ledger_writes_then_fsyncs_every_line(tmp_path, monkeypatch):
    ledger = Ledger(tmp_path)
    lines_on_disk_at_fsync: list[int] = []
    directory_syncs: list[int] = []
    real_fsync = os.fsync

    def spy(fd):
        if stat.S_ISREG(os.fstat(fd).st_mode):
            lines_on_disk_at_fsync.append(ledger.calls_path.read_bytes().count(b"\n"))
        else:
            directory_syncs.append(fd)
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", spy)
    for n in range(3):
        ledger.append_call(call_row(call_id=f"m{n}", seq=n))
    # when the n-th line was synced, it, and the lines before it, were already in the file
    assert lines_on_disk_at_fsync == [1, 2, 3]
    # the directories are synced once, when the first append creates them: `ledger` (for the new
    # file's entry) and tmp_path (for the entry of `ledger`). The next lines sync no directory
    assert len(directory_syncs) == 2


def directory_syncs_of(monkeypatch) -> list[tuple[int, int]]:
    """Record (device, inode) of every directory that is fsynced from now on."""
    synced: list[tuple[int, int]] = []
    real_fsync = os.fsync

    def spy(fd):
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            synced.append((info.st_dev, info.st_ino))
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", spy)
    return synced


def identity(path) -> tuple[int, int]:
    info = path.stat()
    return (info.st_dev, info.st_ino)


def test_ledger_syncs_every_directory_it_creates_not_only_the_last(tmp_path, monkeypatch):
    # a power loss could otherwise take the name of a directory the first append created, with the
    # synced file inside it. Each new directory is synced, and the first existing one above them
    synced = directory_syncs_of(monkeypatch)
    root = tmp_path / "a" / "b"  # neither `a` nor `b` exists
    ledger = Ledger(root)
    ledger.append_call(call_row())
    assert synced == [
        identity(root / "ledger"),  # the entry of calls.jsonl
        identity(root),  # the entry of `ledger`
        identity(tmp_path / "a"),  # the entry of `b`
        identity(tmp_path),  # the entry of `a`: the first directory that already existed
    ]
    synced.clear()
    ledger.append_call(call_row(call_id="m2", seq=1))
    assert synced == []  # nothing new was created


def test_ledger_syncs_only_the_entries_that_are_new(tmp_path, monkeypatch):
    synced = directory_syncs_of(monkeypatch)
    (tmp_path / "ledger").mkdir()  # the directory is there already, the files are not
    ledger = Ledger(tmp_path)
    ledger.append_call(call_row())
    assert synced == [identity(tmp_path / "ledger")]  # the entry of calls.jsonl only
    synced.clear()
    ledger.append_run(run_row())  # another new file in the directory: its entry is synced too
    assert synced == [identity(tmp_path / "ledger")]
    synced.clear()
    ledger.append_run(run_row(attempt=2))
    assert synced == []


def test_ledger_fsyncs_every_pause_row(tmp_path, monkeypatch):
    ledger = Ledger(tmp_path)
    lines_on_disk_at_fsync: list[int] = []
    real_fsync = os.fsync

    def spy(fd):
        if stat.S_ISREG(os.fstat(fd).st_mode):
            lines_on_disk_at_fsync.append(ledger.pauses_path.read_bytes().count(b"\n"))
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", spy)
    ledger.append_pause(pause_row())
    ledger.append_pause(pause_row(run_id="run-2"))
    assert lines_on_disk_at_fsync == [1, 2]


def test_ledger_never_rewrites_what_it_has_written(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_call(call_row(call_id="a"))
    before = ledger.calls_path.read_bytes()
    inode = ledger.calls_path.stat().st_ino
    ledger.append_call(call_row(call_id="b", seq=1))
    after = ledger.calls_path.read_bytes()
    assert after.startswith(before) and len(after) > len(before)
    assert ledger.calls_path.stat().st_ino == inode  # appended in place, not replaced


def test_ledger_two_writers_on_one_root_lose_no_row(tmp_path):
    one, other = Ledger(tmp_path), Ledger(tmp_path)
    for n in range(10):
        (one if n % 2 else other).append_call(call_row(call_id=f"m{n}", seq=n))
    assert [r.call_id for r in one.calls()] == [f"m{n}" for n in range(10)]


# --- what it refuses to write ---------------------------------------------------------------------


def test_ledger_refuses_a_naive_call_timestamp_and_writes_nothing(tmp_path):
    ledger = Ledger(tmp_path)
    with pytest.raises(ValueError, match="timezone"):
        ledger.append_call(call_row(ts=datetime(2026, 11, 3, 12, 0, 0)))
    assert not ledger.calls_path.exists()


@pytest.mark.parametrize("field", ["started", "ended"])
def test_ledger_refuses_a_naive_run_timestamp_and_writes_nothing(tmp_path, field):
    ledger = Ledger(tmp_path)
    with pytest.raises(ValueError, match="timezone"):
        ledger.append_run(run_row(**{field: datetime(2026, 11, 3, 12, 0, 0)}))
    assert not ledger.runs_path.exists()


@pytest.mark.parametrize("field", ["started", "ended"])
def test_ledger_refuses_a_naive_pause_time_and_writes_nothing(tmp_path, field):
    ledger = Ledger(tmp_path)
    with pytest.raises(ValueError, match="timezone"):
        ledger.append_pause(pause_row(**{field: datetime(2026, 11, 3, 12, 0, 0)}))
    assert not ledger.pauses_path.exists()


@pytest.mark.parametrize("value", [math.nan, math.inf])
def test_ledger_refuses_a_figure_that_json_cannot_hold_and_writes_nothing(tmp_path, value):
    ledger = Ledger(tmp_path)
    with pytest.raises(ValueError):
        ledger.append_run(run_row(active_sec=value))
    assert not ledger.runs_path.exists()
