"""Typed settings, loaded from the TOML files in coding-eval/config/.

conditions.toml  the measured conditions (model x CLI x reasoning effort)
run.toml         limits, night window, quota cap, statistics settings, data location
tasks.toml       the pinned Terminal-Bench 4.0 task set
prices.toml      the versioned price table (loaded by coding_eval.pricing)
"""

import math
import tomllib
from dataclasses import dataclass
from datetime import time
from pathlib import Path
from typing import Any, Literal, get_args

Provider = Literal["anthropic", "openai"]
Cli = Literal["claude", "codex"]


@dataclass(frozen=True)
class Condition:
    """One measured condition: a model run through one CLI at one reasoning effort."""

    id: str
    provider: Provider
    cli: Cli
    model: str
    effort: str
    label: str  # chart label, "Model (effort)"


@dataclass(frozen=True)
class RunSettings:
    """Run-wide settings. The defaults are the values fixed by the design spec."""

    step_limit: int = 500  # model calls per task
    active_time_limit_sec: int = 28800  # 8 h of active time; paused time does not count
    night_start: time = time(0)  # runs proceed only inside [night_start, night_end) in `tz`
    night_end: time = time(8)
    tz: str = "Asia/Tokyo"
    weekly_cap_points: float = 25.0  # quota points per provider per week this measurement may use
    concurrency: int = 2  # tasks in parallel
    hollow_missing_usage_frac: float = 0.05  # a chart point is hollow above this missing share
    bootstrap_resamples: int = 10000
    seed: int = 20261103
    invalid_retry_limit: int = 2  # restarts of an invalid run before the task is excluded
    data_root: Path = Path.home() / "projects/_data/coding-eval"
    codex_weekly_run_cap: int | None = None  # runs per week, only if Codex reports no quota
    # the pinned CLI executables, the only ones launched (R40, R21; docs/interfaces.md section 0.1)
    claude_binary: Path = Path.home() / "projects/_data/coding-eval/bin/claude-2.1.317"
    codex_binary: Path = Path.home() / "projects/_data/coding-eval/bin/codex-0.164.0"
    # the least a model call is taken to add to a quota window, in points (R49): the readings
    # come in whole points; an episode uses the larger of this and the largest rise it has seen
    max_step_floor_pct: float = 1.0

    def __post_init__(self) -> None:
        if not 0 <= self.max_step_floor_pct < math.inf:  # written so that NaN fails too
            raise ValueError(
                f"max_step_floor_pct must be finite and not negative, got {self.max_step_floor_pct}"
            )


@dataclass(frozen=True)
class TaskSet:
    """The pinned benchmark release and the tasks measured from it, in run order."""

    dataset: str
    version: str
    commit: str
    tasks: tuple[str, ...]


def load_conditions(path: Path) -> dict[str, Condition]:
    """Read the `[[condition]]` blocks into a dict keyed by condition id, in file order."""
    conditions: dict[str, Condition] = {}
    for row in _read_toml(path)["condition"]:
        condition = Condition(**row)
        where = f"{path}: condition {condition.id!r}"
        _require_one_of(condition.provider, get_args(Provider), f"{where}: provider")
        _require_one_of(condition.cli, get_args(Cli), f"{where}: cli")
        if condition.id in conditions:
            raise ValueError(f"{path}: duplicate condition id {condition.id!r}")
        conditions[condition.id] = condition
    return conditions


def load_run_settings(path: Path) -> RunSettings:
    """Read run settings. A key missing from the file keeps its RunSettings default."""
    table = _read_toml(path)
    for key in ("data_root", "claude_binary", "codex_binary"):
        if key in table:
            table[key] = Path(table[key]).expanduser()
    return RunSettings(**table)


def load_task_set(path: Path) -> TaskSet:
    table = _read_toml(path)
    table["tasks"] = tuple(table["tasks"])
    return TaskSet(**table)


def _read_toml(path: Path) -> dict[str, Any]:
    with Path(path).open("rb") as f:
        return tomllib.load(f)


def _require_one_of(value: str, allowed: tuple[str, ...], what: str) -> None:
    if value not in allowed:
        raise ValueError(f"{what} must be one of {allowed}, got {value!r}")
