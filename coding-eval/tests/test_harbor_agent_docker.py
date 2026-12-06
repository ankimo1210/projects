"""The Harbor agent through the real Harbor and Docker: the hello task, with a fake CLI.

`test_agent_solves_hello_task_with_fake_cli` runs only with CODING_EVAL_DOCKER set: it needs
Docker, builds two small images (debian:bookworm-slim) and takes a minute or two.

    cd coding-eval && CODING_EVAL_DOCKER=1 env -u VIRTUAL_ENV uv run --extra dev \
        pytest tests/test_harbor_agent_docker.py -q

It starts `coding-eval run` as a process, which starts the real `harbor run` on the task
tests/fixtures/tasks/hello (copied in as the pinned TB4 copy of a data root made for the test). The
pinned Claude binary is tests/fakes/fake_binary.py: it answers the quota probe from the recorded
fixture, and plays an episode that writes /app/hello.txt through the bridge, runs a command past
mini's 30 s limit, and submits. What only this test sees:

- Harbor builds the agent from the job file's import path and the `--ak` kwargs, and the agent's
  preflight passes;
- setup's uname and tool check run in a real container;
- harbor_executor's commands run in that container: the file the command wrote is collected as
  the task's artifact and the separate verifier gives reward 1;
- a command past the limit is killed inside the container and reported as mini reports a timeout
  (bridge._KILLED, exit status 137 from Docker, was not seen before this test);
- the RunRow, and a second `run` that finds the pair decided and starts no job.

The other test checks, without Docker, that the fixture is a task Harbor accepts.
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from coding_eval.ledger import Ledger
from coding_eval.mini_prompts import SUBMIT_SENTINEL, render_observation, render_timeout
from harbor.models.task.task import Task

HERE = Path(__file__).parent
CONFIG = HERE.parent / "config"
HELLO = HERE / "fixtures" / "tasks" / "hello"
FAKE_BINARY = HERE / "fakes" / "fake_binary.py"
COND = "opus-5.5-high"
COMMIT = "0123456789abcdef0123456789abcdef01234567"  # the test's "pinned" copy
SESSION = "00000000-0000-4000-8000-0000000000cc"
WRITE = "printf 'Hello, world!\\n' > /app/hello.txt"
TOO_LONG = "sleep 45"  # past mini's 30 s


def test_the_hello_fixture_is_a_task_harbor_accepts():
    assert Task.is_valid_dir(HELLO)
    task = Task(HELLO)
    assert task.short_name == "hello"
    assert task.config.artifacts == ["/app/hello.txt"]
    assert task.config.verifier.environment_mode == "separate"
    assert (HELLO / "tests" / "test.sh").stat().st_mode & 0o111  # the verifier runs it


@pytest.mark.skipif(not os.environ.get("CODING_EVAL_DOCKER"), reason="needs Docker")
def test_agent_solves_hello_task_with_fake_cli(tmp_path, socket_path):
    data = tmp_path / "data"
    config = tmp_path / "config"
    config.mkdir()
    for name in ("conditions.toml", "prices.toml"):
        shutil.copy(CONFIG / name, config / name)
    (config / "tasks.toml").write_text(
        'dataset = "coding-eval/hello"\nversion = "4.0.0"\n'
        f'commit = "{COMMIT}"\ntasks = ["hello"]\n',
        encoding="utf-8",
    )
    copy = data / "tb4-v4.0.0"
    shutil.copytree(HELLO, copy / "tasks" / "hello")
    (copy / ".git").mkdir()
    (copy / ".git" / "HEAD").write_text(COMMIT + "\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    scenario = {
        "cli": "claude",
        "processes": [
            [
                {"init": {"session_id": SESSION}},
                {"call": {"id": "msg_1", "commands": [WRITE]}},
                {"call": {"id": "msg_2", "commands": [TOO_LONG]}},
                {"call": {"id": "msg_3", "commands": [f"echo {SUBMIT_SENTINEL}"]}},
            ]
        ],
    }
    subprocess.run(
        [sys.executable, "-I", str(FAKE_BINARY), "install", str(bin_dir)],
        input=json.dumps(scenario),
        text=True,
        check=True,
    )
    # a night window around now, so that nothing is held
    now = datetime.now(ZoneInfo("Asia/Tokyo"))
    start, end = (now - timedelta(hours=1)).time(), (now + timedelta(hours=3)).time()
    (config / "run.toml").write_text(
        f'data_root = "{data}"\n'
        f'claude_binary = "{bin_dir / "claude"}"\n'
        f'codex_binary = "{bin_dir / "codex"}"\n'
        f"night_start = {start:%H:%M:%S}\nnight_end = {end:%H:%M:%S}\n",
        encoding="utf-8",
    )
    (data / "secrets").mkdir(parents=True)
    (data / "secrets" / "claude_oauth_token").write_text("fake-token-for-docker\n")
    scratch = socket_path.parent / "s"

    def coding_eval_run() -> subprocess.CompletedProcess:
        command = [sys.executable, "-m", "coding_eval.cli", "--config-dir", str(config), "run"]
        command += ["--condition", COND, "--scratch-root", str(scratch)]
        return subprocess.run(command, capture_output=True, text=True, timeout=1200, check=False)

    first = coding_eval_run()
    assert first.returncode == 0, first.stdout + first.stderr
    [job] = [p for p in (data / "jobs").iterdir() if p.is_dir()]
    [trial] = [p for p in job.iterdir() if p.is_dir()]
    result = json.loads((trial / "result.json").read_text(encoding="utf-8"))
    assert result["exception_info"] is None, result["exception_info"]
    assert result["verifier_result"]["rewards"]["reward"] == 1.0
    [row] = Ledger(data).runs()
    assert (row.outcome, row.reason, row.task) == ("pending", "submitted", "hello")
    assert row.run_id == f"{job.name}/{trial.name}" and row.steps == 3
    replies = [
        json.loads(line)
        for line in (bin_dir / "cli" / "process-0.replies.jsonl").read_text().splitlines()
    ]
    assert [r["command"] for r in replies] == [WRITE, TOO_LONG]
    assert replies[0]["text"] == render_observation(0, "")
    assert replies[1]["text"] == render_timeout(TOO_LONG, "")
    meta = result["agent_result"]["metadata"]
    assert meta["end"] == "submitted" and meta["template_vars"]["system"] == "Linux"
    assert result["agent_result"]["n_output_tokens"] == 3 * 50

    second = coding_eval_run()
    assert second.returncode == 0, second.stdout + second.stderr
    assert "nothing to run" in second.stdout
    assert [p for p in (data / "jobs").iterdir() if p.is_dir()] == [job]
