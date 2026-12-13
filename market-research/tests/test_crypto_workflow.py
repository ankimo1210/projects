"""Two years of deterministic provider responses through to the offline saved-data UI."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from math import sin
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from market_research.alfred import AlfredRequest, ingest_alfred
from market_research.calendars import auto_session_calendar
from market_research.coinbase import ingest_closes
from market_research.contracts import Instrument
from market_research.ingestion import ingest_prices
from market_research.providers import PriceRequest
from market_research.storage import ResearchStore

START, END = date(2024, 1, 1), date(2025, 12, 31)
OBSERVED = datetime(2026, 1, 2, 12, tzinfo=UTC)
SHOCK = date(2025, 12, 29)
ASSETS = {"BTC": 40000, "ETH": 2100, "SOL": 120, "ADA": 0.7, "XRP": 1.2}


def _now():
    return OBSERVED


class _CandleSource:
    def get(self, url, *, params, headers):
        asset = url.split("/")[-2].removesuffix("-USD")
        frequency = 0.04 + 0.013 * list(ASSETS).index(asset)
        first, stop = (datetime.fromisoformat(params[k]) for k in ("start", "end"))
        candles = []
        # Only hours that could end at midnight or a US market close have ticks.
        day = first
        while day < stop:
            i = (day.date() - START).days
            jump = 0.12 if asset == "BTC" and day.date() >= SHOCK else 0
            for hour in (16, 17, 19, 20, 23):
                when = day.replace(hour=hour)
                price = ASSETS[asset] * (
                    1 + 0.0002 * i + 0.08 * sin(frequency * i) + jump + 0.0001 * hour
                )
                candles.append([int(when.timestamp()), price, price, price, price, 1])
            day += timedelta(days=1)
        return json.dumps(candles[::-1]).encode()


def _history(symbol, start, end):
    days = auto_session_calendar("XNYS", start, end - timedelta(days=1)).sessions
    frequency = 0.058 if symbol == "QQQ" else 0.073
    prices = [300 + 20 * sin(frequency * (d - START).days) for d in days]
    return pd.DataFrame(
        {"Close": prices}, index=pd.DatetimeIndex(list(days), tz="America/New_York")
    )


class _MacroSource:
    def get(self, url, *, params):
        index = params["series_id"] == "DTWEXBGS"
        observations = []
        for i, day in enumerate(auto_session_calendar("XNYS", START, END).sessions):
            value = 115 + sin(0.057 * i) if index else 2 + 0.1 * sin(0.132 * i)
            observations.append(
                {
                    "date": day.isoformat(),
                    "value": str(value),
                    "realtime_start": day.isoformat(),
                    "realtime_end": "9999-12-31",
                }
            )
        return json.dumps(
            {"offset": 0, "count": len(observations), "observations": observations}
        ).encode()


def seed_crypto_history(root: Path) -> dict[str, tuple[str, ...]]:
    """Seed an isolated test data directory; no network or account access."""
    ids = {}
    with ResearchStore(root) as store:
        store.con.execute("SET threads=1")
        with patch("market_research.coinbase.time"):
            for asset in ASSETS:
                ids[asset] = tuple(
                    ingest_closes(
                        store,
                        f"{asset}-USD",
                        date(yr, 1, 1),
                        date(yr, 12, 31),
                        client=_CandleSource(),
                        now=_now,
                    ).snapshot_id
                    for yr in (2024, 2025)
                )
        with patch("market_research.providers._history", _history):
            for symbol, market in (("QQQ", "XNAS"), ("GLD", "XNYS")):
                request = PriceRequest(
                    Instrument(market, symbol, "USD", "America/New_York"), symbol, START, END
                )
                ids[symbol] = (
                    ingest_prices(store, "yfinance", request, now=_now).snapshot.snapshot_id,
                )
        for series, unit in (("DFII10", "percent"), ("DTWEXBGS", "index")):
            request = AlfredRequest(series, series, START, END, unit, "daily", "nsa")
            ids[series] = (
                ingest_alfred(
                    store, request, client=_MacroSource(), api_key="fixture-only", now=_now
                ).snapshot.snapshot_id,
            )
    return ids


def test_offline_round_trip(tmp_path, crypto_app):
    seed_crypto_history(tmp_path)
    app = crypto_app()
    app.button(key="crypto_latest").click().run()
    assert not app.exception
    assert app.radio(key="crypto_view").value == "概況"
    assert app.session_state["crypto_end"] == pd.Timestamp("2025-12-31 21:00Z")
    app.button(key="crypto_residual").click().run()
    assert not app.exception
    assert app.radio(key="crypto_view").value == "変動要因"
    assert app.session_state["crypto_end"] == pd.Timestamp("2025-12-29 21:00Z")
    app.checkbox(key="crypto_macro").check().run()
    app.checkbox(key="crypto_peers").check().run()
    assert not app.exception
    assert any("M2による改善幅" in w.value for w in app.caption)
    assert any("1bp" in w.value and "観測時刻" in w.value for w in app.caption)
    assert any(m.label == "残差（対数 × 100）" for m in app.metric)
    app.radio(key="crypto_view").set_value("相対価格").run()
    assert not app.exception
    assert app.session_state["crypto_end"] == pd.Timestamp("2025-12-29 21:00Z")
    assert any(w.label == "ETH/BTC" for w in app.metric)
    assert any("GLD口数" in w.value for w in app.caption)
    app.radio(key="crypto_view").set_value("評価・逆算").run()
    assert not app.exception
    assert app.session_state["crypto_end"] == pd.Timestamp("2025-12-29 21:00Z")
    app.number_input(key="btc_probability").set_value(50.0).run()
    needed = next(m.value for m in app.metric if m.label == "必要な定着時総額（兆USD）")
    app.radio(key="crypto_view").set_value("概況").run()
    assert any("定着する確率 50.0%" in w.value for w in app.caption)
    app.radio(key="crypto_view").set_value("評価・逆算").run()
    assert any(m.value == needed for m in app.metric)
    app.radio(key="crypto_clock").set_value("UTC日末").run()
    assert not app.exception
    assert app.session_state["crypto_end"].hour == 0


def test_bad_etf_input_preserves_last_valid_exclusion(tmp_path, crypto_app):
    seed_crypto_history(tmp_path)
    app = crypto_app()
    app.button(key="crypto_latest").click().run()
    app.selectbox(key="crypto_end").select_index(2).run()
    before = app.session_state["crypto_end"]
    app.text_area(key="crypto_exclusions").set_value("QQQ,2025-12-23,分割").run()
    assert any("除外" in c.value and "基準日" in c.value for c in app.caption)
    for invalid in ("QQQ,2025-12-25,休場日", "QQQ,2025-12-2,日付", "QQQ,2025-12-23,"):
        app.text_area(key="crypto_exclusions").set_value(invalid).run()
        assert not app.exception
        assert any("直前の有効" in m.value for m in app.error)
        assert app.session_state["crypto_end"] == before
        with patch("market_research.research.crypto.panel.build_panel") as build:
            app.run()
            build.assert_not_called()
        assert not app.exception
        assert any("直前の有効" in m.value for m in app.error)
        assert pd.isna(
            app.session_state["_crypto_panel"].changes.at[pd.Timestamp("2025-12-23 21:00Z"), "QQQ"]
        )
        assert any(w.label == "BTC / USD" and w.value != "—" for w in app.metric)
    app.radio(key="crypto_view").set_value("相対価格").run()
    app.radio(key="crypto_pair").set_value("BTC/QQQ").run()
    assert any("除外区間" in w.value for w in app.caption)
    app.text_area(key="crypto_exclusions").set_value("").run()
    assert not app.error
    assert not any("除外区間" in w.value for w in app.caption)
