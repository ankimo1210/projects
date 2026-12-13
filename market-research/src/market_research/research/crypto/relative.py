"""Price ratios, prior exposure estimates and non-overlapping historical episodes."""

from __future__ import annotations

from datetime import datetime
from itertools import pairwise
from typing import TYPE_CHECKING, Literal

import numpy as np
import pandas as pd

from .attribution import _check_axis

if TYPE_CHECKING:
    from .panel import Panel


def midrank(history: np.ndarray, value: float) -> float:
    """Fraction of prior valid ratios below the observation, counting ties by half."""
    sample = history[np.isfinite(history)]
    if not len(sample) or not np.isfinite(value):
        return np.nan
    return float(
        (np.count_nonzero(sample < value) + 0.5 * np.count_nonzero(sample == value)) / len(sample)
    )


def _ranks(ratio: np.ndarray, days: pd.DatetimeIndex, years: int) -> tuple[np.ndarray, np.ndarray]:
    cutoffs = days - pd.DateOffset(years=years)
    starts = days.searchsorted(cutoffs)
    valid = np.isfinite(ratio)
    prefix = np.r_[0, valid.cumsum()]
    counts = prefix[:-1] - prefix[starts]
    ranks = np.full(len(days), np.nan)
    if valid.any():
        # Even a dense series must span a full reference period.
        first = days[valid.argmax()]
        covered = (first <= cutoffs) & (counts >= 0.8 * (np.arange(len(days)) - starts))
        for i in np.flatnonzero(valid & covered):
            ranks[i] = midrank(ratio[starts[i] : i], ratio[i])
    return ranks, counts


def _rank_segments(
    panel: Panel, denominator: str, ratio: np.ndarray, days: pd.DatetimeIndex, years: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """An excluded ETF interval separates two potentially different share units."""
    flagged = np.zeros(len(days), dtype=bool)
    if denominator not in ("QQQ", "GLD") or panel.issues.empty:
        return (*_ranks(ratio, days, years), flagged)
    issues = panel.issues
    manual = (issues["asset"] == denominator) & issues["reason"].str.startswith(
        "区間除外　", na=False
    )
    resets = panel.levels.index.isin(issues.loc[manual, "end"])
    boundaries = np.r_[0, np.flatnonzero(resets), len(days)]
    ranks = np.full(len(days), np.nan)
    counts = np.zeros(len(days), dtype=int)
    for start, stop in pairwise(boundaries):
        if start == stop:
            continue
        segment = slice(start, stop)
        ranks[segment], counts[segment] = _ranks(ratio[segment], days[segment], years)
        if resets[start]:
            flagged[segment] = days[segment] - pd.DateOffset(years=years) < days[start]
    return ranks, counts, flagged


def _betas(ra: np.ndarray, rb: np.ndarray, window: int) -> np.ndarray:
    """Intercept-adjusted OLS slope on the previous paired valid changes."""
    valid = np.flatnonzero(np.isfinite(ra) & np.isfinite(rb))
    result = np.full(len(ra), np.nan)
    for i, stop in enumerate(np.searchsorted(valid, np.arange(len(ra)))):
        if stop < window:
            continue
        past = valid[stop - window : stop]
        x, y = rb[past], ra[past]
        # A constant compounded rate can acquire tiny nonzero variance in log differences.
        coef, _, rank, _ = np.linalg.lstsq(np.column_stack((np.ones(window), x)), y, rcond=None)
        if rank == 2:
            result[i] = coef[1]
    return result


def pair_history(panel: Panel, a: str, b: str, *, years: int, window: int) -> pd.DataFrame:
    """Keep one row per expected close, including unavailable observations."""
    allowed = {("ETH", "BTC")}
    if panel.clock == "ny":
        allowed.update({("BTC", "GLD"), ("BTC", "QQQ")})
    if panel.clock not in ("utc", "ny") or (a, b) not in allowed:
        raise ValueError("対象の時計で比較できるペアを指定してください。")
    if years not in (1, 3, 5) or window not in (90, 252):
        raise ValueError("過去1・3・5年と90または252区間を指定してください。")
    index = panel.levels.index
    _check_axis(index)
    if not panel.changes.index.equals(index):
        raise ValueError("価格と変化の時刻が一致しません。")
    left, right = panel.levels.reindex(columns=[a, b]).to_numpy(dtype=float, na_value=np.nan).T
    ra, rb = panel.changes.reindex(columns=[a, b]).to_numpy(dtype=float, na_value=np.nan).T
    good = (left > 0) & (right > 0) & np.isfinite(left) & np.isfinite(right)
    ratio = np.divide(left, right, where=good, out=np.full(len(index), np.nan))
    days = index.tz_convert("UTC").normalize()
    if panel.clock == "utc":
        days = days - pd.Timedelta(days=1)
    ranks, counts, rank_excluded = _rank_segments(panel, b, ratio, days, years)
    beta = _betas(ra, rb, window)
    return pd.DataFrame(
        {
            "ratio": ratio,
            "r_a": ra,
            "r_b": rb,
            "beta": beta,
            "adjusted": ra - beta * rb,
            "percentile": ranks,
            "n": counts,
            "rank_excluded": rank_excluded,
        },
        index=index,
    )


def similar_events(
    history: pd.DataFrame,
    end: datetime,
    *,
    side: Literal["low", "high"],
    horizon: int,
) -> pd.DataFrame:
    """First tail entries only. A censored or interrupted path gives no outcome."""
    _check_axis(history.index)
    if pd.Timestamp(end).tz is None or side not in ("low", "high") or horizon not in (5, 20):
        raise ValueError("終了時刻と分位の方向、5または20区間を指定してください。")
    selected = history.loc[:end]
    index = selected.index
    ranks = selected["percentile"].to_numpy(dtype=float, na_value=np.nan)
    levels = selected["ratio"].to_numpy(dtype=float, na_value=np.nan)
    observed = np.isfinite(ranks)
    extreme = ranks <= 0.1 if side == "low" else ranks >= 0.9
    # The first non-missing rank may itself be a candidate. After a later gap,
    # require a known non-tail observation before counting a fresh entry.
    starts = np.zeros(len(index), dtype=bool)
    if observed.any():
        starts[observed.argmax()] = True
    starts[1:] |= observed[:-1] & ~extreme[:-1]
    good = np.isfinite(levels) & (levels > 0)
    intervals = np.ones(len(index), dtype=bool)
    for leg in ("r_a", "r_b"):
        if leg in selected:
            intervals &= np.isfinite(selected[leg].to_numpy(dtype=float, na_value=np.nan))
    positions = []
    available = 0
    for i in np.flatnonzero(starts & observed & extreme):
        j = i + horizon
        if j >= len(index):
            break
        if i < available or not good[i : j + 1].all() or not intervals[i + 1 : j + 1].all():
            continue
        positions.append(i)
        available = j
    start = np.asarray(positions, dtype=int)
    stop = start + horizon
    changes = np.log(levels[stop]) - np.log(levels[start])
    return pd.DataFrame(
        {
            "maturity": index[stop],
            "change": changes,
            "reverted": changes > 0 if side == "low" else changes < 0,
        },
        index=index[start].rename("start"),
    )
