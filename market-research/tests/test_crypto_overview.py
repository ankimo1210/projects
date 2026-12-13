from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from market_research.research.crypto.valuation import Scenario


def test_only_full_period_and_latest_available():
    from market_research.research.crypto.overview import overview

    idx = pd.date_range("2026-01-05 21:00", periods=4, tz="UTC")
    prices = pd.DataFrame(
        {
            "BTC": [100, 105, 110, 200],
            "ETH": [10, 11, np.nan, 12],
            "GLD": [200, 201, 202, 203],
            "DFII10": [2.6, 2.5, 2.4, 2.5],
        },
        index=idx,
    )
    changes = np.log(prices).diff()
    changes.loc[idx[1], "GLD"] = np.nan
    panel = SimpleNamespace(levels=prices, changes=changes)
    result = overview(panel, idx[2], 2)
    assert result.loc["BTC", "change"] == pytest.approx(0.10)
    assert result.loc["BTC", "close"] == 110
    assert result.loc["ETH", "latest"] == idx[1]
    assert pd.isna(result.loc["ETH", "close"])
    assert result.loc["GLD", "n"] == 1
    assert pd.isna(result.loc["GLD", "change"])
    assert "DFII10" not in result.index
    assert pd.isna(overview(panel, idx[1], 2).loc["BTC", "change"])
    with pytest.raises(ValueError):
        overview(panel, idx[1], 0)


def test_implied_history_preserves_index_and_missing_days():
    from market_research.research.crypto.overview import implied_history

    s = Scenario(14e12, 0.2, 0.7, 0, 21e6, 5, 0.1)
    idx = pd.date_range("2026-03-01", periods=3, tz="UTC")
    prices = pd.Series([47700.0, np.nan, 23850.0], index=idx)
    out = implied_history(prices, s)
    assert out.index.equals(idx)
    assert out.required_total.iloc[0] == pytest.approx(2304639810000.0)
    assert out.required_share.iloc[2] == pytest.approx(0.0823085646)
    assert pd.isna(out.required_share.iloc[1])
