"""When the measurement may call a model: night window, weekly quota share, five-hour window.

`Gate.decide` is asked before every model call. It says no, with a reason and the earliest time
worth asking again (`resume_at`), while any of these holds:

- the clock is outside the night window (`NightWindow`);
- this measurement has used up its share of the provider's weekly quota (`QuotaBudget`);
- the provider's five-hour window could run out on the next call.

A hold can last days (the weekly cap waits for the weekly reset), and no model call is made
while it lasts, so no fresh quota reading arrives to end it. The clock has to end it: a reading
whose window has reset by now is treated as obsolete, and a week for which the CLI reports no
reset time is taken to end 7 days after its first reading, so every hold has an end.

Every datetime here is timezone-aware. A naive one is a ValueError: converting it would quietly
use the system's local time.
"""

import fcntl
import json
import math
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from coding_eval.events import RateLimit

_WEEK = timedelta(days=7)
# How far the `resets_at` of one week may differ between readings and still be that week.
_RESET_TIME_JITTER = timedelta(hours=1)
_STATE_VERSION = 2


@dataclass(frozen=True)
class GateDecision:
    """Whether the next model call may go ahead, and if not, why and until when."""

    allowed: bool
    reason: str | None  # why it may not; None when allowed
    resume_at: datetime | None  # earliest time worth asking again; None if allowed or not known


_ALLOWED = GateDecision(True, None, None)


@dataclass(frozen=True)
class NightWindow:
    """The hours in which runs proceed: [start, end) on the wall clock of `tz`.

    `tz` is an IANA zone name; the system's local time is never consulted. A window whose start
    is later than its end (22:00-06:00) runs past midnight.
    """

    start: time
    end: time
    tz: str

    def __post_init__(self) -> None:
        if self.start == self.end:
            raise ValueError(f"night window start and end must differ, both are {self.start}")
        ZoneInfo(self.tz)  # an unknown zone fails here, not at the first decision

    def contains(self, now: datetime) -> bool:
        _require_aware(now, "now")
        local_time = now.astimezone(ZoneInfo(self.tz)).time()
        if self.start < self.end:
            return self.start <= local_time < self.end
        return local_time >= self.start or local_time < self.end

    def next_open(self, now: datetime) -> datetime:
        """The first moment at or after `now` when the window is open, in the window's zone."""
        _require_aware(now, "now")
        zone = ZoneInfo(self.tz)
        local = now.astimezone(zone)
        if self.contains(now):
            return local
        opening = datetime.combine(local.date(), self.start, tzinfo=zone)
        if opening <= local:
            opening += timedelta(days=1)  # the same wall-clock time on the next day
        return opening


@dataclass
class _State:
    """The contents of a state file."""

    week_started_at: datetime | None = None  # when the week's first reading was taken in
    week_resets_at: datetime | None = None  # reset time of the weekly window last seen
    last_used_pct: float | None = None  # its utilization at the last reading, from any trial
    points: float = 0.0  # what this measurement has used of that window, in points
    run_starts: list[datetime] = field(default_factory=list)  # for the run-count fallback


class QuotaBudget:
    """This measurement's share of one provider's weekly quota, shared by all concurrent trials.

    One point is one percentage point of the provider's `seven_day` utilization. The share used
    is counted from the readings that `observe` is given:

    - A reading is differenced against the last one *any* trial saw, so trials that read the
      same growth do not count it twice. The first reading of a week only sets that baseline.
    - With `after_gap` the increase is capped at one step: the user may have used the quota in
      the daytime, and that is not the measurement's. The caller sets `after_gap` on each
      process's first reading after a pause or after the process started. The baseline moves
      to the new reading either way.
    - Which week a reading belongs to goes by its `resets_at`. Two readings are of the same week
      if their `resets_at` are within an hour of each other (the figure jitters) or if either is
      unknown. Within a week the baseline only moves up: trials running at the same time can
      deliver readings out of order, so a reading below the last one is stale and is ignored
      whole (no points, no baseline change). So is a reading whose `resets_at` is more than an
      hour before the stored one: a straggler from an earlier week. The week keeps the latest
      `resets_at` reported, so jitter never ends a hold early.
    - A week ends at its `resets_at`. If the CLI never reports one, the week is taken to end 7
      days after its first reading (`week_started_at`): a real weekly reset has happened by
      then, so every hold ends.
    - A new week starts, with points back at 0 and the reading as the baseline, when both
      `resets_at` are known and the new one is more than an hour later; when either is unknown
      and `used_pct` fell by more than `max_step_increment_pct`, a fall too big for reordering;
      or when the reading comes after the end of the stored week, whether or not usage fell.
      That end is the later of the stored one and the reset time the reading itself reports, if
      that is within an hour of it: a reading that still reports the week as running belongs to
      it. With both reset times known, a fall alone starts nothing.
    - One spurious high reading is absorbing for the week: the baseline only moves up, so the
      genuine readings after it are below it and ignored. Mid-run that fails closed, because
      the points it adds stay and the budget holds. On an `after_gap` reading it does not: the
      baseline jumps but the points rise by at most one step, so the budget under-counts until
      the readings climb past the new baseline.

    `check` refuses once the points reach `weekly_cap_points`, until the week ends (a week that
    has ended counts as empty). With `run_cap` set it also refuses once that many runs have
    started in the trailing 7 x 24 h: the fallback for a CLI that reports no quota (see
    `note_run_started`). The run count is looked at on every `check`, so a run that is already
    going would be held too once the cap is reached; `Gate` therefore refuses a budget that has
    a `run_cap`. Use two budgets on the same state file: one with `run_cap`, which decides
    whether to admit another run, and one with `run_cap=None` behind the per-call `Gate`.
    Admission (`check`, then `note_run_started`) is not atomic across processes, which is fine
    for the single serial runner that does it.

    The state is one JSON file per provider, shared by every process that opens the same path:
    {"version", "provider", "week_started_at", "week_resets_at", "last_used_pct", "points",
    "run_starts"}. Updates are read-modify-write under an exclusive `flock` on
    `<state_path>.lock`, and the new state replaces the old by rename, so a crash leaves the
    old, complete file. The lock is on a separate file because the rename gives the state file
    a new inode, and a lock on the old one would not exclude a process that has already opened
    the new one. A state file that cannot be read, or has another version, is a ValueError,
    never a fresh start: that would spend more quota than the cap allows.
    """

    def __init__(
        self, state_path: Path, provider: str, weekly_cap_points: float, run_cap: int | None
    ) -> None:
        if not 0 < weekly_cap_points < math.inf:  # written so that NaN fails too
            raise ValueError(
                f"weekly_cap_points must be positive and finite, got {weekly_cap_points}"
            )
        if run_cap is not None and run_cap < 1:
            raise ValueError(f"run_cap must be at least 1 or None, got {run_cap}")
        self.state_path = Path(state_path)
        self.provider = provider
        self.weekly_cap_points = weekly_cap_points
        self.run_cap = run_cap

    def observe(
        self, rl: RateLimit, now: datetime, after_gap: bool, max_step_increment_pct: float
    ) -> None:
        """Take in a reading of the provider's weekly window. Other windows are ignored.

        A stale reading (see the class docstring) changes nothing. The caller passes
        `after_gap=True` on each process's first reading after a pause or after the process
        started. `max_step_increment_pct` is the largest rise one model call can cause: it caps
        that first reading, and it tells reordering from a new week when `resets_at` is unknown.
        """
        _require_aware(now, "now")
        if rl.resets_at is not None:
            _require_aware(rl.resets_at, "resets_at")
        _require_finite(rl)
        _require_step(max_step_increment_pct)
        if rl.window != "seven_day":
            return
        with self._locked():
            before = self._read()
            after = _apply_reading(before, rl, now, after_gap, max_step_increment_pct)
            if after != before:
                self._write(after)

    def points_used_this_week(self) -> float:
        """Points of the weekly quota this measurement has used, as of the last reading.

        A week that has ended since then restarts at 0 with the next reading.
        """
        return self._read().points

    def week_ends_at(self) -> datetime | None:
        """When the stored week is over: its reset time, else 7 days after its first reading.

        None before the first reading. A week that has ended counts as empty (`check`).
        """
        return _week_end(self._read())

    def note_run_started(self, now: datetime) -> None:
        """Record that a run has started, for the `run_cap` fallback."""
        _require_aware(now, "now")
        with self._locked():
            state = self._read()
            recent = [t for t in state.run_starts if t > _a_week_before(now)]
            self._write(replace(state, run_starts=[*recent, now]))

    def check(self, now: datetime) -> GateDecision:
        """May the measurement use more of this provider's quota at `now`?"""
        _require_aware(now, "now")
        state = self._read()  # no lock: the state is replaced whole, never edited in place
        return _combine([self._weekly_decision(state, now), self._run_cap_decision(state, now)])

    def _weekly_decision(self, state: _State, now: datetime) -> GateDecision:
        week_end = _week_end(state)
        week_is_over = week_end is not None and now >= week_end
        if week_is_over or state.points < self.weekly_cap_points:
            return _ALLOWED
        return GateDecision(
            False,
            f"{self.provider} weekly cap reached: "
            f"{state.points:.1f} of {self.weekly_cap_points:.1f} points used",
            week_end,
        )

    def _run_cap_decision(self, state: _State, now: datetime) -> GateDecision:
        if self.run_cap is None:
            return _ALLOWED
        # a start stamped after `now` (a clock running ahead elsewhere) does not count yet
        recent = sorted(t for t in state.run_starts if _a_week_before(now) < t <= now)
        if len(recent) < self.run_cap:
            return _ALLOWED
        # the cap clears when enough of the oldest starts have left the trailing 7 days
        clears_at = recent[len(recent) - self.run_cap] + _WEEK
        return GateDecision(
            False,
            f"{self.provider} run cap reached: "
            f"{len(recent)} runs started in the last 7 days (cap {self.run_cap})",
            clears_at,
        )

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.state_path.with_name(self.state_path.name + ".lock")
        with lock_path.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)  # released when the file is closed
            yield

    def _read(self) -> _State:
        try:
            return self._parse(self.state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return _State()
        except (ValueError, KeyError, TypeError) as e:  # a bad encoding is a ValueError too
            raise ValueError(
                f"{self.state_path}: unusable quota state for {self.provider!r} "
                f"({type(e).__name__}: {e})"
            ) from e

    def _parse(self, text: str) -> _State:
        raw = json.loads(text)
        if raw["version"] != _STATE_VERSION:
            raise ValueError(f"unknown state version {raw['version']!r}")
        if raw["provider"] != self.provider:
            raise ValueError(f"the state is of provider {raw['provider']!r}")
        started, resets_at = raw["week_started_at"], raw["week_resets_at"]
        last = raw["last_used_pct"]
        return _State(
            week_started_at=None if started is None else _parse_time(started),
            week_resets_at=None if resets_at is None else _parse_time(resets_at),
            last_used_pct=None if last is None else float(last),
            points=float(raw["points"]),
            run_starts=[_parse_time(t) for t in raw["run_starts"]],
        )

    def _write(self, state: _State) -> None:
        raw = {
            "version": _STATE_VERSION,
            "provider": self.provider,
            "week_started_at": _format_time(state.week_started_at),
            "week_resets_at": _format_time(state.week_resets_at),
            "last_used_pct": state.last_used_pct,
            "points": state.points,
            "run_starts": [t.isoformat() for t in state.run_starts],
        }
        # One fixed temporary name is safe: writers hold the exclusive lock.
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(raw, f, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.state_path)


@dataclass(frozen=True)
class Gate:
    """Everything that decides whether the next model call may be made.

    The budget must have no `run_cap`: the Gate decides before every model call, and a run cap
    would hold runs that are already going (see `QuotaBudget` for the two-budget set-up).
    """

    window: NightWindow
    budget: QuotaBudget  # the episode loop feeds its weekly readings to `budget.observe`

    def __post_init__(self) -> None:
        if self.budget.run_cap is not None:
            raise ValueError(
                "the Gate's budget must have run_cap=None: a run cap would hold runs that are "
                "already going. Admit runs with a second budget on the same state file."
            )

    def decide(
        self, now: datetime, last_five_hour: RateLimit | None, max_step_increment_pct: float
    ) -> GateDecision:
        """May a model call be made at `now`?

        All conditions are checked, in this order: the night window, the budget (weekly cap),
        the five-hour window. If several refuse, `resume_at` is the latest of their times and
        `reason` lists them all.

        `last_five_hour` is the last `five_hour` reading seen. The caller passes None when there
        is none yet, and once the last one is older than five hours: a reading with no
        `resets_at` never expires by itself, and an old one says nothing about the window now.
        """
        _require_aware(now, "now")
        _require_step(max_step_increment_pct)
        return _combine(
            [
                self._window_decision(now),
                self.budget.check(now),
                _five_hour_decision(now, last_five_hour, max_step_increment_pct),
            ]
        )

    def _window_decision(self, now: datetime) -> GateDecision:
        if self.window.contains(now):
            return _ALLOWED
        w = self.window
        return GateDecision(
            False,
            f"outside the night window {w.start:%H:%M}-{w.end:%H:%M} {w.tz}",
            w.next_open(now),
        )


def _apply_reading(
    state: _State, rl: RateLimit, now: datetime, after_gap: bool, max_step_increment_pct: float
) -> _State:
    """The state after taking in a weekly reading. The caller holds the lock.

    The rules are in the `QuotaBudget` docstring.
    """
    last = state.last_used_pct
    if last is None:
        return _new_week(state, rl, now)  # nothing to difference against yet
    stored_end, end = state.week_resets_at, rl.resets_at
    if stored_end is not None and end is not None:
        if end - stored_end > _RESET_TIME_JITTER:
            return _new_week(state, rl, now)
        if stored_end - end > _RESET_TIME_JITTER:
            return state  # a straggler from an earlier week
    elif last - rl.used_pct > max_step_increment_pct:
        return _new_week(state, rl, now)  # no reset time to go by, and too big a fall to reorder
    week_end = _week_end(state)
    if week_end is not None:
        if end is not None and abs(end - week_end) <= _RESET_TIME_JITTER:
            week_end = max(week_end, end)  # the CLI has not rolled this week over yet
        if now >= week_end:
            return _new_week(state, rl, now)  # the stored week is over: this opens the next
    if rl.used_pct < last:
        return state  # out of order: another trial has already seen more
    increase = rl.used_pct - last
    counted = min(increase, max_step_increment_pct) if after_gap else increase
    return replace(
        state,
        week_resets_at=max((t for t in (stored_end, end) if t is not None), default=None),
        last_used_pct=rl.used_pct,
        points=state.points + counted,
    )


def _new_week(state: _State, rl: RateLimit, now: datetime) -> _State:
    """A reading that opens a week: points start again at 0 and it is the baseline."""
    return replace(
        state,
        week_started_at=now,
        week_resets_at=rl.resets_at,
        last_used_pct=rl.used_pct,
        points=0.0,
    )


def _week_end(state: _State) -> datetime | None:
    """When the stored week is over: its reset time, else 7 days after its first reading."""
    if state.week_resets_at is not None:
        return state.week_resets_at
    if state.week_started_at is not None:
        return state.week_started_at + _WEEK
    return None


def _five_hour_decision(
    now: datetime, rl: RateLimit | None, max_step_increment_pct: float
) -> GateDecision:
    if rl is None:
        return _ALLOWED
    if rl.window != "five_hour":
        raise ValueError(f"last_five_hour must be a five_hour reading, got {rl.window!r}")
    _require_finite(rl)
    if rl.resets_at is not None:
        _require_aware(rl.resets_at, "resets_at")
        if now >= rl.resets_at:
            return _ALLOWED  # that window is over; the reading is obsolete
    if rl.used_pct + max_step_increment_pct < 100.0:
        return _ALLOWED
    return GateDecision(
        False,
        f"five-hour window about to run out: {rl.used_pct:.1f}% used, "
        f"one step can add {max_step_increment_pct:.1f}%",
        rl.resets_at,
    )


def _combine(decisions: list[GateDecision]) -> GateDecision:
    """Every condition must hold. If some do not, wait for the last of them to clear."""
    refusals = [d for d in decisions if not d.allowed]
    if not refusals:
        return _ALLOWED
    clear_times = [d.resume_at for d in refusals if d.resume_at is not None]
    return GateDecision(
        False,
        "; ".join(d.reason for d in refusals if d.reason),
        max(clear_times, default=None),
    )


def _a_week_before(now: datetime) -> datetime:
    """7 x 24 hours earlier. Done in UTC, so that a daylight-saving change cannot shift it."""
    return now.astimezone(UTC) - _WEEK


def _require_aware(moment: datetime, name: str) -> None:
    if moment.utcoffset() is None:
        raise ValueError(
            f"{name} must be timezone-aware, got the naive datetime {moment.isoformat()}"
        )


def _require_step(max_step_increment_pct: float) -> None:
    if not 0 <= max_step_increment_pct < math.inf:  # written so that NaN fails too
        raise ValueError(
            f"max_step_increment_pct must be finite and not negative, got {max_step_increment_pct}"
        )


def _require_finite(rl: RateLimit) -> None:
    if not math.isfinite(rl.used_pct):
        raise ValueError(f"used_pct must be a finite number, got {rl.used_pct}")


def _format_time(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


def _parse_time(text: str) -> datetime:
    moment = datetime.fromisoformat(text)
    _require_aware(moment, "a stored time")
    return moment
