"""Tests for `coding-eval run` and `coding-eval status` (coding_eval.cli), without Harbor or Docker.

Harbor is tests/fakes/fake_harbor.py: it records how it was called and leaves the job outputs and
the RunRows a job of the agent would leave. The configuration, the data root, the pinned TB4 copy
and the pinned binaries are made under the test's directory. tests/test_harbor_agent_docker.py
runs the command with the real Harbor.
"""

import fcntl
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from coding_eval import cli
from coding_eval.cli_codex import check_codex_home
from coding_eval.config import load_conditions
from coding_eval.events import RateLimit
from coding_eval.gate import QuotaBudget
from coding_eval.harbor_agent import (
    AGENT_IMPORT_PATH,
    HOME_TEMPLATE_VARS,
    DataPaths,
    ProbeState,
    ProbeStateFile,
    mcp_python,
)
from coding_eval.ledger import Ledger, RunRow
from coding_eval.mini_prompts import load_mini_prompts

HERE = Path(__file__).parent
CONFIG = HERE.parent / "config"
FAKE_HARBOR = HERE / "fakes" / "fake_harbor.py"
FAKE_BINARY = HERE / "fakes" / "fake_binary.py"
COND = "opus-5.5-high"
CODEX_COND = "gpt-6.1-sol-high"
COMMIT = "452bf305c6daa62fc59061d22133a7cbc7c1572e"
TASKS = ["task-a", "task-b", "task-c", "task-d", "task-e"]
JST = ZoneInfo("Asia/Tokyo")
CATALOG = {"models": [{"slug": "gpt-6.1-sol", "tool_mode": "code_mode_only"}]}


class Setup:
    """A configuration directory, a data root with the pinned TB4 copy, and the fake Harbor."""

    def __init__(self, tmp_path: Path, scratch: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.tmp = tmp_path
        self.scratch = scratch  # short: a socket goes under it (108 bytes)
        self.config = tmp_path / "config"
        self.config.mkdir()
        shutil.copy(CONFIG / "conditions.toml", self.config / "conditions.toml")
        shutil.copy(CONFIG / "prices.toml", self.config / "prices.toml")
        names = ", ".join(f'"{task}"' for task in TASKS)
        (self.config / "tasks.toml").write_text(
            f'dataset = "terminal-bench/terminal-bench"\nversion = "4.0.0"\n'
            f'commit = "{COMMIT}"\ntasks = [{names}]\n',
            encoding="utf-8",
        )
        self.data = tmp_path / "data"
        self.bin = tmp_path / "bin"
        subprocess.run(
            [sys.executable, "-I", str(FAKE_BINARY), "install", str(self.bin)],
            input=json.dumps({"cli": "codex", "processes": []}),
            text=True,
            check=True,
        )
        (self.bin / "catalog.json").write_text(json.dumps(CATALOG), encoding="utf-8")
        (self.config / "run.toml").write_text(
            f'data_root = "{self.data}"\n'
            f'claude_binary = "{self.bin / "claude"}"\n'
            f'codex_binary = "{self.bin / "codex"}"\n',
            encoding="utf-8",
        )
        (self.data / "secrets").mkdir(parents=True)
        (self.data / "secrets" / "claude_oauth_token").write_text("tok-123\n", encoding="utf-8")
        repo = self.data / "tb4-v4.0.0"
        for task in TASKS:
            (repo / "tasks" / task).mkdir(parents=True)
            (repo / "tasks" / task / "task.toml").write_text('schema_version = "1.1"\n')
        (repo / ".git").mkdir()
        (repo / ".git" / "HEAD").write_text(COMMIT + "\n", encoding="utf-8")
        self.plan_path = tmp_path / "plan.json"
        self.write_plan({})
        harbor = tmp_path / "harbor"
        harbor.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" -I "{FAKE_HARBOR}" "{self.plan_path}" "$@"\n'
        )
        harbor.chmod(0o755)
        monkeypatch.setattr(cli, "HARBOR", harbor)

    @property
    def paths(self) -> DataPaths:
        return DataPaths(self.data)

    def write_plan(self, trials: dict, **more) -> None:
        plan = {"ledger": str(self.data / "ledger" / "runs.jsonl"), "trials": trials, **more}
        self.plan_path.write_text(json.dumps(plan), encoding="utf-8")

    def main(self, *args: str) -> int:
        return cli.main(["--config-dir", str(self.config), *args])

    def run(self, *args: str) -> int:
        return self.main("run", "--scratch-root", str(self.scratch), *args)

    def harbor_calls(self) -> list[list[str]]:
        path = self.tmp / "harbor-calls.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def earlier_job(self, name: str, trials: dict[str, tuple[float | None, str | None]]) -> None:
        """A finished job of this condition: per task, (reward, the RunRow's reason)."""
        job = self.data / "jobs" / name
        job.mkdir(parents=True)
        agent = {"name": AGENT_IMPORT_PATH, "kwargs": {"condition": COND}}
        (job / "config.json").write_text(json.dumps({"job_name": name, "agents": [agent]}))
        ledger = Ledger(self.data)
        for n, (task, (reward, end)) in enumerate(trials.items()):
            for k, (r, e) in enumerate(
                [(reward, end)] if end != "x3" else [(0.0, "cli_error")] * 3
            ):
                trial = job / f"{task}__old{n}{k}"
                trial.mkdir()
                started = datetime(2026, 11, 3, 16, 0, tzinfo=UTC) + timedelta(minutes=n * 10 + k)
                result = {
                    "task_name": f"terminal-bench/{task}",
                    "started_at": started.isoformat(),
                    "verifier_result": None if r is None else {"rewards": {"reward": r}},
                    "exception_info": None,
                }
                (trial / "result.json").write_text(json.dumps(result))
                ledger.append_run(row(f"{name}/{trial.name}", task, e, started))


def row(run_id: str, task: str, reason: str, started: datetime, condition: str = COND) -> RunRow:
    return RunRow(
        run_id=run_id,
        condition_id=condition,
        task=task,
        attempt=1,
        outcome="pending",
        reason=reason,
        steps=3,
        active_sec=1.0,
        paused_sec=0.0,
        refusals=0,
        submitted=reason == "submitted",
        started=started,
        ended=started,
        cli_version="claude-2.1.317",
        harbor_job=run_id.split("/")[0],
    )


@pytest.fixture
def setup(tmp_path, socket_path, monkeypatch):
    return Setup(tmp_path, socket_path.parent / "s", monkeypatch)


def today() -> str:
    return datetime.now(JST).date().isoformat()


# --- run ----------------------------------------------------------------------------------------


def test_run_skips_finished_and_retries_invalid(setup, capsys):
    # Review Focus 1: what is run again is decided from the job outputs and the ledger
    setup.earlier_job(
        f"{COND}-2026-11-03",
        {
            "task-a": (1.0, "submitted"),  # passed: decided
            "task-b": (0.0, "step_limit"),  # failed: decided
            "task-c": (0.0, "cli_error"),  # invalid once: run again
            "task-e": (None, "x3"),  # invalid three times: past the 2 restarts, excluded
        },
    )
    setup.write_plan(
        {
            "task-c": {"reward": 1.0, "end": "submitted"},
            "task-d": {"reward": 0.0, "end": "time_limit"},
        }
    )
    assert setup.run("--condition", COND) == 0
    [argv] = setup.harbor_calls()
    assert argv[0] == "run"
    assert [argv[i + 1] for i, a in enumerate(argv) if a == "-i"] == ["task-c", "task-d"]
    assert argv[argv.index("-p") + 1] == str(setup.data / "tb4-v4.0.0" / "tasks")
    assert argv[argv.index("--env") + 1] == "docker"
    assert argv[argv.index("--n-concurrent") + 1] == "2"
    assert argv[argv.index("-k") + 1] == "1"
    assert argv[argv.index("-o") + 1] == str(setup.data / "jobs")
    assert argv[argv.index("--job-name") + 1] == f"{COND}-{today()}"
    kwargs = [argv[i + 1] for i, a in enumerate(argv) if a == "--ak"]
    assert f"condition={COND}" in kwargs and f"config_dir={setup.config}" in kwargs
    job_config = json.loads(Path(argv[argv.index("-c") + 1]).read_text(encoding="utf-8"))
    [agent] = job_config["agents"]
    assert agent["import_path"] == AGENT_IMPORT_PATH
    assert agent["override_timeout_sec"] == 30 * 24 * 3600  # R54: holds count against it
    out = capsys.readouterr().out
    assert "task-e" in out and "excluded" in out
    # after the job: every pair but the excluded one is decided, and nothing is left to run
    assert setup.run("--condition", COND) == 0
    assert len(setup.harbor_calls()) == 1
    assert "nothing to run" in capsys.readouterr().out


def test_a_second_job_on_the_same_day_gets_a_name_of_its_own(setup):
    setup.write_plan({"task-a": {"reward": None, "end": "cli_error"}})
    assert setup.run("--condition", COND, "--tasks", "task-a") == 0
    assert setup.run("--condition", COND, "--tasks", "task-a") == 0
    names = [argv[argv.index("--job-name") + 1] for argv in setup.harbor_calls()]
    assert names == [f"{COND}-{today()}", f"{COND}-{today()}-2"]


def test_tasks_restricts_the_run_and_unknown_tasks_are_refused(setup, capsys):
    assert setup.run("--condition", COND, "--tasks", "task-d, task-b") == 0
    [argv] = setup.harbor_calls()
    assert [argv[i + 1] for i, a in enumerate(argv) if a == "-i"] == ["task-b", "task-d"]
    assert setup.run("--condition", COND, "--tasks", "task-z") == 2
    assert "task-z" in capsys.readouterr().err


def test_an_unknown_condition_is_refused(setup, capsys):
    assert setup.run("--condition", "nope") == 2
    assert "unknown condition" in capsys.readouterr().err
    assert setup.harbor_calls() == []


def test_the_pilot_runs_its_tasks_once_in_a_job_of_its_own(setup):
    setup.earlier_job(f"{COND}-2026-11-03", {"task-a": (1.0, "submitted")})
    assert setup.run("--condition", COND, "--pilot") == 0
    [argv] = setup.harbor_calls()
    # the first two tasks, decided or not: the pilot is a wiring check, not the measurement
    assert [argv[i + 1] for i, a in enumerate(argv) if a == "-i"] == ["task-a", "task-b"]
    assert argv[argv.index("--job-name") + 1] == f"pilot-{COND}-{today()}"
    assert argv[argv.index("-k") + 1] == "1"
    # the pilot's trials are not part of the measurement's reconciliation
    assert setup.run("--condition", COND, "--tasks", "task-b") == 0
    second = setup.harbor_calls()[1]
    assert [second[i + 1] for i, a in enumerate(second) if a == "-i"] == ["task-b"]
    assert second[second.index("--job-name") + 1] == f"{COND}-{today()}"


def test_a_stop_file_ends_harbor_and_the_run_fails_with_its_message(setup, capsys):
    setup.write_plan({}, stop="the Codex home is not the isolated one")
    assert setup.run("--condition", COND, "--tasks", "task-a") == 1
    err = capsys.readouterr().err
    assert "the Codex home is not the isolated one" in err


def test_a_failing_harbor_fails_the_run(setup, capsys):
    setup.write_plan({}, exit=3)
    assert setup.run("--condition", COND, "--tasks", "task-a") == 3
    assert "harbor" in capsys.readouterr().err


def test_configuration_problems_stop_the_run_before_harbor(setup, capsys):
    (setup.data / "secrets" / "claude_oauth_token").unlink()
    assert setup.run("--condition", COND) == 1
    assert "token" in capsys.readouterr().err
    assert setup.harbor_calls() == []


def test_the_tb4_copy_must_be_at_the_pinned_commit(setup, capsys):
    head = setup.data / "tb4-v4.0.0" / ".git" / "HEAD"
    head.write_text("0" * 40 + "\n")
    assert setup.run("--condition", COND) == 1
    assert COMMIT[:12] in capsys.readouterr().err
    head.write_text("ref: refs/tags/v4.0.0\n")
    (head.parent / "packed-refs").write_text(f"# pack-refs\n{COMMIT} refs/tags/v4.0.0\n")
    assert setup.run("--condition", COND) == 0


def test_one_run_of_a_condition_at_a_time(setup, capsys):
    lock = setup.paths.state / f"run-{COND}.lock"
    lock.parent.mkdir(parents=True)
    with lock.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        assert setup.run("--condition", COND) == 1
    assert "already" in capsys.readouterr().err
    assert setup.harbor_calls() == []


def test_a_codex_run_writes_the_home_from_the_live_catalog_then_runs_the_preflight(
    setup, monkeypatch
):
    seen = []

    def preflight(cond):
        seen.append(cond.id)
        return []

    monkeypatch.setattr(cli, "preflight", preflight)
    assert setup.run("--condition", CODEX_COND, "--tasks", "task-a") == 0
    cond = load_conditions(setup.config / "conditions.toml")[CODEX_COND]
    check_codex_home(
        setup.paths.codex_home, cond, mcp_python(), load_mini_prompts(HOME_TEMPLATE_VARS)
    )
    assert seen == [CODEX_COND]
    launches = [
        json.loads(line) for line in (setup.bin / "launches.jsonl").read_text().splitlines()
    ]
    assert [entry["args"] for entry in launches] == [["debug", "models"]]
    assert "CODEX_HOME" in launches[0]["env_names"]
    assert len(setup.harbor_calls()) == 1


def test_a_preflight_problem_stops_the_run(setup, monkeypatch, capsys):
    monkeypatch.setattr(cli, "preflight", lambda cond: ["the instance prompt leaks"])
    assert setup.run("--condition", COND) == 1
    assert "the instance prompt leaks" in capsys.readouterr().err
    assert setup.harbor_calls() == []


def test_the_preflight_hook_finds_nothing_until_task_12_fills_it():
    cond = load_conditions(CONFIG / "conditions.toml")[COND]
    assert cli.preflight(cond) == []


# --- status ---------------------------------------------------------------------------------------


def test_status_shows_points_holds_probes_and_what_is_left(setup, capsys):
    setup.earlier_job(f"{COND}-2026-11-03", {"task-a": (1.0, "submitted"), "task-e": (None, "x3")})
    budget = QuotaBudget(setup.paths.quota_state("anthropic"), "anthropic", 25.0, None)
    now = datetime.now(UTC)
    resets = now + timedelta(days=3)
    budget.observe(RateLimit("seven_day", 10.0, resets), now - timedelta(hours=2), False, 1.0)
    budget.observe(RateLimit("seven_day", 36.0, resets), now - timedelta(hours=1), False, 1.0)
    probes = ProbeStateFile(setup.paths.probe_state("anthropic"))
    probed = now - timedelta(minutes=30)
    probes.change(lambda s: ProbeState(last_probe_at=probed, last_probe_ok=True))
    assert setup.main("status") == 0
    out = capsys.readouterr().out
    assert "anthropic" in out and "openai" in out
    assert "26.0 of 25.0 points" in out
    assert resets.astimezone(JST).isoformat(timespec="minutes") in out
    assert "weekly cap reached" in out  # the hold, and when it ends
    assert probed.astimezone(JST).isoformat(timespec="minutes") in out
    assert f"{COND}: 1 decided, 3 to run, 1 excluded" in out
    assert "task-e" in out
