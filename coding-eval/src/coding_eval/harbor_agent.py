"""The Harbor agent: one TB4 task run through a subscription CLI as mini-swe-agent's harness.

Harbor 0.25.0 (docs/interfaces.md section 3) makes one `SubscriptionMiniAgent` per trial, from the
trial's logs directory and the job's agent kwargs (`condition=<id>`), calls `setup` once the task
container is up, and then `run` with the task's instruction, inside the agent limit (30 days for
real runs, R54: the 8 hours of active time are counted by the episode itself, spec section 10).
The task is run by `coding_eval.episode.run_episode`: the CLI of the condition, as its pinned
binary (R40), with mini's prompts and its one bash tool, whose commands run in the task container.
Harbor grades the trial after the agent is done, so the agent knows only how its run ended: it
writes a RunRow with outcome "pending" and reason = the episode's end, and
`coding_eval.outcome.classify` decides the outcome from that and the reward.

setup(environment)
    Reads mini's template variables, the container's `uname -s`, `-r`, `-v` and `-m`, and checks
    once that the tools the bridge's command wrapper runs exist in the container: `timeout`,
    `cat` and `bash` (R55), and `/bin/sh`, which runs the command itself. Without them every
    command would fail and the run would be graded on nothing. A problem is recorded, not raised:
    `run` then writes the RunRow with end "infra_error" and returns without starting the CLI. It
    also records, for the metadata (R34), what Harbor did with the task's skills_dir: Harbor
    passes the path to the agent and uploads nothing into it (it uploads only skills a job
    injects, and the jobs of `coding-eval run` inject none), so what the directory holds is the
    task image's own, listed as setup found it. mini shows the model no skills.

run(instruction, environment, context)
    1. Admission (R36, `Admission`): the trial waits, as a hold does, until the per-call Gate and
       a second QuotaBudget on the same state file (with `codex_weekly_run_cap` for Codex, none
       for Claude) both allow a model call; then the run start is noted. For Claude, a quota
       probe (R44a) first refreshes the readings when no running process can have reported them.
    2. The episode: the per-call Gate(NightWindow, QuotaBudget(run_cap=None)) on
       `<data_root>/state/<provider>.json`, `harbor_executor` at mini's command limit, a socket
       path under 108 bytes, the launcher of the condition's CLI, its stdout parser, the system
       clock, the trial's logs directory as run_dir and, for Codex, `<CODEX_HOME>/sessions`.
    3. The context, from the run's CallRows in the ledger: the tokens (`n_input_tokens` counts
       every input class, cache included, as Harbor defines it; `n_cache_tokens` the cache
       reads), the API-equivalent `cost_usd` (each call at the price in force on its UTC day) and
       the metadata. Then the RunRow.

Errors. Every way out of `run`, and a `setup` that Harbor cuts off, writes the trial's RunRow:

- A problem that every trial would meet (`ConfigurationError`: a missing binary or token, a Codex
  home that is not the isolated one, a launch that cannot be built, an unusable quota state, the
  configuration checks of `run_episode`) is written as end "infra_error" with the error in
  `detail`; the job is marked to stop (`<job dir>/coding-eval.stop.json`, which `coding-eval run`
  watches) and the error is raised, so that Harbor records it and grades nothing. Retried as an
  invalid run it would use up the restarts of every task (spec section 10), so a trial that ended
  with it is no attempt (`coding_eval.outcome`). `preflight` runs the same checks before Harbor
  queues the first trial.
- An OSError from `run_episode` (most often a bridge socket that cannot be opened) is the trial's
  own infrastructure failure: end "infra_error" with the error as detail, and `run` returns, so
  that Harbor grades the trial and the reconciliation runs it again.
- A cancelled trial (Harbor's limit, a cancelled job) and any other exception: end
  "infra_error", and the exception goes on to Harbor.

Files. The CLI's own files (the system prompt, the tool spec, Claude's MCP config) and its empty
working and home directories are made for each run under `<scratch_root>/{files,cwd,home}/<key>`
and the socket is `<scratch_root>/sock/<key>.sock`; scratch_root is /var/tmp/coding-eval, above
which there is no instruction file and no repository (docs/interfaces.md section 4). They are
removed when the run is over. The logs directory gets the episode's files (`coding_eval.episode`),
`agent.jsonl` (setup, admission, probes and their launches, through `CliLaunch.redacted()` only,
and the end) and the raw output of each probe. The OAuth token is read from
`<data_root>/secrets/claude_oauth_token` into memory only.
"""

import asyncio
import contextlib
import dataclasses
import fcntl
import json
import logging
import os
import shlex
import shutil
import signal
import sys
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from coding_eval import __version__
from coding_eval.bridge import harbor_executor
from coding_eval.cli_claude import (
    QUOTA_PROBE_MODEL,
    claude_launch,
    claude_quota_probe_launch,
    write_claude_mcp_config,
    write_claude_settings,
)
from coding_eval.cli_codex import check_codex_home, codex_launch
from coding_eval.cli_common import CliLaunch, write_system_prompt, write_text_atomic
from coding_eval.config import (
    Condition,
    RunSettings,
    TaskSet,
    load_conditions,
    load_run_settings,
    load_task_set,
)
from coding_eval.episode import (
    Clock,
    EpisodeResult,
    EpisodeTiming,
    Launcher,
    ParserFactory,
    SystemClock,
    run_episode,
)
from coding_eval.events import ModelCall, RateLimit, SessionInit, TurnEnd
from coding_eval.events_claude import ClaudeStreamParser
from coding_eval.events_codex import CodexJsonParser
from coding_eval.gate import Gate, GateDecision, NightWindow, QuotaBudget
from coding_eval.ledger import CallRow, Ledger, RunRow
from coding_eval.mcp_bash import write_tool_spec
from coding_eval.mini_prompts import MiniPrompts, load_mini_prompts, render_instance
from coding_eval.outcome import AGENT_IMPORT_PATH
from coding_eval.pricing import Price, cost_usd, load_prices, price_on

__all__ = [
    "AGENT_IMPORT_PATH",
    "AGENT_NAME",
    "CONFIG_DIR",
    "HOME_TEMPLATE_VARS",
    "PROBE_TIMEOUT_SEC",
    "SCRATCH_ROOT",
    "STOP_FILE",
    "Admission",
    "AdmissionResult",
    "AgentConfig",
    "AgentHooks",
    "ClaudeProbe",
    "ConfigurationError",
    "DataPaths",
    "ProbeOutcome",
    "ProbeRunner",
    "ProbeState",
    "ProbeStateFile",
    "RunDirs",
    "SubscriptionMiniAgent",
    "check_configuration",
    "load_agent_config",
    "mcp_python",
    "read_token",
]

logger = logging.getLogger(__name__)

AGENT_NAME = "coding-eval-subscription-mini"
CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"  # coding-eval/config/
# Where the CLIs' per-run files and directories go: no ancestor holds a CLAUDE.md, an AGENTS.md, a
# repository or a .claude/.codex/.agents directory (docs/interfaces.md section 4).
SCRATCH_ROOT = Path("/var/tmp/coding-eval")
STOP_FILE = "coding-eval.stop.json"  # in the job directory: a configuration error stops the job

# The template variables the runner writes the Codex home with, before any container exists. Only
# the system prompt and the tool go into the home, and mini 2.4.6's system prompt takes no uname
# value (a test pins this), so the home fits every container.
HOME_TEMPLATE_VARS = {"system": "Linux", "release": "", "version": "", "machine": ""}

_UNAME_KEYS = ("system", "release", "version", "machine")
_UNAME_COMMAND = "uname -s && uname -r && uname -v && uname -m"
# What the bridge's wrapper runs (coding_eval.bridge.container_command): `timeout`, a nested
# `bash`, `cat`, and `/bin/sh` for the command itself. A missing one is printed.
_TOOL_CHECK = (
    'for tool in timeout cat bash; do command -v "$tool" >/dev/null 2>&1 || echo "$tool"; done; '
    "[ -x /bin/sh ] || echo /bin/sh"
)
_SETUP_EXEC_TIMEOUT_SEC = 60
_SOCKET_LIMIT = 108  # bytes of a Unix socket address, its terminating NUL included
_KEY_LENGTH = 12  # hex digits of a run's key in its scratch paths

# The quota probe (R44a).
PROBE_TIMEOUT_SEC = 120.0
_PROBE_RETRY = timedelta(minutes=5)  # a probe that found no reading is not repeated sooner
_CLAUDE_IDLE = timedelta(minutes=30)  # no Claude process alive this long: probe (R44a)
_FIVE_HOURS = timedelta(hours=5)  # a five_hour reading older than this says nothing (gate.decide)
_HEARTBEAT_SEC = 60.0  # how often a running Claude episode notes that a process is alive
_LOCK_POLL_SEC = 0.05
_ADMISSION_RECHECK_SEC = 60.0  # as the episode's holds: when the refusal names no time
_ADMISSION_MIN_SLEEP_SEC = 1.0


class ConfigurationError(ValueError):
    """A set-up problem that every trial would meet: it stops the batch (see the module)."""


def _describe(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}"


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


def _later(a: datetime | None, b: datetime | None) -> datetime | None:
    return b if a is None else a if b is None else max(a, b)


# --- configuration and data paths --------------------------------------------------------------


@dataclass(frozen=True)
class AgentConfig:
    """The four files of coding-eval/config/ (coding_eval.config, coding_eval.pricing)."""

    directory: Path
    conditions: dict[str, Condition]
    settings: RunSettings
    tasks: TaskSet
    prices: list[Price]

    def condition(self, condition_id: str) -> Condition:
        try:
            return self.conditions[condition_id]
        except KeyError:
            known = ", ".join(self.conditions)
            raise ConfigurationError(
                f"unknown condition {condition_id!r} ({self.directory / 'conditions.toml'} has "
                f"{known})"
            ) from None


def load_agent_config(directory: str | os.PathLike[str]) -> AgentConfig:
    """Read conditions.toml, run.toml, tasks.toml and prices.toml from `directory`."""
    root = Path(directory)
    current = root
    try:
        current = root / "conditions.toml"
        conditions = load_conditions(current)
        current = root / "run.toml"
        settings = load_run_settings(current)
        current = root / "tasks.toml"
        tasks = load_task_set(current)
        current = root / "prices.toml"
        prices = load_prices(current)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ConfigurationError(f"cannot read {current}: {_describe(error)}") from error
    return AgentConfig(root, conditions, settings, tasks, prices)


@dataclass(frozen=True)
class DataPaths:
    """Where the measurement keeps its data, under RunSettings.data_root (plan: jobs, ledger,
    state, secrets, cli-home; the pinned TB4 copy, R56)."""

    root: Path

    @property
    def jobs(self) -> Path:
        return self.root / "jobs"

    @property
    def state(self) -> Path:
        return self.root / "state"

    @property
    def token(self) -> Path:
        return self.root / "secrets" / "claude_oauth_token"

    @property
    def claude_config(self) -> Path:
        """Claude Code's isolated CLAUDE_CONFIG_DIR, shared by every run (cli_claude)."""
        return Path(os.path.abspath(self.root / "cli-home" / "claude"))

    @property
    def codex_home(self) -> Path:
        """The isolated CODEX_HOME, with the login's auth.json; one absolute spelling, the one
        `write_codex_home` and `codex_launch` are both given."""
        return Path(os.path.abspath(self.root / "cli-home" / "codex"))

    def dataset(self, tasks: TaskSet) -> Path:
        """The pinned local copy of the benchmark's tasks directory (R56)."""
        return self.root / f"tb4-v{tasks.version}" / "tasks"

    def quota_state(self, provider: str) -> Path:
        return self.state / f"{provider}.json"

    def probe_state(self, provider: str) -> Path:
        return self.state / f"{provider}.probes.json"

    def probe_lock(self, provider: str) -> Path:
        return self.state / f"{provider}.probe.lock"

    def ledger(self) -> Ledger:
        return Ledger(self.root)


def mcp_python() -> Path:
    """The interpreter that runs coding_eval.mcp_bash, spelled the one way every config uses.

    Codex's config.toml names it and `check_codex_home` compares the spelling, so the runner and
    the agent must give the same path: this environment's `bin/python`, not resolved (the
    resolved file is the base interpreter, which has no coding_eval).
    """
    return Path(sys.prefix) / "bin" / "python"


def read_token(path: Path) -> str:
    """The subscription's OAuth token, into memory only. No error text holds any of it."""
    try:
        token = Path(path).read_text(encoding="utf-8").strip()
    except OSError as error:
        why = error.strerror or type(error).__name__
        raise ConfigurationError(f"cannot read the Claude OAuth token file {path}: {why}") from None
    except UnicodeDecodeError:
        raise ConfigurationError(f"the Claude OAuth token file {path} is not text") from None
    if not token or token.split() != [token]:
        raise ConfigurationError(f"the Claude OAuth token file {path} is empty or not one word")
    return token


def _pinned_binary(settings: RunSettings, cond: Condition) -> Path:
    return settings.claude_binary if cond.cli == "claude" else settings.codex_binary


def _socket_path(scratch_root: Path, key: str) -> Path:
    return scratch_root / "sock" / f"{key}.sock"


def check_configuration(config: AgentConfig, cond: Condition, scratch_root: Path) -> list[str]:
    """The problems every trial of `cond` would meet, one sentence each; [] when there are none.

    `coding-eval run` checks them before it starts Harbor, `SubscriptionMiniAgent.preflight`
    before Harbor queues a trial, and `run` before each episode. It makes the scratch root.
    """
    settings = config.settings
    paths = DataPaths(settings.data_root)
    problems: list[str] = []
    binary = _pinned_binary(settings, cond)
    if not (binary.is_absolute() and binary.is_file() and os.access(binary, os.X_OK)):
        problems.append(f"the pinned {cond.cli} binary {binary} is not an executable file (R40)")
    if cond.cli == "claude":
        try:
            read_token(paths.token)
        except ConfigurationError as error:
            problems.append(str(error))
    else:
        try:
            prompts = load_mini_prompts(HOME_TEMPLATE_VARS)
            check_codex_home(paths.codex_home, cond, mcp_python(), prompts)
        except ValueError as error:
            problems.append(str(error))
    scratch = Path(scratch_root)
    socket = _socket_path(scratch, "0" * _KEY_LENGTH)
    if not scratch.is_absolute() or len(os.fsencode(socket)) >= _SOCKET_LIMIT:
        problems.append(
            f"the scratch root {scratch} must be absolute and short: a socket under it ({socket}) "
            f"must stay under {_SOCKET_LIMIT} bytes"
        )
    else:
        try:
            for name in ("cwd", "home", "files", "sock"):
                (scratch / name).mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as error:
            problems.append(f"cannot make the scratch directories under {scratch}: {error}")
        else:
            if not os.access(scratch / "sock", os.W_OK):
                problems.append(f"the scratch root {scratch} is not writable")
    return problems


# --- the probe state (R44a) --------------------------------------------------------------------


@dataclass(frozen=True)
class ProbeState:
    """What the probe cadence of one provider goes by, shared by every trial and every runner."""

    last_probe_at: datetime | None = None  # when the last probe ended
    last_probe_ok: bool | None = None  # whether it gave a reading
    last_reading_at: datetime | None = None  # the newest weekly reading taken in, any source
    last_alive_at: datetime | None = None  # the last time a Claude process was seen alive
    five_hour: RateLimit | None = None  # the five_hour reading of the last probe that had one
    five_hour_at: datetime | None = None


_PROBE_STATE_VERSION = 1


class ProbeStateFile:
    """The per-provider probe record, `<data_root>/state/<provider>.probes.json`.

    Read without a lock (the file is replaced whole) and changed read-modify-write under an
    exclusive flock on `<path>.lock`, like the quota state. A file that cannot be read is taken
    as empty, with a warning: the worst that does is one probe too many. The times only move
    forward. `note` never raises (it runs inside the episode, through the gate's budget, and from
    the heartbeat).
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def read(self) -> ProbeState:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if raw.get("version") != _PROBE_STATE_VERSION:
                raise ValueError(f"version {raw.get('version')!r}")
            five = raw["five_hour"]
            return ProbeState(
                last_probe_at=_parse_time(raw["last_probe_at"]),
                last_probe_ok=raw["last_probe_ok"],
                last_reading_at=_parse_time(raw["last_reading_at"]),
                last_alive_at=_parse_time(raw["last_alive_at"]),
                five_hour=None
                if five is None
                else RateLimit(
                    "five_hour", float(five["used_pct"]), _parse_time(five["resets_at"])
                ),
                five_hour_at=_parse_time(raw["five_hour_at"]),
            )
        except FileNotFoundError:
            return ProbeState()
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            logger.warning("%s: unusable probe state, taken as empty (%s)", self.path, error)
            return ProbeState()

    def change(self, change: Callable[[ProbeState], ProbeState]) -> ProbeState:
        """Apply `change` to the stored state under the lock; returns the new state."""
        with self._locked():
            state = change(self.read())
            self._write(state)
        return state

    def note(self, *, alive_at: datetime | None = None, reading_at: datetime | None = None) -> None:
        """A Claude process was alive at `alive_at`, a weekly reading came in at `reading_at`."""
        try:
            self.change(
                lambda s: replace(
                    s,
                    last_alive_at=_later(s.last_alive_at, alive_at),
                    last_reading_at=_later(s.last_reading_at, reading_at),
                )
            )
        except Exception as error:  # never stop an episode for this
            logger.error("%s: cannot note a probe-state change: %s", self.path, _describe(error))

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_name(self.path.name + ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def _write(self, state: ProbeState) -> None:
        five = state.five_hour
        raw = {
            "version": _PROBE_STATE_VERSION,
            "last_probe_at": _iso(state.last_probe_at),
            "last_probe_ok": state.last_probe_ok,
            "last_reading_at": _iso(state.last_reading_at),
            "last_alive_at": _iso(state.last_alive_at),
            "five_hour": None
            if five is None
            else {"used_pct": five.used_pct, "resets_at": _iso(five.resets_at)},
            "five_hour_at": _iso(state.five_hour_at),
        }
        write_text_atomic(self.path, json.dumps(raw, indent=2) + "\n")


def _parse_time(value: object) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"a time must be a string, got {value!r}")
    moment = datetime.fromisoformat(value)
    if moment.utcoffset() is None:
        raise ValueError(f"a stored time without a timezone: {value!r}")
    return moment


class _StampedBudget(QuotaBudget):
    """The per-call Gate's budget. A weekly reading it takes in (the episode's, from a running CLI)
    is also noted in the probe state, as the newest reading R44a's cadence goes by."""

    def __init__(
        self, state_path: Path, provider: str, weekly_cap_points: float, probes: ProbeStateFile
    ) -> None:
        super().__init__(state_path, provider, weekly_cap_points, None)
        self._probes = probes

    def observe(
        self, rl: RateLimit, now: datetime, after_gap: bool, max_step_increment_pct: float
    ) -> None:
        super().observe(rl, now, after_gap, max_step_increment_pct)
        if rl.window == "seven_day":
            self._probes.note(reading_at=now)


# --- admission (R36) and the quota probes (R44a) -----------------------------------------------


@dataclass(frozen=True)
class ProbeOutcome:
    """What one quota probe gave: its readings, and the rest of its record for probes.jsonl."""

    readings: tuple[RateLimit, ...]
    record: Mapping[str, Any] = field(default_factory=dict)


# Makes one probe: given why it is made ("night_start", "reset_passed", "no_claude_process").
ProbeRunner = Callable[[str], Awaitable[ProbeOutcome]]


@dataclass(frozen=True)
class AdmissionResult:
    waited_sec: float  # on the agent's clock
    holds: tuple[str, ...]  # the reasons it waited for, in order
    probes: tuple[str, ...]  # the triggers of the probes it made


class Admission:
    """Lets a trial's episode start once a model call may be made, and notes the start (R36).

    The decision is the per-call Gate's (night window, weekly cap, five-hour window) and the
    admission budget's `check` (the weekly cap again, and the run cap): a second QuotaBudget on
    the provider's state file, with `codex_weekly_run_cap` for Codex and none for Claude. While it
    is no, the trial waits on the clock until the refusal's `resume_at` (60 s when it names none,
    never less than 1 s), as the episode's holds do: it is not ended. `check` and
    `note_run_started` follow each other with no await in between, so the trials of one Harbor
    process (one event loop) cannot both pass a run cap that has room for one; across processes
    that is not atomic (R36, parked).

    The five-hour window is judged by the newest probe reading under five hours old: the
    episodes' own five_hour readings stay in the episodes.

    Probes (R44a, Claude only, `probe` set). Inside the night window, before the decision, a probe
    is made when no running process can have reported the quota:

    - "reset_passed": the trial waited for a provider hold (the weekly cap, the run cap or the
      five-hour window, not only the night) whose time has passed, and no reading came after it;
    - "night_start": no reading came in since the night window opened;
    - "no_claude_process": no Claude process has been alive for 30 minutes.

    A trigger whose probe has already been tried since its reference time (the reset, the
    night's start, 30 minutes ago), less than 5 minutes ago, waits: that probe found no reading.
    The probe runs under an exclusive lock (`probe_lock`), and the triggers are looked at again
    once it is held, so concurrent trials and runners probe once. Its weekly reading goes to the
    budget's `observe` with `after_gap=True` and the floor as the step (R49), its five_hour
    reading to the probe state, and its record (usage included) to `ledger/probes.jsonl`: it
    belongs to no run.
    """

    def __init__(
        self,
        *,
        gate: Gate,
        budget: QuotaBudget,
        probes: ProbeStateFile,
        probe: ProbeRunner | None,
        probe_lock: Path,
        ledger: Ledger,
        settings: RunSettings,
        clock: Clock,
        note: Callable[..., None] | None = None,
    ) -> None:
        self._gate = gate
        self._budget = budget
        self._probes = probes
        self._probe = probe
        self._probe_lock = Path(probe_lock)
        self._ledger = ledger
        self._settings = settings
        self._clock = clock
        self._note = note or (lambda event, **fields: None)

    async def admit(self) -> AdmissionResult:
        clock = self._clock
        started = clock.monotonic()
        holds: list[str] = []
        probes: list[str] = []
        provider_reset: datetime | None = None  # the time of the provider hold waited for
        while True:
            now = clock.now()
            if self._probe is not None and self._gate.window.contains(now):
                trigger = await self._probe_if_due(provider_reset)
                if trigger is not None:
                    probes.append(trigger)
                now = clock.now()
            decision, provider_hold = self._decide(now)
            if decision.allowed:
                self._budget.note_run_started(now)  # no await since the check
                waited = clock.monotonic() - started
                self._note("admitted", waited_sec=waited, holds=holds, probes=probes)
                return AdmissionResult(waited, tuple(holds), tuple(probes))
            reason = decision.reason or "admission refused"
            if not holds or holds[-1] != reason:
                holds.append(reason)
                self._note("admission_hold", reason=reason, resume_at=_iso(decision.resume_at))
            provider_reset = decision.resume_at if provider_hold else None
            wait = _ADMISSION_RECHECK_SEC
            if decision.resume_at is not None:
                wait = (decision.resume_at - now).total_seconds()
            await clock.sleep(max(wait, _ADMISSION_MIN_SLEEP_SEC))

    def decide(self, now: datetime) -> GateDecision:
        """The admission's decision at `now`, without waiting or noting anything."""
        return self._decide(now)[0]

    def _decide(self, now: datetime) -> tuple[GateDecision, bool]:
        """The decision, and whether it is (also) a provider hold rather than only the night."""
        per_call = self._gate.decide(
            now, self._fresh_five_hour(now), self._settings.max_step_floor_pct
        )
        admission = self._budget.check(now)
        provider_hold = not admission.allowed or (
            not per_call.allowed and self._gate.window.contains(now)
        )
        return _merge(per_call, admission), provider_hold

    def _fresh_five_hour(self, now: datetime) -> RateLimit | None:
        state = self._probes.read()
        if state.five_hour is None or state.five_hour_at is None:
            return None
        return state.five_hour if now - state.five_hour_at <= _FIVE_HOURS else None

    def _due(self, state: ProbeState, now: datetime, provider_reset: datetime | None) -> str | None:
        """The trigger of the probe due now, if any; see the class docstring."""

        def tried_since(since: datetime) -> bool:
            last = state.last_probe_at
            return last is not None and last >= since and now - last < _PROBE_RETRY

        def before(moment: datetime | None, reference: datetime) -> bool:
            return moment is None or moment < reference

        if (
            provider_reset is not None
            and provider_reset <= now
            and before(state.last_reading_at, provider_reset)
            and not tried_since(provider_reset)
        ):
            return "reset_passed"
        night_start = _window_opened_at(self._gate.window, now)
        if before(state.last_reading_at, night_start) and not tried_since(night_start):
            return "night_start"
        idle_since = now - _CLAUDE_IDLE
        if before(state.last_alive_at, idle_since) and not tried_since(idle_since):
            return "no_claude_process"
        return None

    async def _probe_if_due(self, provider_reset: datetime | None) -> str | None:
        assert self._probe is not None
        if self._due(self._probes.read(), self._clock.now(), provider_reset) is None:
            return None
        async with _exclusive(self._probe_lock):
            now = self._clock.now()
            trigger = self._due(self._probes.read(), now, provider_reset)  # another may have
            if trigger is None:
                return None
            self._note("probe", trigger=trigger)
            outcome = await self._probe(trigger)
            self._take(outcome, trigger, self._clock.now())
        return trigger

    def _take(self, outcome: ProbeOutcome, trigger: str, done: datetime) -> None:
        floor = self._settings.max_step_floor_pct
        weekly = [r for r in outcome.readings if r.window == "seven_day"]
        five = [r for r in outcome.readings if r.window == "five_hour"]
        for reading in weekly:
            self._budget.observe(reading, done, True, floor)
        got = bool(outcome.readings)

        def change(state: ProbeState) -> ProbeState:
            state = replace(state, last_probe_at=done, last_probe_ok=got)
            if weekly:
                state = replace(state, last_reading_at=_later(state.last_reading_at, done))
            if got:  # the probe was a Claude process that reported
                state = replace(state, last_alive_at=_later(state.last_alive_at, done))
            if five:
                state = replace(state, five_hour=five[-1], five_hour_at=done)
            return state

        self._probes.change(change)
        record = {
            **outcome.record,
            "ts": done.astimezone(UTC).isoformat(),
            "provider": self._budget.provider,
            "trigger": trigger,
            "readings": [_reading_json(r) for r in outcome.readings],
        }
        self._ledger.append_probe(record)
        self._note("probe_taken", trigger=trigger, readings=record["readings"])


def _merge(a: GateDecision, b: GateDecision) -> GateDecision:
    """Both must allow; the reasons of both (each once), and the later time to ask again."""
    if a.allowed and b.allowed:
        return a
    reasons: list[str] = []
    for decision in (a, b):
        for reason in (decision.reason or "").split("; "):
            if reason and reason not in reasons:
                reasons.append(reason)
    times = [d.resume_at for d in (a, b) if not d.allowed and d.resume_at is not None]
    return GateDecision(False, "; ".join(reasons) or None, max(times, default=None))


def _window_opened_at(window: NightWindow, now: datetime) -> datetime:
    """The latest opening of the window at or before `now`."""
    zone = ZoneInfo(window.tz)
    local = now.astimezone(zone)
    opening = datetime.combine(local.date(), window.start, tzinfo=zone)
    if opening > local:
        opening -= timedelta(days=1)
    return opening


def _reading_json(reading: RateLimit) -> dict[str, Any]:
    return {
        "window": reading.window,
        "used_pct": reading.used_pct,
        "resets_at": None if reading.resets_at is None else reading.resets_at.isoformat(),
    }


@contextlib.asynccontextmanager
async def _exclusive(path: Path) -> AsyncIterator[None]:
    """An exclusive flock on `path`, waited for without blocking the event loop."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                await asyncio.sleep(_LOCK_POLL_SEC)
        yield  # released when the file is closed


class ClaudeProbe:
    """The production `ProbeRunner`: `claude_quota_probe_launch` with the pinned binary (R44a).

    Each probe gets fresh empty working and home directories and the system prompt file under
    the scratch root (removed afterwards), and the isolated config directory of the episodes. Its
    launch goes to the agent log through `CliLaunch.redacted()`, its raw output to
    `<logs_dir>/probe-<n>.stdout.jsonl` and `.stderr`. The record for probes.jsonl holds the
    probe's usage as the CLI's result line gives it (the probe's argv has no partial messages,
    so its call's own usage is not readable), and what went wrong, if anything. A probe that
    fails gives no reading; it never raises but for a cancellation.
    """

    def __init__(
        self,
        *,
        settings: RunSettings,
        prompts: MiniPrompts,
        config_dir: Path,
        token: str,
        scratch_root: Path,
        logs_dir: Path,
        note: Callable[..., None],
        timeout_sec: float = PROBE_TIMEOUT_SEC,
    ) -> None:
        self._settings = settings
        self._prompts = prompts
        self._config_dir = config_dir
        self._token = token
        self._scratch = scratch_root
        self._logs_dir = logs_dir
        self._note = note
        self._timeout_sec = timeout_sec
        self._count = 0

    async def __call__(self, trigger: str) -> ProbeOutcome:
        self._count += 1
        number = self._count
        record: dict[str, Any] = {"model": QUOTA_PROBE_MODEL, "number": number}
        try:
            dirs = RunDirs.make(self._scratch)
        except OSError as error:
            record["error"] = f"the probe's directories could not be made: {_describe(error)}"
            return ProbeOutcome((), record)
        try:
            try:
                system_file = dirs.files / "system.txt"
                write_system_prompt(system_file, self._prompts)
                launch = claude_quota_probe_launch(
                    self._prompts,
                    dirs.cwd,
                    self._config_dir,
                    self._token,
                    system_prompt_file=system_file,
                    process_home=dirs.home,
                    binary=self._settings.claude_binary,
                )
            except (OSError, ValueError) as error:
                record["error"] = _scrub(
                    f"the probe could not be built: {_describe(error)}", self._token
                )
                return ProbeOutcome((), record)
            self._note("probe_launch", number=number, trigger=trigger, launch=launch.redacted())
            stdout_path = self._logs_dir / f"probe-{number}.stdout.jsonl"
            stderr_path = self._logs_dir / f"probe-{number}.stderr"
            returncode, stdout, error = await _run_once(
                launch, stdout_path, stderr_path, self._timeout_sec
            )
            record.update(_probe_record(stdout))
            record["returncode"] = returncode
            record["stdout"] = str(stdout_path)
            if error is not None:
                record["error"] = _scrub(error, self._token)
            readings = tuple(_probe_readings(stdout))
            if not readings and "error" not in record:
                record["error"] = "the probe printed no quota reading"
            return ProbeOutcome(readings, record)
        finally:
            dirs.remove()


async def _run_once(
    launch: CliLaunch, stdout_path: Path, stderr_path: Path, timeout_sec: float
) -> tuple[int | None, bytes, str | None]:
    """Run one short CLI process in a session of its own: (returncode, stdout, error)."""
    stdout_path.parent.mkdir(parents=True, exist_ok=True)
    with stderr_path.open("wb") as stderr:
        try:
            proc = await asyncio.create_subprocess_exec(
                *launch.argv,
                env=launch.env,
                cwd=launch.cwd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=stderr,
                start_new_session=True,
            )
        except OSError as error:
            return None, b"", f"the probe could not be started: {_describe(error)}"
        error = None
        stdout = b""
        try:
            stdout, _ = await asyncio.wait_for(
                proc.communicate(launch.stdin_text.encode("utf-8")), timeout_sec
            )
        except TimeoutError:
            error = f"the probe did not end within {timeout_sec:.0f} s; it was killed"
        finally:
            if proc.returncode is None:  # a timeout or a cancellation: stop its whole group
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                with contextlib.suppress(Exception):
                    await asyncio.shield(proc.wait())
    stdout_path.write_bytes(stdout)
    return proc.returncode, stdout, error


def _probe_readings(stdout: bytes) -> Iterator[RateLimit]:
    parser = ClaudeStreamParser()
    for line in stdout.decode("utf-8", errors="replace").splitlines():
        for event in parser.feed(line):
            if isinstance(event, RateLimit):
                yield event


def _probe_record(stdout: bytes) -> dict[str, Any]:
    """The usage and the outcome of a probe, from its stream: the result line, and its calls."""
    parser = ClaudeStreamParser()
    calls: list[dict[str, Any]] = []
    record: dict[str, Any] = {"usage": None, "session_id": None, "is_error": None}
    for line in stdout.decode("utf-8", errors="replace").splitlines():
        for event in parser.feed(line):
            if isinstance(event, ModelCall):
                usage = None if event.usage is None else dataclasses.asdict(event.usage)
                calls.append(
                    {
                        "call_id": event.call_id,
                        "model": event.model,
                        "usage": usage,
                        "notes": list(event.notes),
                    }
                )
            elif isinstance(event, SessionInit):
                record["session_id"] = event.session_id
            elif isinstance(event, TurnEnd):
                record["is_error"] = event.is_error
        with contextlib.suppress(ValueError):
            raw = json.loads(line)
            if isinstance(raw, dict) and raw.get("type") == "result":
                usage = raw.get("usage")
                record["usage"] = usage if isinstance(usage, dict) else None
                cost = raw.get("total_cost_usd")
                if isinstance(cost, int | float) and not isinstance(cost, bool):
                    record["cli_cost_usd"] = cost
    record["calls"] = calls
    return record


def _scrub(text: str, secret: str) -> str:
    return text.replace(secret, "***") if secret else text


# --- one run's files ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RunDirs:
    """The empty working and home directories and the files directory of one CLI run."""

    key: str
    cwd: Path
    home: Path
    files: Path

    @classmethod
    def make(cls, scratch_root: Path) -> "RunDirs":
        key = uuid.uuid4().hex[:_KEY_LENGTH]
        dirs = cls(
            key,
            scratch_root / "cwd" / key,
            scratch_root / "home" / key,
            scratch_root / "files" / key,
        )
        for directory in (dirs.cwd, dirs.home, dirs.files):
            directory.mkdir(mode=0o700, parents=True)
        return dirs

    def remove(self) -> None:
        for directory in (self.cwd, self.home, self.files):
            shutil.rmtree(directory, ignore_errors=True)


# --- the agent ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class AgentHooks:
    """Seams for the tests; Harbor sets none of them."""

    clock: Clock | None = None  # the agent's and the episode's clock (SystemClock)
    timing: EpisodeTiming | None = None  # the episode's real-time intervals
    probe: ProbeRunner | None = None  # in place of ClaudeProbe


@dataclass
class _SetupRecord:
    template_vars: dict[str, str] | None = None
    problem: str | None = None
    skills: dict[str, Any] = field(default_factory=dict)


class SubscriptionMiniAgent(BaseAgent):
    """One TB4 task through the subscription CLI of a condition; see the module docstring.

    Harbor's kwargs: `condition` (the condition id, required), and optionally `config_dir` (the
    directory of conditions.toml, run.toml, tasks.toml and prices.toml; coding-eval/config by
    default) and `scratch_root` (/var/tmp/coding-eval by default). `coding-eval run` passes the
    first two.
    """

    capabilities: ClassVar[AgentCapabilities] = AgentCapabilities(skills=True)  # R34

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        condition: str = "",
        config_dir: str | os.PathLike[str] | None = None,
        scratch_root: str | os.PathLike[str] | None = None,
        hooks: AgentHooks | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(logs_dir, model_name, **kwargs)
        self.condition_id = condition
        self.config_dir = Path(config_dir) if config_dir else CONFIG_DIR
        self.scratch_root = Path(scratch_root) if scratch_root else SCRATCH_ROOT
        self._hooks = hooks or AgentHooks()
        self._setup = _SetupRecord()
        self._setup_ran = False

    @staticmethod
    def name() -> str:
        return AGENT_NAME

    def version(self) -> str | None:
        return __version__

    @classmethod
    def preflight(
        cls, kwargs: dict[str, Any] | None = None, env: Mapping[str, str] | None = None
    ) -> None:
        """Harbor's check before it queues the first trial: a ValueError aborts the job."""
        super().preflight(kwargs, env)
        options = dict(kwargs or {})
        condition = str(options.get("condition") or "")
        config = load_agent_config(options.get("config_dir") or CONFIG_DIR)
        cond = config.condition(condition)
        scratch = Path(options.get("scratch_root") or SCRATCH_ROOT)
        problems = check_configuration(config, cond, scratch)
        if problems:
            raise ConfigurationError(f"{AGENT_NAME} cannot run {cond.id}: " + "; ".join(problems))

    @property
    def template_vars(self) -> dict[str, str] | None:
        return self._setup.template_vars

    @property
    def setup_problem(self) -> str | None:
        if not self._setup_ran:
            return "setup was not run before run"
        return self._setup.problem

    async def setup(self, environment: BaseEnvironment) -> None:
        """Read the container's uname values and check its tools (R55); never raises for what
        it finds, which `run` reports. Cut off by Harbor's setup limit, it writes the RunRow."""
        self._setup_ran = True
        try:
            self._setup = await _inspect_container(environment, self.skills_dir)
        except asyncio.CancelledError:
            # Harbor's setup limit (asyncio.wait_for) or a cancelled job: run is not called
            trial = _Trial(self, environment, AgentContext())
            with contextlib.suppress(Exception):
                trial.finish_alone(
                    "infra_error",
                    "the agent's setup was cancelled (Harbor's setup limit, or a cancelled job)",
                )
            raise
        _append_log(
            self.logs_dir,
            "setup",
            template_vars=self._setup.template_vars,
            problem=self._setup.problem,
            skills=self._setup.skills,
        )

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        await _Trial(self, environment, context).run(instruction)


async def _inspect_container(environment: BaseEnvironment, skills_dir: str | None) -> _SetupRecord:
    record = _SetupRecord(skills=await _skills_record(environment, skills_dir))
    try:
        result = await environment.exec(_UNAME_COMMAND, timeout_sec=_SETUP_EXEC_TIMEOUT_SEC)
    except Exception as error:
        record.problem = f"uname could not run in the task container: {_describe(error)}"
        return record
    lines = (result.stdout or "").splitlines()
    if result.return_code != 0 or len(lines) != len(_UNAME_KEYS):
        record.problem = (
            f"uname in the task container gave exit code {result.return_code} and "
            f"{len(lines)} lines, not 4: {(result.stdout or '')[:500]!r}"
        )
        return record
    record.template_vars = dict(zip(_UNAME_KEYS, lines, strict=True))
    try:
        check = await environment.exec(_TOOL_CHECK, timeout_sec=_SETUP_EXEC_TIMEOUT_SEC)
    except Exception as error:
        record.problem = f"the tool check could not run in the task container: {_describe(error)}"
        return record
    missing = (check.stdout or "").split()
    if check.return_code != 0:
        record.problem = (
            f"the tool check in the task container ended with exit code {check.return_code} "
            f"(R55): {(check.stdout or '')[:500]!r}"
        )
    elif missing:
        record.problem = (
            f"the task container lacks {', '.join(missing)}, which every command runs through "
            "(R55): each command would fail"
        )
    return record


async def _skills_record(environment: BaseEnvironment, skills_dir: str | None) -> dict[str, Any]:
    """What Harbor did with the task's skills_dir (R34), for the metadata."""
    record: dict[str, Any] = {
        "skills_dir": skills_dir,
        "uploaded_by_harbor": False,  # Harbor uploads only a job's injected skills; ours has none
        "shown_to_model": False,  # mini has no skills: nothing about them is in its prompts
        "entries": None,
    }
    if not skills_dir:
        return record
    try:
        result = await environment.exec(
            f"ls -1A -- {shlex.quote(skills_dir)}", timeout_sec=_SETUP_EXEC_TIMEOUT_SEC
        )
    except Exception as error:
        record["listing_error"] = _describe(error)
        return record
    if result.return_code == 0:
        record["entries"] = (result.stdout or "").splitlines()
    else:
        record["listing_error"] = f"exit code {result.return_code}: {(result.stdout or '')[:500]}"
    return record


def _append_log(logs_dir: Path, event: str, **fields: Any) -> None:
    """One record in `<logs_dir>/agent.jsonl`. Never raises: a record that cannot be written goes
    to the logger. Nothing given to it holds a credential (launches come redacted)."""
    line = None
    try:
        record = {"ts": datetime.now(UTC).isoformat(), "event": event, **fields}
        line = json.dumps(record, default=str)
        logs_dir.mkdir(parents=True, exist_ok=True)
        with (logs_dir / "agent.jsonl").open("a", encoding="utf-8") as file:
            file.write(line + "\n")
    except Exception as error:
        logger.error("cannot write to %s/agent.jsonl (%s): %s", logs_dir, _describe(error), line)


@dataclass
class _Runtime:
    """What one episode is built from, and the files to remove after it."""

    cond: Condition
    prompts: MiniPrompts
    dirs: RunDirs
    socket: Path
    gate: Gate
    admission: Admission
    launcher: Launcher
    parser_factory: ParserFactory
    rollout_root: Path | None
    probes: ProbeStateFile

    def remove(self) -> None:
        self.dirs.remove()
        with contextlib.suppress(OSError):
            self.socket.unlink()


_settings_written: set[Path] = set()  # Claude config dirs given their settings.json in this process


class _Trial:
    """One `run` (or a `setup` cut off): everything that goes into its RunRow and its context."""

    def __init__(
        self, agent: SubscriptionMiniAgent, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        self._agent = agent
        self._environment = environment
        self._context = context
        self._clock: Clock = agent._hooks.clock or SystemClock()
        self._entered = self._clock.now()
        self._started: datetime | None = None
        trial_dir = Path(agent.logs_dir).parent  # <jobs>/<job>/<trial>/agent
        self._job_dir = trial_dir.parent
        self._job = self._job_dir.name
        self._run_id = f"{self._job}/{trial_dir.name}"
        name = getattr(environment, "environment_name", None)
        self._task = name if isinstance(name, str) and name else trial_dir.name.rsplit("__", 1)[0]
        self._config: AgentConfig | None = None
        self._cond: Condition | None = None
        self._admitted: AdmissionResult | None = None
        self._finished = False
        self._token = ""

    # --- the run ---------------------------------------------------------------------------------

    async def run(self, instruction: str) -> None:
        try:
            self._load()
            problem = self._agent.setup_problem
            if problem is not None:
                self._finish("infra_error", problem)
                return
            runtime = self._prepare(instruction)
            try:
                await self._admit(runtime)
                await self._episode(runtime, instruction)
            finally:
                runtime.remove()
        except ConfigurationError as error:
            message = _scrub(str(error), self._token)
            self._mark_job_stopped(message)
            self._finish("infra_error", f"configuration error: {message}")
            raise
        except asyncio.CancelledError:
            self._finish(
                "infra_error", "the trial was cancelled (Harbor's agent limit, or a cancelled job)"
            )
            raise
        except Exception as error:
            self._finish(
                "infra_error", _scrub(f"the agent failed: {_describe(error)}", self._token)
            )
            raise

    def finish_alone(self, end: str, detail: str) -> None:
        """The RunRow of a trial that never reached `run` (a setup cut off)."""
        with contextlib.suppress(ConfigurationError):
            self._load()
        self._finish(end, detail)

    def _load(self) -> None:
        self._config = load_agent_config(self._agent.config_dir)
        self._cond = self._config.condition(self._agent.condition_id)

    def _prepare(self, instruction: str) -> _Runtime:
        """Everything the episode needs; any problem here is one every trial would meet."""
        assert self._config is not None and self._cond is not None
        config, cond = self._config, self._cond
        settings = config.settings
        scratch = self._agent.scratch_root
        problems = check_configuration(config, cond, scratch)
        if problems:
            raise ConfigurationError("; ".join(problems))
        template_vars = self._agent.template_vars
        assert template_vars is not None  # setup gave them, or setup_problem is set
        paths = DataPaths(settings.data_root)
        dirs: RunDirs | None = None
        try:
            prompts = load_mini_prompts(template_vars)
            dirs = RunDirs.make(scratch)
            socket = _socket_path(scratch, dirs.key)
            (scratch / "sock").mkdir(mode=0o700, parents=True, exist_ok=True)
            probes = ProbeStateFile(paths.probe_state(cond.provider))
            gate = Gate(
                NightWindow(settings.night_start, settings.night_end, settings.tz),
                _StampedBudget(
                    paths.quota_state(cond.provider),
                    cond.provider,
                    settings.weekly_cap_points,
                    probes,
                ),
            )
            run_cap = settings.codex_weekly_run_cap if cond.cli == "codex" else None
            budget = QuotaBudget(
                paths.quota_state(cond.provider), cond.provider, settings.weekly_cap_points, run_cap
            )
            tool_spec = dirs.files / "tool_spec.json"
            write_tool_spec(tool_spec, prompts)
            probe: ProbeRunner | None = None
            rollout_root: Path | None = None
            if cond.cli == "claude":
                self._token = read_token(paths.token)
                launcher = self._claude_launcher(
                    cond, settings, paths, prompts, dirs, socket, tool_spec
                )
                probe = self._agent._hooks.probe or ClaudeProbe(
                    settings=settings,
                    prompts=prompts,
                    config_dir=paths.claude_config,
                    token=self._token,
                    scratch_root=scratch,
                    logs_dir=self._agent.logs_dir,
                    note=self._note,
                )
                parser_factory: ParserFactory = ClaudeStreamParser
            else:
                launcher = self._codex_launcher(
                    cond, settings, paths, prompts, dirs, socket, tool_spec
                )
                rollout_root = paths.codex_home / "sessions"
                parser_factory = CodexJsonParser
            # build the first launch now: a launch that cannot be built is a configuration error
            # (it would fail every trial), not one trial's infra_error
            launcher(render_instance(instruction, template_vars), None)
        except ConfigurationError:
            if dirs is not None:
                dirs.remove()
            raise
        except Exception as error:
            if dirs is not None:
                dirs.remove()
            raise ConfigurationError(
                _scrub(f"the run could not be prepared: {_describe(error)}", self._token)
            ) from error
        admission = Admission(
            gate=gate,
            budget=budget,
            probes=probes,
            probe=probe,
            probe_lock=paths.probe_lock(cond.provider),
            ledger=paths.ledger(),
            settings=settings,
            clock=self._clock,
            note=self._note,
        )
        return _Runtime(
            cond,
            prompts,
            dirs,
            socket,
            gate,
            admission,
            launcher,
            parser_factory,
            rollout_root,
            probes,
        )

    def _claude_launcher(
        self,
        cond: Condition,
        settings: RunSettings,
        paths: DataPaths,
        prompts: MiniPrompts,
        dirs: RunDirs,
        socket: Path,
        tool_spec: Path,
    ) -> Launcher:
        config_dir = paths.claude_config
        if config_dir not in _settings_written:  # once per config dir (the file never changes)
            write_claude_settings(config_dir)
            _settings_written.add(config_dir)
        system_file = dirs.files / "system.txt"
        write_system_prompt(system_file, prompts)
        mcp_config = dirs.files / "mcp.json"
        write_claude_mcp_config(mcp_config, mcp_python(), socket, tool_spec)
        token = self._token

        def launch(message: str, resume_id: str | None) -> CliLaunch:
            return claude_launch(
                cond,
                prompts,
                message,
                resume_id,
                dirs.cwd,
                config_dir,
                token,
                mcp_config,
                system_prompt_file=system_file,
                process_home=dirs.home,
                binary=settings.claude_binary,
            )

        return launch

    def _codex_launcher(
        self,
        cond: Condition,
        settings: RunSettings,
        paths: DataPaths,
        prompts: MiniPrompts,
        dirs: RunDirs,
        socket: Path,
        tool_spec: Path,
    ) -> Launcher:
        home = paths.codex_home  # written by `coding-eval run` (write_codex_home), checked here

        def launch(message: str, resume_id: str | None) -> CliLaunch:
            return codex_launch(
                cond,
                message,
                resume_id,
                dirs.cwd,
                home,
                prompts=prompts,
                python=mcp_python(),
                socket=socket,
                tool_spec=tool_spec,
                process_home=dirs.home,
                binary=settings.codex_binary,
            )

        return launch

    async def _admit(self, runtime: _Runtime) -> None:
        try:
            self._admitted = await runtime.admission.admit()
        except (asyncio.CancelledError, ConfigurationError):
            raise
        except Exception as error:  # an unusable quota or probe state: every trial reads it
            raise ConfigurationError(f"admission failed: {_describe(error)}") from error

    async def _episode(self, runtime: _Runtime, instruction: str) -> None:
        assert self._config is not None and self._cond is not None and self._agent.template_vars
        claude = runtime.cond.cli == "claude"
        self._started = self._clock.now()
        heartbeat = asyncio.ensure_future(self._heartbeat(runtime.probes)) if claude else None
        if claude:
            runtime.probes.note(alive_at=self._started)
        try:
            result = await run_episode(
                runtime.cond,
                instruction,
                harbor_executor(
                    self._environment, runtime.prompts.env, runtime.prompts.command_timeout_sec
                ),
                runtime.prompts,
                self._config.settings,
                runtime.gate,
                DataPaths(self._config.settings.data_root).ledger(),
                self._run_id,
                self._task,
                runtime.launcher,
                runtime.parser_factory,
                self._clock,
                run_dir=Path(self._agent.logs_dir),
                socket_path=runtime.socket,
                template_vars=self._agent.template_vars,
                rollout_root=runtime.rollout_root,
                timing=self._agent._hooks.timing or EpisodeTiming(),
            )
        except ValueError as error:  # a configuration run_episode refuses before it starts
            raise ConfigurationError(f"run_episode refused the run: {error}") from error
        except OSError as error:  # the bridge's socket, most often: this trial's own failure
            self._finish("infra_error", f"the episode met an OS error: {_describe(error)}")
            return
        finally:
            if heartbeat is not None:
                heartbeat.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await heartbeat
            if claude:
                runtime.probes.note(alive_at=self._clock.now())
        self._finish(result.end, result.detail, result)

    async def _heartbeat(self, probes: ProbeStateFile) -> None:
        """While a Claude episode runs, its process is alive: note it for R44a's 30 minutes."""
        while True:
            await asyncio.sleep(_HEARTBEAT_SEC)
            probes.note(alive_at=self._clock.now())

    # --- the end ---------------------------------------------------------------------------------

    def _finish(self, end: str, detail: str | None, result: EpisodeResult | None = None) -> None:
        """Fill the context and write the RunRow, once. A RunRow that cannot be written raises:
        Harbor then records an exception, and the trial counts as invalid, not as failed."""
        if self._finished:
            return
        self._finished = True
        ended = self._clock.now()
        config = self._config
        settings = config.settings if config is not None else RunSettings()
        ledger = DataPaths(settings.data_root).ledger()
        cond_id = self._cond.id if self._cond is not None else self._agent.condition_id
        calls = self._calls(ledger)
        self._fill_context(end, detail, result, calls)
        binary = _pinned_binary(settings, self._cond) if self._cond is not None else None
        row = RunRow(
            run_id=self._run_id,
            condition_id=cond_id,
            task=self._task,
            attempt=self._attempt(ledger, cond_id),
            outcome="pending",
            reason=end,
            steps=0 if result is None else result.steps,
            active_sec=0.0 if result is None else result.active_sec,
            paused_sec=0.0 if result is None else result.paused_sec,
            refusals=0 if result is None else result.refusals,
            submitted=end == "submitted",
            started=self._started or self._entered,
            ended=ended,
            cli_version=None if binary is None else binary.name,
            harbor_job=self._job,
            detail=detail,
        )
        self._note("end", end=end, detail=detail)
        ledger.append_run(row)

    def _calls(self, ledger: Ledger) -> list[CallRow]:
        try:
            return ledger.calls(self._run_id)
        except (OSError, ValueError) as error:
            self._note("calls_unreadable", error=_describe(error))
            return []

    def _attempt(self, ledger: Ledger, cond_id: str) -> int:
        """1 + the RunRows written before for this task and condition."""
        try:
            earlier = ledger.runs()
        except (OSError, ValueError) as error:
            self._note("runs_unreadable", error=_describe(error))
            return 1
        return 1 + sum(1 for r in earlier if r.condition_id == cond_id and r.task == self._task)

    def _fill_context(
        self, end: str, detail: str | None, result: EpisodeResult | None, calls: list[CallRow]
    ) -> None:
        context = self._context
        prices = self._config.prices if self._config is not None else []
        default_model = self._cond.model if self._cond is not None else None
        n_input = n_cache = n_output = 0
        cost = 0.0
        without_usage = without_price = 0
        for row in calls:
            usage = row.usage
            if usage is None:
                without_usage += 1
                continue
            n_input += usage.prompt_tokens()
            n_cache += usage.cache_read
            n_output += usage.output
            model = row.model or default_model
            try:
                if model is None:
                    raise KeyError("no model")
                price = price_on(prices, model, row.ts.astimezone(UTC).date())
            except KeyError:
                without_price += 1
                continue
            cost += cost_usd(usage, price)
        context.n_input_tokens = n_input
        context.n_cache_tokens = n_cache
        context.n_output_tokens = n_output
        context.cost_usd = cost
        admitted = self._admitted
        context.metadata = {
            "condition": self._cond.id if self._cond is not None else self._agent.condition_id,
            "run_id": self._run_id,
            "end": end,
            "detail": detail,
            "steps": 0 if result is None else result.steps,
            "active_sec": 0.0 if result is None else result.active_sec,
            "paused_sec": 0.0 if result is None else result.paused_sec,
            "refusals": 0 if result is None else result.refusals,
            "model_ids": [] if result is None else sorted(result.model_ids),
            "session_id": None if result is None else result.session_id,
            "calls": len(calls),
            "calls_without_usage": without_usage,  # they add nothing to the tokens and the cost
            "calls_without_price": without_price,  # tokens counted, no cost
            "totals_check": self._totals_checks(),
            "admission": None
            if admitted is None
            else {
                "waited_sec": admitted.waited_sec,
                "holds": list(admitted.holds),
                "probes": list(admitted.probes),
            },
            "template_vars": self._agent.template_vars,
            "skills": self._agent._setup.skills,
        }

    def _totals_checks(self) -> list[Any]:
        """Each CLI process's `totals_check`, from the episode log's exit records."""
        path = Path(self._agent.logs_dir) / "episode.jsonl"
        checks: list[Any] = []
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return checks
        for line in lines:
            with contextlib.suppress(ValueError):
                record = json.loads(line)
                if isinstance(record, dict) and record.get("event") == "exit":
                    checks.append(record.get("totals_check"))
        return checks

    def _mark_job_stopped(self, message: str) -> None:
        """Tell `coding-eval run` that the job is to stop: every trial would meet this error."""
        record = {
            "ts": self._clock.now().astimezone(UTC).isoformat(),
            "run_id": self._run_id,
            "condition": self._agent.condition_id,
            "error": message,
        }
        try:
            write_text_atomic(self._job_dir / STOP_FILE, json.dumps(record, indent=2) + "\n")
        except OSError as error:
            logger.error("cannot write %s: %s", self._job_dir / STOP_FILE, error)
        self._note("job_stopped", error=message)

    def _note(self, event: str, **fields: Any) -> None:
        _append_log(Path(self._agent.logs_dir), event, run_id=self._run_id, **fields)
