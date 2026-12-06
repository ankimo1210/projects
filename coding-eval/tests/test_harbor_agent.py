"""Tests for the Harbor agent (coding_eval.harbor_agent), without Docker.

The agent runs as Harbor runs it: `setup`, then `run`, with the real episode loop, bridge, gate,
ledger and launch builders. The stand-ins are the task container (a bash here: Harbor's docker
`exec` is `bash -c <command>` in the container, docs/interfaces.md section 3), the pinned CLI
binaries (tests/fakes/fake_binary.py takes the production argv and plays a fake_cli.py scenario),
and the clock, which moves only in a hold or an admission wait. The admission and its probes are
also tested on their own, with a fake probe. tests/test_harbor_agent_docker.py runs the agent
through Harbor and a real container.

The async scenarios are plain functions run with asyncio.run: the suite has no async test plugin.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from coding_eval import episode, harbor_agent
from coding_eval.cli_codex import write_codex_home
from coding_eval.config import Condition, RunSettings
from coding_eval.episode import EpisodeTiming
from coding_eval.events import RateLimit
from coding_eval.gate import Gate, NightWindow, QuotaBudget
from coding_eval.harbor_agent import (
    HOME_TEMPLATE_VARS,
    STOP_FILE,
    Admission,
    AgentHooks,
    ConfigurationError,
    DataPaths,
    ProbeOutcome,
    ProbeStateFile,
    SubscriptionMiniAgent,
    load_agent_config,
    mcp_python,
)
from coding_eval.ledger import Ledger
from coding_eval.mini_prompts import SUBMIT_SENTINEL, load_mini_prompts
from coding_eval.pricing import cost_usd, load_prices, price_on
from harbor.environments.base import ExecResult
from harbor.models.agent.context import AgentContext

HERE = Path(__file__).parent
CONFIG = HERE.parent / "config"
FAKE_BINARY = HERE / "fakes" / "fake_binary.py"
TOKEN = "fake-oauth-token-0123456789abcdef"  # a credential no file may ever show
INSTRUCTION = "Create /app/hello.txt."
SUBMIT = f"echo {SUBMIT_SENTINEL}"
SESSION = "00000000-0000-4000-8000-0000000000aa"
THREAD = "00000000-0000-7000-8000-0000000000bb"
JST = ZoneInfo("Asia/Tokyo")
T0 = datetime(2026, 11, 4, 1, 0, tzinfo=JST)  # inside the night window (00:00-08:00 JST)
FAST = EpisodeTiming(poll_sec=0.02, settle_sec=0.05, stop_grace_sec=1.0)
NIGHT = NightWindow(time(0), time(8), "Asia/Tokyo")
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
CATALOG = {
    "models": [
        {
            "slug": "gpt-6.1-sol",
            "tool_mode": "code_mode_only",
            "apply_patch_tool_type": "freeform",
            "experimental_supported_tools": ["tool_a"],
            "supports_search_tool": True,
            "multi_agent_version": "v2",
        }
    ]
}
# the readings in tests/fixtures/claude_stream/quota_probe.jsonl
PROBE_FIVE_HOUR = RateLimit("five_hour", 25.0, datetime.fromtimestamp(1793750400, UTC))
PROBE_SEVEN_DAY = RateLimit("seven_day", 10.0, datetime.fromtimestamp(1794268800, UTC))


def run(scenario):
    """Run one async scenario, with a limit so that a hang fails the test instead of the suite."""
    return asyncio.run(asyncio.wait_for(scenario, timeout=60))


# --- the scenario's actions (tests/fakes/fake_cli.py) ----------------------------------------


def init(session: str = SESSION, **fields) -> dict:
    return {"init": {"session_id": session, **fields}}


def call(call_id: str, *commands: str, **fields) -> dict:
    return {"call": {"id": call_id, "commands": list(commands), **fields}}


SUBMITTING = [[init(), call("c1", "echo hi"), call("c2", SUBMIT)]]
CODEX_SUBMITTING = [[init(THREAD), call("r1", "echo hi"), call("r2", SUBMIT)]]


# --- stand-ins ---------------------------------------------------------------------------------


class FakeClock:
    """The agent's clock. Time moves only when `advance` is called; a sleep moves it."""

    def __init__(self, start: datetime = T0) -> None:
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

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.advance(seconds)
        await asyncio.sleep(0)


class LocalContainer:
    """The task container, played by a bash here, as Harbor's docker `exec` runs `bash -c`.

    `answers` maps the start of a command to the ExecResult (or exception) to give instead.
    """

    def __init__(self, cwd: Path, answers: dict[str, Any] | None = None, name: str = "hello"):
        self.environment_name = name
        self.cwd = cwd
        self.answers = answers or {}
        self.commands: list[str] = []

    async def exec(self, command, cwd=None, env=None, timeout_sec=None, user=None):
        self.commands.append(command)
        for start, answer in self.answers.items():
            if command.startswith(start):
                if isinstance(answer, BaseException):
                    raise answer
                return answer
        process = await asyncio.create_subprocess_exec(
            "bash",
            "-c",
            command,
            cwd=cwd or self.cwd,
            env={**os.environ, **(env or {})},
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        stdout, _ = await process.communicate()
        code = process.returncode
        assert code is not None
        text = stdout.decode("utf-8", errors="replace")
        return ExecResult(stdout=text or None, return_code=128 - code if code < 0 else code)


@dataclass
class World:
    """A configuration, a data root and the fake binaries, all under the test's directories."""

    config_dir: Path
    data: Path
    scratch: Path
    bin: Path
    logs_dir: Path
    container: Path
    clock: FakeClock = field(default_factory=FakeClock)

    @property
    def paths(self) -> DataPaths:
        return DataPaths(self.data)

    @property
    def ledger(self) -> Ledger:
        return Ledger(self.data)

    def launches(self) -> list[dict]:
        path = self.bin / "launches.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def episode_launches(self) -> list[dict]:
        return [
            entry
            for entry in self.launches()
            if entry["cli"] == "codex" or "--mcp-config" in entry["args"]
        ]

    def agent_log(self, event: str | None = None) -> list[dict]:
        path = self.logs_dir / "agent.jsonl"
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        return [r for r in records if event is None or r["event"] == event]

    def agent(self, condition: str = CLAUDE.id, **hooks: Any) -> SubscriptionMiniAgent:
        return SubscriptionMiniAgent(
            logs_dir=self.logs_dir,
            condition=condition,
            config_dir=str(self.config_dir),
            scratch_root=str(self.scratch),
            hooks=AgentHooks(clock=hooks.pop("clock", self.clock), timing=FAST, **hooks),
        )


def make_world(
    tmp_path: Path,
    socket_path: Path,
    processes: list[list[dict]] = SUBMITTING,
    *,
    cli: str = "claude",
    run_toml: str = "",
) -> World:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    for name in ("conditions.toml", "tasks.toml", "prices.toml"):
        shutil.copy(CONFIG / name, config_dir / name)
    bin_dir = tmp_path / "bin"
    subprocess.run(
        [sys.executable, "-I", str(FAKE_BINARY), "install", str(bin_dir)],
        input=json.dumps({"cli": cli, "processes": processes}),
        text=True,
        check=True,
    )
    (bin_dir / "catalog.json").write_text(json.dumps(CATALOG), encoding="utf-8")
    data = tmp_path / "data"
    (config_dir / "run.toml").write_text(
        f'data_root = "{data}"\n'
        f'claude_binary = "{bin_dir / "claude"}"\n'
        f'codex_binary = "{bin_dir / "codex"}"\n' + run_toml,
        encoding="utf-8",
    )
    secrets = data / "secrets"
    secrets.mkdir(parents=True)
    (secrets / "claude_oauth_token").write_text(TOKEN + "\n", encoding="utf-8")
    logs_dir = data / "jobs" / "job-1" / "hello__abcdefg" / "agent"
    logs_dir.mkdir(parents=True)
    container = tmp_path / "container"
    container.mkdir()
    # the socket goes under the scratch root: it must be short (108 bytes), tmp_path may not be
    return World(config_dir, data, socket_path.parent / "s", bin_dir, logs_dir, container)


def write_home(world: World) -> None:
    """What `coding-eval run` writes once per Codex condition before Harbor starts."""
    catalog = world.data / "catalog.json"
    catalog.write_text(json.dumps(CATALOG), encoding="utf-8")
    write_codex_home(
        world.paths.codex_home,
        CODEX,
        mcp_python(),
        prompts=load_mini_prompts(HOME_TEMPLATE_VARS),
        base_catalog=catalog,
    )


async def trial(
    agent: SubscriptionMiniAgent, container: LocalContainer, context: AgentContext | None = None
) -> AgentContext:
    """One trial as Harbor runs it: setup, then run with a fresh context."""
    context = context if context is not None else AgentContext()
    await agent.setup(container)
    await agent.run(INSTRUCTION, container, context)
    return context


def play(world: World, condition: str = CLAUDE.id, **hooks: Any) -> AgentContext:
    container = LocalContainer(world.container)
    return run(trial(world.agent(condition, **hooks), container))


def all_text(*roots: Path) -> str:
    """Every file under the roots, read as text: what a log or a record could have leaked."""
    texts = []
    for root in roots:
        for path in root.rglob("*"):
            if path.is_file() and not path.is_socket():
                texts.append(path.read_bytes().decode("utf-8", errors="replace"))
    return "\n".join(texts)


# --- the agent as Harbor sees it -----------------------------------------------------------------


def test_agent_is_named_and_declares_the_skills_capability():
    assert SubscriptionMiniAgent.name() == "coding-eval-subscription-mini"
    assert SubscriptionMiniAgent.capabilities.skills is True  # R34: cumulative-layout-shift
    assert SubscriptionMiniAgent.capabilities.mcp_servers is False
    assert SubscriptionMiniAgent.import_path() == harbor_agent.AGENT_IMPORT_PATH


def test_agent_takes_harbors_constructor_arguments(tmp_path):
    agent = SubscriptionMiniAgent(
        logs_dir=tmp_path,
        model_name=None,
        condition="opus-5.5-high",
        skills_dir="/app/.agents/skills",
        extra_env={},
        logger=None,
    )
    assert agent.condition_id == "opus-5.5-high"
    assert agent.skills_dir == "/app/.agents/skills"
    assert agent.version() == "0.1.0"


def test_home_template_vars_give_the_system_prompt_of_any_container():
    # the runner writes the Codex home before any container exists: that is right only because
    # mini's system prompt takes no uname value
    other = {"system": "Darwin", "release": "9", "version": "#9", "machine": "arm64"}
    assert load_mini_prompts(HOME_TEMPLATE_VARS).system == load_mini_prompts(other).system


# --- setup ---------------------------------------------------------------------------------------


def test_setup_reads_unames_and_checks_the_tools(tmp_path, socket_path):
    world = make_world(tmp_path, socket_path)
    container = LocalContainer(world.container)
    agent = world.agent()
    run(agent.setup(container))
    uname = os.uname()
    assert agent.template_vars == {
        "system": uname.sysname,
        "release": uname.release,
        "version": uname.version,
        "machine": uname.machine,
    }
    assert agent.setup_problem is None
    assert any("command -v" in command for command in container.commands)


def test_a_missing_tool_ends_the_run_infra_error_without_starting_the_cli(tmp_path, socket_path):
    world = make_world(tmp_path, socket_path)
    answers = {"for tool in": ExecResult(stdout="timeout\n", return_code=0)}
    container = LocalContainer(world.container, answers)
    context = run(trial(world.agent(), container))
    [row] = world.ledger.runs()
    assert (row.outcome, row.reason) == ("pending", "infra_error")
    assert "timeout" in row.detail and "R55" in row.detail
    assert world.launches() == []  # neither a probe nor the CLI
    assert row.steps == 0 and row.harbor_job == "job-1"
    assert context.metadata["end"] == "infra_error"


def test_setup_that_cannot_run_uname_is_an_infra_error(tmp_path, socket_path):
    world = make_world(tmp_path, socket_path)
    answers = {"uname": RuntimeError("the container is gone")}
    run(trial(world.agent(), LocalContainer(world.container, answers)))
    [row] = world.ledger.runs()
    assert row.reason == "infra_error" and "the container is gone" in row.detail


def test_a_cancelled_setup_writes_its_run_row(tmp_path, socket_path):
    # Harbor cuts setup off at its limit (asyncio.wait_for): run is never called
    world = make_world(tmp_path, socket_path)

    class Hanging(LocalContainer):
        async def exec(self, command, **kwargs):
            await asyncio.sleep(3600)

    async def cut_off():
        await asyncio.wait_for(world.agent().setup(Hanging(world.container)), timeout=0.05)

    with pytest.raises(TimeoutError):
        run(cut_off())
    [row] = world.ledger.runs()
    assert row.reason == "infra_error" and "setup" in row.detail


def test_setup_records_what_harbor_did_with_the_skills_dir(tmp_path, socket_path):
    world = make_world(tmp_path, socket_path)
    skills = world.container / "skills"
    (skills / "lint").mkdir(parents=True)
    agent = SubscriptionMiniAgent(
        logs_dir=world.logs_dir,
        condition=CLAUDE.id,
        config_dir=str(world.config_dir),
        scratch_root=str(world.scratch),
        skills_dir=str(skills),
        hooks=AgentHooks(clock=world.clock, timing=FAST),
    )
    context = run(trial(agent, LocalContainer(world.container)))
    record = context.metadata["skills"]
    assert record["skills_dir"] == str(skills)
    assert record["entries"] == ["lint"]
    assert record["uploaded_by_harbor"] is False and record["shown_to_model"] is False


# --- a run ---------------------------------------------------------------------------------------


def test_a_claude_run_fills_the_context_and_writes_a_pending_run_row(tmp_path, socket_path):
    world = make_world(tmp_path, socket_path)
    context = play(world)
    [row] = world.ledger.runs()
    assert row.run_id == "job-1/hello__abcdefg"
    assert (row.condition_id, row.task, row.attempt) == (CLAUDE.id, "hello", 1)
    assert (row.outcome, row.reason, row.submitted, row.steps) == ("pending", "submitted", True, 2)
    assert row.cli_version == "claude" and row.harbor_job == "job-1"
    assert row.started <= row.ended
    # fake_cli's usage per call: 2 uncached, 1000 cache reads, 100 cache writes (1 h), 50 output
    calls = world.ledger.calls(row.run_id)
    assert len(calls) == 2
    assert context.n_input_tokens == 2 * (2 + 1000 + 100)
    assert context.n_cache_tokens == 2 * 1000
    assert context.n_output_tokens == 2 * 50
    price = price_on(load_prices(CONFIG / "prices.toml"), "claude-opus-5-5", T0.date())
    assert price.effective.isoformat() == "2026-11-03"  # T0 is 2026-11-03 in UTC
    assert context.cost_usd == pytest.approx(sum(cost_usd(c.usage, price) for c in calls))
    meta = context.metadata
    assert meta["end"] == "submitted" and meta["steps"] == 2 and meta["refusals"] == 0
    assert meta["model_ids"] == ["claude-opus-5-5"]
    assert meta["calls_without_usage"] == 0 and meta["calls_without_price"] == 0
    assert meta["totals_check"] == [None]  # the process was stopped before its result line
    assert meta["paused_sec"] == 0.0 and meta["detail"] is None


def test_the_claude_launch_is_the_production_one(tmp_path, socket_path):
    world = make_world(tmp_path, socket_path)
    play(world)
    [launch] = world.episode_launches()
    args = launch["args"]
    assert args[:2] == ["-p", "--setting-sources"]
    assert args[args.index("--model") + 1] == "claude-opus-5-5"
    assert args[args.index("--effort") + 1] == "high"
    assert "CLAUDE_CODE_OAUTH_TOKEN" in launch["env_names"]
    assert Path(launch["cwd"]).parent == world.scratch / "cwd"
    socket = Path(launch["socket"])
    assert socket.parent == world.scratch / "sock" and len(os.fsencode(socket)) < 108
    assert launch["mcp_server"]["command"] == str(mcp_python())
    assert launch["mcp_server"]["timeout"] == 691_200_000  # the 8-day hold (R19)
    # the run's own files are gone once it is over; the config directory keeps settings.json
    assert not any((world.scratch / "cwd").iterdir())
    assert (world.paths.claude_config / "settings.json").is_file()


def test_launch_logging_is_redacted_and_the_token_is_written_nowhere(tmp_path, socket_path):
    world = make_world(tmp_path, socket_path)
    play(world)
    episode_log = [
        json.loads(line)
        for line in (world.logs_dir / "episode.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    [launch] = [r["launch"] for r in episode_log if r["event"] == "launch"]
    assert launch["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "***"
    [probe] = [r["launch"] for r in world.agent_log("probe_launch")]
    assert probe["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "***"
    leaked = all_text(
        world.logs_dir,
        world.data / "ledger",
        world.data / "state",
        world.data / "cli-home",
        world.scratch,
        world.bin,
    )
    assert TOKEN not in leaked


def test_a_codex_run_uses_the_runners_home_and_its_rollout(tmp_path, socket_path):
    world = make_world(tmp_path, socket_path, CODEX_SUBMITTING, cli="codex")
    write_home(world)
    context = play(world, CODEX.id)
    [row] = world.ledger.runs()
    assert (row.reason, row.steps, row.condition_id) == ("submitted", 2, CODEX.id)
    calls = world.ledger.calls(row.run_id)
    assert context.n_input_tokens == sum(c.usage.prompt_tokens() for c in calls)
    assert context.cost_usd > 0
    [launch] = world.episode_launches()
    assert launch["args"][:2] == ["exec", "--json"]
    assert "CODEX_HOME" in launch["env_names"]
    assert world.agent_log("probe_launch") == []  # Codex is never probed
    rollouts = list(world.logs_dir.glob("rollout-*.jsonl"))
    assert len(rollouts) == 1  # the raw usage record, copied into the run's files (R52)


def test_attempts_are_counted_per_task_and_condition(tmp_path, socket_path):
    world = make_world(tmp_path, socket_path)
    play(world)
    second = world.data / "jobs" / "job-2" / "hello__bcdefgh" / "agent"
    second.mkdir(parents=True)
    world.logs_dir = second
    play(world)
    rows = world.ledger.runs()
    assert [(r.run_id, r.attempt) for r in rows] == [
        ("job-1/hello__abcdefg", 1),
        ("job-2/hello__bcdefgh", 2),
    ]


# --- errors --------------------------------------------------------------------------------------


def test_a_configuration_error_writes_a_row_stops_the_job_and_raises(tmp_path, socket_path):
    # no Codex home: the first launch cannot be built, and no trial could build one
    world = make_world(tmp_path, socket_path, CODEX_SUBMITTING, cli="codex")
    with pytest.raises(ConfigurationError, match="Codex home"):
        play(world, CODEX.id)
    [row] = world.ledger.runs()
    assert row.reason == "infra_error" and row.detail.startswith("configuration error:")
    stop = json.loads((world.data / "jobs" / "job-1" / STOP_FILE).read_text(encoding="utf-8"))
    assert stop["run_id"] == "job-1/hello__abcdefg" and "Codex home" in stop["error"]
    assert world.launches() == []


def test_a_missing_token_is_a_configuration_error(tmp_path, socket_path):
    world = make_world(tmp_path, socket_path)
    (world.data / "secrets" / "claude_oauth_token").unlink()
    with pytest.raises(ConfigurationError, match="token"):
        play(world)
    [row] = world.ledger.runs()
    assert row.reason == "infra_error"
    assert (world.data / "jobs" / "job-1" / STOP_FILE).exists()


def test_a_value_error_of_run_episode_is_a_configuration_error(tmp_path, socket_path, monkeypatch):
    # run_episode refuses a configuration that every trial would have (no rollout root, a bad
    # floor, an executor whose timeout is not mini's) with a ValueError before it starts
    world = make_world(tmp_path, socket_path)

    async def refusing(*args, **kwargs):
        raise ValueError("max_step_floor_pct must be finite and not negative, got nan")

    monkeypatch.setattr(harbor_agent, "run_episode", refusing)
    with pytest.raises(ConfigurationError, match="max_step_floor_pct"):
        play(world)
    [row] = world.ledger.runs()
    assert row.reason == "infra_error" and "max_step_floor_pct" in row.detail
    assert (world.data / "jobs" / "job-1" / STOP_FILE).exists()


def test_a_socket_that_cannot_open_is_the_trials_own_infra_error(
    tmp_path, socket_path, monkeypatch
):
    world = make_world(tmp_path, socket_path)

    async def no_socket(self):
        raise OSError(98, "Address already in use")

    monkeypatch.setattr(episode.BridgeServer, "start", no_socket)
    context = play(world)  # returns: Harbor grades the trial and the reconciliation reruns it
    [row] = world.ledger.runs()
    assert row.reason == "infra_error" and "Address already in use" in row.detail
    assert not (world.data / "jobs" / "job-1" / STOP_FILE).exists()
    assert context.metadata["end"] == "infra_error"


def test_a_cancelled_run_writes_its_row_and_goes_on_being_cancelled(tmp_path, socket_path):
    world = make_world(tmp_path, socket_path, [[init(), {"block": True}]])

    async def cut_off():
        container = LocalContainer(world.container)
        agent = world.agent()
        await agent.setup(container)
        task = asyncio.ensure_future(agent.run(INSTRUCTION, container, AgentContext()))
        for _ in range(500):
            if world.episode_launches():
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.2)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            return "cancelled"
        return "not cancelled"

    assert run(cut_off()) == "cancelled"
    [row] = world.ledger.runs()
    assert row.reason == "infra_error" and "cancelled" in row.detail


def test_preflight_names_the_problems_of_the_configuration(tmp_path, socket_path):
    world = make_world(tmp_path, socket_path)
    kwargs = {
        "condition": CLAUDE.id,
        "config_dir": str(world.config_dir),
        "scratch_root": str(world.scratch),
    }
    SubscriptionMiniAgent.preflight(kwargs, {})  # nothing wrong
    (world.bin / "claude").unlink()
    with pytest.raises(ValueError, match="pinned claude binary"):
        SubscriptionMiniAgent.preflight(kwargs, {})
    with pytest.raises(ValueError, match="unknown condition"):
        SubscriptionMiniAgent.preflight({**kwargs, "condition": "nope"}, {})


# --- admission (R36) -----------------------------------------------------------------------------


def weekly_state(world: World, provider: str, points: float, resets_at: datetime) -> None:
    path = world.paths.quota_state(provider)
    path.parent.mkdir(parents=True, exist_ok=True)
    state = {
        "version": 2,
        "provider": provider,
        "week_started_at": (resets_at - timedelta(days=7)).isoformat(),
        "week_resets_at": resets_at.isoformat(),
        "last_used_pct": 40.0,
        "points": points,
        "run_starts": [],
    }
    path.write_text(json.dumps(state), encoding="utf-8")


def test_admission_waits_for_the_weekly_cap_and_then_runs(tmp_path, socket_path):
    world = make_world(tmp_path, socket_path)
    reset = T0 + timedelta(hours=2)
    weekly_state(world, "anthropic", 25.0, reset)  # the cap is reached until the week resets
    probes = []

    async def probe(trigger):
        probes.append((trigger, world.clock.now()))
        return ProbeOutcome((), {"error": "no reading"})

    context = play(world, probe=probe)
    [row] = world.ledger.runs()
    assert row.reason == "submitted"  # the trial waited; it did not fail
    assert world.clock.now() >= reset
    admission = context.metadata["admission"]
    assert admission["waited_sec"] == pytest.approx((reset - T0).total_seconds())
    assert any("weekly cap reached" in hold for hold in admission["holds"])
    # the hold waited for a reset instant: once it passed, the readings were refreshed (R44a)
    assert [trigger for trigger, _ in probes] == ["night_start", "reset_passed"]
    assert probes[1][1] == reset


def test_admission_holds_codex_at_its_run_cap(tmp_path, socket_path):
    world = make_world(
        tmp_path, socket_path, CODEX_SUBMITTING, cli="codex", run_toml="codex_weekly_run_cap = 1\n"
    )
    write_home(world)
    budget = QuotaBudget(world.paths.quota_state("openai"), "openai", 25.0, 1)
    earlier = T0 - timedelta(days=6)
    budget.note_run_started(earlier)
    context = play(world, CODEX.id)
    [row] = world.ledger.runs()
    assert row.reason == "submitted"
    assert world.clock.now() >= earlier + timedelta(days=7)
    assert any("run cap" in hold for hold in context.metadata["admission"]["holds"])


# --- the probe cadence (R44a), with a fake probe -------------------------------------------------


@dataclass
class Admitting:
    """An Admission on its own: the real gate and budgets, a fake clock and a fake probe.

    The probe gives `readings`; with `later` set, the probes after the first give those instead.
    """

    tmp_path: Path
    clock: FakeClock = field(default_factory=FakeClock)
    readings: tuple[RateLimit, ...] = (PROBE_FIVE_HOUR, PROBE_SEVEN_DAY)
    later: tuple[RateLimit, ...] | None = None
    probes: list[tuple[str, datetime]] = field(default_factory=list)
    provider: str = "anthropic"
    with_probe: bool = True

    def __post_init__(self) -> None:
        self.paths = DataPaths(self.tmp_path / "data")
        self.state = ProbeStateFile(self.paths.probe_state(self.provider))

    async def probe(self, trigger: str) -> ProbeOutcome:
        readings = self.readings if not self.probes or self.later is None else self.later
        self.probes.append((trigger, self.clock.now()))
        return ProbeOutcome(readings, {"usage": {"input_tokens": 380}})

    def admission(self) -> Admission:
        settings = RunSettings(data_root=self.paths.root)
        path = self.paths.quota_state(self.provider)
        gate = Gate(NIGHT, QuotaBudget(path, self.provider, 25.0, None))
        return Admission(
            gate=gate,
            budget=QuotaBudget(path, self.provider, 25.0, None),
            probes=self.state,
            probe=self.probe if self.with_probe else None,
            probe_lock=self.paths.probe_lock(self.provider),
            ledger=Ledger(self.paths.root),
            settings=settings,
            clock=self.clock,
        )

    def admit(self):
        return run(self.admission().admit())

    def triggers(self) -> list[str]:
        return [trigger for trigger, _ in self.probes]


def test_the_first_admission_of_a_night_probes_and_feeds_the_budget(tmp_path):
    a = Admitting(tmp_path)
    result = a.admit()
    assert a.triggers() == ["night_start"] and result.probes == ("night_start",)
    budget = QuotaBudget(a.paths.quota_state("anthropic"), "anthropic", 25.0, None)
    assert budget.points_used_this_week() == 0.0  # the first reading of a week is the baseline
    state = json.loads(a.paths.quota_state("anthropic").read_text(encoding="utf-8"))
    assert state["last_used_pct"] == 10.0
    [record] = [
        json.loads(line)
        for line in (a.paths.root / "ledger" / "probes.jsonl").read_text().splitlines()
    ]
    assert record["trigger"] == "night_start" and record["provider"] == "anthropic"
    assert record["usage"] == {"input_tokens": 380}  # its usage is the probe's, in no run
    assert not (a.paths.root / "ledger" / "calls.jsonl").exists()
    probe_state = a.state.read()
    assert probe_state.last_probe_at == T0 and probe_state.last_reading_at == T0
    assert probe_state.five_hour == PROBE_FIVE_HOUR


def test_a_second_admission_soon_after_does_not_probe_again(tmp_path):
    a = Admitting(tmp_path)
    a.admit()
    a.clock.advance(600)
    a.admit()
    assert a.triggers() == ["night_start"]


def test_an_admission_after_30_minutes_without_a_claude_process_probes(tmp_path):
    a = Admitting(tmp_path)
    a.admit()
    a.clock.advance(29 * 60)
    a.admit()
    assert a.triggers() == ["night_start"]
    a.clock.advance(2 * 60)
    a.admit()
    assert a.triggers() == ["night_start", "no_claude_process"]


def test_a_running_claude_process_keeps_the_probe_away(tmp_path):
    a = Admitting(tmp_path)
    a.admit()
    a.clock.advance(50 * 60)
    a.state.note(alive_at=a.clock.now())  # what an episode's heartbeat writes
    a.clock.advance(60)
    a.admit()
    assert a.triggers() == ["night_start"]


def test_the_next_night_probes_again(tmp_path):
    a = Admitting(tmp_path)
    a.admit()
    a.clock.advance(23 * 3600)  # 00:00 the next night
    a.state.note(alive_at=a.clock.now())
    a.admit()
    assert a.triggers() == ["night_start", "night_start"]


def test_no_probe_outside_the_night_window(tmp_path):
    a = Admitting(tmp_path, clock=FakeClock(datetime(2026, 11, 4, 15, 0, tzinfo=JST)))
    result = a.admit()
    # the admission waited for the window to open, and probed only then
    assert a.triggers() == ["night_start"]
    assert a.probes[0][1] == datetime(2026, 11, 5, 0, 0, tzinfo=JST)
    assert any("night window" in hold for hold in result.holds)


def test_a_failed_probe_is_not_repeated_within_five_minutes(tmp_path):
    a = Admitting(tmp_path, readings=())
    a.admit()
    a.clock.advance(60)
    a.admit()
    assert a.triggers() == ["night_start"]
    a.clock.advance(5 * 60)
    a.admit()
    assert a.triggers() == ["night_start", "night_start"]
    assert a.state.read().last_probe_ok is False


def test_a_hold_on_the_five_hour_window_probes_once_its_reset_has_passed(tmp_path):
    reset = T0 + timedelta(hours=1)
    high = RateLimit("five_hour", 99.5, reset)
    fresh = RateLimit("five_hour", 3.0, reset + timedelta(hours=5))
    a = Admitting(tmp_path, readings=(high, PROBE_SEVEN_DAY), later=(fresh, PROBE_SEVEN_DAY))
    result = a.admit()
    # the probe of the night found the window about to run out: the admission waited for its
    # reset, and then took a fresh reading before it let the run start (R44a)
    assert result.probes == ("night_start", "reset_passed")
    assert any("five-hour window" in hold for hold in result.holds)
    assert a.probes[1][1] == reset and a.clock.now() == reset
    assert a.state.read().five_hour == fresh


def test_codex_admissions_never_probe(tmp_path):
    a = Admitting(tmp_path, provider="openai", with_probe=False)
    a.admit()
    assert a.probes == []


def test_concurrent_admissions_probe_once(tmp_path):
    a = Admitting(tmp_path)
    first, second = a.admission(), a.admission()

    async def both():
        return await asyncio.gather(first.admit(), second.admit())

    results = run(both())
    assert a.triggers() == ["night_start"]
    assert sorted(len(r.probes) for r in results) == [0, 1]


def test_the_agents_probe_runs_the_pinned_binary_and_reads_its_quota(tmp_path, socket_path):
    world = make_world(tmp_path, socket_path)
    play(world)  # the first admission of the night probes, with the production launch
    probes = [e for e in world.launches() if "--mcp-config" not in e["args"]]
    [probe] = probes
    assert probe["args"][probe["args"].index("--model") + 1] == "claude-haiku-5-5"
    assert probe["stdin"] == "Reply with OK."
    [record] = [
        json.loads(line)
        for line in (world.data / "ledger" / "probes.jsonl").read_text().splitlines()
    ]
    assert record["trigger"] == "night_start" and record["returncode"] == 0
    assert record["usage"]["input_tokens"] == 3
    assert record["readings"] == [
        {"window": "five_hour", "used_pct": 25.0, "resets_at": "2026-11-04T00:00:00+00:00"},
        {"window": "seven_day", "used_pct": 10.0, "resets_at": "2026-11-10T00:00:00+00:00"},
    ]
    assert (world.logs_dir / "probe-1.stdout.jsonl").exists()
    state = json.loads(world.paths.quota_state("anthropic").read_text(encoding="utf-8"))
    assert state["last_used_pct"] == 10.0
    # the episode's process was alive: the heartbeat's record says so
    assert ProbeStateFile(world.paths.probe_state("anthropic")).read().last_alive_at == T0


def test_load_agent_config_names_the_file_that_is_wrong(tmp_path):
    shutil.copytree(CONFIG, tmp_path / "config")
    (tmp_path / "config" / "run.toml").write_text("concurrency = [", encoding="utf-8")
    with pytest.raises(ConfigurationError, match=r"run\.toml"):
        load_agent_config(tmp_path / "config")
