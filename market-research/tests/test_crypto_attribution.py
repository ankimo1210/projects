"""Checks for the lagged, descriptive crypto return decomposition."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest


def _panel(n=110):
    rng = np.random.default_rng(10)
    index = pd.date_range("2023-01-03 21:00", periods=n, freq="B", tz="UTC")
    x = pd.DataFrame(
        rng.normal(0, 0.01, (n, 4)), index=index, columns=["QQQ", "GLD", "DFII10", "DTWEXBGS"]
    )
    x["DFII10"] *= 500
    x["BTC"] = 0.002 + 1.5 * x["QQQ"] - 0.25 * x["GLD"]
    x["ETH"] = x["BTC"] - 0.001 * x["DFII10"] + 0.3 * x["DTWEXBGS"]
    return SimpleNamespace(clock="ny", changes=x)


def test_future_shock_does_not_change_beta():
    from market_research.research.crypto.attribution import attribute

    panel = _panel()
    t = panel.changes.index[93]
    base = attribute(panel, "BTC", window=90, macro=False, peers=False)
    panel.changes.loc[t:, "BTC"] += 0.03
    shocked = attribute(panel, "BTC", window=90, macro=False, peers=False)
    assert base.betas.loc[t, "QQQ"] == pytest.approx(1.5)
    assert base.betas.loc[t, "GLD"] == pytest.approx(-0.25)
    assert base.parts.loc[t, "intercept"] == pytest.approx(0.002)
    np.testing.assert_allclose(base.betas.loc[t], shocked.betas.loc[t], atol=1e-10)
    assert shocked.parts.loc[t, "residual"] - base.parts.loc[t, "residual"] == pytest.approx(0.03)
    assert base.diagnostics.loc[t, "train_start"] == panel.changes.index[3]
    assert base.diagnostics.loc[t, "train_end"] == panel.changes.index[92]
    assert base.parts.iloc[:90].isna().all().all()
    np.testing.assert_allclose(
        shocked.parts.iloc[90:].sum(axis=1), panel.changes["BTC"].iloc[90:], atol=1e-10
    )


def test_macro_bp_and_missing_column():
    from market_research.research.crypto.attribution import attribute

    panel = _panel()
    result = attribute(panel, "ETH", window=90, macro=True, peers=False)
    assert result.betas.iloc[-1]["DFII10"] == pytest.approx(-0.001)
    assert result.betas.iloc[-1]["DTWEXBGS"] == pytest.approx(0.3)
    del panel.changes["DTWEXBGS"]
    missing = attribute(panel, "ETH", window=90, macro=True, peers=False)
    assert "DTWEXBGS" in missing.diagnostics.iloc[-1]["reason"]
    assert missing.parts.isna().all().all()


def test_peer_overlap():
    from market_research.research.crypto.attribution import attribute

    panel = _panel(91)
    x = panel.changes
    # Four orthogonal columns over exactly 90 training periods.
    theta = np.arange(91) * (2 * np.pi / 90)
    x["QQQ"] = 0.01 * np.sin(theta)
    x["GLD"] = 0.01 * np.cos(theta)
    extra = 0.02 * np.cos(2 * theta)
    x["BTC"] = 0.003 + 0.7 * x["GLD"] + 1.8 * extra
    x["SOL"] = 3 * x["QQQ"] + 3 * extra
    x["ADA"] = 2 * x["GLD"]
    x["XRP"] = x["GLD"]
    x["ETH"] = np.nan
    result = attribute(panel, "BTC", window=90, macro=False, peers=True)
    assert result.betas.iloc[-1]["peers"] == pytest.approx(1.8)
    assert result.parts.iloc[-1]["peers"] == pytest.approx(0.036)
    assert result.parts.iloc[-1]["residual"] == pytest.approx(0, abs=1e-10)
    assert result.diagnostics.iloc[-1]["M1"] == pytest.approx(0.010)
    assert result.diagnostics.iloc[-1]["M2"] == pytest.approx(0.046)
    x["SOL"] = 3 * x["QQQ"]
    redundant = attribute(panel, "BTC", window=90, macro=False, peers=True)
    assert redundant.parts.iloc[-1].isna().all()
    assert pd.isna(redundant.diagnostics.iloc[-1]["M2"])
    assert redundant.diagnostics.iloc[-1]["reason"]
    x.loc[x.index[-1], "SOL"] = np.nan
    gap = attribute(panel, "BTC", window=90, macro=False, peers=True)
    assert "SOL" in gap.diagnostics.iloc[-1]["reason"]


def test_bounded_history_excludes_missing_rows_but_does_not_stretch_forever():
    from market_research.research.crypto.attribution import attribute

    panel = _panel(184)
    panel.changes.loc[panel.changes.index[93:183], "QQQ"] = np.nan
    valid = attribute(panel, "BTC", window=90, macro=False, peers=False)
    assert valid.diagnostics.iloc[-1]["n"] == 90
    assert valid.diagnostics.iloc[-1]["train_start"] == panel.changes.index[3]
    panel.changes.loc[panel.changes.index[3], "GLD"] = np.nan
    short = attribute(panel, "BTC", window=90, macro=False, peers=False)
    assert short.diagnostics.iloc[-1]["n"] == 89
    assert short.parts.iloc[-1].isna().all()


@pytest.mark.parametrize("constant", [True, False])
def test_rank_deficient_model_is_withheld(constant):
    from market_research.research.crypto.attribution import attribute

    panel = _panel()
    panel.changes["QQQ"] = 0.1 if constant else panel.changes["GLD"] * 2
    result = attribute(panel, "BTC", window=90, macro=False, peers=False)
    assert result.parts.isna().all().all()
    assert result.diagnostics.iloc[-1]["reason"]


def test_common_sample_and_negative_score():
    from market_research.research.crypto.attribution import score

    d = pd.DataFrame(
        {
            "actual": [1.0, 0.0, 3.0],
            "M0": [0.0, 0.0, 0.0],
            "M1": [-1.0, 0.0, 3.0],
            "M2": [1.0, 0.0, np.nan],
        }
    )
    out = score(d, ("M0", "M1", "M2"))
    assert out["n"].tolist() == [2, 2, 2]
    assert out.loc["M1", "improvement"] == pytest.approx(-3)
    assert out.loc["M1", "rmse"] == pytest.approx(np.sqrt(2))
    assert out.loc["M2", "improvement"] == pytest.approx(1)
    assert score(d, ("M1",)).loc["M1", "improvement"] == pytest.approx(0.6)
    assert pd.isna(score(d.iloc[[1]], ("M1",)).loc["M1", "improvement"])
    empty = score(d.iloc[0:0], ("M1",))
    assert empty.loc["M1", "n"] == 0
    assert pd.isna(empty.loc["M1", "rmse"])


def test_waterfall_reconciles_and_never_skips_incomplete_intervals():
    from market_research.research.crypto.attribution import attribute, summarize

    panel = _panel()
    end = panel.changes.index[-1]
    panel.changes.loc[panel.changes.index[-2:], "BTC"] = np.log([1.10, 0.90])
    a = attribute(panel, "BTC", window=90, macro=False, peers=False)
    total = summarize(a, end, 2)
    assert total.sum() == pytest.approx(np.log(0.99))
    assert np.expm1(total.sum()) == pytest.approx(-0.01)
    assert summarize(a, end + pd.Timedelta(days=1), 2).isna().all()
    assert summarize(a, end, 21).isna().all()
    panel.changes.loc[panel.changes.index[-2], "GLD"] = np.nan
    incomplete = attribute(panel, "BTC", window=90, macro=False, peers=False)
    assert summarize(incomplete, end, 2).isna().all()


def test_refuse_invalid_time_axis_or_clock():
    from market_research.research.crypto.attribution import attribute

    panel = _panel()
    panel.clock = "utc"
    with pytest.raises(ValueError):
        attribute(panel, "BTC", window=90, macro=False, peers=False)
    panel.clock = "ny"
    panel.changes = panel.changes.iloc[::-1]
    with pytest.raises(ValueError):
        attribute(panel, "BTC", window=90, macro=False, peers=False)
