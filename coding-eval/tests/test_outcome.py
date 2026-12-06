"""Tests for coding_eval.outcome: how a run attempt counts, and which pairs are still to run.

The job outputs are written here in the shape Harbor 0.25.0 gives them (docs/interfaces.md section
3): a job directory with config.json (the JobConfig, defaults left out), one directory per trial
with result.json once the trial is over. The ledger rows are real `RunRow`s.
"""

import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from coding_eval.ledger import RunRow
from coding_eval.outcome import (
    AGENT_IMPORT_PATH,
    INVALID_ENDS,
    PILOT_PREFIX,
    REWARD_ENDS,
    classify,
    counts_toward_retry_limit,
    reconcile,
    reward_of,
)

COND = "opus-5.5-high"
OTHER = "gpt-6.1-sol-high"
T0 = datetime(2026, 11, 4, 0, 30, tzinfo=UTC)
TASKS = ("task-a", "task-b", "task-c", "task-d")


# --- classify ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "end,reward,infra,expected",
    [
        ("submitted", 1.0, None, ("pass", "submitted")),
        ("step_limit", 1.0, None, ("pass", "step_limit")),  # 合否は採点だけで決める
        ("step_limit", 0.0, None, ("fail", "step_limit")),
        ("refusal", 0.0, None, ("fail", "refusal")),
        ("cli_error", None, None, ("invalid", "cli_error")),
        ("model_mismatch", 0.0, None, ("invalid", "model_mismatch")),
        ("submitted", None, None, ("invalid", "verifier_error")),
        (None, None, "docker_error", ("invalid", "docker_error")),
        ("unknown_end", 0.0, None, ("fail", "unknown")),  # 判別できないものは失敗
        # the rows the notes add (R9, R50)
        ("infra_error", 1.0, None, ("invalid", "infra_error")),
        ("rate_limited", 0.0, None, ("invalid", "rate_limited")),
        ("resume_failed", 1.0, None, ("invalid", "resume_failed")),
        ("time_limit", None, None, ("invalid", "verifier_error")),
        ("time_limit", 1.0, None, ("pass", "time_limit")),
        ("gave_up", 0.0, None, ("fail", "gave_up")),
        ("context_overflow", 0.0, None, ("fail", "context_overflow")),
        ("refusal", None, None, ("invalid", "verifier_error")),
    ],
)
def test_classify(end, reward, infra, expected):
    assert classify(end, reward, infra) == expected


def test_an_exception_from_harbor_makes_any_run_invalid_whatever_the_reward():
    for end in sorted(REWARD_ENDS):
        assert classify(end, 1.0, "VerifierTimeoutError") == ("invalid", "VerifierTimeoutError")
    assert classify(None, 1.0, "SandboxBuildFailedError") == ("invalid", "SandboxBuildFailedError")


def test_an_end_that_says_the_run_broke_names_the_reason_before_harbors_exception():
    # the agent records infra_error and then raises: the end says why, not the exception's type
    assert classify("infra_error", None, "ConfigurationError") == ("invalid", "infra_error")
    assert classify("rate_limited", None, "AgentTimeoutError") == ("invalid", "rate_limited")


def test_the_tables_of_ends_cover_every_end_an_episode_can_have():
    from typing import get_args

    from coding_eval.episode import EpisodeEnd

    assert INVALID_ENDS | REWARD_ENDS == set(get_args(EpisodeEnd))
    assert not INVALID_ENDS & REWARD_ENDS


def test_without_a_run_row_or_an_exception_the_run_is_a_failure():
    assert classify(None, 1.0, None) == ("fail", "unknown")
    assert classify(None, None, None) == ("fail", "unknown")


@pytest.mark.parametrize("reward", [math.nan, math.inf, -math.inf])
def test_a_reward_that_is_not_a_finite_number_is_no_reward(reward):
    assert classify("submitted", reward, None) == ("invalid", "verifier_error")


def test_a_partial_reward_is_not_a_pass():
    # TB4 writes 1 only when every test passes (tests/test.sh of each task)
    assert classify("submitted", 0.5, None) == ("fail", "submitted")


def test_rate_limited_never_counts_toward_the_retry_limit():
    assert counts_toward_retry_limit("rate_limited") is False


@pytest.mark.parametrize(
    "reason",
    [
        "cli_error",
        "resume_failed",
        "model_mismatch",
        "infra_error",
        "verifier_error",
        "SandboxBuildFailedError",
        "ConfigurationError",
    ],
)
def test_every_other_invalid_reason_counts_toward_the_retry_limit(reason):
    assert counts_toward_retry_limit(reason) is True


@pytest.mark.parametrize(
    "result,expected",
    [
        (None, None),
        ({"rewards": None}, None),
        ({"rewards": {}}, None),
        ({"rewards": {"reward": 1.0}}, 1.0),
        ({"rewards": {"reward": 0}}, 0.0),
        ({"rewards": {"score": 1}}, 1.0),  # one reward under another name
        ({"rewards": {"a": 1.0, "b": 0.0}}, None),  # several, none named reward
        ({"rewards": {"reward": "1"}}, None),
        ({"rewards": {"reward": True}}, None),
    ],
)
def test_reward_of_a_verifier_result(result, expected):
    assert reward_of(result) == expected


# --- job outputs, as Harbor writes them --------------------------------------------------------


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def make_job(jobs: Path, name: str, condition: str = COND, agent: str = AGENT_IMPORT_PATH) -> Path:
    job = jobs / name
    entry = {"import_path": agent, "kwargs": {"condition": condition, "config_dir": "/x"}}
    write_json(job / "config.json", {"job_name": name, "jobs_dir": str(jobs), "agents": [entry]})
    return job


def make_trial(
    job: Path,
    task: str,
    n: int,
    *,
    reward: float | None = None,
    exception: str | None = None,
    finished: bool = True,
    started: datetime | None = None,
) -> str:
    """A trial directory; returns the run id the agent gives it ("<job>/<trial>")."""
    trial = f"{task}__{n:07d}"
    directory = job / trial
    write_json(directory / "config.json", {"trial_name": trial, "trials_dir": str(job)})
    if finished:
        moment = started or T0 + timedelta(hours=n)
        write_json(
            directory / "result.json",
            {
                "task_name": f"terminal-bench/{task}",
                "trial_name": trial,
                "started_at": moment.isoformat(),
                "verifier_result": None if reward is None else {"rewards": {"reward": reward}},
                "exception_info": None
                if exception is None
                else {"exception_type": exception, "exception_message": "boom"},
            },
        )
    return f"{job.name}/{trial}"


def run_row(run_id: str, task: str, reason: str | None, condition: str = COND, **changes) -> RunRow:
    fields = dict(
        run_id=run_id,
        condition_id=condition,
        task=task,
        attempt=1,
        outcome="pending",
        reason=reason,
        steps=3,
        active_sec=10.0,
        paused_sec=0.0,
        refusals=0,
        submitted=reason == "submitted",
        started=T0,
        ended=T0 + timedelta(minutes=5),
        cli_version="claude-2.1.317",
        harbor_job=run_id.split("/")[0],
    )
    fields.update(changes)
    return RunRow(**fields)


def pairs_by_task(reconciliation):
    return {pair.task: pair for pair in reconciliation.pairs}


# --- reconcile ---------------------------------------------------------------------------------


def test_decided_pairs_are_skipped_invalid_ones_rerun_and_unrun_ones_run(tmp_path):
    jobs = tmp_path / "jobs"
    job = make_job(jobs, f"{COND}-2026-11-04")
    runs = [
        run_row(make_trial(job, "task-a", 1, reward=1.0), "task-a", "submitted"),
        run_row(make_trial(job, "task-b", 2, reward=0.0), "task-b", "step_limit"),
        run_row(make_trial(job, "task-c", 3, reward=0.0), "task-c", "cli_error"),
    ]
    result = reconcile(COND, TASKS, jobs, runs, invalid_retry_limit=2)
    pairs = pairs_by_task(result)
    assert (pairs["task-a"].status, pairs["task-a"].outcome) == ("decided", "pass")
    assert (pairs["task-b"].status, pairs["task-b"].outcome) == ("decided", "fail")
    assert (pairs["task-c"].status, pairs["task-c"].counted_invalid) == ("to_run", 1)
    assert (pairs["task-d"].status, pairs["task-d"].attempts) == ("to_run", ())
    assert [pair.task for pair in result.to_run()] == ["task-c", "task-d"]
    assert [pair.task for pair in result.decided()] == ["task-a", "task-b"]
    assert result.excluded() == ()


def test_a_pair_is_excluded_after_the_restarts_the_limit_allows(tmp_path):
    jobs = tmp_path / "jobs"
    job = make_job(jobs, "j")
    rows = []
    for n, reason in enumerate(["cli_error", "infra_error"], start=1):
        rows.append(run_row(make_trial(job, "task-a", n, reward=0.0), "task-a", reason))
    pairs = pairs_by_task(reconcile(COND, ["task-a"], jobs, rows, invalid_retry_limit=2))
    # the first run and one restart were invalid: one more restart is allowed
    assert (pairs["task-a"].status, pairs["task-a"].counted_invalid) == ("to_run", 2)
    rows.append(run_row(make_trial(job, "task-a", 3, reward=0.0), "task-a", "resume_failed"))
    result = reconcile(COND, ["task-a"], jobs, rows, invalid_retry_limit=2)
    assert (result.pairs[0].status, result.pairs[0].counted_invalid) == ("excluded", 3)
    assert [pair.task for pair in result.excluded()] == ["task-a"]


def test_rate_limited_attempts_do_not_use_up_the_retries(tmp_path):
    jobs = tmp_path / "jobs"
    job = make_job(jobs, "j")
    rows = [
        run_row(make_trial(job, "task-a", n, reward=0.0), "task-a", "rate_limited")
        for n in range(1, 6)
    ]
    pair = reconcile(COND, ["task-a"], jobs, rows, invalid_retry_limit=2).pairs[0]
    assert (pair.status, pair.counted_invalid, len(pair.attempts)) == ("to_run", 0, 5)


def test_a_trial_harbor_has_not_finished_or_cancelled_is_no_attempt(tmp_path):
    # as `harbor job resume` treats them: no result.json, or a CancelledError, is redone
    jobs = tmp_path / "jobs"
    job = make_job(jobs, "j")
    cancelled = make_trial(job, "task-a", 1, exception="CancelledError")
    unfinished = make_trial(job, "task-a", 2, finished=False)
    rows = [run_row(cancelled, "task-a", "infra_error", detail="cancelled")]
    result = reconcile(COND, ["task-a"], jobs, rows, invalid_retry_limit=0)
    assert (result.pairs[0].status, result.pairs[0].attempts) == ("to_run", ())
    assert sorted(result.unfinished) == sorted([cancelled, unfinished])


def test_a_trial_stopped_by_a_configuration_error_is_no_attempt(tmp_path):
    # the agent raises ConfigurationError for a set-up every trial would meet and the job is
    # stopped: counted as an invalid attempt it would use up the restarts of every task
    jobs = tmp_path / "jobs"
    job = make_job(jobs, "j")
    stopped = make_trial(job, "task-a", 1, exception="ConfigurationError")
    rows = [run_row(stopped, "task-a", "infra_error", detail="configuration error: no token")]
    result = reconcile(COND, ["task-a"], jobs, rows, invalid_retry_limit=0)
    assert (result.pairs[0].status, result.pairs[0].attempts) == ("to_run", ())
    assert result.unfinished == (stopped,)


def test_a_trial_that_failed_before_the_agent_ran_is_an_invalid_attempt(tmp_path):
    # e.g. the image did not build: Harbor's exception, and no RunRow
    jobs = tmp_path / "jobs"
    job = make_job(jobs, "j")
    make_trial(job, "task-a", 1, exception="SandboxBuildFailedError")
    [attempt] = reconcile(COND, ["task-a"], jobs, [], invalid_retry_limit=2).pairs[0].attempts
    assert (attempt.end, attempt.outcome, attempt.reason) == (
        None,
        "invalid",
        "SandboxBuildFailedError",
    )
    assert attempt.counts


def test_the_first_decided_attempt_decides_the_pair(tmp_path):
    jobs = tmp_path / "jobs"
    job = make_job(jobs, "j")
    rows = [
        run_row(make_trial(job, "task-a", 1, reward=0.0), "task-a", "cli_error"),
        run_row(make_trial(job, "task-a", 2, reward=0.0), "task-a", "submitted"),
        run_row(make_trial(job, "task-a", 3, reward=1.0), "task-a", "submitted"),
    ]
    pair = reconcile(COND, ["task-a"], jobs, rows, invalid_retry_limit=2).pairs[0]
    assert (pair.status, pair.outcome) == ("decided", "fail")
    assert [a.reason for a in pair.attempts] == ["cli_error", "submitted", "submitted"]


def test_attempts_are_in_the_order_they_started_across_jobs(tmp_path):
    jobs = tmp_path / "jobs"
    late, early = make_job(jobs, "a-late"), make_job(jobs, "b-early")
    rows = [
        run_row(
            make_trial(late, "task-a", 1, reward=0.0, started=T0 + timedelta(days=2)),
            "task-a",
            "cli_error",
        ),
        run_row(make_trial(early, "task-a", 2, reward=0.0, started=T0), "task-a", "infra_error"),
    ]
    pair = reconcile(COND, ["task-a"], jobs, rows, invalid_retry_limit=2).pairs[0]
    assert [a.reason for a in pair.attempts] == ["infra_error", "cli_error"]


def test_only_this_conditions_jobs_of_this_agent_count_and_pilots_are_left_out(tmp_path):
    jobs = tmp_path / "jobs"
    mine = make_job(jobs, f"{COND}-2026-11-04")
    other = make_job(jobs, f"{OTHER}-2026-11-04", condition=OTHER)
    oracle = jobs / "oracle-2026-11-03"
    write_json(oracle / "config.json", {"job_name": "oracle-2026-11-03", "n_attempts": 5})
    pilot = make_job(jobs, f"{PILOT_PREFIX}{COND}-2026-11-04")
    rows = [run_row(make_trial(mine, "task-a", 1, reward=0.0), "task-a", "cli_error")]
    rows.append(run_row(make_trial(other, "task-a", 2, reward=1.0), "task-a", "submitted", OTHER))
    make_trial(oracle, "task-a", 3, reward=1.0)
    rows.append(run_row(make_trial(pilot, "task-a", 4, reward=1.0), "task-a", "submitted"))
    (jobs / "loose-file.json").write_text("{}")
    pair = reconcile(COND, ["task-a"], jobs, rows, invalid_retry_limit=2).pairs[0]
    assert [a.run_id for a in pair.attempts] == [f"{mine.name}/task-a__0000001"]
    # the pilot's own reconciliation sees only pilot jobs
    pilot_pair = reconcile(COND, ["task-a"], jobs, rows, 2, pilot=True).pairs[0]
    assert [(a.outcome, a.run_id.split("/")[0]) for a in pilot_pair.attempts] == [
        ("pass", pilot.name)
    ]


def test_an_import_path_given_as_the_agent_name_is_this_agent_too(tmp_path):
    # `harbor run -a module:Class` stores the import path under `name`
    jobs = tmp_path / "jobs"
    job = jobs / "j"
    entry = {"name": AGENT_IMPORT_PATH, "kwargs": {"condition": COND}}
    write_json(job / "config.json", {"job_name": "j", "agents": [entry]})
    run_id = make_trial(job, "task-a", 1, reward=1.0)
    pair = reconcile(COND, ["task-a"], jobs, [run_row(run_id, "task-a", "submitted")], 2).pairs[0]
    assert pair.outcome == "pass"


def test_a_run_row_whose_trial_is_gone_is_ignored(tmp_path):
    jobs = tmp_path / "jobs"
    make_job(jobs, "j")
    rows = [run_row("j/task-a__0000009", "task-a", "submitted")]
    pair = reconcile(COND, ["task-a"], jobs, rows, invalid_retry_limit=2).pairs[0]
    assert (pair.status, pair.attempts) == ("to_run", ())


def test_the_run_row_of_another_condition_is_not_paired_with_this_trial(tmp_path):
    jobs = tmp_path / "jobs"
    job = make_job(jobs, "j")
    run_id = make_trial(job, "task-a", 1, reward=1.0)
    [attempt] = (
        reconcile(COND, ["task-a"], jobs, [run_row(run_id, "task-a", "submitted", OTHER)], 2)
        .pairs[0]
        .attempts
    )
    assert (attempt.end, attempt.outcome) == (None, "fail")


def test_the_detail_of_the_run_row_is_kept_with_the_attempt(tmp_path):
    jobs = tmp_path / "jobs"
    job = make_job(jobs, "j")
    run_id = make_trial(job, "task-a", 1, reward=0.0)
    rows = [run_row(run_id, "task-a", "infra_error", detail="OSError: no socket")]
    [attempt] = reconcile(COND, ["task-a"], jobs, rows, 2).pairs[0].attempts
    assert attempt.detail == "OSError: no socket"


def test_a_missing_jobs_directory_means_nothing_has_run(tmp_path):
    result = reconcile(COND, TASKS, tmp_path / "nowhere", [], invalid_retry_limit=2)
    assert [pair.status for pair in result.pairs] == ["to_run"] * len(TASKS)


def test_a_result_json_that_is_not_json_is_an_unfinished_trial(tmp_path):
    jobs = tmp_path / "jobs"
    job = make_job(jobs, "j")
    run_id = make_trial(job, "task-a", 1, reward=1.0)
    (job / run_id.split("/")[1] / "result.json").write_text("{not json")
    result = reconcile(COND, ["task-a"], jobs, [run_row(run_id, "task-a", "submitted")], 2)
    assert (result.pairs[0].attempts, result.unfinished) == ((), (run_id,))
