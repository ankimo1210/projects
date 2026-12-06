"""How a run attempt counts, and which (task, condition) pairs are still to be run.

Harbor grades a trial after the agent is done, so the agent cannot know whether its run passed. It
writes a `RunRow` with `outcome="pending"` and `reason=<the episode's end>`, and the outcome is
decided here, from that end, the reward Harbor's verifier gave the trial, and the exception Harbor
recorded for it (`classify`). `coding-eval run` decides with it what to run, `coding-eval status`
what is left, and Task 13's `collect` what goes into the tables.

`classify(end, reward, infra_error)` (spec section 10, R9, R50):

- invalid whatever the reward: an end that says the run itself broke (`INVALID_ENDS`), and then any
  exception Harbor recorded for the trial (a Docker failure, a crashed verifier, ...), by its type;
- decided by the reward: the ends of a run that went its course (`REWARD_ENDS`). A pass is a
  reward of 1: TB4's tests write 1 when every test passes and 0 otherwise. A run with no reward is
  ("invalid", "verifier_error");
- anything else, a trial without a RunRow among them, is ("fail", "unknown"): what cannot be told
  apart counts as a failure (spec section 10).

An invalid attempt counts toward `invalid_retry_limit` unless it is "rate_limited", which is quota,
not infrastructure (R50): `counts_toward_retry_limit`.

The reconciliation reads the job outputs under the jobs directory and the ledger's RunRows. A job
is one of a condition's when its config.json runs this agent (`AGENT_IMPORT_PATH`, as `import_path`
or, as `harbor run -a module:Class` stores it, as `name`) with `condition=<id>`. Pilot jobs (named
`PILOT_PREFIX...`) are a wiring check, not the measurement, and are read only for a pilot. A trial
is an attempt of its pair once Harbor has finished it, as `harbor job resume` counts them
(docs/interfaces.md section 3): a trial directory without a readable result.json, and one whose
exception is a CancelledError (the default of `resume -f`), is redone from scratch and is no
attempt. Neither is a trial that the agent ended with a ConfigurationError, a set-up problem that
every trial would meet and that stops the job (coding_eval.harbor_agent): as if `resume` were
given `-f CancelledError -f ConfigurationError`. Every other trial is an attempt, paired with the
RunRow of run id "<job>/<trial>" (and of the same condition). A pair is decided by its first
attempt, in the order they started, that passed or failed. Otherwise it is to be run while it has
at most `invalid_retry_limit` invalid attempts that count: the limit is the number of restarts an
invalid run gets (config.RunSettings). After that the pair is excluded.
"""

import json
import logging
import math
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, cast

from coding_eval.ledger import RunRow

__all__ = [
    "AGENT_IMPORT_PATH",
    "INVALID_ENDS",
    "PILOT_PREFIX",
    "REWARD_ENDS",
    "RUN_AGAIN_ERRORS",
    "Attempt",
    "Pair",
    "Reconciliation",
    "classify",
    "counts_toward_retry_limit",
    "reconcile",
    "reward_of",
]

logger = logging.getLogger(__name__)

# The Harbor agent of this package (coding_eval.harbor_agent.SubscriptionMiniAgent.import_path()).
# It is spelled out here so that reading the job outputs does not import Harbor and mini.
AGENT_IMPORT_PATH = "coding_eval.harbor_agent:SubscriptionMiniAgent"

# The job name of a `coding-eval run --pilot`.
PILOT_PREFIX = "pilot-"

# Ends of a run that broke: invalid, whatever the reward (R9, R50).
INVALID_ENDS = frozenset(
    {"cli_error", "resume_failed", "model_mismatch", "infra_error", "rate_limited"}
)
# Ends of a run that went its course: the reward decides.
REWARD_ENDS = frozenset(
    {"submitted", "step_limit", "time_limit", "refusal", "gave_up", "context_overflow"}
)
# Invalid reasons that do not use up a restart: quota, not infrastructure (R50).
_NOT_COUNTED = frozenset({"rate_limited"})

# The exception types of trials that are no attempt and are run again: what `harbor job resume`
# deletes by default (its `-f/--filter-error-type`, docs/interfaces.md section 3), and the agent's
# ConfigurationError (harbor_agent), which stops the job instead of using up a restart.
RUN_AGAIN_ERRORS = frozenset({"CancelledError", "ConfigurationError"})

Outcome = Literal["pass", "fail", "invalid"]


def classify(end: str | None, reward: float | None, infra_error: str | None) -> tuple[str, str]:
    """("pass" | "fail" | "invalid", reason) for one attempt; see the module docstring.

    `end` is the RunRow's reason (the episode's end, None when there is no RunRow), `reward` the
    verifier's (None when there is none; a value that is not a finite number counts as none), and
    `infra_error` the type of the exception Harbor recorded for the trial, if any.
    """
    if end in INVALID_ENDS:
        return "invalid", end
    if infra_error is not None:
        return "invalid", infra_error
    if end in REWARD_ENDS:
        if reward is None or not math.isfinite(reward):
            return "invalid", "verifier_error"
        return ("pass" if reward >= 1.0 else "fail"), end
    return "fail", "unknown"


def counts_toward_retry_limit(reason: str) -> bool:
    """Whether an invalid attempt with this reason uses up one of the restarts (R50)."""
    return reason not in _NOT_COUNTED


def reward_of(verifier_result: Mapping[str, Any] | None) -> float | None:
    """The reward in a trial's `verifier_result`: its `reward`, or its only value; else None."""
    if not isinstance(verifier_result, Mapping):
        return None
    rewards = verifier_result.get("rewards")
    if not isinstance(rewards, Mapping) or not rewards:
        return None
    if "reward" in rewards:
        value = rewards["reward"]
    elif len(rewards) == 1:
        [value] = rewards.values()
    else:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


@dataclass(frozen=True)
class Attempt:
    """One trial Harbor finished, with what the ledger says of it."""

    run_id: str  # "<job>/<trial>", the agent's run id
    task: str
    started_at: datetime | None
    end: str | None  # the RunRow's reason; None without a RunRow
    reward: float | None
    infra_error: str | None  # the type of the exception Harbor recorded for the trial
    outcome: Outcome
    reason: str
    detail: str | None  # the RunRow's detail

    @property
    def counts(self) -> bool:
        """Whether it is an invalid attempt that uses up a restart."""
        return self.outcome == "invalid" and counts_toward_retry_limit(self.reason)


PairStatus = Literal["decided", "to_run", "excluded"]


@dataclass(frozen=True)
class Pair:
    """Where one (task, condition) pair stands."""

    task: str
    condition_id: str
    status: PairStatus
    outcome: Literal["pass", "fail"] | None  # set when decided
    attempts: tuple[Attempt, ...]  # in the order they started
    counted_invalid: int  # invalid attempts that used up a restart


@dataclass(frozen=True)
class Reconciliation:
    """Every pair of a condition, in task order, and the trials that are no attempt (yet)."""

    pairs: tuple[Pair, ...]
    unfinished: tuple[str, ...]  # run ids of trials without a result, or cancelled ones

    def decided(self) -> tuple[Pair, ...]:
        return tuple(pair for pair in self.pairs if pair.status == "decided")

    def to_run(self) -> tuple[Pair, ...]:
        return tuple(pair for pair in self.pairs if pair.status == "to_run")

    def excluded(self) -> tuple[Pair, ...]:
        return tuple(pair for pair in self.pairs if pair.status == "excluded")


def reconcile(
    condition_id: str,
    tasks: Sequence[str],
    jobs_root: Path,
    runs: Iterable[RunRow],
    invalid_retry_limit: int,
    *,
    pilot: bool = False,
) -> Reconciliation:
    """Where each of `tasks` stands for `condition_id`; see the module docstring.

    `runs` are the ledger's RunRows (`Ledger.runs()`). With `pilot`, only the pilot jobs are read.
    """
    rows = {row.run_id: row for row in runs if row.condition_id == condition_id}
    attempts: dict[str, list[Attempt]] = {task: [] for task in tasks}
    unfinished: list[str] = []
    for job, trial, result in _trials(Path(jobs_root), condition_id, pilot):
        run_id = f"{job}/{trial.name}"
        if result is None or _exception_type(result) in RUN_AGAIN_ERRORS:
            unfinished.append(run_id)
            continue
        task = _short_task_name(result, trial.name)
        if task not in attempts:
            continue
        row = rows.get(run_id)
        attempts[task].append(_attempt(run_id, task, result, row))
    pairs = [
        _pair(task, condition_id, sorted(attempts[task], key=_start_order), invalid_retry_limit)
        for task in tasks
    ]
    return Reconciliation(tuple(pairs), tuple(sorted(unfinished)))


def _pair(task: str, condition_id: str, attempts: list[Attempt], limit: int) -> Pair:
    counted = sum(1 for attempt in attempts if attempt.counts)
    decided = next((a for a in attempts if a.outcome in ("pass", "fail")), None)
    if decided is not None:
        outcome: Literal["pass", "fail"] = "pass" if decided.outcome == "pass" else "fail"
        return Pair(task, condition_id, "decided", outcome, tuple(attempts), counted)
    status: PairStatus = "excluded" if counted > limit else "to_run"
    return Pair(task, condition_id, status, None, tuple(attempts), counted)


def _attempt(run_id: str, task: str, result: Mapping[str, Any], row: RunRow | None) -> Attempt:
    end = None if row is None else row.reason
    reward = reward_of(result.get("verifier_result"))
    infra = _exception_type(result)
    outcome, reason = classify(end, reward, infra)
    return Attempt(
        run_id=run_id,
        task=task,
        started_at=_time(result.get("started_at")),
        end=end,
        reward=reward,
        infra_error=infra,
        outcome=cast(Outcome, outcome),
        reason=reason,
        detail=None if row is None else row.detail,
    )


def _start_order(attempt: Attempt) -> tuple[bool, datetime | None, str]:
    # attempts with no start time go last; the run id keeps the order stable
    return (attempt.started_at is None, attempt.started_at, attempt.run_id)


def _trials(
    jobs_root: Path, condition_id: str, pilot: bool
) -> Iterator[tuple[str, Path, dict[str, Any] | None]]:
    """(job name, trial directory, its result or None) for every trial of the condition's jobs."""
    if not jobs_root.is_dir():
        return
    for job in sorted(jobs_root.iterdir()):
        if not job.is_dir() or job.name.startswith(PILOT_PREFIX) != pilot:
            continue
        config = _read_json(job / "config.json")
        if config is None or not _runs_condition(config, condition_id):
            continue
        for trial in sorted(job.iterdir()):
            if trial.is_dir() and not trial.name.startswith("."):
                yield job.name, trial, _read_json(trial / "result.json")


def _runs_condition(config: Mapping[str, Any], condition_id: str) -> bool:
    agents = config.get("agents")
    if not isinstance(agents, list):
        return False
    for agent in agents:
        if not isinstance(agent, Mapping):
            continue
        path = agent.get("import_path") or agent.get("name")
        kwargs = agent.get("kwargs")
        if (
            path == AGENT_IMPORT_PATH
            and isinstance(kwargs, Mapping)
            and kwargs.get("condition") == condition_id
        ):
            return True
    return False


def _read_json(path: Path) -> dict[str, Any] | None:
    """The JSON object in `path`; None if it is missing or is not one (a half-written file)."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        logger.warning("cannot read %s: %s", path, error)
        return None
    return value if isinstance(value, dict) else None


def _exception_type(result: Mapping[str, Any]) -> str | None:
    info = result.get("exception_info")
    if not isinstance(info, Mapping):
        return None
    kind = info.get("exception_type")
    return kind if isinstance(kind, str) and kind else "unknown_exception"


def _short_task_name(result: Mapping[str, Any], trial_name: str) -> str:
    """The task's name without its registry org ("terminal-bench/x" -> "x"), as the agent has it
    (`environment.environment_name`, Harbor's `Task.short_name`)."""
    name = result.get("task_name")
    if isinstance(name, str) and name:
        return name.rsplit("/", 1)[-1]
    return trial_name.rsplit("__", 1)[0]


def _time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.utcoffset() is not None else None
