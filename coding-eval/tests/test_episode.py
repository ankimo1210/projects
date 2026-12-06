"""Tests for the episode loop (coding_eval.episode): one task, run through a CLI as mini's harness.

The CLI is tests/fakes/fake_cli.py, started as a real subprocess in a process group of its own. It
prints lines shaped like the recorded fixtures and calls the bridge's real socket for every bash
command, so that the stream parsers, the bridge, the gate and the ledger are the real ones. The
stand-ins are the executor (no container: it answers from a table, and can move the clock, as a
long command does), the clock (it moves only when a test or a hold moves it), and the launcher (it
builds the fake's launch and records what it was asked for).

Where a test needs to know what the loop had parsed when a tool result was about to be sent, the
executor waits for it (`ready`) before it returns: the loop reads the CLI's output and serves the
bridge at the same time, and without that the order would be left to the scheduler. Where the fake
CLI must act at a known point (after a command has run, once a hold has begun, once the loop has
decided to stop), it waits for a marker file that the executor, the clock or the test makes, never
for a fixed time.

The async scenarios are plain functions run with asyncio.run: the suite has no async test plugin.
"""

import asyncio
import contextlib
import errno
import json
import logging
import math
import os
import signal
import sys
import time as clock_time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any, get_args
from zoneinfo import ZoneInfo

import pytest
from coding_eval import episode
from coding_eval.bridge import BridgeServer, ExecOutcome
from coding_eval.cli_common import CliLaunch
from coding_eval.config import Condition, RunSettings
from coding_eval.episode import (
    EpisodeEnd,
    EpisodeResult,
    EpisodeTiming,
    SystemClock,
    run_episode,
)
from coding_eval.events import RateLimit
from coding_eval.events_claude import ClaudeStreamParser
from coding_eval.events_codex import CodexJsonParser
from coding_eval.gate import Gate, GateDecision, NightWindow, QuotaBudget
from coding_eval.ledger import Ledger
from coding_eval.mini_prompts import (
    SUBMIT_SENTINEL,
    load_mini_prompts,
    render_format_error,
    render_instance,
)

FAKE_CLI = Path(__file__).parent / "fakes" / "fake_cli.py"
FIXTURES = Path(__file__).parent / "fixtures"
UNAME = {"system": "Linux", "release": "6.1.0", "version": "#1 SMP", "machine": "x86_64"}
PROMPTS = load_mini_prompts(UNAME)
INSTRUCTION = "Make the failing test in /app pass."
CLAUDE = Condition(
    id="opus-5.5-high",
    provider="anthropic",
    cli="claude",
    model="claude-opus-5-5",
    effort="high",
    label="Claude Opus 5.5 (high)",
)
CODEX = Condition(
    id="gpt-6.1-sol-high",
    provider="openai",
    cli="codex",
    model="gpt-6.1-sol",
    effort="high",
    label="GPT-6.1 Sol (high)",
)
SESSION = "00000000-0000-4000-8000-0000000000aa"
THREAD = "00000000-0000-7000-8000-0000000000bb"
SUBMIT = f"echo {SUBMIT_SENTINEL}"
TOKEN = "fake-oauth-token-0123456789abcdef"  # a credential the logs must never show
JST = ZoneInfo("Asia/Tokyo")
T0 = datetime(2026, 11, 4, 1, 0, tzinfo=JST)  # inside the night window
NIGHT = NightWindow(time(0), time(8), "Asia/Tokyo")
HOUR = 3600.0
FAST = EpisodeTiming(poll_sec=0.02, settle_sec=0.05, stop_grace_sec=1.0)


def run(scenario):
    """Run one async scenario, with a limit so that a hang fails the test instead of the suite."""
    return asyncio.run(asyncio.wait_for(scenario, timeout=60))


def unix(moment: datetime) -> int:
    return int(moment.timestamp())


FIVE_RESET = unix(T0 + timedelta(hours=3))
WEEK_RESET = unix(T0 + timedelta(days=5))


# --- the scenario's actions (tests/fakes/fake_cli.py) ----------------------------------------


def init(session: str = SESSION, **fields) -> dict:
    return {"init": {"session_id": session, **fields}}


def call(call_id: str, *commands: str, **fields) -> dict:
    return {"call": {"id": call_id, "commands": list(commands), **fields}}


def result(**fields) -> dict:
    return {"result": fields}


def weekly(pct: float) -> dict:
    return {"seven_day": pct, "seven_day_resets_at": WEEK_RESET}


# --- stand-ins ---------------------------------------------------------------------------------


class FakeClock:
    """The episode's clock. Time moves only when `advance` is called; a hold's sleep moves it."""

    def __init__(self, start: datetime = T0) -> None:
        self.start = start
        self._now = start
        self._monotonic = 1000.0
        self.sleeps: list[float] = []

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return self._monotonic

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)
        self._monotonic += seconds

    def elapsed(self) -> float:
        return (self._now - self.start).total_seconds()

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.advance(seconds)
        await asyncio.sleep(0)


class MarkingHoldClock(FakeClock):
    """A hold here moves the clock, makes the marker file, and then lasts until the episode ends it
    (stopping the bridge cancels it), so that the CLI can be made to act while it is held."""

    def __init__(self, start: datetime, marker: Path) -> None:
        super().__init__(start)
        self.marker = marker

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.advance(seconds)
        self.marker.touch()
        await asyncio.sleep(3600)


async def wait_until(predicate: Callable[[], bool], timeout: float = 10.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("the condition never held")
        await asyncio.sleep(0.005)


class FakeExecutor:
    """Runs no command. Answers from `outputs` (a submission for SUBMIT, else a line naming the
    command), moves the clock by `advance[command]` seconds, and waits for `ready[command]()`.

    With `marks` (the fake CLI's directory) it makes the marker "ran <command>" as it returns. The
    bridge checks the limits right after, without giving the loop a chance to read the CLI's
    output in between, so a line the fake prints once it sees the marker is parsed after that check.
    """

    def __init__(
        self, clock: FakeClock, outputs=None, advance=None, ready=None, marks: Path | None = None
    ) -> None:
        self.clock = clock
        self.outputs: dict[str, Any] = outputs or {}
        self.advance: dict[str, float] = advance or {}
        self.ready: dict[str, Callable[[], bool]] = ready or {}
        self.marks = marks
        self.commands: list[str] = []

    async def __call__(self, command: str) -> ExecOutcome:
        self.commands.append(command)
        if command in self.advance:
            self.clock.advance(self.advance[command])
        if command in self.ready:
            await wait_until(self.ready[command])
        if self.marks is not None:
            (self.marks / f"ran {command}").touch()
        if command in self.outputs:
            return self.outputs[command]
        if command == SUBMIT:
            return ExecOutcome(0, f"{SUBMIT_SENTINEL}\n", False)
        return ExecOutcome(0, f"ran {command}\n", False)


def rows_at_least(tmp_path: Path, n: int) -> Callable[[], bool]:
    """Whether the ledger holds n call rows by now (counted on disk, without parsing)."""
    path = tmp_path / "data" / "ledger" / "calls.jsonl"

    def ready() -> bool:
        return path.exists() and path.read_bytes().count(b"\n") >= n

    return ready


@dataclass(frozen=True)
class Decision:
    now: datetime
    last_five_hour: RateLimit | None
    max_step: float
    decision: GateDecision


@dataclass(frozen=True)
class Observed:
    reading: RateLimit
    after_gap: bool
    max_step: float


class SpyBudget:
    def __init__(self, budget: QuotaBudget) -> None:
        self.inner = budget
        self.observed: list[Observed] = []

    def observe(self, rl, now, after_gap, max_step_increment_pct) -> None:
        self.observed.append(Observed(rl, after_gap, max_step_increment_pct))
        self.inner.observe(rl, now, after_gap, max_step_increment_pct)


class SpyGate:
    """The real Gate, with what the loop asked it and fed it written down."""

    def __init__(self, gate: Gate) -> None:
        self.inner = gate
        self.budget = SpyBudget(gate.budget)
        self.decisions: list[Decision] = []

    def decide(self, now, last_five_hour, max_step_increment_pct) -> GateDecision:
        decision = self.inner.decide(now, last_five_hour, max_step_increment_pct)
        self.decisions.append(Decision(now, last_five_hour, max_step_increment_pct, decision))
        return decision

    def steps_with_a_reading(self) -> list[float]:
        return [d.max_step for d in self.decisions if d.last_five_hour is not None]


def make_gate(tmp_path: Path, window: NightWindow = NIGHT, provider: str = "anthropic") -> Gate:
    budget = QuotaBudget(tmp_path / "state" / f"{provider}.json", provider, 25.0, None)
    return Gate(window, budget)


class FakeLauncher:
    """Builds the launch of the fake CLI for each process and records what it was asked for."""

    def __init__(
        self,
        tmp_path: Path,
        socket_path: Path,
        scenario: dict,
        *,
        fail_on_launch: int | None = None,
        failure: Exception | None = None,
        program: str = sys.executable,
    ) -> None:
        self.cli_dir = tmp_path / "cli"
        self.cli_dir.mkdir()
        self.workdir = tmp_path / "work"
        self.workdir.mkdir()
        self.codex_home = tmp_path / "codex-home"
        self.scenario = tmp_path / "scenario.json"
        self.scenario.write_text(json.dumps(scenario), encoding="utf-8")
        self.socket_path = socket_path
        self.fail_on_launch = fail_on_launch
        self.failure = failure
        self.program = program
        self.calls: list[tuple[str, str | None]] = []
        self.launches: list[CliLaunch] = []

    def __call__(self, message: str, resume_id: str | None) -> CliLaunch:
        number = len(self.calls)
        self.calls.append((message, resume_id))
        if number == self.fail_on_launch:
            raise self.failure or ValueError("the launch could not be built")
        argv = [self.program, "-I", str(FAKE_CLI), str(self.scenario), str(number)]
        if resume_id is not None:
            argv += ["--resume", resume_id]
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "FAKE_CLI_DIR": str(self.cli_dir),
            "CODING_EVAL_BRIDGE_SOCKET": str(self.socket_path),
            "CODEX_HOME": str(self.codex_home),
            "CLAUDE_CODE_OAUTH_TOKEN": TOKEN,
        }
        launch = CliLaunch(argv=argv, env=env, cwd=self.workdir, stdin_text=message)
        self.launches.append(launch)
        return launch


@dataclass
class Played:
    result: EpisodeResult
    ledger: Ledger
    launcher: FakeLauncher
    executor: FakeExecutor
    clock: FakeClock
    run_dir: Path
    gate: Any = field(default=None)

    def calls(self):
        return self.ledger.calls("run-1")

    def pauses(self):
        return self.ledger.pauses("run-1")

    def process(self, number: int) -> dict:
        return json.loads((self.launcher.cli_dir / f"process-{number}.json").read_text())

    def log(self, event: str | None = None) -> list[dict]:
        lines = (self.run_dir / "episode.jsonl").read_text(encoding="utf-8").splitlines()
        records = [json.loads(line) for line in lines]
        return [r for r in records if event is None or r["event"] == event]


def play(
    tmp_path: Path,
    socket_path: Path,
    processes: list[list[dict]],
    *,
    cond: Condition = CLAUDE,
    settings: RunSettings | None = None,
    clock: FakeClock | None = None,
    executor: FakeExecutor | None = None,
    gate: Any = None,
    timing: EpisodeTiming = FAST,
    launcher_options: dict | None = None,
    alongside: Callable[[Ledger, FakeClock, FakeLauncher], Any] | None = None,
) -> Played:
    """Run one episode of the fake CLI through the loop and return what came of it."""
    clock = clock or FakeClock()
    executor = executor or FakeExecutor(clock)
    gate = gate or make_gate(tmp_path, provider=cond.provider)
    ledger = Ledger(tmp_path / "data")
    scenario = {"cli": cond.cli, "processes": processes}
    launcher = FakeLauncher(tmp_path, socket_path, scenario, **(launcher_options or {}))
    run_dir = tmp_path / "run"
    parser_factory = ClaudeStreamParser if cond.cli == "claude" else CodexJsonParser
    rollout_root = launcher.codex_home / "sessions" if cond.cli == "codex" else None

    async def episode_with_side_task() -> EpisodeResult:
        side = asyncio.ensure_future(alongside(ledger, clock, launcher)) if alongside else None
        try:
            return await run_episode(
                cond,
                INSTRUCTION,
                executor,
                PROMPTS,
                settings or RunSettings(),
                gate,
                ledger,
                "run-1",
                "task-a",
                launcher,
                parser_factory,
                clock,
                run_dir=run_dir,
                socket_path=socket_path,
                template_vars=UNAME,
                rollout_root=rollout_root,
                timing=timing,
            )
        finally:
            if side is not None:
                side.cancel()
                with contextlib.suppress(BaseException):
                    await side

    outcome = run(episode_with_side_task())
    return Played(outcome, ledger, launcher, executor, clock, run_dir, gate)


def alive(pid: int) -> bool:
    """Whether the process runs: it exists and is not a zombie waiting to be reaped."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_bytes()
    except FileNotFoundError:
        return False
    state = stat[stat.rfind(b")") + 2 :].split()[0]
    return state not in (b"Z", b"X")


def gone(pid: int, within: float = 2.0) -> bool:
    """Whether the process has ended, or ends within `within` seconds (a signal takes a moment)."""
    deadline = clock_time.monotonic() + within
    while alive(pid):
        if clock_time.monotonic() > deadline:
            return False
        clock_time.sleep(0.01)
    return True


def kill_leftovers(cli_dir: Path) -> None:
    """Test hygiene: SIGKILL the group of every fake CLI that a failing test left running."""
    for record in cli_dir.glob("process-*.json"):
        process = json.loads(record.read_text())
        if process["pgid"] == process["pid"] != os.getpgrp():  # a group of its own, not ours
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process["pgid"], signal.SIGKILL)


# --- the API -------------------------------------------------------------------------------------


def test_the_ways_an_episode_can_end():
    assert set(get_args(EpisodeEnd)) == {
        "submitted",
        "step_limit",
        "time_limit",
        "refusal",
        "gave_up",
        "context_overflow",
        "model_mismatch",
        "cli_error",
        "resume_failed",
        "rate_limited",  # R50
        "infra_error",  # R50
    }


def test_the_system_clock_is_aware_and_sleeps():
    clock = SystemClock()
    assert clock.now().utcoffset() == timedelta(0)
    before = clock.monotonic()
    run(clock.sleep(0.01))
    assert clock.monotonic() > before


def unstarted(tmp_path, socket_path, cond=CLAUDE, settings=None, rollout_root=None, executor=None):
    """`run_episode` with stand-ins and no scenario, for the checks made before anything starts."""
    clock = FakeClock()
    launcher = FakeLauncher(tmp_path, socket_path, {"cli": cond.cli, "processes": [[]]})
    return run_episode(
        cond,
        INSTRUCTION,
        executor or FakeExecutor(clock),
        PROMPTS,
        settings or RunSettings(),
        make_gate(tmp_path, provider=cond.provider),
        Ledger(tmp_path / "data"),
        "run-1",
        "task-a",
        launcher,
        ClaudeStreamParser if cond.cli == "claude" else CodexJsonParser,
        clock,
        run_dir=tmp_path / "run",
        socket_path=socket_path,
        template_vars=UNAME,
        rollout_root=rollout_root,
    )


def test_a_codex_episode_needs_the_rollout_root(tmp_path, socket_path):
    with pytest.raises(ValueError, match="rollout_root"):
        run(unstarted(tmp_path, socket_path, CODEX, rollout_root=None))


@pytest.mark.parametrize("floor", [-1.0, math.nan, math.inf])
def test_a_step_floor_that_is_no_number_of_points_is_refused(tmp_path, socket_path, floor):
    # RunSettings refuses such a floor itself; run_episode checks again, for settings that were
    # changed after they were made
    settings = RunSettings()
    object.__setattr__(settings, "max_step_floor_pct", floor)
    with pytest.raises(ValueError, match="max_step_floor_pct"):
        run(unstarted(tmp_path, socket_path, settings=settings))
    assert not (tmp_path / "cli" / "process-0.json").exists()  # nothing was started


def test_an_executor_that_kills_commands_at_another_limit_than_minis_is_refused(
    tmp_path, socket_path
):
    # the bridge's check still sees the executor's limit through the episode's wrapper
    executor = FakeExecutor(FakeClock())
    executor.timeout_sec = PROMPTS.command_timeout_sec + 1
    with pytest.raises(ValueError, match="mini's limit"):
        run(unstarted(tmp_path, socket_path, executor=executor))


# --- submission and steps ------------------------------------------------------------------------


def test_submission_stops_cli_and_records_steps(tmp_path, socket_path):
    played = play(
        tmp_path,
        socket_path,
        [
            [
                init(),
                call("msg_1", "ls"),
                call("msg_2", "cat notes.txt"),
                call("msg_3", SUBMIT),
                {"exit": 0},  # never reached: a submission is not answered
            ]
        ],
    )
    r = played.result
    assert (r.end, r.steps, r.refusals, r.detail) == ("submitted", 3, 0, None)
    assert r.session_id == SESSION
    assert r.model_ids == frozenset({"claude-opus-5-5"})
    assert played.executor.commands == ["ls", "cat notes.txt", SUBMIT]
    rows = played.calls()
    assert [(c.seq, c.call_id, c.request_id, c.after_pause) for c in rows] == [
        (1, "msg_1", "req_msg_1", False),
        (2, "msg_2", "req_msg_2", False),
        (3, "msg_3", "req_msg_3", False),
    ]
    first = rows[0]
    assert (first.run_id, first.condition_id, first.task) == ("run-1", "opus-5.5-high", "task-a")
    assert (first.session_id, first.model, first.stop_reason, first.ts) == (
        SESSION,
        "claude-opus-5-5",
        "tool_use",
        T0,
    )
    usage = first.usage
    assert (usage.input_uncached, usage.cache_write_1h, usage.output) == (2, 100, 50)
    process = played.process(0)
    assert process["stdin"] == render_instance(INSTRUCTION, UNAME)
    assert process["resume"] is None
    assert not alive(process["pid"])  # the CLI waiting for the submission's result was stopped
    assert len(played.launcher.calls) == 1


def test_step_limit_counts_model_calls_not_tool_calls(tmp_path, socket_path):
    clock = FakeClock()
    ready = {cmd: rows_at_least(tmp_path, 1) for cmd in ("a", "b", "c")}
    ready["d"] = rows_at_least(tmp_path, 2)
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "a", "b", "c"), call("msg_2", "d"), call("msg_3", SUBMIT)]],
        settings=RunSettings(step_limit=2),
        clock=clock,
        executor=FakeExecutor(clock, ready=ready),
    )
    # one response with three tool calls is one step: the limit of two is reached at the second
    # response, after four tool calls
    assert (played.result.end, played.result.steps) == ("step_limit", 2)
    assert played.executor.commands == ["a", "b", "c", "d"]
    assert len(played.calls()) == 2


def test_step_limit_stops_at_500(tmp_path, socket_path):
    clock = FakeClock()
    ready = {f"step {n}": rows_at_least(tmp_path, n) for n in range(1, 601)}
    played = play(
        tmp_path,
        socket_path,
        [[init(), {"calls": {"count": 600, "id": "msg_{n}", "commands": ["step {n}"]}}]],
        clock=clock,
        executor=FakeExecutor(clock, ready=ready),
    )
    assert RunSettings().step_limit == 500
    assert (played.result.end, played.result.steps) == ("step_limit", 500)
    assert len(played.calls()) == 500
    # the 500th call's command ran, as mini runs the actions of its last call; no 501st call
    assert played.executor.commands == [f"step {n}" for n in range(1, 501)]
    assert not alive(played.process(0)["pid"])


def logged(tmp_path: Path, text: str) -> Callable[[], bool]:
    """Whether the run's episode.jsonl holds `text` by now."""
    path = tmp_path / "run" / "episode.jsonl"
    return lambda: path.exists() and text.encode() in path.read_bytes()


def touch_once_logged(text: str, name: str) -> Callable[..., Any]:
    """An `alongside` task: make the marker `name` once the episode has logged `text`."""

    async def touch(ledger, clock, launcher) -> None:
        await wait_until(logged(launcher.cli_dir.parent, text))
        (launcher.cli_dir / name).touch()

    return touch


def test_a_call_counted_late_slips_past_the_step_limit_and_is_counted(tmp_path, socket_path):
    # The stream can print a call's usage after its tool call reached the bridge (interfaces.md
    # section 4), so the count can trail by one when a result is about to be sent: the call that
    # slips through is tolerated, and it shows in `steps` and in the ledger. Here each usage comes
    # once its command has run, so every check sees one call less; the fourth check sees three
    # (its command waits for the third row), and the fourth usage comes after the stop is decided
    timing = EpisodeTiming(poll_sec=0.02, settle_sec=1.0, stop_grace_sec=3.0)
    clock = FakeClock()
    executor = FakeExecutor(
        clock, ready={"step 4": rows_at_least(tmp_path, 3)}, marks=tmp_path / "cli"
    )
    calls = [call(f"msg_{n}", f"step {n}", delta_after=f"ran step {n}") for n in (1, 2, 3)]
    calls += [call("msg_4", "step 4", delta_after="stopping"), call("msg_5", "step 5")]
    played = play(
        tmp_path,
        socket_path,
        [[init(), *calls]],
        settings=RunSettings(step_limit=3),
        clock=clock,
        executor=executor,
        timing=timing,
        alongside=touch_once_logged('"end": "step_limit"', "stopping"),
    )
    assert (played.result.end, played.result.steps) == ("step_limit", 4)
    assert [c.call_id for c in played.calls()] == ["msg_1", "msg_2", "msg_3", "msg_4"]
    assert played.executor.commands == ["step 1", "step 2", "step 3", "step 4"]


def test_the_call_that_submits_is_recorded_when_its_usage_comes_after_its_tool_call(
    tmp_path, socket_path
):
    # stopping the CLI waits until its output has gone quiet, so that the last call's usage,
    # printed after its tool call was made (here: once the stop has been decided), is not cut off
    timing = EpisodeTiming(poll_sec=0.02, settle_sec=1.0, stop_grace_sec=3.0)
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "ls"), call("msg_2", SUBMIT, delta_after="stopping")]],
        timing=timing,
        alongside=touch_once_logged('"end": "submitted"', "stopping"),
    )
    assert (played.result.end, played.result.steps) == ("submitted", 2)
    assert [c.call_id for c in played.calls()] == ["msg_1", "msg_2"]


def test_a_turn_that_ends_at_the_step_limit_is_not_resumed(tmp_path, socket_path):
    # mini would stop before its next call too: a resume is a model call
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "ls"), call("msg_2"), result()], [init(), call("msg_3", SUBMIT)]],
        settings=RunSettings(step_limit=2),
    )
    assert (played.result.end, played.result.steps) == ("step_limit", 2)
    assert len(played.launcher.calls) == 1


def test_a_call_read_twice_is_one_step(tmp_path, socket_path):
    # steps are the calls after dedup, across processes too: a call printed again is not a step
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1"), result()], [init(), call("msg_1"), call("msg_2", SUBMIT)]],
    )
    assert (played.result.end, played.result.steps) == ("submitted", 2)
    assert [(c.seq, c.call_id) for c in played.calls()] == [(1, "msg_1"), (2, "msg_2")]


# --- active time ---------------------------------------------------------------------------------

EVENING = datetime(2026, 11, 4, 15, 0, tzinfo=JST)
UNTIL_22 = NightWindow(time(0), time(22), "Asia/Tokyo")  # 22:00-24:00 is a hold


def test_time_limit_excludes_paused_time(tmp_path, socket_path):
    clock = FakeClock(EVENING)
    executor = FakeExecutor(
        clock, advance={"build": 7 * HOUR}, ready={"build": rows_at_least(tmp_path, 1)}
    )
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "build"), call("msg_2", SUBMIT)]],
        clock=clock,
        executor=executor,
        gate=make_gate(tmp_path, window=UNTIL_22),
    )
    # 9 hours went by, 2 of them held until midnight: 7 hours of active time, under the 8
    assert clock.elapsed() == 9 * HOUR
    r = played.result
    assert (r.end, r.active_sec, r.paused_sec) == ("submitted", 7 * HOUR, 2 * HOUR)


def test_time_limit_ends_the_episode_at_eight_hours_of_active_time(tmp_path, socket_path):
    clock = FakeClock(EVENING)
    executor = FakeExecutor(
        clock,
        advance={"build": 7 * HOUR, "test": HOUR},
        ready={"build": rows_at_least(tmp_path, 1), "test": rows_at_least(tmp_path, 2)},
    )
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "build"), call("msg_2", "test"), call("msg_3", SUBMIT)]],
        clock=clock,
        executor=executor,
        gate=make_gate(tmp_path, window=UNTIL_22),
    )
    r = played.result
    assert RunSettings().active_time_limit_sec == 8 * HOUR
    assert (r.end, r.steps, r.active_sec, r.paused_sec) == ("time_limit", 2, 8 * HOUR, 2 * HOUR)
    assert played.executor.commands == ["build", "test"]


def test_time_limit_is_watched_while_the_model_is_answering(tmp_path, socket_path):
    replies = tmp_path / "cli" / "process-0.replies.jsonl"

    async def eight_hours_pass(ledger, clock, launcher):
        await wait_until(replies.exists)  # the result of `ls` was sent: the model is at work
        clock.advance(8 * HOUR)

    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "ls"), {"block": True}]],
        alongside=eight_hours_pass,
    )
    assert (played.result.end, played.result.active_sec) == ("time_limit", 8 * HOUR)
    assert not alive(played.process(0)["pid"])


# --- turns that end without a tool call ----------------------------------------------------------


def test_no_tool_call_resumes_with_format_error(tmp_path, socket_path):
    played = play(
        tmp_path,
        socket_path,
        [
            [init(), call("msg_1", "ls"), call("msg_2"), result()],  # msg_2 calls no tool
            [init(), call("msg_3", SUBMIT)],
        ],
    )
    first, second = played.launcher.calls
    assert first == (render_instance(INSTRUCTION, UNAME), None)
    assert second == (render_format_error(hit_output_limit=False), SESSION)
    assert played.process(1)["stdin"] == render_format_error(hit_output_limit=False)
    assert played.process(1)["resume"] == SESSION
    r = played.result
    assert (r.end, r.steps, r.session_id) == ("submitted", 3, SESSION)
    assert [(c.seq, c.call_id, c.session_id) for c in played.calls()] == [
        (1, "msg_1", SESSION),
        (2, "msg_2", SESSION),
        (3, "msg_3", SESSION),
    ]
    first_exit = played.log("exit")[0]
    assert (first_exit["returncode"], first_exit["totals_check"]) == (0, "ok")


def test_a_reply_cut_off_by_the_output_limit_resumes_with_the_short_format_error(
    tmp_path, socket_path
):
    played = play(
        tmp_path,
        socket_path,
        [
            [init(), call("msg_1", stop_reason="max_tokens"), result(stop_reason="max_tokens")],
            [init(), call("msg_2", SUBMIT)],
        ],
    )
    assert played.launcher.calls[1] == (render_format_error(hit_output_limit=True), SESSION)
    assert played.result.end == "submitted"


def test_a_cli_that_lingers_after_its_turn_ended_is_stopped_and_resumed(tmp_path, socket_path):
    timing = EpisodeTiming(poll_sec=0.02, settle_sec=0.05, stop_grace_sec=0.3)
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1"), result(), {"block": True}], [init(), call("msg_2", SUBMIT)]],
        timing=timing,
    )
    assert (played.result.end, len(played.launcher.calls)) == ("submitted", 2)
    assert not alive(played.process(0)["pid"])


def test_refusal_ends_episode_and_counts(tmp_path, socket_path):
    played = play(
        tmp_path,
        socket_path,
        [
            [
                init(),
                call("msg_1", "ls"),
                call("msg_2", stop_reason="refusal"),
                result(stop_reason="refusal"),
            ],
            [init(), call("msg_3", SUBMIT)],
        ],
    )
    r = played.result
    # the refusal's call and the result's stop reason are the same refusal, counted once
    assert (r.end, r.refusals, r.steps) == ("refusal", 1, 2)
    assert len(played.launcher.calls) == 1  # a refusal is not answered with the format error


def test_a_refusal_seen_only_in_the_result_ends_with_refusal(tmp_path, socket_path):  # R53
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1"), result(safety_stops=1)], [init(), call("msg_2", SUBMIT)]],
    )
    assert (played.result.end, played.result.refusals) == ("refusal", 1)


# --- the model -----------------------------------------------------------------------------------


def test_model_mismatch_stops_episode(tmp_path, socket_path):
    clock = FakeClock()
    executor = FakeExecutor(clock, ready={"ls -la": rows_at_least(tmp_path, 2)})
    played = play(
        tmp_path,
        socket_path,
        [
            [
                init(),
                call("msg_1", "ls"),
                call("msg_2", "ls -la", model="claude-opus-5"),  # answered by another model
                call("msg_3", "pwd"),
                call("msg_4", SUBMIT),
            ]
        ],
        clock=clock,
        executor=executor,
    )
    r = played.result
    assert r.end == "model_mismatch"
    assert "claude-opus-5" in r.detail
    assert r.model_ids == frozenset({"claude-opus-5-5", "claude-opus-5"})
    assert "pwd" not in played.executor.commands  # no model call after the other model's
    assert not alive(played.process(0)["pid"])


def test_the_invalid_model_run_of_the_fixtures_is_cli_error(tmp_path, socket_path):
    # R51: the CLI's own <synthetic> message is no model call; the run shows only as a failed turn
    lines = (FIXTURES / "claude_stream" / "invalid_model.jsonl").read_text().splitlines()
    played = play(tmp_path, socket_path, [[{"stdout_lines": lines}, {"exit": 1}]])
    r = played.result
    assert (r.end, r.steps, r.model_ids) == ("cli_error", 0, frozenset())


# --- failures ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "crash",
    [
        pytest.param({"exit": 1}, id="exit-1"),
        pytest.param({"kill": "SIGKILL"}, id="killed"),
    ],
)
def test_cli_crash_is_cli_error_and_ledger_intact(tmp_path, socket_path, crash):
    cut = '{"type":"stream_event","event":{"type":"message_st'
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "ls"), call("msg_2", "make"), {"partial": cut}, crash]],
    )
    r = played.result
    assert (r.end, r.steps) == ("cli_error", 2)
    assert "exit code" in r.detail
    # every row written before the crash is there, whole, for a fresh reader of the files
    assert [c.call_id for c in Ledger(tmp_path / "data").calls("run-1")] == ["msg_1", "msg_2"]
    calls_file = tmp_path / "data" / "ledger" / "calls.jsonl"
    assert calls_file.read_bytes().count(b"\n") == 2 and calls_file.read_bytes().endswith(b"\n")
    assert (played.run_dir / "cli-0.stdout.jsonl").read_text().endswith(cut)  # kept as it came


@pytest.mark.parametrize(
    ("fields", "end"),
    [
        pytest.param(
            {
                "is_error": True,
                "terminal_reason": "api_error",
                "api_error_status": 429,
                "result": "API Error: 429",
            },
            "rate_limited",
            id="usage-limit",  # R50
        ),
        pytest.param(
            {
                "is_error": True,
                "terminal_reason": "prompt_too_long",
                "result": "Prompt is too long",
            },
            "context_overflow",
            id="context",
        ),
        pytest.param(
            {"is_error": True, "subtype": "error_during_execution", "terminal_reason": "aborted"},
            "cli_error",
            id="other",
        ),
    ],
)
def test_a_turn_that_failed_ends_the_episode_by_its_kind(tmp_path, socket_path, fields, end):
    played = play(
        tmp_path,
        socket_path,
        [
            [init(), call("msg_1", "ls"), result(**fields), {"exit": 1}],
            [init(), call("m2", SUBMIT)],
        ],
    )
    assert (played.result.end, played.result.steps) == (end, 1)
    assert len(played.launcher.calls) == 1  # not resumed: the spec forbids a partial resume


def test_a_codex_usage_limit_is_rate_limited(tmp_path, socket_path):  # R50
    message = "You\N{RIGHT SINGLE QUOTATION MARK}ve hit your usage limit. Try again at Nov 10th."
    played = play(
        tmp_path,
        socket_path,
        [[init(THREAD), call("resp_1", "ls"), result(is_error=True, message=message), {"exit": 1}]],
        cond=CODEX,
        executor=None,
    )
    assert played.result.end == "rate_limited"


@pytest.mark.parametrize(
    "tools",
    [
        pytest.param([], id="no-tool"),  # the MCP server came up too late
        pytest.param(["mcp__mini__bash", "Bash"], id="another-tool"),
        pytest.param(["mcp__other__bash"], id="another-server"),
    ],
)
def test_a_session_without_exactly_the_bash_tool_is_infra_error(tmp_path, socket_path, tools):
    played = play(tmp_path, socket_path, [[init(tools=tools), {"block": True}]])
    assert played.result.end == "infra_error"
    assert "mcp__mini__bash" in played.result.detail
    assert not alive(played.process(0)["pid"])


@pytest.mark.parametrize("cond", [CLAUDE, CODEX], ids=lambda c: c.cli)
def test_a_cli_that_ends_before_its_session_starts_is_infra_error(tmp_path, socket_path, cond):
    # Codex's `required` MCP server that fails to start: no event at all, exit code 1
    failed = "Error: thread/start: required MCP servers failed to initialize"
    played = play(tmp_path, socket_path, [[{"stderr": failed}, {"exit": 1}]], cond=cond)
    assert played.result.end == "infra_error"
    assert "exit code 1" in played.result.detail
    assert failed in (played.run_dir / "cli-0.stderr").read_text()


def test_a_cli_that_cannot_be_started_is_infra_error(tmp_path, socket_path):
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", SUBMIT)]],
        launcher_options={"program": str(tmp_path / "no-such-cli")},
    )
    assert played.result.end == "infra_error"
    assert "no-such-cli" in played.result.detail


def test_a_bridge_failure_ends_the_episode_as_infra_error(tmp_path, socket_path):
    clock = FakeClock()
    executor = FakeExecutor(clock, outputs={"boom": "not an ExecOutcome"})  # breaks its contract
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "boom"), call("msg_2", SUBMIT)]],
        clock=clock,
        executor=executor,
    )
    assert played.result.end == "infra_error"
    assert "AttributeError" in played.result.detail
    assert SUBMIT not in played.executor.commands
    assert not alive(played.process(0)["pid"])


def test_a_bridge_failure_beats_a_submission(tmp_path, socket_path, monkeypatch):
    # a hook can fail while another call of the same response submits (the bridge then calls
    # on_submit after recording the failure): the run is invalid all the same
    class FailingWhileSubmitting(BridgeServer):
        def __init__(self, socket_path, executor, prompts, before_reply, on_submit):
            def submit_after_a_failure():
                self.failure = RuntimeError("a hold failed while the submission ran")
                on_submit()

            super().__init__(socket_path, executor, prompts, before_reply, submit_after_a_failure)

    monkeypatch.setattr(episode, "BridgeServer", FailingWhileSubmitting)
    played = play(tmp_path, socket_path, [[init(), call("msg_1", SUBMIT)]])
    assert played.result.end == "infra_error"
    assert "a hold failed while the submission ran" in played.result.detail


class UnreadableGate:
    """The real gate, until its quota state cannot be read: from its `fail_from`-th decision on."""

    def __init__(self, gate: Gate, fail_from: int) -> None:
        self.inner = gate
        self.budget = gate.budget
        self.fail_from = fail_from
        self.decisions = 0

    def decide(self, now, last_five_hour, max_step_increment_pct) -> GateDecision:
        self.decisions += 1
        if self.decisions >= self.fail_from:
            raise OSError("the quota state cannot be read")
        return self.inner.decide(now, last_five_hour, max_step_increment_pct)


@pytest.mark.parametrize(
    ("fail_from", "steps", "launches"),
    [
        pytest.param(1, 0, 0, id="before-the-launch"),
        pytest.param(2, 1, 1, id="before-a-reply"),  # the bridge fails closed: no reply
    ],
)
def test_a_gate_that_cannot_decide_is_infra_error(
    tmp_path, socket_path, fail_from, steps, launches
):
    gate = UnreadableGate(make_gate(tmp_path), fail_from)
    played = play(
        tmp_path, socket_path, [[init(), call("msg_1", "ls"), call("msg_2", SUBMIT)]], gate=gate
    )
    r = played.result
    assert (r.end, r.steps, len(played.launcher.calls)) == ("infra_error", steps, launches)
    assert "the quota state cannot be read" in r.detail
    assert SUBMIT not in played.executor.commands


def test_a_call_that_cannot_be_written_down_is_infra_error(tmp_path, socket_path, monkeypatch):
    def no_space(self, row):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Ledger, "append_call", no_space)
    played = play(tmp_path, socket_path, [[init(), call("msg_1", "ls"), {"block": True}]])
    assert played.result.end == "infra_error"
    assert "No space left on device" in played.result.detail
    assert not alive(played.process(0)["pid"])


# --- resumes -------------------------------------------------------------------------------------


def test_a_resume_whose_launch_cannot_be_built_is_resume_failed_and_redacted(tmp_path, socket_path):
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1"), result()]],
        launcher_options={
            "fail_on_launch": 1,
            "failure": ValueError(f"cannot resume with {TOKEN}"),
        },
    )
    r = played.result
    assert r.end == "resume_failed"
    assert TOKEN not in r.detail and "***" in r.detail


def test_a_first_launch_that_cannot_be_built_is_infra_error(tmp_path, socket_path):
    played = play(
        tmp_path, socket_path, [[init(), call("msg_1")]], launcher_options={"fail_on_launch": 0}
    )
    assert played.result.end == "infra_error"


def test_a_resumed_cli_that_ends_before_its_session_starts_is_resume_failed(tmp_path, socket_path):
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1"), result()], [{"stderr": "No conversation found"}, {"exit": 1}]],
    )
    assert played.result.end == "resume_failed"


def test_a_resume_that_starts_another_session_is_resume_failed(tmp_path, socket_path):
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1"), result()], [init(session="another"), {"block": True}]],
    )
    assert played.result.end == "resume_failed"
    assert "another" in played.result.detail
    assert not alive(played.process(1)["pid"])


# --- holds ---------------------------------------------------------------------------------------

MORNING = datetime(2026, 11, 4, 7, 0, tzinfo=JST)  # an hour before the night window closes


def test_pause_marks_next_call_after_pause(tmp_path, socket_path):
    clock = FakeClock(MORNING)
    executor = FakeExecutor(
        clock, advance={"make": 1.5 * HOUR}, ready={"make": rows_at_least(tmp_path, 2)}
    )
    played = play(
        tmp_path,
        socket_path,
        [
            [
                init(),
                call("msg_1", "ls"),
                call("msg_2", "make"),  # runs past 08:00: its result is held until midnight
                call("msg_3", "make test"),
                call("msg_4", SUBMIT),
            ]
        ],
        clock=clock,
        executor=executor,
    )
    assert [(c.call_id, c.after_pause) for c in played.calls()] == [
        ("msg_1", False),
        ("msg_2", False),
        ("msg_3", True),
        ("msg_4", False),
    ]
    midnight = datetime(2026, 11, 5, 0, 0, tzinfo=JST)
    assert played.calls()[2].ts == midnight
    [pause] = played.pauses()
    assert (pause.run_id, pause.started, pause.ended) == (
        "run-1",
        datetime(2026, 11, 4, 8, 30, tzinfo=JST),
        midnight,
    )
    assert "night window" in pause.reason
    r = played.result
    assert (r.end, r.paused_sec, r.active_sec) == ("submitted", 15.5 * HOUR, 1.5 * HOUR)
    [start] = played.log("pause_start")
    assert start["resume_at"] == midnight.isoformat()


def test_after_gap_marks_the_first_weekly_reading_of_each_process_and_after_a_hold(
    tmp_path, socket_path
):
    clock = FakeClock(MORNING)
    gate = SpyGate(make_gate(tmp_path))

    def observed(n: int) -> Callable[[], bool]:
        return lambda: len(gate.budget.observed) >= n

    executor = FakeExecutor(
        clock,
        advance={"make": 1.5 * HOUR},
        ready={"ls": observed(1), "make": observed(2), "test": observed(3), "pwd": observed(4)},
    )
    played = play(
        tmp_path,
        socket_path,
        [
            [
                init(),
                call("msg_1", "ls", rate_limit=weekly(5.0)),
                call("msg_2", "make", rate_limit=weekly(6.0)),  # its result is held
                call("msg_3", "test", rate_limit=weekly(7.0)),
                call("msg_4"),
                result(),
            ],
            [init(), call("msg_5", "pwd", rate_limit=weekly(8.0)), call("msg_6", SUBMIT)],
        ],
        clock=clock,
        executor=executor,
        gate=gate,
    )
    assert played.result.end == "submitted"
    assert [(o.reading.used_pct, o.after_gap) for o in gate.budget.observed] == [
        (5.0, True),  # the first reading of the process
        (6.0, False),
        (7.0, True),  # the first after the hold
        (8.0, True),  # the first of the resumed process
    ]
    assert [c.call_id for c in played.calls() if c.after_pause] == ["msg_3"]
    assert len(played.pauses()) == 1


def test_the_first_launch_waits_for_the_gate(tmp_path, socket_path):
    clock = FakeClock(datetime(2026, 11, 4, 9, 0, tzinfo=JST))  # after the night window
    played = play(tmp_path, socket_path, [[init(), call("msg_1", SUBMIT)]], clock=clock)
    midnight = datetime(2026, 11, 5, 0, 0, tzinfo=JST)
    [pause] = played.pauses()
    assert (pause.started, pause.ended) == (datetime(2026, 11, 4, 9, 0, tzinfo=JST), midnight)
    [first] = played.calls()
    assert first.ts == midnight
    assert first.after_pause is False  # no call before it, so no cache that could have expired
    r = played.result
    assert (r.end, r.paused_sec, r.active_sec) == ("submitted", 15 * HOUR, 0.0)


def test_a_cli_that_ends_while_its_result_is_held_is_resume_failed(tmp_path, socket_path):
    # a hold that breaks (the CLI gave up waiting for the result and went on) cannot be continued;
    # the CLI gives up once the hold has begun (the clock makes the marker as the hold sleeps)
    clock = MarkingHoldClock(MORNING, tmp_path / "cli" / "holding")
    executor = FakeExecutor(clock, advance={"make": 1.5 * HOUR})
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "make", give_up_when="holding"), result(), {"exit": 0}]],
        clock=clock,
        executor=executor,
    )
    assert played.result.end == "resume_failed"
    assert "held" in played.result.detail
    assert len(played.pauses()) == 1


def test_a_model_call_made_while_its_result_is_held_is_resume_failed(tmp_path, socket_path):
    # the CLI gave up waiting for the held result and asked the model again: the hold broke
    clock = MarkingHoldClock(MORNING, tmp_path / "cli" / "holding")
    executor = FakeExecutor(clock, advance={"make": 1.5 * HOUR})
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "make", give_up_when="holding"), call("msg_2"), {"block": True}]],
        clock=clock,
        executor=executor,
    )
    r = played.result
    assert (r.end, r.steps) == ("resume_failed", 2)
    assert "msg_2" in r.detail and "held" in r.detail
    assert len(played.pauses()) == 1
    assert not alive(played.process(0)["pid"])


def test_a_response_still_streaming_when_its_result_is_held_is_waited_for(tmp_path, socket_path):
    # R58: Claude Code runs a tool as soon as its block closes, so the response that called it
    # can stream on (here for 7 s, past the stop grace) when its result is to be held. The hold
    # waits for it: its call is no call made during the hold, and the next one comes after it
    timing = EpisodeTiming(poll_sec=0.02, settle_sec=0.05, stop_grace_sec=5.0)
    clock = FakeClock(MORNING)
    executor = FakeExecutor(clock, advance={"make": 1.5 * HOUR})
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "make", stream_for=7.0), call("msg_2", SUBMIT)]],
        clock=clock,
        executor=executor,
        timing=timing,
    )
    assert played.result.end == "submitted"
    assert [(c.call_id, c.after_pause) for c in played.calls()] == [
        ("msg_1", False),
        ("msg_2", True),
    ]
    [pause] = played.pauses()
    assert pause.started == datetime(2026, 11, 4, 8, 30, tzinfo=JST)


def test_a_silent_spell_of_a_response_whose_result_is_held_does_not_end_the_wait(
    tmp_path, socket_path
):
    # the response has printed nothing for a while but is still open (no message_delta yet): the
    # wait goes by the parser's open calls, not by the quiet alone
    clock = FakeClock(MORNING)
    executor = FakeExecutor(clock, advance={"make": 1.5 * HOUR})
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "make", delta_delay=1.0), call("msg_2", SUBMIT)]],
        clock=clock,
        executor=executor,
    )
    assert played.result.end == "submitted"
    assert [(c.call_id, c.after_pause) for c in played.calls()] == [
        ("msg_1", False),
        ("msg_2", True),
    ]


def test_the_wait_for_a_response_that_does_not_close_ends_at_its_cap(tmp_path, socket_path):
    # R58's cap: a request whose message_delta does not come (here not before the hold began) is
    # waited for that long, and then the result is held all the same; the call closing during the
    # hold then reads as one made during it
    clock = MarkingHoldClock(MORNING, tmp_path / "cli" / "holding")
    timing = EpisodeTiming(
        poll_sec=0.02, settle_sec=0.05, stop_grace_sec=1.0, response_wait_sec=0.3
    )
    executor = FakeExecutor(clock, advance={"make": 1.5 * HOUR})
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "make", delta_after="holding"), {"block": True}]],
        clock=clock,
        executor=executor,
        timing=timing,
    )
    assert played.result.end == "resume_failed"
    assert "msg_1" in played.result.detail
    [gave_up] = played.log("response_wait_over")
    assert gave_up["open_calls"] == 1
    assert EpisodeTiming().response_wait_sec == 600  # 10 minutes


@pytest.mark.parametrize(
    ("step_limit", "model", "end"),
    [
        pytest.param(1, "claude-opus-5-5", "step_limit", id="the-step-limit"),
        pytest.param(500, "claude-opus-5", "model_mismatch", id="a-stop"),
    ],
)
def test_nothing_is_held_when_the_awaited_response_ends_the_episode(
    tmp_path, socket_path, step_limit, model, end
):
    # the response closes while it is waited for (its message_delta waits for the marker the
    # executor makes as it returns, after the checks before the wait): the stop and the limits are
    # looked at again, so no hold begins and no result is sent
    clock = FakeClock(MORNING)
    executor = FakeExecutor(clock, advance={"make": 1.5 * HOUR}, marks=tmp_path / "cli")
    played = play(
        tmp_path,
        socket_path,
        [
            [
                init(),
                call("msg_1", "make", model=model, delta_after="ran make"),
                call("msg_2", "more"),
            ]
        ],
        settings=RunSettings(step_limit=step_limit),
        clock=clock,
        executor=executor,
    )
    r = played.result
    assert (r.end, r.steps, r.paused_sec) == (end, 1, 0.0)
    assert played.pauses() == [] and played.log("pause_start") == []
    assert played.executor.commands == ["make"]


# --- quota readings (R49) ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("first", "second", "second_reset", "step", "held"),
    [
        pytest.param(95.0, 98.0, FIVE_RESET, 3.0, True, id="a-3-point-rise"),
        pytest.param(97.0, 98.0, FIVE_RESET, 1.0, False, id="a-1-point-rise"),
        pytest.param(2.0, 5.0, FIVE_RESET + 5 * 3600, 1.0, False, id="across-two-windows"),
    ],
)
def test_the_step_is_the_largest_rise_seen_between_five_hour_readings(
    tmp_path, socket_path, first, second, second_reset, step, held
):
    clock = FakeClock()
    gate = SpyGate(make_gate(tmp_path))
    executor = FakeExecutor(
        clock,
        ready={
            "a": lambda: len(gate.budget.observed) >= 1,
            "b": lambda: len(gate.budget.observed) >= 2,
        },
    )

    def reading(five_hour: float, resets_at: int) -> dict:
        return {"five_hour": five_hour, "five_hour_resets_at": resets_at} | weekly(5.0)

    played = play(
        tmp_path,
        socket_path,
        [
            [
                init(),
                call("msg_1", "a", rate_limit=reading(first, FIVE_RESET)),
                call("msg_2", "b", rate_limit=reading(second, second_reset)),
                call("msg_3", SUBMIT),
            ]
        ],
        clock=clock,
        executor=executor,
        gate=gate,
    )
    assert played.result.end == "submitted"
    asked = gate.steps_with_a_reading()
    assert asked[0] == 1.0  # max_step_floor_pct: one reading shows no rise yet
    assert set(asked[1:]) == {step}
    assert [o.max_step for o in gate.budget.observed] == [1.0, step]
    assert bool(played.pauses()) is held
    if held:  # 98 % plus a step of 3 would run the window out: wait for its reset
        [pause] = played.pauses()
        assert "five-hour" in pause.reason
        assert pause.ended == T0 + timedelta(hours=3)


def test_a_rise_across_a_hold_is_not_taken_for_a_step(tmp_path, socket_path):
    # both readings are of one five-hour window, but between them the run was held, and the use
    # made meanwhile is not one model call's
    clock = FakeClock(datetime(2026, 11, 4, 21, 0, tzinfo=JST))
    gate = SpyGate(make_gate(tmp_path, window=UNTIL_22))
    one_window = unix(datetime(2026, 11, 5, 1, 0, tzinfo=JST))

    def reading(five_hour: float) -> dict:
        return {"five_hour": five_hour, "five_hour_resets_at": one_window} | weekly(5.0)

    executor = FakeExecutor(
        clock,
        advance={"make": HOUR},  # to 22:00: held until midnight
        ready={
            "make": lambda: len(gate.budget.observed) >= 1,
            "test": lambda: len(gate.budget.observed) >= 2,
        },
    )
    played = play(
        tmp_path,
        socket_path,
        [
            [
                init(),
                call("msg_1", "make", rate_limit=reading(20.0)),
                call("msg_2", "test", rate_limit=reading(60.0)),
                call("msg_3", SUBMIT),
            ]
        ],
        clock=clock,
        executor=executor,
        gate=gate,
    )
    assert played.result.end == "submitted"
    assert len(played.pauses()) == 1
    assert set(gate.steps_with_a_reading()) == {1.0}


def test_a_five_hour_reading_older_than_five_hours_is_not_passed_to_the_gate(tmp_path, socket_path):
    clock = FakeClock()
    gate = SpyGate(make_gate(tmp_path))
    late = {"five_hour": 40.0, "five_hour_resets_at": FIVE_RESET} | weekly(5.0)
    executor = FakeExecutor(
        clock,
        advance={"slow": 5 * HOUR + 1},
        ready={"a": lambda: len(gate.budget.observed) >= 1},
    )
    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "a", rate_limit=late), call("msg_2", "slow"), call("m3", SUBMIT)]],
        clock=clock,
        executor=executor,
        gate=gate,
    )
    assert played.result.end == "submitted"
    fresh, stale = gate.decisions[-2:]
    assert fresh.last_five_hour is not None and fresh.last_five_hour.used_pct == 40.0
    assert stale.last_five_hour is None


# --- Codex ---------------------------------------------------------------------------------------


def test_codex_rollout_tailing_gives_the_steps_and_the_readings(tmp_path, socket_path):
    clock = FakeClock()
    gate = SpyGate(make_gate(tmp_path, provider="openai"))
    executor = FakeExecutor(
        clock, ready={"ls": rows_at_least(tmp_path, 1), "pwd": rows_at_least(tmp_path, 2)}
    )
    played = play(
        tmp_path,
        socket_path,
        [
            [
                init(THREAD),
                call("resp_1", "ls", rate_limit=weekly(50.0)),
                call("resp_2", "pwd", rate_limit=weekly(51.0)),
                call("resp_3"),  # no tool call: the turn ends
                result(),
            ],
            [init(THREAD), call("resp_4", SUBMIT, rate_limit=weekly(52.0))],
        ],
        cond=CODEX,
        clock=clock,
        executor=executor,
        gate=gate,
    )
    r = played.result
    assert (r.end, r.steps, r.session_id) == ("submitted", 4, THREAD)
    assert r.model_ids == frozenset({"gpt-6.1-sol"})
    # the resumed process appends to the same rollout; what was read before is not read again
    assert [(c.seq, c.call_id) for c in played.calls()] == [
        (1, "resp_1"),
        (2, "resp_2"),
        (3, "resp_3"),
        (4, "resp_4"),
    ]
    assert {c.session_id for c in played.calls()} == {THREAD}
    assert [(o.reading.used_pct, o.after_gap) for o in gate.budget.observed] == [
        (50.0, True),
        (51.0, False),
        (52.0, True),
    ]
    assert played.launcher.calls[1] == (render_format_error(hit_output_limit=False), THREAD)
    # R52: the run's raw usage record is its rollout, copied into the run directory
    [rollout] = (played.launcher.codex_home / "sessions").rglob(f"rollout-*-{THREAD}.jsonl")
    assert (played.run_dir / rollout.name).read_bytes() == rollout.read_bytes()


def test_codex_model_mismatch_is_read_from_the_rollout_turn_context(tmp_path, socket_path):
    clock = FakeClock()
    played = play(
        tmp_path,
        socket_path,
        [[init(THREAD), call("resp_1", "ls", model="gpt-6-luna"), call("resp_2", SUBMIT)]],
        cond=CODEX,
        clock=clock,
        executor=FakeExecutor(clock, ready={"ls": rows_at_least(tmp_path, 1)}),
    )
    assert played.result.end == "model_mismatch"
    assert played.result.model_ids == frozenset({"gpt-6-luna"})


# --- processes and logs --------------------------------------------------------------------------


def test_stopping_the_cli_leaves_no_process_of_its_group(tmp_path, socket_path):
    # the CLI and its child (as an MCP server is) both ignore SIGTERM: SIGKILL ends them
    timing = EpisodeTiming(poll_sec=0.02, settle_sec=0.05, stop_grace_sec=0.5)
    played = play(
        tmp_path,
        socket_path,
        [
            [
                {"ignore_term": True},
                {"spawn_child": {"ignore_term": True}},
                init(),
                call("msg_1", SUBMIT),
            ]
        ],
        timing=timing,
    )
    process = played.process(0)
    child = int((played.launcher.cli_dir / "process-0.child.pid").read_text())
    assert process["pgid"] == process["pid"]  # the CLI leads a process group of its own
    assert played.result.end == "submitted"
    assert not alive(process["pid"])
    assert not alive(child)


def test_the_launch_is_logged_only_redacted(tmp_path, socket_path, caplog):
    with caplog.at_level(logging.DEBUG):
        played = play(
            tmp_path,
            socket_path,
            [
                [init(), call("msg_1", "ls"), call("msg_2"), result()],
                [init(), call("msg_3", SUBMIT)],
            ],
        )
    assert played.result.end == "submitted"
    first, second = played.log("launch")
    assert first["launch"] == played.launcher.launches[0].redacted()
    assert second["launch"] == played.launcher.launches[1].redacted()
    assert first["launch"]["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "***"
    assert TOKEN not in caplog.text
    for path in played.run_dir.rglob("*"):
        if path.is_file():
            assert TOKEN.encode() not in path.read_bytes(), path
    [end] = played.log("end")
    assert end["result"]["end"] == "submitted"


# --- a stop that nothing keeps from happening ---------------------------------------------------

# A CLI with a child, both ignoring SIGTERM: only SIGKILL ends their group.
STUBBORN = [{"ignore_term": True}, {"spawn_child": {"ignore_term": True}}, init()]


def test_a_log_that_cannot_be_written_keeps_nothing_from_happening(
    tmp_path, socket_path, monkeypatch, caplog
):
    # every write to episode.jsonl fails (a full disk): the episode ends as it would, and every
    # process of the CLI's group is stopped
    real_open = Path.open

    def full_disk(self, mode="r", *args, **kwargs):
        if self.name == "episode.jsonl" and "a" in mode:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", full_disk)
    timing = EpisodeTiming(poll_sec=0.02, settle_sec=0.05, stop_grace_sec=0.5)
    try:
        with caplog.at_level(logging.ERROR, logger="coding_eval.episode"):
            played = play(
                tmp_path, socket_path, [[*STUBBORN, call("msg_1", SUBMIT)]], timing=timing
            )
        assert played.result.end == "submitted"
        child = int((tmp_path / "cli" / "process-0.child.pid").read_text())
        assert gone(played.process(0)["pid"]) and gone(child)
        assert not (tmp_path / "run" / "episode.jsonl").exists()
        assert "No space left on device" in caplog.text
    finally:
        kill_leftovers(tmp_path / "cli")


def test_a_failure_while_stopping_the_cli_still_stops_its_whole_group(
    tmp_path, socket_path, monkeypatch
):
    async def broken(self, process):
        raise RuntimeError("the settle broke")

    monkeypatch.setattr(episode._Episode, "_settle", broken)
    timing = EpisodeTiming(poll_sec=0.02, settle_sec=0.05, stop_grace_sec=0.5)
    try:
        with pytest.raises(RuntimeError, match="the settle broke"):
            play(tmp_path, socket_path, [[*STUBBORN, call("msg_1", SUBMIT)]], timing=timing)
        process = json.loads((tmp_path / "cli" / "process-0.json").read_text())
        child = int((tmp_path / "cli" / "process-0.child.pid").read_text())
        assert gone(process["pid"]) and gone(child)
    finally:
        kill_leftovers(tmp_path / "cli")


def test_the_stop_signals_first_and_writes_it_down_after(tmp_path, socket_path, monkeypatch):
    order = []
    real_signal, real_log = episode._signal_group, episode._Episode._log

    def signalling(group, signum):
        order.append(("signal", signal.Signals(signum).name))
        real_signal(group, signum)

    def writing(self, event, **fields):
        if event == "stop":
            order.append(("log", fields["signal"]))
        real_log(self, event, **fields)

    monkeypatch.setattr(episode, "_signal_group", signalling)
    monkeypatch.setattr(episode._Episode, "_log", writing)
    timing = EpisodeTiming(poll_sec=0.02, settle_sec=0.05, stop_grace_sec=0.3)
    scenario = [[{"ignore_term": True}, init(), call("msg_1", SUBMIT)]]
    assert play(tmp_path, socket_path, scenario, timing=timing).result.end == "submitted"
    assert order == [
        ("signal", "SIGTERM"),
        ("log", "SIGTERM"),
        ("signal", "SIGKILL"),
        ("log", "SIGKILL"),
    ]


def test_a_second_cancel_while_the_cli_is_being_stopped_still_kills_its_group(
    tmp_path, socket_path
):
    timing = EpisodeTiming(poll_sec=0.02, settle_sec=0.05, stop_grace_sec=5.0)
    clock = FakeClock()
    launcher = FakeLauncher(
        tmp_path, socket_path, {"cli": "claude", "processes": [[*STUBBORN, {"block": True}]]}
    )

    async def cancelled_twice() -> None:
        task = asyncio.ensure_future(
            run_episode(
                CLAUDE,
                INSTRUCTION,
                FakeExecutor(clock),
                PROMPTS,
                RunSettings(),
                make_gate(tmp_path),
                Ledger(tmp_path / "data"),
                "run-1",
                "task-a",
                launcher,
                ClaudeStreamParser,
                clock,
                run_dir=tmp_path / "run",
                socket_path=socket_path,
                template_vars=UNAME,
                timing=timing,
            )
        )
        await wait_until(logged(tmp_path, '"event": "session"'))  # the CLI and its child run
        task.cancel()  # the episode stops the CLI, which ignores SIGTERM
        await wait_until(logged(tmp_path, '"signal": "SIGTERM"'))
        task.cancel()  # and is cancelled again within the grace
        with contextlib.suppress(asyncio.CancelledError):
            await task

    try:
        run(cancelled_twice())
        process = json.loads((launcher.cli_dir / "process-0.json").read_text())
        child = int((launcher.cli_dir / "process-0.child.pid").read_text())
        assert gone(process["pid"]) and gone(child)  # within 2 s: before the grace was over
    finally:
        kill_leftovers(launcher.cli_dir)


def test_a_tool_call_that_comes_after_the_time_limit_is_never_run(tmp_path, socket_path):
    # once the episode has decided to stop, the bridge runs no new command: this one comes while
    # the CLI, which ignores SIGTERM, is being stopped. The CLI gives up on it once the episode has
    # written down that it was not run, and ends by itself, well within the grace
    replies = tmp_path / "cli" / "process-0.replies.jsonl"

    async def time_runs_out_then_the_tool_is_called(ledger, clock, launcher):
        await wait_until(replies.exists)  # the result of `ls` reached the CLI
        clock.advance(8 * HOUR)
        await wait_until(logged(tmp_path, '"signal": "SIGTERM"'))
        (launcher.cli_dir / "send-late").touch()
        await wait_until(logged(tmp_path, '"command_not_run"'))
        (launcher.cli_dir / "give-up").touch()

    timing = EpisodeTiming(poll_sec=0.02, settle_sec=0.05, stop_grace_sec=30.0)
    late = call("msg_2", "late", send_after="send-late", give_up_when="give-up")
    played = play(
        tmp_path,
        socket_path,
        [[{"ignore_term": True}, init(), call("msg_1", "ls"), late]],
        timing=timing,
        alongside=time_runs_out_then_the_tool_is_called,
    )
    assert played.result.end == "time_limit"
    assert played.executor.commands == ["ls"]
    assert len(played.log("command_not_run")) == 1  # it reached the bridge, which did not run it
    assert [stop["signal"] for stop in played.log("stop")] == ["SIGTERM"]  # no SIGKILL needed


def test_a_call_still_streaming_at_the_stop_is_reported_and_its_usage_not_made_up(
    tmp_path, socket_path
):
    raw = tmp_path / "run" / "cli-0.stdout.jsonl"

    async def time_runs_out_while_msg_2_streams(ledger, clock, launcher):
        await wait_until(lambda: raw.exists() and b'"msg_2"' in raw.read_bytes())
        clock.advance(8 * HOUR)

    played = play(
        tmp_path,
        socket_path,
        [[init(), call("msg_1", "ls"), call("msg_2", "make", delta_after="never")]],
        alongside=time_runs_out_while_msg_2_streams,
    )
    r = played.result
    assert (r.end, r.steps) == ("time_limit", 1)
    assert r.detail == (
        "1 call still streaming when CLI process 0 was stopped; its usage is unrecorded"
    )
    assert [c.call_id for c in played.calls()] == ["msg_1"]
    assert [e["open_calls"] for e in played.log("exit")] == [1]


def test_a_pause_reaches_the_ledger_before_the_log(tmp_path, socket_path, monkeypatch):
    in_the_log_already = []
    real_append = Ledger.append_pause

    def appending(self, row):
        in_the_log_already.append(logged(tmp_path, '"pause_end"')())
        real_append(self, row)

    monkeypatch.setattr(Ledger, "append_pause", appending)
    clock = FakeClock(datetime(2026, 11, 4, 9, 0, tzinfo=JST))  # the first launch is held
    played = play(tmp_path, socket_path, [[init(), call("msg_1", SUBMIT)]], clock=clock)
    assert played.result.end == "submitted"
    assert in_the_log_already == [False]
    assert len(played.pauses()) == 1
