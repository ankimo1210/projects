from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest


def test_missing_macro_is_shown_without_switch():
    app = AppTest.from_string("""
from types import SimpleNamespace
import pandas as pd
from market_research.research.crypto.attribution import attribute
from market_research.app_crypto_attribution import render_attribution
frame = pd.DataFrame({"BTC":[.01]*5},index=pd.date_range("2026-03-01",periods=5,tz="UTC"))
a=attribute(SimpleNamespace(changes=frame,clock="ny"),"BTC",window=90,macro=True,peers=False)
render_attribution(a,"BTC",frame.index[-1],1)
""").run()
    assert not app.exception
    assert any("DTWEXBGS" in w.value for w in app.warning)


def test_waterfall_and_earliest_largest_residual_is_not_future():
    from market_research.app_crypto_attribution import largest_residual, waterfall

    parts = pd.DataFrame(
        {"intercept": [0.0, 0.0, 0.0], "QQQ": [0.01, -0.01, 0.0], "residual": [0.04, -0.04, 0.1]},
        index=pd.date_range(datetime(2026, 1, 1, tzinfo=UTC), periods=3),
    )
    assert largest_residual(parts, parts.index[1], 2) == parts.index[1]
    assert largest_residual(parts, parts.index[0], 2) is None
    parts.loc[parts.index[0], "residual"] = np.nan
    assert largest_residual(parts, parts.index[1], 2) is None
    total = pd.Series({"intercept": 0.01, "QQQ": 0.02, "residual": -0.06})
    bars = waterfall(total).data[0]
    assert list(bars.measure) == ["relative"] * 3 + ["total"]
    assert sum(bars.y[:-1]) == pytest.approx(-3)
