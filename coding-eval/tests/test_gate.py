"""Tests for the gate: night window, weekly quota budget and five-hour window."""

import json
import os
import time as clock
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from pathlib import Path

import pytest
from coding_eval.events import RateLimit
from coding_eval.gate import Gate, GateDecision, NightWindow, QuotaBudget


def dt(text: str) -> datetime:
    return datetime.fromisoformat(text)


NIGHT = NightWindow(time(0), time(8), "Asia/Tokyo")
THREE_AM = dt("2026-11-04T03:00+09:00")  # inside the window
WEEK_END = dt("2026-11-09T14:00+09:00")  # when the provider's weekly window resets
NEXT_WEEK_END = WEEK_END + timedelta(days=7)


def weekly(pct: float, resets_at: datetime | None = WEEK_END) -> RateLimit:
    return RateLimit("seven_day", pct, resets_at)


def five_hour(pct: float, resets_at: datetime | None) -> RateLimit:
    return RateLimit("five_hour", pct, resets_at)


def observe(
    budget: QuotaBudget,
    pct: float,
    *,
    resets_at: datetime | None = WEEK_END,
    now: datetime = THREE_AM,
    after_gap: bool = False,
    max_step: float = 2.0,
) -> None:
    """One weekly reading, by default in the middle of a run (no pause before it)."""
    budget.observe(weekly(pct, resets_at), now, after_gap, max_step)


def budget_at(tmp_path: Path, provider: str = "anthropic", run_cap: int | None = None):
    # the state directory does not exist yet: the budget has to create it
    return QuotaBudget(tmp_path / "state" / f"{provider}.json", provider, 25.0, run_cap)


@contextmanager
def system_timezone(name: str):
    """Make `name` the process's local time zone (what the system clock shows) for a while."""
    previous = os.environ.get("TZ")
    os.environ["TZ"] = name
    clock.tzset()
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = previous
        clock.tzset()


# --- night window ------------------------------------------------------------------------


def test_night_window_jst():
    w = NightWindow(time(0), time(8), "Asia/Tokyo")
    assert w.contains(dt("2026-11-04T07:59+09:00")) and not w.contains(dt("2026-11-04T08:00+09:00"))
    assert w.next_open(dt("2026-11-04T08:00+09:00")) == dt("2026-11-05T00:00+09:00")
    # [start, end): the first instant is in, the last minute of the day is out
    assert w.contains(dt("2026-11-04T00:00+09:00")) and not w.contains(dt("2026-11-04T23:59+09:00"))
    assert w.next_open(dt("2026-11-04T23:59+09:00")) == dt("2026-11-05T00:00+09:00")
    # already open: nothing to wait for
    assert w.next_open(dt("2026-11-04T03:00+09:00")) == dt("2026-11-04T03:00+09:00")


def test_night_window_uses_tz_not_system_clock():
    w = NightWindow(time(0), time(8), "Asia/Tokyo")
    inside = dt("2026-11-03T15:00+00:00")  # 00:00 JST
    edge = dt("2026-11-03T23:00+00:00")  # 08:00 JST
    outside = dt("2026-11-04T00:30+00:00")  # 09:30 JST, though 00:30 is "night" on a UTC clock
    for system_tz in ("UTC", "America/New_York", "Asia/Tokyo", "Pacific/Auckland"):
        with system_timezone(system_tz):
            assert w.contains(inside)
            assert not w.contains(edge) and not w.contains(outside)
            reopening = w.next_open(edge)
            assert reopening == dt("2026-11-05T00:00+09:00")
            assert reopening.utcoffset() == timedelta(hours=9)  # answered in the window's zone
            assert w.next_open(outside) == dt("2026-11-04T15:00+00:00")  # the coming JST midnight


def test_night_window_that_wraps_past_midnight():
    w = NightWindow(time(22), time(6), "Asia/Tokyo")
    assert w.contains(dt("2026-11-04T22:00+09:00")) and w.contains(dt("2026-11-05T05:59+09:00"))
    assert not w.contains(dt("2026-11-05T06:00+09:00"))
    assert not w.contains(dt("2026-11-04T21:59+09:00"))
    assert w.next_open(dt("2026-11-05T06:00+09:00")) == dt("2026-11-05T22:00+09:00")
    assert w.next_open(dt("2026-11-04T23:00+09:00")) == dt("2026-11-04T23:00+09:00")
    with pytest.raises(ValueError, match="differ"):
        NightWindow(time(8), time(8), "Asia/Tokyo")


def test_naive_datetimes_are_rejected(tmp_path):
    naive = datetime(2026, 11, 4, 3, 0)
    b = budget_at(tmp_path)
    gate = Gate(NIGHT, b)
    calls = [
        lambda: NIGHT.contains(naive),
        lambda: NIGHT.next_open(naive),
        lambda: b.observe(weekly(10.0), naive, False, 2.0),
        lambda: b.observe(weekly(10.0, datetime(2026, 11, 9, 14, 0)), THREE_AM, False, 2.0),
        lambda: b.check(naive),
        lambda: b.note_run_started(naive),
        lambda: gate.decide(naive, None, 2.0),
        lambda: gate.decide(THREE_AM, five_hour(90.0, datetime(2026, 11, 4, 5, 0)), 2.0),
    ]
    for call in calls:
        with pytest.raises(ValueError, match="naive"):
            call()


# --- weekly budget -----------------------------------------------------------------------


def test_budget_counts_only_increases_between_observations(tmp_path):
    b = budget_at(tmp_path)
    for pct in (10.0, 12.0, 15.0):
        observe(b, pct, max_step=1.0)  # the cap on one step applies only after a pause
    assert b.points_used_this_week() == 5.0  # the 10 already there when we started is not ours


def test_budget_rebaselines_after_daytime_gap(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 10.0)
    # The user used 20 points during the day. The first reading after the pause is capped at one
    # step; the rest is not ours, and the baseline moves to 30.
    observe(b, 30.0, after_gap=True, max_step=2.0)
    assert b.points_used_this_week() == 2.0
    observe(b, 31.0)
    assert b.points_used_this_week() == 3.0  # counted from 30, not from 10
    # a real increase smaller than one step is counted as it is
    observe(b, 31.5, after_gap=True, max_step=2.0)
    assert b.points_used_this_week() == 3.5


def test_budget_no_double_count_across_trials(tmp_path):
    a, b = budget_at(tmp_path), budget_at(tmp_path)  # two trials, one provider
    observe(a, 10.0)
    observe(a, 12.0)  # trial A: +2
    observe(b, 12.0)  # trial B reads the same 12: nothing new
    assert a.points_used_this_week() == b.points_used_this_week() == 2.0

    # both trials read the same growth as it happens; it is counted once
    for pct in (13.0, 15.0):
        observe(a, pct)
        observe(b, pct)
    assert a.points_used_this_week() == 5.0


@pytest.mark.parametrize(
    "second",
    [
        pytest.param(weekly(3.0, NEXT_WEEK_END), id="next_week_usage_drops"),
        pytest.param(weekly(20.0, NEXT_WEEK_END), id="next_week_usage_higher"),
        pytest.param(weekly(3.0, None), id="reset_time_unknown_usage_drops_by_more_than_a_step"),
    ],
)
def test_budget_resets_when_weekly_window_resets(tmp_path, second):
    b = budget_at(tmp_path)
    observe(b, 10.0)
    observe(b, 14.0)
    assert b.points_used_this_week() == 4.0

    b.observe(second, THREE_AM, False, 2.0)  # the first reading of the new week
    assert b.points_used_this_week() == 0.0  # counted afresh, and not negative

    observe(b, second.used_pct + 1.5, resets_at=second.resets_at)
    assert b.points_used_this_week() == 1.5  # from the new baseline


def test_budget_ignores_stale_weekly_readings(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 10.0)
    observe(b, 12.0)
    assert b.points_used_this_week() == 2.0

    # A concurrent trial's reading, taken just before the last one, arrives after it.
    observe(b, 11.9)
    assert b.points_used_this_week() == 2.0
    observe(b, 12.5)
    assert b.points_used_this_week() == 2.5  # counted from 12.0: the baseline did not move down

    # While the reset time says it is the same week, even a large fall is only a stale reading.
    observe(b, 3.0)
    assert b.points_used_this_week() == 2.5
    observe(b, 13.0)
    assert b.points_used_this_week() == 3.0


def test_a_stale_reading_changes_nothing_not_even_the_reset_time(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 40.0)
    observe(b, 65.0)  # 25 points: held until WEEK_END
    observe(b, 64.9, resets_at=WEEK_END + timedelta(minutes=5))
    observe(b, 30.0, resets_at=WEEK_END - timedelta(minutes=5))
    assert b.points_used_this_week() == 25.0
    assert b.check(THREE_AM).resume_at == WEEK_END
    observe(b, 65.5)
    assert b.points_used_this_week() == 25.5  # counted from 65.0


def test_budget_reset_time_jitter_stays_in_the_same_week(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 10.0)
    observe(b, 12.0, resets_at=WEEK_END + timedelta(seconds=4))
    observe(b, 15.0, resets_at=WEEK_END - timedelta(minutes=3))
    observe(b, 16.0, resets_at=WEEK_END + timedelta(minutes=45))
    assert b.points_used_this_week() == 6.0  # 2 + 3 + 1: none of them started a new week

    # Each reading is compared with the last one taken in: exactly an hour later is still the
    # same week, one second more is the next.
    jittered = WEEK_END + timedelta(minutes=45)
    observe(b, 17.0, resets_at=jittered + timedelta(hours=1))
    assert b.points_used_this_week() == 7.0
    observe(b, 18.0, resets_at=jittered + timedelta(hours=2, seconds=1))
    assert b.points_used_this_week() == 0.0


def test_budget_ignores_a_straggler_from_the_previous_week(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 40.0)
    observe(b, 65.0)  # 25 points: held until WEEK_END
    observe(b, 5.0, resets_at=NEXT_WEEK_END, now=WEEK_END)  # the first reading of the new week
    observe(b, 6.5, resets_at=NEXT_WEEK_END, now=WEEK_END)
    assert b.points_used_this_week() == 1.5

    # a trial's late reading from the old week: higher than the new baseline, old reset time
    observe(b, 66.0, resets_at=WEEK_END, now=WEEK_END)
    assert b.points_used_this_week() == 1.5
    observe(b, 7.0, resets_at=NEXT_WEEK_END, now=WEEK_END)
    assert b.points_used_this_week() == 2.0  # counted from 6.5


def test_budget_without_a_reset_time_tells_reordering_from_a_new_week_by_the_step(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 10.0)
    observe(b, 14.0)
    assert b.points_used_this_week() == 4.0

    # No reset time on the new reading: a fall of up to one step is reordering, and ignored.
    observe(b, 13.0, resets_at=None, max_step=2.0)
    observe(b, 12.0, resets_at=None, max_step=2.0)  # exactly one step
    assert b.points_used_this_week() == 4.0
    observe(b, 14.5, resets_at=None)
    assert b.points_used_this_week() == 4.5  # counted from 14.0: the baseline did not move down

    # A fall of more than one step cannot be reordering: a new week, with no reset time known.
    observe(b, 11.0, resets_at=None, max_step=2.0)
    assert b.points_used_this_week() == 0.0
    observe(b, 12.0, resets_at=None)
    observe(b, 11.5, resets_at=None, max_step=2.0)  # no reset time on either side: same rule
    assert b.points_used_this_week() == 1.0


def test_budget_blocks_at_25_points_until_reset(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 40.0)  # the provider's own figure includes what the user used
    observe(b, 64.0)
    assert b.points_used_this_week() == 24.0
    assert b.check(THREE_AM) == GateDecision(True, None, None)

    observe(b, 65.0)  # 25 points: the measurement's share for the week is used up
    blocked = b.check(THREE_AM)
    assert not blocked.allowed and blocked.resume_at == WEEK_END
    assert "weekly cap" in blocked.reason
    assert not b.check(WEEK_END - timedelta(seconds=1)).allowed
    # No model call is made while blocked, so no new reading can announce the new week:
    # the clock alone ends the hold.
    assert b.check(WEEK_END).allowed
    # and the first reading of the new week starts from zero
    observe(b, 6.0, resets_at=NEXT_WEEK_END, now=WEEK_END)
    assert b.points_used_this_week() == 0.0
    assert b.check(WEEK_END).allowed


def test_budget_counts_only_the_weekly_window(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 10.0)
    # five-hour readings, with a reset time and without, must not be taken for weekly ones
    b.observe(five_hour(50.0, THREE_AM + timedelta(hours=2)), THREE_AM, False, 2.0)
    b.observe(five_hour(60.0, None), THREE_AM, False, 2.0)
    b.observe(five_hour(5.0, None), THREE_AM, False, 2.0)
    observe(b, 11.0)
    assert b.points_used_this_week() == 1.0


def test_a_missing_reset_time_does_not_start_a_new_week(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 10.0, resets_at=None)  # the CLI did not say when the week resets
    observe(b, 12.0)  # now it does: learned, and not mistaken for a new week
    observe(b, 13.0, resets_at=None)  # and missing again
    assert b.points_used_this_week() == 3.0

    observe(b, 35.0, resets_at=None)  # 25 points used; the reset time learned earlier is kept
    assert b.check(THREE_AM).resume_at == WEEK_END

    never_told = budget_at(tmp_path, "openai")
    observe(never_told, 10.0, resets_at=None)
    observe(never_told, 40.0, resets_at=None)
    blocked = never_told.check(THREE_AM)
    # no reset time was ever reported: the week is taken to end 7 days after its first reading
    assert not blocked.allowed and blocked.resume_at == THREE_AM + timedelta(days=7)


def test_the_end_of_the_stored_week_is_its_reset_time_or_seven_days_on(tmp_path):
    b = budget_at(tmp_path)
    assert b.week_ends_at() is None  # no reading yet
    observe(b, 40.0)
    assert b.week_ends_at() == WEEK_END
    c = budget_at(tmp_path / "other")
    observe(c, 40.0, resets_at=None)
    assert c.week_ends_at() == THREE_AM + timedelta(days=7)


def test_a_weekly_hold_without_a_reset_time_ends_after_seven_days(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 40.0, resets_at=None)  # the first reading of the week, at THREE_AM
    observe(b, 65.0, resets_at=None, now=THREE_AM + timedelta(hours=1))  # 25 points
    week_end = THREE_AM + timedelta(days=7)  # a real weekly reset has happened by then

    held = b.check(THREE_AM + timedelta(hours=2))
    assert not held.allowed and held.resume_at == week_end
    assert not b.check(week_end - timedelta(seconds=1)).allowed
    assert b.check(week_end).allowed

    # the first reading of the next week (usage fell: the real reset) starts from zero
    observe(b, 3.0, resets_at=None, now=week_end)
    assert b.points_used_this_week() == 0.0
    assert b.check(week_end).allowed


def test_a_reading_after_the_end_of_the_week_opens_a_new_one_even_if_usage_did_not_fall(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 40.0, resets_at=None)
    observe(b, 65.0, resets_at=None, now=THREE_AM + timedelta(hours=1))
    week_end = THREE_AM + timedelta(days=7)
    assert b.check(week_end).allowed

    # The real reset came days ago and the user has since used 70 points of the new week: no
    # fall to go by, but the stored week is over, so this is the first reading of the next one.
    observe(b, 70.0, resets_at=None, now=week_end)
    assert b.points_used_this_week() == 0.0
    # and the cap is armed again, for the new week
    observe(b, 95.0, resets_at=None, now=week_end + timedelta(hours=1))
    held = b.check(week_end + timedelta(hours=2))
    assert not held.allowed and held.resume_at == week_end + timedelta(days=7)

    # the same with a reported reset time: a reading at that time that still reports it
    known = budget_at(tmp_path, "openai")
    observe(known, 40.0)
    observe(known, 65.0)
    observe(known, 70.0, now=WEEK_END)
    assert known.points_used_this_week() == 0.0


def test_a_reading_that_still_belongs_to_the_stored_week_does_not_open_a_new_one(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 40.0)
    observe(b, 65.0)  # 25 points; the week ends at WEEK_END
    # The CLI has not rolled the week over yet: ten minutes after WEEK_END a reading still
    # reports a reset time half an hour on. It belongs to the stored week, which then lasts
    # until that time: the points stay, and so does the hold.
    later = WEEK_END + timedelta(minutes=30)
    observe(b, 65.5, resets_at=later, now=WEEK_END + timedelta(minutes=10))
    assert b.points_used_this_week() == 25.5
    held = b.check(WEEK_END + timedelta(minutes=20))
    assert not held.allowed and held.resume_at == later
    # a stale reading in the meantime changes nothing
    observe(
        b, 64.9, resets_at=WEEK_END + timedelta(minutes=25), now=WEEK_END + timedelta(minutes=15)
    )
    assert b.points_used_this_week() == 25.5
    assert b.check(WEEK_END + timedelta(minutes=20)).resume_at == later
    # once that time has come, the next reading is the first of the next week
    observe(b, 66.0, resets_at=later, now=later)
    assert b.points_used_this_week() == 0.0

    # the same when no reset time was reported: the 7-day bound is compared with the later of
    # itself and the reset time the reading reports
    unreported = budget_at(tmp_path, "openai")
    observe(unreported, 40.0, resets_at=None)
    observe(unreported, 65.0, resets_at=None, now=THREE_AM + timedelta(hours=1))
    bound = THREE_AM + timedelta(days=7)
    observe(
        unreported, 65.5, resets_at=bound + timedelta(minutes=30), now=bound + timedelta(minutes=10)
    )
    assert unreported.points_used_this_week() == 25.5
    held = unreported.check(bound + timedelta(minutes=20))
    assert not held.allowed and held.resume_at == bound + timedelta(minutes=30)


def test_a_reading_after_the_seven_day_bound_that_reports_a_reset_a_week_on_is_a_new_week(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 40.0, resets_at=None)
    observe(b, 65.0, resets_at=None, now=THREE_AM + timedelta(hours=1))
    bound = THREE_AM + timedelta(days=7)
    # a reset time far from the bound is another week's, not jitter of this one's
    observe(b, 70.0, resets_at=bound + timedelta(days=7), now=bound + timedelta(minutes=10))
    assert b.points_used_this_week() == 0.0


def test_a_reset_time_learned_later_replaces_the_seven_day_bound(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 40.0, resets_at=None)  # the week starts at THREE_AM; no reset time yet
    observe(b, 65.0)  # reported now: it, not THREE_AM + 7 days, is when the hold ends
    assert b.check(THREE_AM).resume_at == WEEK_END


def test_reset_time_jitter_never_moves_a_hold_earlier(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 40.0)
    observe(b, 55.0, resets_at=WEEK_END + timedelta(minutes=10))  # a little later: ends later
    observe(b, 65.0, resets_at=WEEK_END - timedelta(minutes=20))  # a little earlier: does not
    held = b.check(THREE_AM)
    assert not held.allowed and held.resume_at == WEEK_END + timedelta(minutes=10)


def test_budget_run_cap_fallback_when_no_rate_limits(tmp_path):
    b = budget_at(tmp_path, "openai", run_cap=3)
    starts = [
        dt("2026-11-04T00:10+09:00"),
        dt("2026-11-04T00:20+09:00"),
        dt("2026-11-05T00:30+09:00"),
    ]
    for start in starts:
        assert b.check(start).allowed
        b.note_run_started(start)

    fourth = b.check(dt("2026-11-05T01:00+09:00"))
    assert not fourth.allowed and "run cap" in fourth.reason
    # the window is the trailing 7 x 24 h, not a calendar week: the oldest start leaves it first
    assert fourth.resume_at == starts[0] + timedelta(days=7)
    assert not b.check(fourth.resume_at - timedelta(seconds=1)).allowed
    assert b.check(fourth.resume_at).allowed


def test_run_starts_in_the_future_do_not_count_yet(tmp_path):
    b = budget_at(tmp_path, "openai", run_cap=1)
    start = dt("2026-11-05T00:10+09:00")
    b.note_run_started(start)  # from a process whose clock runs ahead of ours
    assert b.check(start - timedelta(minutes=1)).allowed
    assert not b.check(start).allowed


def test_budget_state_shared_across_instances(tmp_path):
    path = tmp_path / "state" / "anthropic.json"
    a = QuotaBudget(path, "anthropic", 25.0, run_cap=2)
    b = QuotaBudget(path, "anthropic", 25.0, run_cap=2)
    observe(a, 10.0)
    observe(a, 13.0)
    assert b.points_used_this_week() == 3.0
    observe(b, 14.0)
    assert a.points_used_this_week() == 4.0

    a.note_run_started(dt("2026-11-04T00:10+09:00"))
    b.note_run_started(dt("2026-11-04T00:20+09:00"))
    assert not a.check(THREE_AM).allowed  # the two starts add up to the cap of 2
    # a new instance, as a new process would be, finds the same totals
    c = QuotaBudget(path, "anthropic", 25.0, run_cap=None)
    assert c.points_used_this_week() == 4.0 and c.check(THREE_AM).allowed


# --- the state file ----------------------------------------------------------------------


def test_concurrent_updates_are_serialized_by_the_lock(tmp_path):
    path = tmp_path / "state" / "openai.json"
    workers, per_worker = 6, 10
    first = dt("2026-11-04T00:00+09:00")

    def start_runs(worker: int) -> None:
        trial = QuotaBudget(path, "openai", 25.0, run_cap=None)  # every trial has its own instance
        for i in range(per_worker):
            trial.note_run_started(first + timedelta(seconds=worker * per_worker + i))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(start_runs, range(workers)))  # list() re-raises a worker's exception

    total = workers * per_worker
    after = dt("2026-11-04T01:00+09:00")
    assert not QuotaBudget(path, "openai", 25.0, run_cap=total).check(after).allowed
    assert QuotaBudget(path, "openai", 25.0, run_cap=total + 1).check(after).allowed  # none extra


def test_a_failed_write_leaves_the_previous_state_intact(tmp_path, monkeypatch):
    b = budget_at(tmp_path)
    observe(b, 10.0)
    observe(b, 13.0)
    assert b.points_used_this_week() == 3.0

    def crash(src, dst):
        raise OSError("the process died before the new state was published")

    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(OSError, match="died"):
        observe(b, 20.0)
    monkeypatch.undo()

    assert b.points_used_this_week() == 3.0  # the old state, whole
    observe(b, 14.0)
    assert b.points_used_this_week() == 4.0  # and the budget still works


STATE = {  # the documented format of a state file, here for an empty budget
    "version": 2,
    "provider": "anthropic",
    "week_started_at": None,
    "week_resets_at": None,
    "last_used_pct": None,
    "points": 0.0,
    "run_starts": [],
}


def raw(state: dict) -> bytes:
    return json.dumps(state).encode()


def test_a_state_file_in_the_documented_format_is_read(tmp_path):
    b = budget_at(tmp_path)
    b.state_path.parent.mkdir(parents=True)
    state = {
        **STATE,
        "points": 7.5,
        "last_used_pct": 40.0,
        "week_started_at": THREE_AM.isoformat(),
        "week_resets_at": WEEK_END.isoformat(),
    }
    b.state_path.write_bytes(raw(state))
    assert b.points_used_this_week() == 7.5
    observe(b, 41.0)  # differenced against the stored 40
    assert b.points_used_this_week() == 8.5
    assert b.check(THREE_AM).allowed


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"{not json", id="not_json"),
        pytest.param(b"", id="empty_file"),
        pytest.param(b"\xff\xfe\x00\x80 not utf-8", id="binary_garbage"),
        pytest.param(raw({**STATE, "version": 99}), id="unknown_version"),
        pytest.param(raw({**STATE, "version": 1}), id="old_version"),
        pytest.param(raw({"version": 2, "provider": "anthropic"}), id="fields_missing"),
        pytest.param(raw({**STATE, "week_resets_at": "2026-11-09T14:00"}), id="naive_reset_time"),
        pytest.param(raw({**STATE, "week_started_at": "2026-11-04T03:00"}), id="naive_start_time"),
        pytest.param(raw({**STATE, "run_starts": [None]}), id="null_run_start"),
    ],
)
def test_unreadable_state_file_is_an_error_not_a_reset(tmp_path, data):
    # Starting over from zero would spend more of the user's quota than the cap allows.
    b = budget_at(tmp_path)
    b.state_path.parent.mkdir(parents=True)
    b.state_path.write_bytes(data)
    for call in (
        b.points_used_this_week,
        lambda: b.check(THREE_AM),
        lambda: observe(b, 10.0),
        lambda: b.note_run_started(THREE_AM),
    ):
        with pytest.raises(ValueError, match=r"anthropic\.json"):
            call()
    assert b.state_path.read_bytes() == data  # and nothing was overwritten


def test_state_file_of_another_provider_is_refused(tmp_path):
    path = tmp_path / "state" / "shared.json"
    QuotaBudget(path, "openai", 25.0, None).note_run_started(THREE_AM)
    with pytest.raises(ValueError, match="openai"):
        QuotaBudget(path, "anthropic", 25.0, None).check(THREE_AM)


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf")])
def test_a_weekly_cap_that_is_not_a_positive_finite_number_is_rejected(tmp_path, bad):
    # NaN would hold for ever (no point count is below it); inf would never hold at all.
    with pytest.raises(ValueError, match="weekly_cap_points"):
        QuotaBudget(tmp_path / "state" / "anthropic.json", "anthropic", bad, None)


def test_a_run_cap_below_one_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="run_cap"):
        QuotaBudget(tmp_path / "state" / "openai.json", "openai", 25.0, 0)


@pytest.mark.parametrize("bad", [-1.0, float("nan"), float("inf")])
def test_a_max_step_that_is_negative_or_not_finite_is_rejected(tmp_path, bad):
    b = budget_at(tmp_path)
    with pytest.raises(ValueError, match="max_step_increment_pct"):
        b.observe(weekly(10.0), THREE_AM, False, bad)
    with pytest.raises(ValueError, match="max_step_increment_pct"):
        Gate(NIGHT, b).decide(THREE_AM, None, bad)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_a_used_pct_that_is_not_finite_is_rejected(tmp_path, bad):
    b = budget_at(tmp_path)
    for reading in (weekly(bad), five_hour(bad, None)):
        with pytest.raises(ValueError, match="finite"):
            b.observe(reading, THREE_AM, False, 2.0)
    gate = Gate(NIGHT, b)
    for resets_at in (THREE_AM + timedelta(hours=2), THREE_AM - timedelta(hours=1), None):
        with pytest.raises(ValueError, match="finite"):
            gate.decide(THREE_AM, five_hour(bad, resets_at), 2.0)  # even one that is obsolete
    assert not b.state_path.exists()  # nothing was taken in


# --- the gate ----------------------------------------------------------------------------


def test_gate_allows_inside_window_within_budget(tmp_path):
    b = budget_at(tmp_path)
    gate = Gate(NIGHT, b)
    assert gate.budget is b  # the episode loop feeds readings to it
    assert gate.decide(THREE_AM, None, 2.0) == GateDecision(True, None, None)
    assert gate.decide(THREE_AM, five_hour(40.0, THREE_AM + timedelta(hours=2)), 2.0).allowed


def test_gate_refuses_a_budget_with_a_run_cap(tmp_path):
    # The Gate decides before every model call, so a run cap would hold runs already going.
    with pytest.raises(ValueError, match="run_cap"):
        Gate(NIGHT, budget_at(tmp_path, run_cap=3))


def test_gate_holds_outside_the_night_window(tmp_path):
    gate = Gate(NIGHT, budget_at(tmp_path))
    decision = gate.decide(dt("2026-11-04T14:00+09:00"), None, 2.0)
    assert not decision.allowed and "night window" in decision.reason
    assert decision.resume_at == dt("2026-11-05T00:00+09:00")


def test_gate_pauses_before_five_hour_exhaustion(tmp_path):
    gate = Gate(NIGHT, budget_at(tmp_path))
    reset = dt("2026-11-04T05:30+09:00")

    stopped = gate.decide(THREE_AM, five_hour(96.0, reset), 5.0)  # 96 + 5 >= 100
    assert not stopped.allowed and stopped.resume_at == reset
    assert "five-hour" in stopped.reason
    # one step cannot exhaust the window: go on
    assert gate.decide(THREE_AM, five_hour(94.0, reset), 5.0).allowed
    # exactly 100 is exhaustion
    assert not gate.decide(THREE_AM, five_hour(95.0, reset), 5.0).allowed
    # no reading yet: nothing to stop on
    assert gate.decide(THREE_AM, None, 5.0).allowed
    # the reset ends the hold; a model call is needed to get a fresh reading, so the old one
    # (still 96) must not keep blocking
    assert gate.decide(reset, five_hour(96.0, reset), 5.0).allowed
    # a reading from the wrong window is a wiring mistake, not something to guess around
    with pytest.raises(ValueError, match="five_hour"):
        gate.decide(THREE_AM, weekly(10.0), 5.0)


def test_gate_waits_for_the_latest_of_all_blockers(tmp_path):
    b = budget_at(tmp_path)
    observe(b, 40.0)
    observe(b, 65.0)  # the weekly cap is reached; the week resets at WEEK_END
    afternoon = dt("2026-11-04T14:00+09:00")
    decision = Gate(NIGHT, b).decide(afternoon, five_hour(99.0, dt("2026-11-04T18:00+09:00")), 2.0)
    assert not decision.allowed
    assert decision.resume_at == WEEK_END  # later than the next night and the five-hour reset
    assert all(part in decision.reason for part in ("night window", "weekly cap", "five-hour"))
