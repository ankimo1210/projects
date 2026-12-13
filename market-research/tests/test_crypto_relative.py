"""Relative valuation checks: historical rank, hedge exposure, non-overlapping episodes."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest


def _panel(n=390):
    index = pd.date_range("2022-01-02", periods=n, tz="UTC")
    b = np.where(np.arange(n) % 2, 0.04, -0.01)
    levels = pd.DataFrame(
        {"BTC": 100 * np.exp(np.cumsum(b)), "ETH": 50 * np.exp(np.cumsum(1.5 * b))}, index=index
    )
    return SimpleNamespace(clock="utc", levels=levels, changes=np.log(levels).diff())


def _pair(panel):
    from market_research.research.crypto.relative import pair_history

    return pair_history(panel, "ETH", "BTC", years=1, window=90)


def test_beta_adjusted_difference():
    panel = _panel(92)
    row = _pair(panel).iloc[-1]
    assert row.r_a == pytest.approx(0.06)
    assert row.r_b == pytest.approx(0.04)
    assert row.beta == pytest.approx(1.5)
    assert row.adjusted == pytest.approx(0, abs=1e-10)
    panel.changes.loc[panel.changes.index[-1], "ETH"] += 0.05
    shock = _pair(panel).iloc[-1]
    assert shock.beta == pytest.approx(1.5)
    assert shock.adjusted == pytest.approx(0.05)


def test_missing_or_constant_changes_cannot_supply_beta():
    panel = _panel(92)
    panel.changes.iloc[10, 0] = np.nan
    assert pd.isna(_pair(panel).iloc[-1].beta)
    panel.changes["BTC"] = 0.01
    assert pd.isna(_pair(panel).iloc[-1].beta)
    del panel.levels["ETH"]
    del panel.changes["ETH"]
    missing = _pair(panel)
    assert missing[["ratio", "r_a", "adjusted", "percentile"]].isna().all().all()


def test_constant_compounding_roundoff_does_not_create_a_beta():
    panel = _panel(100)
    panel.levels["BTC"] = np.exp(8 + np.arange(100) * 0.01)
    panel.changes = np.log(panel.levels).diff()
    assert pd.isna(_pair(panel).iloc[-1].beta)


def test_past_only_midrank():
    from market_research.research.crypto.relative import midrank

    assert midrank(np.array([1.0, 2.0, 2.0, 3.0]), 2.0) == pytest.approx(0.5)
    panel = _panel()
    t = panel.levels.index[365]
    panel.levels["BTC"] = 100.0
    panel.levels["ETH"] = 50.0
    panel.levels.loc[t, "ETH"] = 60.0
    before = _pair(panel)
    assert before.percentile.iloc[:365].isna().all()
    assert before.loc[t, "n"] == 365
    assert before.loc[t, "ratio"] == pytest.approx(0.6)
    assert before.loc[t, "percentile"] == pytest.approx(1)
    assert before.percentile.iloc[366] == pytest.approx(182 / 365)
    panel.levels.loc[panel.levels.index[366] :, "ETH"] = 1.0
    after = _pair(panel)
    pd.testing.assert_frame_equal(before.loc[:t], after.loc[:t])


def test_coverage_requires_eighty_percent_and_a_valid_current_ratio():
    panel = _panel(366)
    panel.levels.iloc[1:74, 0] = np.nan
    result = _pair(panel)
    assert result.n.iloc[-1] == 292
    assert pd.notna(result.percentile.iloc[-1])
    panel.levels.iloc[74, 0] = np.nan
    assert pd.isna(_pair(panel).percentile.iloc[-1])
    panel = _panel(366)
    panel.levels.iloc[:15, 0] = np.nan
    assert pd.isna(_pair(panel).percentile.iloc[-1])
    panel = _panel(366)
    panel.levels.iloc[-1, 0] = np.nan
    assert pd.isna(_pair(panel).percentile.iloc[-1])


def test_utc_leap_year_uses_session_date_instead_of_midnight_after_close():
    panel = _panel(791)
    # Feb 29 settles on March 1 UTC. Its 1y reference window starts Feb 28.
    result = _pair(panel)
    assert result.loc["2024-03-01", "n"] == 366
    assert result.loc["2024-02-29", "n"] == 365


def _etf_panel():
    index = pd.date_range("2016-01-01 21:00", "2026-01-15 21:00", freq="B", tz="UTC")
    levels = pd.DataFrame(
        {"BTC": 100.0, "ETH": 10.0, "QQQ": 20.0, "GLD": 50.0 + np.sin(np.arange(len(index)))},
        index=index,
    )
    split = pd.Timestamp("2021-01-05 21:00Z")
    levels.loc[split:, "GLD"] *= 0.5
    changes = np.log(levels).diff()
    changes.loc[split, "GLD"] = np.nan
    issues = pd.DataFrame({"asset": ["GLD"], "end": [split], "reason": ["区間除外　分割"]})
    return SimpleNamespace(clock="ny", levels=levels, changes=changes, issues=issues), split


@pytest.mark.parametrize("years", [1, 3, 5])
def test_split_restarts_only_reference_window_and_cannot_create_tail_event(years):
    from market_research.research.crypto.relative import pair_history, similar_events

    panel, split = _etf_panel()
    history = pair_history(panel, "BTC", "GLD", years=years, window=90)
    before = split - pd.offsets.BDay()
    anniversary = split + pd.DateOffset(years=years)
    crossing = history.loc[split : anniversary - pd.offsets.BDay()]
    assert pd.notna(history.at[before, "percentile"])
    assert crossing.percentile.isna().all()
    assert crossing.rank_excluded.all()
    assert crossing.n.tolist() == list(range(len(crossing)))
    assert history.at[anniversary, "n"] == len(crossing)
    assert pd.notna(history.at[anniversary, "percentile"])
    assert not history.at[anniversary, "rank_excluded"]
    assert not history.at[before, "rank_excluded"]
    assert split not in similar_events(history, history.index[-1], side="high", horizon=5).index
    panel.issues = panel.issues.iloc[:0]
    unfiltered = pair_history(panel, "BTC", "GLD", years=years, window=90)
    assert unfiltered.at[split, "percentile"] == 1.0
    pd.testing.assert_frame_equal(history.loc[:before], unfiltered.loc[:before])
    for name in ("ratio", "beta", "adjusted"):
        pd.testing.assert_series_equal(history[name], unfiltered[name])


def test_multiple_resets_ignore_unrelated_pairs_and_ordinary_missing_observations():
    from market_research.research.crypto.relative import pair_history

    panel, split = _etf_panel()
    reset = split + pd.offsets.BDay(10)
    missing = split + pd.offsets.BDay(12)
    panel.issues.loc[1] = ("GLD", reset, "区間除外　別の異常値")
    panel.issues.loc[2] = ("GLD", missing, "終値欠測")
    panel.levels.loc[missing, "GLD"] = np.nan
    panel.changes.loc[[reset, missing, missing + pd.offsets.BDay()], "GLD"] = np.nan
    h = pair_history(panel, "BTC", "GLD", years=1, window=90)
    assert h.at[reset, "n"] == 0
    assert h.at[missing + pd.offsets.BDay(), "n"] == 2
    assert h.at[split + pd.DateOffset(years=1), "rank_excluded"]
    assert not h.at[reset + pd.DateOffset(years=1), "rank_excluded"]
    assert pd.notna(h.at[reset + pd.DateOffset(years=1), "percentile"])
    for a, b in [("ETH", "BTC"), ("BTC", "QQQ")]:
        other = pair_history(panel, a, b, years=1, window=90)
        assert not other.rank_excluded.any()
        assert other.at[split, "n"] > 250
        assert other.at[reset, "percentile"] == 0.5


def test_nonoverlap_and_maturity():
    from market_research.research.crypto.relative import similar_events

    dates = pd.date_range("2023-01-01", periods=15, tz="UTC")
    h = pd.DataFrame({"ratio": np.arange(100.0, 115.0), "percentile": 0.50}, index=dates)
    h.loc[dates[[0, 1, 3, 7, 12]], "percentile"] = 0.1
    events = similar_events(h, dates[13], side="low", horizon=5)
    assert events.index.tolist() == [dates[0], dates[7]]
    assert events.maturity.tolist() == [dates[5], dates[12]]
    assert events.change.iloc[0] == pytest.approx(np.log(1.05))
    assert events.reverted.all()
    assert similar_events(h, dates[13], side="high", horizon=5).empty
    assert similar_events(h, dates[13], side="low", horizon=20).empty


def test_dont_restart_episode_after_maturity_or_missing_rank():
    from market_research.research.crypto.relative import similar_events

    dates = pd.date_range("2023-01-01", periods=30, tz="UTC")
    h = pd.DataFrame({"ratio": np.arange(100.0, 70.0, -1), "percentile": 0.9}, index=dates)
    h.loc[dates[[0, 12]], "percentile"] = np.nan
    h.loc[dates[19], "percentile"] = 0.8
    events = similar_events(h, dates[-1], side="high", horizon=5)
    assert events.index.tolist() == [dates[1], dates[20]]
    assert events.reverted.all()
    assert events.change.iloc[-1] == pytest.approx(np.log(75 / 80))


def test_incomplete_path_and_excluded_return_are_never_counted():
    from market_research.research.crypto.relative import similar_events

    dates = pd.date_range("2023-01-01", periods=24, tz="UTC")
    h = pd.DataFrame(
        {"ratio": np.arange(100.0, 124.0), "percentile": 0.5, "r_a": 0.01, "r_b": 0.02}, index=dates
    )
    h.loc[dates[[0, 6, 12]], "percentile"] = 0.95
    h.loc[dates[2], "ratio"] = np.nan
    h.loc[dates[8], "r_b"] = np.nan
    events = similar_events(h, dates[-1], side="high", horizon=5)
    assert events.index.tolist() == [dates[12]]
    assert not events.reverted.iloc[0]


def test_invalid_order_and_utc_cross_market_pair_are_rejected():
    from market_research.research.crypto.relative import pair_history

    panel = _panel()
    with pytest.raises(ValueError):
        pair_history(panel, "BTC", "GLD", years=1, window=90)
    panel.changes = panel.changes.iloc[::-1]
    with pytest.raises(ValueError):
        _pair(panel)
