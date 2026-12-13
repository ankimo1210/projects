"""Calendar and response boundaries for USD crypto closes."""

from datetime import UTC, date, datetime

import pandas as pd
import pytest
from market_research.coinbase import close_grid, parse_candles
from market_research.fetch import FetchError


def test_dst_early_close_and_holiday():
    grid = close_grid(date(2026, 3, 6), date(2026, 11, 27))
    assert grid.loc[date(2026, 3, 6), "ny_end"] == pd.Timestamp("2026-03-06 21:00Z")
    assert grid.loc[date(2026, 3, 9), "ny_end"] == pd.Timestamp("2026-03-09 20:00Z")
    assert pd.isna(grid.loc[date(2026, 11, 26), "ny_end"])
    assert grid.loc[date(2026, 11, 27), "ny_end"] == pd.Timestamp("2026-11-27 18:00Z")
    assert grid.loc[date(2026, 11, 27), "utc_end"] == pd.Timestamp("2026-11-28 00:00Z")


def test_weekend_only_and_bad_range():
    grid = close_grid(date(2026, 3, 7), date(2026, 3, 8))
    assert grid.ny_end.isna().all()
    assert grid.utc_end.to_list() == list(pd.date_range("2026-03-08", periods=2, tz="UTC"))
    with pytest.raises(ValueError):
        close_grid(date(2026, 3, 8), date(2026, 3, 7))


H1 = datetime.fromtimestamp(3600, UTC)
H2 = datetime.fromtimestamp(7200, UTC)


def test_only_requested_hours():
    raw = b"[[7200,1,4,2,4],[3600,1,4,2,3,10],[0,1,3,1,2],[3600,1,4,2,3]]"
    assert parse_candles(raw, H1, H2) == {H2: 3.0}


@pytest.mark.parametrize(
    "raw",
    [
        b"[[3600,1,4,2,3],[3600,1,4,2,4]]",
        b"[[3601,1,2,1,1]]",
        b"[[3600,1,2,1,0]]",
        b"[[3600,1,2,1,NaN]]",
        b"[[3600,1,2,1,true]]",
        b"[[3600,1,2,1]]",
        b"{}",
        b"bad",
    ],
)
def test_bad_data_fails_closed(raw):
    with pytest.raises(FetchError):
        parse_candles(raw, H1, H2)
