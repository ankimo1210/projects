"""Clock- and version-aware return panels with no forward fills."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from market_research.alfred import AlfredRequest
from market_research.contracts import Instrument, MacroObservation, PriceBar
from market_research.ingestion import cache_key
from market_research.providers import PriceRequest
from market_research.research.crypto.panel import ExclusionError, build_panel
from market_research.storage import ResearchStore

D0 = date(2026, 3, 6)  # Friday before US daylight savings
D1 = date(2026, 3, 9)
D2 = date(2026, 3, 10)
H0 = datetime(2026, 3, 6, 21, tzinfo=UTC)
H1 = datetime(2026, 3, 9, 20, tzinfo=UTC)
H2 = datetime(2026, 3, 10, 20, tzinfo=UTC)
OBS = datetime(2026, 3, 11, 15, tzinfo=UTC)


def prices(store, rows, *, asset="BTC", currency="USD", start=D0, end=D2, warn=None, frozen=None):
    etf = asset in ("QQQ", "GLD")
    market = {"QQQ": "XNAS", "GLD": "XNYS"}.get(asset, "CRYPTO")
    symbol = asset if etf else f"{asset}-{currency}"
    inst = Instrument(market, symbol, currency, "America/New_York" if etf else "UTC")
    provider = "yfinance" if etf else "coinbase"
    request = PriceRequest(inst, symbol, start, end)
    key = replace(cache_key(provider, request), interval="1d" if etf else "1h")
    if frozen is not None:
        info = json.loads(key.request_json)
        info["calendar"] = {
            "market": market if etf else "XNYS",
            "version": "old-release",
            "sessions": [
                {
                    "date": when.date().isoformat(),
                    "open": (when - timedelta(hours=6)).isoformat(),
                    "close": when.isoformat(),
                }
                for when in frozen
            ],
        }
        key = replace(key, request_json=json.dumps(info))
    bars = [
        PriceBar(
            inst,
            provider,
            key.interval,
            hour - timedelta(hours=6.5 if etf else 1),
            hour,
            OBS,
            OBS,
            value,
            "raw",
            str(value),
            provider_symbol=symbol,
            quality="warn" if hour == warn else "ok",
        )
        for hour, value in rows
    ]
    return store.save(key, repr(rows).encode(), observed_at=OBS, prices=bars).snapshot_id


def panel(store, ids, **kwargs):
    return build_panel(
        store,
        ids,
        start=D0,
        end=D2,
        as_of=kwargs.pop("as_of", OBS),
        clock=kwargs.pop("clock", "ny"),
        **kwargs,
    )


def test_no_bridge_across_gap(tmp_path):
    with ResearchStore(tmp_path) as store:
        btc = prices(store, [(H0, 100), (H2, 110)])
        eth = prices(store, [(H0, 20), (H1, 25), (H2, 30)], asset="ETH", warn=H2)
        view = panel(store, {"BTC": (btc,), "ETH": (eth,)})
        assert list(view.levels.index) == [H0, H1, H2]
        assert view.changes["BTC"].isna().all()
        assert view.changes.loc[H1, "ETH"] == pytest.approx(np.log(1.25))
        assert pd.isna(view.levels.loc[H2, "ETH"])
        assert set(view.issues["end"]) == {H1, H2}
        assert set(view.sources["snapshot_id"]) == {btc, eth}


def test_utc_labels_and_etf_exclusions(tmp_path):
    with ResearchStore(tmp_path) as store:
        midnight = datetime(2026, 3, 7, tzinfo=UTC)
        btc = prices(store, [(H0, 100), (midnight, 105), (H1, 110), (H2, 115)])
        qqq = prices(store, [(H0, 100), (H1, 50), (H2, 55)], asset="QQQ")
        ids = {"BTC": (btc,), "QQQ": (qqq,)}
        utc = panel(store, ids, clock="utc")
        assert utc.levels.index[0] == midnight
        assert list(utc.levels.columns) == ["BTC"]
        assert utc.levels.iloc[0, 0] == 105
        view = panel(store, ids, exclusions={("QQQ", D1): "分割確認待ち"})
        assert view.levels.loc[H0, "BTC"] == 100
        assert pd.isna(view.changes.loc[H1, "QQQ"])
        assert view.changes.loc[H2, "QQQ"] == pytest.approx(np.log(1.1))
        assert view.changes.loc[H1, "BTC"] == pytest.approx(np.log(1.1))
        assert any("分割" in r for r in view.issues.reason)


@pytest.mark.parametrize(
    "bad_day",
    [
        date(2026, 3, 7),  # Saturday
        date(2026, 3, 5),  # Outside the selected panel
        D1,  # Between two disjoint QQQ snapshot ranges
    ],
)
def test_exclusion_must_land_on_a_session_in_that_etfs_snapshots(tmp_path, bad_day):
    with ResearchStore(tmp_path) as store:
        first = prices(store, [(H0, 100)], asset="QQQ", end=D0)
        last = prices(store, [(H2, 110)], asset="QQQ", start=D2)
        gld = prices(store, [(H0, 30), (H1, 35), (H2, 40)], asset="GLD")
        ids = {"QQQ": (first, last), "GLD": (gld,)}
        with pytest.raises(ExclusionError, match=f"QQQ.*{bad_day}"):
            panel(store, ids, exclusions={("QQQ", bad_day): "分割確認待ち"})


def test_exclusions_of_unselected_etfs_do_not_affect_other_assets_or_utc(tmp_path):
    with ResearchStore(tmp_path) as store:
        qqq = prices(store, [(H0, 100)], asset="QQQ")
        btc = prices(store, [(H0, 105), (datetime(2026, 3, 7, tzinfo=UTC), 110)])
        exclusions = {("QQQ", date(2026, 3, 7)): "分割確認待ち"}
        ny = panel(store, {"BTC": (btc,)}, exclusions=exclusions)
        utc = panel(store, {"BTC": (btc,), "QQQ": (qqq,)}, clock="utc", exclusions=exclusions)
        assert ny.levels.loc[H0, "BTC"] == 105
        assert utc.levels.iloc[0, 0] == 110


def test_mismatched_usdt_or_hour(tmp_path):
    with ResearchStore(tmp_path) as store:
        wrong = prices(store, [(H0, 100)], currency="USDT")
        with pytest.raises(ValueError, match=wrong[:8]):
            panel(store, {"BTC": (wrong,)})
        mismatched = prices(store, [(H0, 100), (H1 + timedelta(hours=1), 102)])
        view = panel(store, {"BTC": (mismatched,)})
        assert pd.isna(view.levels.loc[H1, "BTC"])
        assert view.issues.loc[view.issues.end == H1, "snapshot_id"].iloc[0] == mismatched


def test_disjoint_versions(tmp_path):
    with ResearchStore(tmp_path) as store:
        first = prices(store, [(H0, 100)], end=D0)
        second = prices(store, [(H1, 110)], start=D1)
        overlap = prices(store, [(H0, 101)], end=D1)
        view = panel(store, {"BTC": (second, first)})
        assert view.changes.loc[H1, "BTC"] == pytest.approx(np.log(1.1))
        with pytest.raises(ValueError):
            panel(store, {"BTC": (overlap, second)})
        with pytest.raises(ValueError):
            panel(store, {"BTC": (first,)}, as_of=OBS - timedelta(hours=1))
        with pytest.raises(ValueError):
            panel(store, {"BTC": (first,)}, as_of=OBS.replace(tzinfo=None))


@pytest.mark.parametrize("asset", ["BTC", "QQQ"])
@pytest.mark.parametrize(
    "frozen",
    [
        [H0, H1 - timedelta(hours=3), H2],  # changed early close
        [H0, H2],  # previously closed exchange
        [H0, H0 + timedelta(days=1), H1, H2],  # previously open exchange
    ],
)
def test_changed_ny_sessions_require_reselection(tmp_path, asset, frozen):
    with ResearchStore(tmp_path) as store:
        sid = prices(store, [(H0, 100), (H1, 110)], asset=asset, frozen=frozen)
        ids = {asset: (sid,)}
        with pytest.raises(ValueError, match="取引日"):
            panel(store, ids)
        single = build_panel(store, ids, start=D0, end=D0, clock="ny", as_of=OBS)
        assert single.levels.loc[H0, asset] == 100
        if asset == "BTC":
            assert len(panel(store, ids, clock="utc").levels) == 5


def test_calendar_version_and_padding_do_not_change_actual_closes(tmp_path):
    with ResearchStore(tmp_path) as store:
        sid = prices(store, [(H0, 100), (H1, 101)], frozen=[H0 - timedelta(days=6), H0, H1, H2])
        assert panel(store, {"BTC": (sid,)}).changes.loc[H1, "BTC"] == pytest.approx(np.log(1.01))


def test_alfred_cannot_splice_distinct_vintages_even_for_disjoint_periods(tmp_path):
    with ResearchStore(tmp_path) as store:
        ids = []
        for d in (D0, D1):
            key = AlfredRequest("DFII10", "DFII10", d, d, "percent", "daily", "nsa").key
            row = MacroObservation(
                "DFII10",
                d,
                OBS,
                2.5,
                "alfred",
                "a",
                unit="percent",
                frequency="daily",
                seasonal_adjustment="nsa",
            )
            ids.append(
                store.save(key, d.isoformat().encode(), observed_at=OBS, macro=(row,)).snapshot_id
            )
        with pytest.raises(ValueError, match="1版"):
            panel(store, {"DFII10": tuple(ids)})


def test_unreleased_or_future_vintage(tmp_path):
    with ResearchStore(tmp_path) as store:
        key = AlfredRequest("DFII10", "DFII10", D0, D2, "percent", "daily", "nsa").key
        t1 = OBS - timedelta(days=1)
        a = MacroObservation(
            "DFII10",
            D0,
            t1,
            2.50,
            "alfred",
            "a",
            unit="percent",
            frequency="daily",
            seasonal_adjustment="nsa",
        )
        b = replace(a, period_start=D1, value=2.55)
        c = replace(
            a,
            period_start=D2,
            value=2.56,
            vintage_kind="estimated",
            release_precision="date",
            source_release_date=OBS.date(),
            release_at=OBS + timedelta(hours=13),
        )
        old = store.save(key, b"v1", observed_at=t1, macro=(a, b))
        new = store.save(
            key,
            b"v2",
            observed_at=OBS,
            macro=(a, b, c, replace(a, release_at=OBS, vintage_id="updated", value=2.6)),
        )
        early = panel(store, {"DFII10": (old.snapshot_id,)}, as_of=t1)
        revised = panel(store, {"DFII10": (new.snapshot_id,)})
        assert early.changes.loc[H1, "DFII10"] == pytest.approx(5)
        assert revised.changes.loc[H1, "DFII10"] == pytest.approx(-5)
        assert pd.isna(revised.levels.loc[H2, "DFII10"])
        assert (
            panel(store, {"DFII10": (new.snapshot_id,)}, as_of=OBS + timedelta(days=1)).levels.loc[
                H2, "DFII10"
            ]
            == 2.56
        )
        with pytest.raises(ValueError):
            panel(store, {"DFII10": (new.snapshot_id,)}, as_of=t1)
        bad = store.save(replace(key, currency="bp"), b"bp", observed_at=OBS, macro=(a,))
        with pytest.raises(ValueError):
            panel(store, {"DFII10": (bad.snapshot_id,)})


def test_nonpositive_dollar_index_is_unusable(tmp_path):
    with ResearchStore(tmp_path) as store:
        key = AlfredRequest("DTWEXBGS", "DTWEXBGS", D0, D2, "index", "daily", "nsa").key
        row = MacroObservation(
            "DTWEXBGS",
            D0,
            OBS,
            100.0,
            "alfred",
            "a",
            unit="index",
            frequency="daily",
            seasonal_adjustment="nsa",
        )
        snap = store.save(
            key,
            b"index",
            observed_at=OBS,
            macro=(
                row,
                replace(row, period_start=D1, value=101),
                replace(row, period_start=D2, value=0),
            ),
        )
        view = panel(store, {"DTWEXBGS": (snap.snapshot_id,)})
        assert view.changes.loc[H1, "DTWEXBGS"] == pytest.approx(np.log(1.01))
        assert pd.isna(view.levels.loc[H2, "DTWEXBGS"])
