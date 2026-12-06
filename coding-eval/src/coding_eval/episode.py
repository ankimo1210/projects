"""One benchmark task (an "episode") run through a subscription CLI as the mini-swe-agent harness.

The CLI (Claude Code or Codex) runs the agent loop itself. It is given mini's system prompt and the
task as mini's instance message, and its only tool is the bash tool that coding_eval.mcp_bash serves
over MCP. Every call of that tool comes to the `BridgeServer` started here, which runs the command in
the task container (`executor`) and holds its result while the run must not make another model call.
`run_episode` starts the CLI, reads what it prints, and ends with one `EpisodeResult`. Task 11 wraps
it in a Harbor agent and writes the run's `RunRow`; quota probes and admission are the runner's
(R44a, R36), not the episode's.

Steps. A step is a model call: one `ModelCall` from the parsers (after their dedup, and after the
episode's own, by call id), written to the ledger as a `CallRow` the moment it is parsed. Tool calls
are not steps (`BridgeServer.tool_calls` is never used): a response can call the tool several times.
The limit (`settings.step_limit`) is checked against the calls parsed so far, before each tool
result is sent and before each resume. The command whose result is about to be sent has run by
then, as mini runs the actions of its last call (of a last response with several tool calls, those
the CLI has not sent yet do not run). Claude Code can print a call's usage after its tool call has
reached the bridge (docs/interfaces.md section 4), so the count can trail by one at that moment: one
call past the limit can slip through, and it is counted.

Active time is the episode clock's time less the time held. The episode stops when it reaches
`settings.active_time_limit_sec`. It is checked before each tool result is sent, before each
launch, and every `timing.poll_sec` while a CLI runs.

Holds (R19, spec section 12). Before each tool result is sent (the bridge's `before_reply`) and
before each launch (which makes a model call too) the loop asks `gate.decide`. While the gate says
no, it sleeps on `clock` until the gate's `resume_at`, or 60 s when the gate names no time, and asks
again; the CLI just waits for its tool result. Each hold is a `PauseRow` in the ledger and adds to
`paused_sec`, and the first model call after it is marked `after_pause` (its prompt cache has
expired), unless no call came before it. Before a hold in `before_reply` starts, the loop waits
for the response that made the tool call (R58): Claude Code runs a tool as soon as its block
closes, so that response can still be streaming (more tool calls, then its usage). The wait ends
once the stdout parser has no open call (Claude's `open_calls`; Codex's parsers keep no such count)
and the output has been quiet for `timing.settle_sec`, or once the process ends, and at the latest
after `timing.response_wait_sec` (10 minutes). It is active time, as the model is generating, and
the stop and the limits are looked at again after it. A model call parsed during the hold then
comes from a new request: the CLI went on without its result, and so does a CLI that ends during
the hold. The hold broke, which ends the episode "resume_failed".

Quota readings. Every `seven_day` reading goes to `gate.budget.observe`, with `after_gap` on the
first reading of each process and on the first after each hold. The last `five_hour` reading goes
to `gate.decide` until it is five hours old. The most one model call is taken to add to a window
(R49) is the larger of `settings.max_step_floor_pct` and the largest rise between two consecutive
`five_hour` readings of the episode, leaving out a rise across a hold or between two windows (the
use made meanwhile, or another window's count, is not one call's).

Ends (`EpisodeResult.end`):

- "submitted": a command printed mini's sentinel; the CLI is stopped.
- "step_limit", "time_limit": a limit was reached; the CLI is stopped.
- A turn that ends without a tool call is answered as mini answers it: the same session is resumed
  with mini's format error (the one for a reply cut off by the output limit when the last call
  stopped at "max_tokens"). If the process saw a refusal (a call that stopped at "refusal", or the
  parser's `refusal_seen`, R53) it ends "refusal" instead. mini has no other way out of its loop, so
  "gave_up" is never produced here.
- "model_mismatch": a call came from another model than the condition's (Codex reports only the
  model asked for, from the rollout's turn_context, R45); the CLI is stopped. It outranks every end
  but "infra_error", whenever it is seen.
- A failed turn: "context_overflow", "rate_limited" (R50: usage the gate could not see; the episode
  cannot go on in that process and is not resumed) or, for any other error, "cli_error". A CLI that
  ends without finishing its turn: "cli_error".
- "resume_failed": a resume could not be built or started, ended before its session started, or
  started another session; or a hold broke.
- "infra_error": the bridge failed (this outranks everything, a submission included), a Claude
  session started without exactly the bash tool (a late MCP server gives a run without its tool),
  the first CLI could not be started or ended before its session started (Codex with a `required`
  MCP server that failed), or the quota state could not be read or written.

`detail` holds the error text of an end that has one, redacted with the launch's credentials. When a
process ended with calls still open (`open_calls`: their usage never came, and none is made up for
them), it says so too, e.g. "1 call still streaming when CLI process 0 was stopped; its usage is
unrecorded".

Processes. Each CLI process runs in a session of its own (start_new_session), with the launch's
environment and working directory, and its stdin gets the launch's message and is closed. It is
stopped by signalling its whole process group, the MCP server included: SIGTERM, then SIGKILL after
`timing.stop_grace_sec`, or at once if that wait is cancelled. Before that, the loop waits until
the CLI's output has been quiet for `timing.settle_sec` (at most `stop_grace_sec`), so that a call
whose usage is still being printed is recorded. A CLI that has not ended `stop_grace_sec` after
its turn ended is stopped too. Each stage of the stop runs whatever the stage before it did, so
that no process of the group outlives the episode. Once the episode has decided to stop, a command
that reaches the bridge is never run: it waits until the bridge stops.

Codex prints neither model calls nor quota readings on stdout: both come from its session rollout
file, `<rollout_root>/**/rollout-*-<thread_id>.jsonl`, which is read as it grows, each process from
where the previous one left off (a resumed thread appends to the same file). At the end of the
episode every rollout file read is copied into `run_dir`: it is the raw usage record (R52).

Files in `run_dir`: `episode.jsonl` (each launch, through `CliLaunch.redacted()` only; the end of
each process with its exit code, its parser's `totals_check` and its `open_calls`; holds; rollout
paths; the end), `cli-<n>.stdout.jsonl` and `cli-<n>.stderr` (process n's raw output), and the
rollout copies. A record of episode.jsonl that cannot be written (a full disk) goes to the logger
instead: the log never stops the episode, nor the stop of a CLI.
"""

import asyncio
import contextlib
import dataclasses
import glob
import json
import logging
import math
import os
import shutil
import signal
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Any, Literal, Protocol

from coding_eval.bridge import BridgeServer, ExecOutcome, Executor
from coding_eval.cli_common import CliLaunch
from coding_eval.config import Condition, RunSettings
from coding_eval.events import EventParser, ModelCall, RateLimit, SessionInit, TurnEnd
from coding_eval.events_codex import CodexRolloutParser
from coding_eval.gate import Gate, GateDecision
from coding_eval.ledger import CallRow, Ledger, PauseRow
from coding_eval.mcp_bash import SERVER_NAME
from coding_eval.mini_prompts import MiniPrompts, render_format_error, render_instance

__all__ = [
    "Clock",
    "EpisodeEnd",
    "EpisodeResult",
    "EpisodeTiming",
    "Launcher",
    "ParserFactory",
    "SystemClock",
    "run_episode",
]

logger = logging.getLogger(__name__)

EpisodeEnd = Literal[
    "submitted",
    "step_limit",
    "time_limit",
    "refusal",
    "gave_up",  # listed for the classification table; mini's loop has no such end (see above)
    "context_overflow",
    "model_mismatch",
    "cli_error",
    "resume_failed",
    "rate_limited",  # R50
    "infra_error",  # R50
]

# An end with a higher rank replaces one recorded before it; otherwise the first one stands.
_RANK = {"infra_error": 2, "model_mismatch": 1}

_FIVE_HOURS_SEC = 5 * 3600.0  # a five_hour reading older than this is not passed to the gate
_HOLD_RECHECK_SEC = 60.0  # how long a hold waits when the gate names no time to ask again
_HOLD_MIN_SLEEP_SEC = 1.0  # never ask again sooner: a refusal whose time has passed would spin
# Two readings are of one window when their reset times are this close (the gate's jitter rule).
_SAME_WINDOW = timedelta(hours=1)
_READ_CHUNK = 1 << 16  # stdout is read in chunks: a line of stream-json has no length limit
_GROUP_POLL_SEC = 0.02  # how often a stopping process group is looked at


class Launcher(Protocol):
    """Builds one CLI process's launch: a new session (`resume_id` None) or a resume of it.

    Task 11 builds it from `claude_launch` or `codex_launch`, with the pinned binaries.
    """

    def __call__(self, message: str, resume_id: str | None) -> CliLaunch: ...


class Clock(Protocol):
    """The episode's time: a timezone-aware `now`, a `monotonic` count of seconds, and `sleep`.

    Active time and holds go by this clock; `SystemClock` is the real one, and the tests give a
    fake one that moves only when told to. How often a running CLI is looked at, and how long a
    stop waits, go by real time (`EpisodeTiming`).
    """

    def now(self) -> datetime: ...

    def monotonic(self) -> float: ...

    async def sleep(self, seconds: float) -> None: ...


ParserFactory = Callable[[], EventParser]


class SystemClock:
    """The real time: `now` in UTC, `time.monotonic`, `asyncio.sleep`."""

    def now(self) -> datetime:
        return datetime.now(UTC)

    def monotonic(self) -> float:
        return time.monotonic()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


@dataclass(frozen=True)
class EpisodeTiming:
    """Real-time intervals of the loop (not on the episode's clock)."""

    poll_sec: float = 1.0  # how often a running CLI is looked at: bridge failure, time, its end
    settle_sec: float = 1.0  # quiet output that shows a CLI has printed what it started
    stop_grace_sec: float = 5.0  # SIGTERM to SIGKILL; the longest wait for quiet output
    # and how long a CLI may go on after its turn ended
    response_wait_sec: float = 600.0  # R58: the longest wait, before a hold, for the response
    # that made the held tool call to finish printing


@dataclass(frozen=True)
class EpisodeResult:
    """How one episode ended. `steps` counts model calls; the times are seconds."""

    end: EpisodeEnd
    steps: int
    active_sec: float  # the episode clock's time less the time held
    paused_sec: float
    refusals: int
    session_id: str | None  # the CLI's session (Codex: thread) id, kept across resumes
    model_ids: frozenset[str]  # every model the calls came from (Codex: were asked of)
    detail: str | None = None  # the error behind the end, redacted; None when there is none


async def run_episode(
    cond: Condition,
    instruction: str,
    executor: Executor,
    prompts: MiniPrompts,
    settings: RunSettings,
    gate: Gate,
    ledger: Ledger,
    run_id: str,
    task: str,
    launcher: Launcher,
    parser_factory: ParserFactory,
    clock: Clock,
    *,
    run_dir: Path,
    socket_path: Path,
    template_vars: Mapping[str, str],
    rollout_root: Path | None = None,
    timing: EpisodeTiming = EpisodeTiming(),
) -> EpisodeResult:
    """Run one task through the CLI of `cond` until it ends; see the module docstring.

    `instruction` is the task's text and `template_vars` the task container's uname values, from
    which mini's instance message is rendered. `executor` runs a command in the task container and
    `prompts` are the mini settings it was built from. `gate` decides whether a model call may be
    made; its budget takes the weekly readings. `launcher` builds each process's launch (the
    bridge's socket in the launch must be `socket_path`, where the bridge listens), and
    `parser_factory` makes the stdout parser of each process (`ClaudeStreamParser` or
    `CodexJsonParser`). `run_dir` receives the raw files of the run (made if missing).
    `rollout_root` is `<CODEX_HOME>/sessions`, needed for a Codex condition.
    """
    if cond.cli == "codex" and rollout_root is None:
        raise ValueError(
            "a Codex episode needs rollout_root, the sessions directory of its CODEX_HOME: its "
            "model calls and quota readings are in the session rollout"
        )
    if not 0 <= settings.max_step_floor_pct < math.inf:  # written so that NaN fails too
        raise ValueError(
            f"max_step_floor_pct must be finite and not negative, got {settings.max_step_floor_pct}"
        )
    episode = _Episode(
        cond=cond,
        instruction=instruction,
        executor=executor,
        prompts=prompts,
        settings=settings,
        gate=gate,
        ledger=ledger,
        run_id=run_id,
        task=task,
        launcher=launcher,
        parser_factory=parser_factory,
        clock=clock,
        run_dir=Path(run_dir),
        socket_path=Path(socket_path),
        template_vars=template_vars,
        rollout_root=None if rollout_root is None else Path(rollout_root),
        timing=timing,
    )
    return await episode.run()


@dataclass
class _Process:
    """One CLI process of the episode, and what has been seen of it."""

    number: int
    resume_id: str | None
    parser: EventParser
    last_output_at: float  # event-loop time of its latest output, on stdout or in its rollout
    proc: asyncio.subprocess.Process | None = None
    session_id: str | None = None
    turn_end: TurnEnd | None = None
    ending_since: float | None = None  # event-loop time it first showed that it is ending
    stopped_after_turn: bool = False  # it went on after its turn ended, and was stopped
    stopped: bool = False  # its process group was signalled
    stdout_done: bool = False
    calls: int = 0
    refusal_calls: int = 0
    last_stop_reason: str | None = None
    rollout: Path | None = None
    rollout_parser: CodexRolloutParser | None = None

    @property
    def finished(self) -> bool:
        return self.proc is not None and self.proc.returncode is not None and self.stdout_done


@dataclass(frozen=True)
class _Hold:
    started: float  # clock.monotonic()
    in_reply: bool  # a tool result is held (rather than a launch)


class _Episode:
    """The state of one `run_episode`."""

    def __init__(
        self,
        *,
        cond: Condition,
        instruction: str,
        executor: Executor,
        prompts: MiniPrompts,
        settings: RunSettings,
        gate: Gate,
        ledger: Ledger,
        run_id: str,
        task: str,
        launcher: Launcher,
        parser_factory: ParserFactory,
        clock: Clock,
        run_dir: Path,
        socket_path: Path,
        template_vars: Mapping[str, str],
        rollout_root: Path | None,
        timing: EpisodeTiming,
    ) -> None:
        self._cond = cond
        self._instruction = instruction
        self._executor = executor
        self._prompts = prompts
        self._settings = settings
        self._gate = gate
        self._ledger = ledger
        self._run_id = run_id
        self._task = task
        self._launcher = launcher
        self._parser_factory = parser_factory
        self._clock = clock
        self._run_dir = run_dir
        self._socket_path = socket_path
        self._template_vars = template_vars
        self._rollout_root = rollout_root
        self._timing = timing
        self._codex = cond.cli == "codex"
        self._tool = f"mcp__{SERVER_NAME}__{prompts.tool_name}"  # the one tool a Claude run has
        self._log_path = run_dir / "episode.jsonl"
        self._bridge: BridgeServer | None = None
        self._launch: CliLaunch | None = None  # the latest, for redacting error texts
        self._process: _Process | None = None  # the one running
        self._stop = asyncio.Event()
        self._end: EpisodeEnd | None = None
        self._detail: str | None = None
        self._unrecorded: list[str] = []  # for `detail`: the processes that ended with open calls
        self._start = 0.0
        self._steps = 0
        self._seen_calls: set[str] = set()
        self._model_ids: set[str] = set()
        self._refusals = 0
        self._session_id: str | None = None
        self._paused_sec = 0.0
        self._hold: _Hold | None = None
        self._after_pause = False  # the next model call is the first after a hold
        self._gap = True  # the next seven_day reading is the first after a gap
        self._five_hour: RateLimit | None = None
        self._five_hour_at = 0.0  # clock.monotonic() when it was read
        self._five_hour_gap = False  # a hold came after the last five_hour reading
        self._largest_rise = 0.0  # between consecutive five_hour readings (R49)
        self._rollouts: list[Path] = []
        self._offsets: dict[Path, int] = {}  # how far each rollout file has been read

    # --- the episode --------------------------------------------------------------------------

    async def run(self) -> EpisodeResult:
        self._run_dir.mkdir(parents=True, exist_ok=True)
        self._start = self._clock.monotonic()
        bridge = BridgeServer(
            self._socket_path,
            _UntilStopped(self._executor, self._stop, self._not_run),
            self._prompts,
            self._before_reply,
            self._on_submit,
        )
        self._bridge = bridge
        await bridge.start()
        try:
            await self._loop()
        finally:
            # every CLI process has been stopped by now; this ends a hold that still waits for a
            # result nobody will receive, and the hold writes its pause row on the way out
            await bridge.stop()
            self._archive_rollouts()
        result = self._result()
        self._log(
            "end",
            result=dataclasses.asdict(result) | {"model_ids": sorted(result.model_ids)},
            largest_five_hour_rise=self._largest_rise,
            max_step_increment_pct=self._max_step(),
        )
        logger.info(
            "episode %s ended %s after %d steps (%s)",
            self._run_id,
            result.end,
            result.steps,
            result.detail,
        )
        return result

    async def _loop(self) -> None:
        message = render_instance(self._instruction, self._template_vars)
        resume_id: str | None = None
        number = 0
        while True:
            if self._limit_reached():
                return
            try:
                await self._hold_until_allowed(in_reply=False)  # a launch makes a model call
            except Exception as error:  # the quota state could not be read
                self._set_end("infra_error", f"the gate could not decide: {_describe(error)}")
                return
            try:
                launch = self._launcher(message, resume_id)
            except Exception as error:
                self._set_end(
                    _failed_start(resume_id),
                    f"the CLI's launch could not be built: {_describe(error)}",
                )
                return
            process = await self._run_process(launch, number, resume_id)
            number += 1
            if self._end is not None or not self._ended_without_tool_call(process):
                return
            message = render_format_error(hit_output_limit=process.last_stop_reason == "max_tokens")
            resume_id = process.session_id

    def _limit_reached(self) -> bool:
        """Whether the step or the time limit has been reached; if so, the episode is to stop."""
        if self._steps >= self._settings.step_limit:
            self._request_stop("step_limit")
        elif self._active_sec() >= self._settings.active_time_limit_sec:
            self._request_stop("time_limit")
        else:
            return False
        return True

    def _ended_without_tool_call(self, process: _Process) -> bool:
        """Classify a process that ended by itself: True for a turn that called no tool."""
        how = _exit_text(process.proc)
        if self._hold is not None and self._hold.in_reply:
            self._set_end(
                "resume_failed",
                f"the CLI ended ({how}) while its tool result was held: the hold broke",
            )
            return False
        if process.session_id is None:
            self._set_end(
                _failed_start(process.resume_id),
                f"the CLI ended ({how}) before its session started",
            )
            return False
        if self._refusals_of(process):
            self._set_end("refusal")
            return False
        turn = process.turn_end
        if turn is not None and turn.is_error:
            end: EpisodeEnd = "cli_error"
            if turn.error_kind in ("context_overflow", "rate_limited"):
                end = turn.error_kind
            self._set_end(end, f"the CLI's turn failed ({turn.error_kind}; {how})")
            return False
        returncode = process.proc.returncode if process.proc is not None else None
        if turn is None or not (returncode == 0 or process.stopped_after_turn):
            self._set_end("cli_error", f"the CLI ended ({how}) without finishing its turn")
            return False
        return True

    def _result(self) -> EpisodeResult:
        failure = self._bridge.failure if self._bridge is not None else None
        if failure is not None:  # it outranks every other end, a submission included
            self._end, self._detail = "infra_error", f"the bridge failed: {_describe(failure)}"
        if self._end is None:  # every way out of the loop records an end; this is a backstop
            self._end, self._detail = "infra_error", "the episode ended without a recorded end"
        notes = [text for text in (self._detail, *self._unrecorded) if text]
        return EpisodeResult(
            end=self._end,
            steps=self._steps,
            active_sec=self._active_sec(),
            paused_sec=self._paused_sec,
            refusals=self._refusals,
            session_id=self._session_id,
            model_ids=frozenset(self._model_ids),
            detail=self._scrub("; ".join(notes) or None),
        )

    def _set_end(self, end: EpisodeEnd, detail: str | None = None) -> None:
        if self._end is None or _RANK.get(end, 0) > _RANK.get(self._end, 0):
            self._end, self._detail = end, detail
            self._log("end_reason", end=end, detail=self._scrub(detail))

    def _request_stop(self, end: EpisodeEnd, detail: str | None = None) -> None:
        self._set_end(end, detail)
        self._stop.set()

    def _active_sec(self) -> float:
        now = self._clock.monotonic()
        held = self._paused_sec + (now - self._hold.started if self._hold is not None else 0.0)
        return max(0.0, now - self._start - held)

    # --- one CLI process ------------------------------------------------------------------------

    async def _run_process(self, launch: CliLaunch, number: int, resume_id: str | None) -> _Process:
        loop = asyncio.get_running_loop()
        self._launch = launch
        process = _Process(number, resume_id, self._parser_factory(), loop.time())
        self._process = process
        self._gap = True  # the first reading of a process may include use from before it
        shown = launch.redacted()  # a launch is logged through this only: its env holds the token
        self._log("launch", process=number, resume_id=resume_id, launch=shown)
        logger.info("episode %s: starting CLI process %d: %s", self._run_id, number, shown["argv"])
        stdout_path = self._run_dir / f"cli-{number}.stdout.jsonl"
        try:
            with (
                (self._run_dir / f"cli-{number}.stderr").open("wb") as stderr,
                stdout_path.open("wb") as raw,
            ):
                try:
                    process.proc = await asyncio.create_subprocess_exec(
                        *launch.argv,
                        env=launch.env,
                        cwd=launch.cwd,
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=stderr,
                        start_new_session=True,
                    )
                except OSError as error:
                    self._set_end(
                        _failed_start(resume_id),
                        f"the CLI could not be started: {_describe(error)}",
                    )
                    return process
                await self._follow(process, launch, raw)
        finally:
            self._process = None
            self._refusals += self._refusals_of(process)
            self._log_exit(process)
        return process

    async def _follow(self, process: _Process, launch: CliLaunch, raw: IO[bytes]) -> None:
        """Feed the process its message, read it until it ends or is stopped, then stop it."""
        assert process.proc is not None
        reader = asyncio.ensure_future(self._read_stdout(process, raw))
        feeder = asyncio.ensure_future(_feed_stdin(process.proc, launch.stdin_text))
        tail = asyncio.ensure_future(self._tail_rollout(process)) if self._codex else None
        returned = False
        try:
            await self._watch(process, reader)
            returned = True
        finally:
            # each stage runs whatever the one before it did (raised, or was cancelled): the
            # group is stopped and the helpers are ended in any case
            try:
                if returned:
                    await self._settle(process)
            finally:
                try:
                    await self._stop_group(process)
                finally:
                    try:
                        await self._finish(process, reader, feeder, tail)
                    finally:
                        self._read_rollout(process)  # what the process wrote last

    async def _watch(self, process: _Process, reader: asyncio.Future[None]) -> None:
        """Wait until the process ends by itself, or something calls for it to be stopped."""
        loop = asyncio.get_running_loop()
        assert process.proc is not None and self._bridge is not None
        exited = asyncio.ensure_future(process.proc.wait())
        stopping = asyncio.ensure_future(self._stop.wait())
        try:
            while not self._stop.is_set():
                if self._bridge.failure is not None:
                    self._request_stop("infra_error")  # the failure itself goes into `detail`
                    return
                if self._active_sec() >= self._settings.active_time_limit_sec:
                    self._request_stop("time_limit")
                    return
                if exited.done() and reader.done():
                    return  # it ended
                if exited.done() or reader.done() or process.turn_end is not None:
                    if process.ending_since is None:
                        process.ending_since = loop.time()
                    if loop.time() - process.ending_since >= self._timing.stop_grace_sec:
                        process.stopped_after_turn = process.turn_end is not None
                        return  # it does not end by itself, so it is stopped
                waiting = [task for task in (exited, stopping, reader) if not task.done()]
                await asyncio.wait(
                    waiting, timeout=self._timing.poll_sec, return_when=asyncio.FIRST_COMPLETED
                )
        finally:
            for task in (exited, stopping):
                task.cancel()
            await asyncio.gather(exited, stopping, return_exceptions=True)

    async def _settle(self, process: _Process) -> None:
        """Wait until the process's output has been quiet for `settle_sec` (at most the grace).

        What the CLI is printing when it is stopped is the end of a call it has made already: its
        usage must be counted.
        """
        loop = asyncio.get_running_loop()
        give_up = loop.time() + self._timing.stop_grace_sec
        while not process.finished:
            self._read_rollout(process)
            quiet = loop.time() - process.last_output_at
            wait = min(self._timing.settle_sec - quiet, give_up - loop.time())
            if wait <= 0:
                return
            await asyncio.sleep(wait)

    async def _stop_group(self, process: _Process) -> None:
        """End the CLI and every process of its group: SIGTERM, then SIGKILL after the grace.

        Each signal is sent before it is written down. SIGKILL is sent also when the wait for the
        group to end is cancelled, as a second cancel of the episode would do.
        """
        proc = process.proc
        if proc is None:
            return
        group = proc.pid  # start_new_session: the CLI leads a group of its own
        if proc.returncode is not None and not _group_members(group):
            return
        process.stopped = True
        _signal_group(group, signal.SIGTERM)
        gone = False
        try:
            self._log("stop", process=process.number, signal="SIGTERM")
            gone = await _group_gone(proc, group, self._timing.stop_grace_sec)
        finally:
            if not gone:  # the grace is over, or the wait was cancelled (or failed)
                _signal_group(group, signal.SIGKILL)
                self._log("stop", process=process.number, signal="SIGKILL")
        if not await _group_gone(proc, group, self._timing.stop_grace_sec):
            logger.error(
                "episode %s: processes of group %d outlived SIGKILL: %s",
                self._run_id,
                group,
                _group_members(group),
            )

    async def _finish(
        self,
        process: _Process,
        reader: asyncio.Future[None],
        feeder: asyncio.Future[None],
        tail: asyncio.Future[None] | None,
    ) -> None:
        """After the group is gone: read stdout to its end, reap the CLI, end the helpers."""
        await asyncio.wait({reader}, timeout=self._timing.stop_grace_sec)
        helpers = [task for task in (reader, feeder, tail) if task is not None]
        for task in helpers:
            if not task.done():
                task.cancel()
        for outcome in await asyncio.gather(*helpers, return_exceptions=True):
            if isinstance(outcome, Exception):  # a bug: a cancelled helper is no Exception
                logger.error("episode %s: reading the CLI failed: %r", self._run_id, outcome)
                self._set_end("infra_error", f"reading the CLI failed: {_describe(outcome)}")
        if process.proc is not None:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(process.proc.wait(), self._timing.stop_grace_sec)

    async def _read_stdout(self, process: _Process, raw: IO[bytes]) -> None:
        """Keep the raw output and parse it line by line, a last line without its newline too."""
        assert process.proc is not None and process.proc.stdout is not None
        stream = process.proc.stdout
        loop = asyncio.get_running_loop()
        pending = bytearray()
        try:
            while chunk := await stream.read(_READ_CHUNK):
                process.last_output_at = loop.time()
                raw.write(chunk)
                raw.flush()
                start = 0
                while (end := chunk.find(b"\n", start)) != -1:
                    pending += chunk[start:end]
                    self._take(process.parser, bytes(pending), process)
                    pending.clear()
                    start = end + 1
                pending += chunk[start:]
            if pending:
                self._take(process.parser, bytes(pending), process)
        finally:
            process.stdout_done = True

    def _log_exit(self, process: _Process) -> None:
        """Write down how the process ended; calls it left open go into `detail` too (no usage
        is made up for them: their message_delta, which carries it, never came)."""
        turn = process.turn_end
        open_calls = getattr(process.parser, "open_calls", None)  # None: the parser keeps no count
        self._log(
            "exit",
            process=process.number,
            returncode=None if process.proc is None else process.proc.returncode,
            session_id=process.session_id,
            calls=process.calls,
            turn_end=None if turn is None else dataclasses.asdict(turn),
            totals_check=getattr(process.parser, "totals_check", None),
            refusal_seen=getattr(process.parser, "refusal_seen", None),
            open_calls=open_calls,
            stopped=process.stopped,
            rollout=None if process.rollout is None else str(process.rollout),
        )
        if open_calls:
            calls = "1 call" if open_calls == 1 else f"{open_calls} calls"
            whose = "its" if open_calls == 1 else "their"
            ended = "was stopped" if process.stopped else "ended"
            self._unrecorded.append(
                f"{calls} still streaming when CLI process {process.number} {ended}; "
                f"{whose} usage is unrecorded"
            )

    def _refusals_of(self, process: _Process) -> int:
        """Refusals in one process: calls that stopped at "refusal", or one the parser saw (R53)."""
        seen = getattr(process.parser, "refusal_seen", False) is True
        return max(process.refusal_calls, 1 if seen else 0)

    # --- events ---------------------------------------------------------------------------------

    def _take(self, parser: EventParser, line: bytes, process: _Process) -> None:
        """Parse one line of the CLI's output (stdout or rollout) and act on its events."""
        try:
            for event in parser.feed(line.decode("utf-8", errors="replace")):
                if isinstance(event, ModelCall):
                    self._on_call(event, process)
                elif isinstance(event, RateLimit):
                    self._on_reading(event)
                elif isinstance(event, SessionInit):
                    self._on_session(event, process)
                elif isinstance(event, TurnEnd):
                    process.turn_end = event
        except Exception as error:  # the ledger or the quota state could not be written
            logger.exception("episode %s: the CLI's output could not be recorded", self._run_id)
            self._request_stop(
                "infra_error", f"the CLI's output could not be recorded: {_describe(error)}"
            )

    def _on_session(self, init: SessionInit, process: _Process) -> None:
        if process.session_id is not None:
            return  # one session per process; a repeated start line says nothing new
        process.session_id = init.session_id
        if self._session_id is None:
            self._session_id = init.session_id
        tools = None if init.tools is None else list(init.tools)
        self._log("session", process=process.number, session_id=init.session_id, tools=tools)
        if process.resume_id is not None and init.session_id != process.resume_id:
            self._request_stop(
                "resume_failed",
                f"the resumed CLI started the session {init.session_id!r}, "
                f"not {process.resume_id!r}",
            )
        elif not self._codex and tools != [self._tool]:
            self._request_stop(
                "infra_error",
                f"the CLI's session started with the tools {tools!r}, not exactly "
                f"[{self._tool!r}] (an MCP server that came up too late leaves it no tool)",
            )

    def _on_call(self, call: ModelCall, process: _Process) -> None:
        if call.call_id in self._seen_calls:
            return  # a call read again (a rollout read from an earlier offset)
        self._seen_calls.add(call.call_id)
        self._steps += 1
        after_pause, self._after_pause = self._after_pause, False
        self._ledger.append_call(
            CallRow(
                run_id=self._run_id,
                condition_id=self._cond.id,
                task=self._task,
                seq=self._steps,
                ts=self._clock.now(),
                session_id=process.session_id or self._session_id,
                call_id=call.call_id,
                request_id=call.request_id,
                model=call.model,
                stop_reason=call.stop_reason,
                usage=call.usage,
                after_pause=after_pause,
                notes=call.notes,
            )
        )
        process.calls += 1
        process.last_stop_reason = call.stop_reason
        if call.stop_reason == "refusal":
            process.refusal_calls += 1
        if call.model is not None:
            self._model_ids.add(call.model)
        if call.model != self._cond.model:
            self._request_stop(
                "model_mismatch",
                f"call {call.call_id} came from the model {call.model!r}, not the condition's "
                f"{self._cond.model!r}",
            )
        if self._hold is not None and self._hold.in_reply:
            self._request_stop(
                "resume_failed",
                f"the CLI made the model call {call.call_id} while its tool result was held: "
                "the hold broke",
            )

    def _on_reading(self, reading: RateLimit) -> None:
        if reading.window == "five_hour":
            previous = self._five_hour
            if previous is not None and not self._five_hour_gap and _same_window(previous, reading):
                rise = reading.used_pct - previous.used_pct
                if rise > self._largest_rise:
                    self._largest_rise = rise
                    self._log(
                        "five_hour_rise", rise=rise, readings=[previous.used_pct, reading.used_pct]
                    )
            self._five_hour, self._five_hour_at = reading, self._clock.monotonic()
            self._five_hour_gap = False
        elif reading.window == "seven_day":
            after_gap, self._gap = self._gap, False
            self._gate.budget.observe(reading, self._clock.now(), after_gap, self._max_step())

    def _max_step(self) -> float:
        """The most one model call is taken to add to a quota window, in points (R49)."""
        return max(self._settings.max_step_floor_pct, self._largest_rise)

    def _last_five_hour(self) -> RateLimit | None:
        if self._five_hour is None:
            return None
        if self._clock.monotonic() - self._five_hour_at > _FIVE_HOURS_SEC:
            return None  # it says nothing about the window now (gate.decide)
        return self._five_hour

    # --- the bridge's hooks and holds -----------------------------------------------------------

    def _on_submit(self) -> None:
        self._request_stop("submitted")

    def _not_run(self, command: str) -> None:
        """A command reached the bridge after the episode decided to stop: it is not run."""
        self._log("command_not_run", end=self._end, command=self._scrub(command))
        logger.info(
            "episode %s: a command came after the stop (%s), not run", self._run_id, self._end
        )

    async def _before_reply(self) -> None:
        """Awaited by the bridge before each tool result is sent: return, hold, or never return."""
        try:
            await self._release_reply()
        except Exception as error:
            # the bridge fails closed on this (no reply, `failure` set): the episode is over
            self._request_stop("infra_error", f"before_reply failed: {_describe(error)}")
            raise

    async def _release_reply(self) -> None:
        if not self._stop.is_set():
            if self._process is not None:
                self._read_rollout(self._process)  # Codex: the call that made this tool call
            if not self._limit_reached():
                await self._hold_until_allowed(in_reply=True)
        if self._stop.is_set():
            # no result is sent: the loop stops the CLI, and stopping the bridge ends this wait
            await asyncio.Event().wait()

    async def _hold_until_allowed(self, *, in_reply: bool) -> None:
        """Wait until the gate allows a model call; write the pause down if there was one.

        Before a tool result is held, the response that made the tool call is waited for (R58).
        Nothing is held when meanwhile the episode is to stop or a limit is reached (no result is
        sent then), or the CLI ended (its result goes nowhere; the loop classifies its end).
        """
        decision = self._decide()
        if decision.allowed:
            return
        process = self._process
        if in_reply and process is not None:
            await self._await_the_response(process)
            if self._stop.is_set() or process.finished or self._limit_reached():
                return
            decision = self._decide()
            if decision.allowed:
                return
        reason = decision.reason or "the gate refused"
        started_at, started = self._clock.now(), self._clock.monotonic()
        self._hold = _Hold(started, in_reply)
        self._log("pause_start", reason=reason, resume_at=_iso(decision.resume_at))
        logger.info("episode %s: holding (%s) until %s", self._run_id, reason, decision.resume_at)
        try:
            while not decision.allowed:
                wait = _HOLD_RECHECK_SEC
                if decision.resume_at is not None:
                    wait = (decision.resume_at - self._clock.now()).total_seconds()
                await self._clock.sleep(max(wait, _HOLD_MIN_SLEEP_SEC))
                decision = self._decide()
        finally:
            held = self._clock.monotonic() - started
            self._paused_sec += held
            self._hold = None
            self._after_pause = self._steps > 0  # with no call before, no cache has expired
            self._gap = True
            self._five_hour_gap = True
            ended_at = self._clock.now()
            try:  # the ledger first: it is the record the measurement is made from
                self._ledger.append_pause(PauseRow(self._run_id, started_at, ended_at, reason))
            finally:
                self._log("pause_end", started=_iso(started_at), held_sec=held)
                logger.info("episode %s: hold over after %.0f s", self._run_id, held)

    async def _await_the_response(self, process: _Process) -> None:
        """Wait for the response that made the tool call whose result is to be held (R58).

        Claude Code runs a tool as soon as its block closes, so that response can still be
        streaming: more tool calls, then its usage. The wait ends once the stdout parser has no
        open call (Codex's parsers keep no count: the quiet alone) and the output has been quiet
        for `settle_sec`, once the process ends or the episode is to stop, and at the latest after
        `response_wait_sec`. It is active time: the model is at work.
        """
        loop = asyncio.get_running_loop()
        started = loop.time()
        while not (process.finished or self._stop.is_set()):
            self._read_rollout(process)
            now = loop.time()
            open_calls = _open_calls(process.parser)
            quiet = now - process.last_output_at
            if not open_calls and quiet >= self._timing.settle_sec:
                return
            waited = now - started
            if waited >= self._timing.response_wait_sec:
                self._log(
                    "response_wait_over",
                    process=process.number,
                    open_calls=open_calls,
                    waited_sec=waited,
                )
                logger.warning(
                    "episode %s: CLI process %d still has %d open call(s) after %.0f s; holding",
                    self._run_id,
                    process.number,
                    open_calls,
                    waited,
                )
                return
            pause = self._timing.poll_sec if open_calls else self._timing.settle_sec - quiet
            await asyncio.sleep(min(pause, self._timing.response_wait_sec - waited))

    def _decide(self) -> GateDecision:
        return self._gate.decide(self._clock.now(), self._last_five_hour(), self._max_step())

    # --- Codex's rollout ------------------------------------------------------------------------

    async def _tail_rollout(self, process: _Process) -> None:
        while True:
            self._read_rollout(process)
            await asyncio.sleep(self._timing.poll_sec)

    def _read_rollout(self, process: _Process) -> None:
        """Codex: parse the lines added to the process's rollout since they were last read."""
        if not self._codex or process.session_id is None or self._rollout_root is None:
            return
        if process.rollout is None:
            pattern = f"**/rollout-*-{glob.escape(process.session_id)}.jsonl"
            found = sorted(self._rollout_root.glob(pattern))
            if not found:
                return  # not written yet
            process.rollout = found[-1]
            process.rollout_parser = CodexRolloutParser()
            if process.rollout not in self._rollouts:
                self._rollouts.append(process.rollout)
            self._log("rollout", process=process.number, path=str(process.rollout))
        path, parser = process.rollout, process.rollout_parser
        assert parser is not None
        offset = self._offsets.get(path, 0)
        try:
            with path.open("rb") as file:
                file.seek(offset)
                data = file.read()
        except OSError as error:
            logger.warning("episode %s: cannot read the rollout %s: %s", self._run_id, path, error)
            return
        end = data.rfind(b"\n")
        if end < 0:
            return  # no complete line yet
        self._offsets[path] = offset + end + 1
        process.last_output_at = asyncio.get_running_loop().time()
        for line in data[:end].split(b"\n"):
            self._take(parser, line, process)

    def _archive_rollouts(self) -> None:
        """R52: copy each rollout read into the run directory; it is the raw usage record."""
        for path in self._rollouts:
            target = self._run_dir / path.name
            try:
                shutil.copy2(path, target)
            except OSError as error:
                logger.error(
                    "episode %s: cannot copy the rollout %s: %s", self._run_id, path, error
                )
                self._log("rollout_not_copied", path=str(path), error=str(error))
            else:
                self._log("rollout_copied", path=str(path), copy=str(target))

    # --- records --------------------------------------------------------------------------------

    def _log(self, event: str, **fields: Any) -> None:
        """Append one record to the run's episode.jsonl (nothing in it holds a credential).

        It never raises: a record that cannot be written (a full disk) goes to the logger instead,
        so that the log keeps nothing from happening, the stop of a CLI least of all.
        """
        line = None
        try:
            record = {"ts": _iso(self._clock.now()), "event": event, **fields}
            line = json.dumps(record, default=str)
            with self._log_path.open("a", encoding="utf-8") as file:
                file.write(line + "\n")
        except Exception as error:
            logger.error(
                "episode %s: cannot write to %s (%s): %s",
                self._run_id,
                self._log_path,
                _describe(error),
                event if line is None else line,
            )

    def _scrub(self, text: str | None) -> str | None:
        """`text` with every credential of the launch masked, as `CliLaunch.redacted` masks it."""
        if text is None or self._launch is None:
            return text
        return dataclasses.replace(self._launch, stdin_text=text).redacted()["stdin_text"]


class _UntilStopped:
    """The episode's executor until the episode is to stop; from then on no command is run.

    The bridge itself stops running commands only at a submission or a failure. A tool call that
    reaches it after a limit, a model mismatch or a broken hold is not run (it could change the
    task container): `refused` is told, and the call waits unanswered until the bridge stops.
    `timeout_sec` is the executor's, for the bridge's check of it.
    """

    def __init__(
        self, executor: Executor, stop: asyncio.Event, refused: Callable[[str], None]
    ) -> None:
        self._executor = executor
        self._stop = stop
        self._refused = refused

    @property
    def timeout_sec(self) -> Any:
        return getattr(self._executor, "timeout_sec", None)

    async def __call__(self, command: str) -> ExecOutcome:
        if not self._stop.is_set():
            return await self._executor(command)
        self._refused(command)
        await asyncio.Event().wait()  # nobody sets it: stopping the bridge cancels this wait
        raise AssertionError("unreachable: a command after the stop was let through")


def _open_calls(parser: EventParser) -> int:
    """The calls the parser has seen start and not end (Claude's `open_calls`), else 0."""
    count = getattr(parser, "open_calls", 0)
    return count if isinstance(count, int) else 0


async def _feed_stdin(proc: asyncio.subprocess.Process, text: str) -> None:
    """Write the launch's message to the CLI's stdin and close it, also when it is empty."""
    stdin = proc.stdin
    assert stdin is not None
    try:
        if text:
            stdin.write(text.encode("utf-8"))
            await stdin.drain()
    except (BrokenPipeError, ConnectionResetError):
        pass  # the CLI is gone already; how it ended says the rest
    finally:
        stdin.close()
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            await stdin.wait_closed()


def _group_members(group: int) -> list[int]:
    """The processes of a process group that still run (a zombie does not), from /proc."""
    try:
        names = os.listdir("/proc")
    except OSError:  # no /proc: ask the kernel, which also counts zombies
        try:
            os.killpg(group, 0)
        except ProcessLookupError:
            return []
        return [group]
    members = []
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat", "rb") as file:
                stat = file.read()
        except OSError:
            continue  # it ended meanwhile
        fields = stat[stat.rfind(b")") + 2 :].split()  # after "pid (comm) ": state ppid pgrp
        if len(fields) > 2 and fields[0] not in (b"Z", b"X") and fields[2] == str(group).encode():
            members.append(int(name))
    return members


async def _group_gone(proc: asyncio.subprocess.Process, group: int, seconds: float) -> bool:
    """Wait up to `seconds` for the CLI to be reaped and the rest of its group to end."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + seconds
    while proc.returncode is None or _group_members(group):
        if loop.time() >= deadline:
            return False
        await asyncio.sleep(_GROUP_POLL_SEC)
    return True


def _signal_group(group: int, signum: int) -> None:
    if group <= 1 or group == os.getpgrp():
        raise RuntimeError(f"refusing to signal the process group {group}")
    with contextlib.suppress(ProcessLookupError):
        os.killpg(group, signum)


def _same_window(a: RateLimit, b: RateLimit) -> bool:
    if a.resets_at is None or b.resets_at is None:
        return True
    return abs(a.resets_at - b.resets_at) <= _SAME_WINDOW


def _failed_start(resume_id: str | None) -> EpisodeEnd:
    """The end for a CLI that could not start: a resume's failure, or the infrastructure's."""
    return "infra_error" if resume_id is None else "resume_failed"


def _exit_text(proc: asyncio.subprocess.Process | None) -> str:
    code = None if proc is None else proc.returncode
    if code is None:
        return "no exit code"
    if code < 0:
        with contextlib.suppress(ValueError):
            return f"exit code {code}, {signal.Signals(-code).name}"
    return f"exit code {code}"


def _describe(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}"


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()
