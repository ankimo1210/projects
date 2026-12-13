"""Exercise CoinBase pagination, immutable observations and command-line output."""

import json
import runpy
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from market_research.coinbase import ingest_closes
from market_research.fetch import FetchError, HttpClient
from market_research.storage import ResearchStore

START = date(2026, 3, 2)
END = date(2026, 3, 14)
NOW = datetime(2026, 4, 1, tzinfo=UTC)


class FakeHTTP:
    def __init__(self, *, bad_page=None, price=100):
        self.calls = []
        self.bad_page = bad_page
        self.price = price

    def get(self, url, *, params, headers=None):
        if (
            not headers
            or headers.get("Accept") != "application/json"
            or not headers.get("User-Agent")
        ):
            raise FetchError("authentication", status=403)
        self.calls.append((url, params))
        if len(self.calls) == self.bad_page:
            raise FetchError("server")
        start, end = (int(datetime.fromisoformat(params[k]).timestamp()) for k in ("start", "end"))
        return json.dumps(
            [[s, 1, 200, 3, self.price, 5] for s in range(end, start - 3601, -3600)]
        ).encode()


def test_page_boundary_and_last_hour(tmp_path):
    with ResearchStore(tmp_path) as store:
        client = FakeHTTP()
        snap = ingest_closes(store, "BTC-USD", START, END, client=client, now=lambda: NOW)
        view = store.snapshot_price_view(snap, NOW)
        assert len(client.calls) == 2
        assert client.calls[0][1]["end"] == client.calls[1][1]["start"]
        assert client.calls[0][1]["granularity"] == 3600
        assert (snap.key.identity, snap.key.interval, snap.key.currency) == (
            "CRYPTO:BTC-USD",
            "1h",
            "USD",
        )
        assert len(view.bars) == 23  # 13 calendar days, 10 equity closes
        assert all(b.bar_end - b.bar_start == timedelta(hours=1) for b in view.bars)
        assert all(b.bar_end <= NOW == b.observed_at == b.available_at for b in view.bars)
        assert view.bars[-1].bar_end == datetime(2026, 3, 15, tzinfo=UTC)
        assert json.loads(snap.key.request_json)["calendar"]["hash"]
        pages = json.loads(store.read_raw(snap))["pages"]
        assert len(pages) == 2 and json.loads(pages[0]["body"])[0][4] == 100
        updated = ingest_closes(
            store,
            "BTC-USD",
            START,
            END,
            client=FakeHTTP(price=120),
            now=lambda: NOW + timedelta(hours=2),
        )
        assert updated.snapshot_id != snap.snapshot_id
        assert store.snapshot_price_view(snap, NOW).bars[0].close == 100


def test_crossing_close_during_http_does_not_finalize_it(tmp_path):
    started = datetime(2026, 3, 3, 20, 59, tzinfo=UTC)
    finished = started + timedelta(minutes=2)
    with ResearchStore(tmp_path) as store:
        snap = ingest_closes(
            store,
            "ETH-USD",
            START,
            date(2026, 3, 3),
            client=FakeHTTP(),
            now=iter([started, finished]).__next__,
        )
        view = store.snapshot_price_view(snap, finished)
        assert len(view.bars) == 2
        assert all(b.bar_end < started and b.available_at == finished for b in view.bars)


def test_failure_never_promotes_partial(tmp_path):
    with ResearchStore(tmp_path) as store:
        for client in (FakeHTTP(bad_page=2), HttpClient(transport=lambda *_: (200, {}, b"[]"))):
            with pytest.raises(FetchError):
                ingest_closes(store, "BTC-USD", START, END, client=client, now=lambda: NOW)
        assert not any(x.complete for x in store.snapshots())


def test_raw_tamper(tmp_path):
    with ResearchStore(tmp_path) as store:
        snap = ingest_closes(store, "BTC-USD", START, START, client=FakeHTTP(), now=lambda: NOW)
        snap.raw_path.write_bytes(b"[]")
        with pytest.raises(ValueError, match="hash"):
            store.get_snapshot(snap.snapshot_id)


def test_invalid_request_rejected_before_transport(tmp_path):
    client = FakeHTTP()
    with ResearchStore(tmp_path) as store:
        for product, end in (("BTC-USDT", END), ("SOL-USD", date(2027, 3, 1))):
            with pytest.raises(ValueError):
                ingest_closes(store, product, START, end, client=client, now=lambda: NOW)
        assert not client.calls


def test_cli_reports_missing_endpoints(tmp_path, monkeypatch, capsys):
    path = Path(__file__).parents[1] / "scripts" / "fetch_crypto_closes.py"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(path),
            "--data-root",
            str(tmp_path),
            "--product",
            "BTC-USD",
            "--start",
            "2025-03-03",
            "--end",
            "2025-03-03",
        ],
    )
    ts = int(datetime(2025, 3, 3, 23, tzinfo=UTC).timestamp())
    monkeypatch.setattr(
        HttpClient, "get", lambda *_a, **_kw: json.dumps([[ts, 1, 5, 2, 4]]).encode()
    )
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(path), run_name="__main__")
    assert exc.value.code == 0
    result = json.loads(capsys.readouterr().out)
    assert result["missing"] == 1
    with ResearchStore(tmp_path) as store:
        assert store.get_snapshot(result["snapshot_id"]).complete
