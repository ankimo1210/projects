def test_empty_example_and_reset(crypto_app):
    app = crypto_app()
    assert any("保存価格なし" in x.value for x in app.info)
    assert not app.metric
    app.button(key="crypto_open_example").click().run()
    assert not app.exception
    assert any("57,953" in x.value for x in app.metric)
    app.sidebar.radio(key="saved_view").set_value("市場全般").run()
    assert not app.exception
    assert not any("57,953" in x.value for x in app.metric)


def _seed_recent(tmp_path, bad_macro=False, with_eth=False):
    import json
    from datetime import UTC, date, datetime

    from market_research.coinbase import ingest_closes
    from market_research.storage import CacheKey, ResearchStore

    class Candles:
        def get(self, url, *, params, headers):
            t0, t1 = (int(datetime.fromisoformat(params[x]).timestamp()) for x in ("start", "end"))
            price = 3 if "ETH-USD" in url else 5
            return json.dumps([[t, 1, 7, 2, price] for t in range(t0, t1, 3600)]).encode()

    now = datetime(2026, 4, 1, tzinfo=UTC)
    with ResearchStore(tmp_path) as store:
        ingest_closes(
            store, "BTC-USD", date(2026, 3, 2), date(2026, 3, 10), client=Candles(), now=lambda: now
        )
        if with_eth:
            return ingest_closes(
                store,
                "ETH-USD",
                date(2026, 3, 2),
                date(2026, 3, 10),
                client=Candles(),
                now=lambda: now,
            ).raw_path
        if bad_macro:
            store.save(
                CacheKey(
                    "alfred",
                    "macro",
                    "DFII10",
                    "daily",
                    "bp",
                    "none",
                    request_json=json.dumps(
                        {
                            "start": "2026-03-02",
                            "end": "2026-03-31",
                            "series_id": "DFII10",
                            "seasonal_adjustment": "nsa",
                        }
                    ),
                ),
                b"{}",
                observed_at=now,
            )


def test_damaged_raw_keeps_cached_healthy_series_until_repair(tmp_path, crypto_app):
    from unittest.mock import patch

    eth = _seed_recent(tmp_path, with_eth=True)
    data = eth.read_bytes()
    app = crypto_app()
    app.button(key="crypto_latest").click().run()
    assert any(m.label == "ETH / USD" and m.value == "3.00" for m in app.metric)
    eth.write_bytes(b"damaged")
    app.run()
    assert any("ETH" in w.value and "hash" in w.value for w in app.warning)
    assert any(m.label == "ETH / USD" and m.value == "—" for m in app.metric)
    with patch("market_research.research.crypto.panel.build_panel") as build:
        app.selectbox(key="crypto_end").select_index(1).run()
        build.assert_not_called()
    assert not app.exception
    assert any("ETH" in w.value for w in app.warning)
    assert any(m.label == "BTC / USD" and m.value == "5.00" for m in app.metric)
    eth.write_bytes(data)
    app.run()
    assert not app.warning
    assert any(m.label == "ETH / USD" and m.value == "3.00" for m in app.metric)


def test_transient_read_after_hash_verification_is_retried(tmp_path, crypto_app):
    from unittest.mock import patch

    from market_research.research.crypto.panel import build_panel

    _seed_recent(tmp_path, with_eth=True)
    app = crypto_app()

    def unavailable(store, ids, **kwargs):
        if "ETH" in ids:
            raise OSError("temporary read error")
        return build_panel(store, ids, **kwargs)

    with patch("market_research.research.crypto.panel.build_panel", side_effect=unavailable):
        app.button(key="crypto_latest").click().run()
        assert any("temporary read error" in w.value for w in app.warning)
        assert any(m.label == "BTC / USD" and m.value == "5.00" for m in app.metric)
    app.run()
    assert not app.warning
    assert any(m.label == "ETH / USD" and m.value == "3.00" for m in app.metric)


def test_unrelated_invalid_snapshot_preserves_btc(tmp_path, crypto_app):
    from unittest.mock import patch

    _seed_recent(tmp_path, bad_macro=True)
    app = crypto_app()
    app.button(key="crypto_latest").click().run()
    assert any("DFII10" in w.value for w in app.warning)
    assert any(m.label == "BTC / USD" and m.value == "5.00" for m in app.metric)
    with patch("market_research.research.crypto.panel.build_panel") as build:
        app.selectbox(key="crypto_end").select_index(1).run()
        assert not app.exception
        assert any("DFII10" in w.value for w in app.warning)
        build.assert_not_called()
    app.radio(key="crypto_clock").set_value("UTC日末").run()
    assert not app.exception
    assert app.session_state["crypto_end"].hour == 0
    app.radio(key="crypto_clock").set_value("NY引け").run()
    assert not app.exception
    assert app.session_state["crypto_end"].hour == 20


def test_prefer_long_history_then_newest_without_overlapping_ranges():
    from datetime import date
    from types import SimpleNamespace

    from market_research.app_crypto import _preferred

    day = date(2026, 1, 1)
    week = date(2026, 1, 7)
    last = date(2026, 12, 31)
    choices = {
        "past": ("BTC", date(2025, 1, 1), date(2025, 12, 31)),
        "old": ("BTC", day, last),
        "new": ("BTC", day, last),
        "probe": ("BTC", day, week),
        "rates": ("DFII10", day, last),
        "short": ("DFII10", day, week),
    }
    snapshots = {sid: SimpleNamespace(observed_at=i) for i, sid in enumerate(choices)}
    ids, skipped = _preferred(choices, snapshots)
    assert set(ids) == {"past", "new", "rates"}
    assert skipped == 2


def test_refresh_time_shows_new_snapshots_only_when_requested(tmp_path, crypto_app):
    _seed_recent(tmp_path)
    app = crypto_app()
    app.text_input(key="saved_as_of").set_value("2026-03-15T12:00:00Z").run()
    assert any("基準時刻より後" in w.value for w in app.caption)
    assert not app.multiselect(key="crypto_ids").options
    app.button(key="saved_now").click().run()
    assert not app.exception
    assert len(app.multiselect(key="crypto_ids").options) == 1
    assert not app.multiselect(key="crypto_ids").value


def test_changing_exclusions_keeps_selected_day_and_inputs(tmp_path, crypto_app):
    _seed_recent(tmp_path)
    app = crypto_app()
    app.button(key="crypto_latest").click().run()
    picker = app.selectbox(key="crypto_end")
    picker.select_index(2).run()
    past = app.session_state["crypto_end"]
    exclusion = "QQQ,2026-03-03,分割"
    app.text_area(key="crypto_exclusions").set_value(exclusion).run()
    assert not app.exception
    assert app.session_state["crypto_end"] == past
    app.radio(key="crypto_clock").set_value("UTC日末").run()
    app.radio(key="crypto_clock").set_value("NY引け").run()
    assert app.text_area(key="crypto_exclusions").value == exclusion


def test_explicit_local_crypto_link_only_initializes_once(tmp_path, monkeypatch):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    _seed_recent(tmp_path)
    monkeypatch.setenv("MARKET_RESEARCH_DATA_ROOT", str(tmp_path))
    app = AppTest.from_file(str(Path(__file__).parents[1] / "app" / "main.py"), default_timeout=15)
    app.query_params["view"] = "crypto"
    app.query_params["snapshot"] = "latest"
    app.run()
    assert not app.exception
    assert any(m.label == "BTC / USD" and m.value == "5.00" for m in app.metric)
    app.sidebar.multiselect(key="crypto_ids").set_value([]).run()
    assert not app.metric
