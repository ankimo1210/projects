"""A stand-in for `harbor run`, for the tests of `coding-eval run` (tests/test_cli.py).

    python -I fake_harbor.py <plan.json> run <the argv of harbor run>

It appends its argv to `harbor-calls.jsonl` next to the plan, and then leaves what a Harbor job
of the agent leaves (docs/interfaces.md section 3): `<-o>/<--job-name>/config.json` with the agent
of the `-c` file and the `--ak` kwargs, and one trial directory per `-i` task with its
result.json. For each trial it also appends the RunRow the agent would have written to the ledger
(`ledger` in the plan). It imports nothing from coding_eval.

The plan: {"ledger": "<path of runs.jsonl>", "trials": {"<task>": {"reward": <float or null>,
"end": <the RunRow's reason, or null for no RunRow>, "exception": <type or null>}}, "stop": <text
or null>, "exit": <exit code>}. A task the plan does not name gets reward 1 and end "submitted".
With "stop", it writes the agent's stop file into the job directory and waits for SIGTERM, as a
job whose agent met a configuration error does until `coding-eval run` stops it.
"""

import json
import signal
import sys
import time
from datetime import UTC, datetime
from pathlib import Path


def option(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def options(argv: list[str], name: str) -> list[str]:
    return [argv[i + 1] for i, arg in enumerate(argv) if arg == name]


def main() -> None:
    plan_path = Path(sys.argv[1])
    argv = sys.argv[2:]
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    with (plan_path.parent / "harbor-calls.jsonl").open("a", encoding="utf-8") as calls:
        calls.write(json.dumps(argv) + "\n")
    job_config = json.loads(Path(option(argv, "-c")).read_text(encoding="utf-8"))
    kwargs = dict(item.split("=", 1) for item in options(argv, "--ak"))
    agents = [
        {**agent, "kwargs": {**agent.get("kwargs", {}), **kwargs}} for agent in job_config["agents"]
    ]
    job_name = option(argv, "--job-name")
    job = Path(option(argv, "-o")) / job_name
    job.mkdir(parents=True)
    (job / "config.json").write_text(json.dumps({"job_name": job_name, "agents": agents}))
    if plan.get("stop"):
        stop = {"run_id": f"{job_name}/x", "error": plan["stop"]}
        (job / "coding-eval.stop.json").write_text(json.dumps(stop), encoding="utf-8")
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
        time.sleep(60)
        sys.exit(0)
    now = datetime.now(UTC).isoformat()
    for n, task in enumerate(options(argv, "-i")):
        trial_name = f"{task}__run{n:03d}"
        trial = job / trial_name
        trial.mkdir()
        spec = plan.get("trials", {}).get(task, {"reward": 1.0, "end": "submitted"})
        reward, exception = spec.get("reward"), spec.get("exception")
        result = {
            "task_name": f"terminal-bench/{task}",
            "trial_name": trial_name,
            "started_at": now,
            "verifier_result": None if reward is None else {"rewards": {"reward": reward}},
            "exception_info": None if exception is None else {"exception_type": exception},
        }
        (trial / "result.json").write_text(json.dumps(result), encoding="utf-8")
        if spec.get("end") is not None:
            row = {
                "run_id": f"{job_name}/{trial_name}",
                "condition_id": kwargs["condition"],
                "task": task,
                "attempt": 1,
                "outcome": "pending",
                "reason": spec["end"],
                "steps": 3,
                "active_sec": 1.0,
                "paused_sec": 0.0,
                "refusals": 0,
                "submitted": spec["end"] == "submitted",
                "started": now,
                "ended": now,
                "cli_version": "claude-2.1.317",
                "harbor_job": job_name,
                "detail": None,
            }
            ledger = Path(plan["ledger"])
            ledger.parent.mkdir(parents=True, exist_ok=True)
            with ledger.open("a", encoding="utf-8") as file:
                file.write(json.dumps(row) + "\n")
    sys.exit(plan.get("exit", 0))


if __name__ == "__main__":
    main()
