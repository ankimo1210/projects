"""Observed Coinbase USD closes sampled at UTC midnight and the US equity close."""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

import pandas as pd

from .calendars import auto_session_calendar
from .contracts import Instrument, PriceBar, _utc
from .fetch import FetchError, HttpClient
from .storage import CacheKey, ResearchStore, Snapshot, _json

_HOUR = timedelta(hours=1)
PRODUCTS = ("BTC-USD", "ETH-USD", "SOL-USD", "ADA-USD", "XRP-USD")


def close_grid(start: date, end: date) -> pd.DataFrame:
    """Calendar date D ends at UTC midnight D+1 or at D's XNYS session end."""
    if type(start) is not date or type(end) is not date or start > end:
        raise ValueError("ordered dates required")
    pad = timedelta(days=7)
    calendar = auto_session_calendar("XNYS", start - pad, end + pad)
    days = pd.date_range(start, end, tz="UTC")
    grid = pd.DataFrame(
        {
            "utc_end": days + timedelta(days=1),
            "ny_end": pd.to_datetime(
                [calendar.sessions.get(day, (None, None))[1] for day in days.date], utc=True
            ),
        },
        index=days.date,
    )
    grid.attrs["calendar"] = {
        "market": calendar.market,
        "version": calendar.version,
        "hash": calendar.digest,
        "sessions": [
            {"date": d.isoformat(), "open": a.isoformat(), "close": b.isoformat()}
            for d, (a, b) in sorted(calendar.sessions.items())
        ],
    }
    return grid


def parse_candles(raw: bytes, start: datetime, stop: datetime) -> dict[datetime, float]:
    """Retain hourly buckets starting in [start, stop); index by exclusive end."""
    start, stop = _utc(start, "start"), _utc(stop, "stop")
    if start >= stop:
        raise ValueError("invalid time range")
    closes: dict[datetime, float] = {}
    try:
        records = json.loads(raw)
        if not isinstance(records, list):
            raise FetchError("schema")
        for row in records:
            if not isinstance(row, list) or len(row) not in (5, 6):
                raise FetchError("schema")
            if type(row[0]) is not int or row[0] % 3600:
                raise FetchError("timestamp")
            opened = datetime.fromtimestamp(row[0], UTC)
            if not start <= opened < stop:
                continue
            if type(row[4]) not in (int, float) or not math.isfinite(row[4]) or row[4] <= 0:
                raise FetchError("close")
            closed = opened + _HOUR
            if closes.setdefault(closed, float(row[4])) != row[4]:
                raise FetchError("conflicting_close")
    except (ValueError, OverflowError, OSError):
        raise FetchError("invalid_response") from None
    return closes


def ingest_closes(
    store: ResearchStore,
    product: str,
    start: date,
    end: date,
    *,
    client: HttpClient,
    now: Callable[[], datetime],
) -> Snapshot:
    """Persist one product's closes only after all pages have succeeded."""
    if (
        product not in PRODUCTS
        or type(start) is not date
        or type(end) is not date
        or start.year != end.year
    ):
        raise ValueError("supported USD product and dates in one calendar year required")
    instrument = Instrument("CRYPTO", product, "USD", "UTC")
    grid = close_grid(start, end)
    targets = {ts.to_pydatetime() for col in grid for ts in grid[col].dropna()}
    key = CacheKey(
        "coinbase",
        "prices",
        instrument.instrument_id,
        "1h",
        "USD",
        "raw",
        request_json=_json(
            {
                "start": start,
                "end": end,
                "provider_symbol": product,
                "normalization_version": 1,
                "sampling": "utc-ny-close-v1",
                "calendar": grid.attrs["calendar"],
            }
        ),
    )
    cursor = datetime.combine(start, datetime.min.time(), UTC)
    stop = datetime.combine(end + timedelta(days=1), datetime.min.time(), UTC)
    pages = []
    bars = []
    observed = None
    while cursor < stop:
        if pages:
            time.sleep(0.2)
        started = _utc(now(), "request_started_at")
        if observed is not None and started < observed:
            raise FetchError("clock")
        if not pages:
            # Bound the entire request to completed hours, even across retries.
            stop = min(stop, started.replace(minute=0, second=0, microsecond=0))
        if cursor >= stop:
            break
        until = min(stop, cursor + timedelta(days=12))
        params = {"start": cursor.isoformat(), "end": until.isoformat(), "granularity": 3600}
        raw = client.get(
            f"https://api.exchange.coinbase.com/products/{product}/candles",
            params=params,
            headers={"User-Agent": "market-research/0.1", "Accept": "application/json"},
        )
        observed = _utc(now(), "observed_at")
        if observed < started:
            raise FetchError("clock")
        closes = parse_candles(raw, cursor, until)
        pages.append(
            {
                "params": params,
                "started_at": started,
                "observed_at": observed,
                "body": raw.decode("utf-8"),
            }
        )
        revision = f"coinbase:{observed.isoformat()}:{hashlib.sha256(raw).hexdigest()}"
        for closed in sorted(targets.intersection(closes)):
            bars.append(
                PriceBar(
                    instrument=instrument,
                    provider="coinbase",
                    provider_symbol=product,
                    interval="1h",
                    bar_start=closed - _HOUR,
                    bar_end=closed,
                    available_at=observed,
                    observed_at=observed,
                    close=closes[closed],
                    adjustment="raw",
                    revision_id=revision,
                )
            )
        cursor = until
    if not bars or observed is None:
        raise FetchError("empty")
    return store.save(key, _json({"pages": pages}).encode(), observed_at=observed, prices=bars)
