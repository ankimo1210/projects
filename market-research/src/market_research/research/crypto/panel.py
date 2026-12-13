"""Offline, retrospective panels. Never align observations by date label alone."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

import numpy as np
import pandas as pd

from market_research.coinbase import PRODUCTS, close_grid
from market_research.contracts import _utc
from market_research.research.dataset import load_price_dataset
from market_research.research.macro_view import macro_snapshot_table
from market_research.storage import ResearchStore, Snapshot

CRYPTO = tuple(product.split("-")[0] for product in PRODUCTS)
ETF = {"QQQ": "XNAS", "GLD": "XNYS"}
MACRO = {"DFII10": "percent", "DTWEXBGS": "index"}
ASSETS = (*CRYPTO, *ETF, *MACRO)


class ExclusionError(ValueError):
    """A requested ETF exclusion cannot be applied to the selected sessions."""


@dataclass(frozen=True, slots=True)
class Panel:
    levels: pd.DataFrame
    changes: pd.DataFrame
    sources: pd.DataFrame
    issues: pd.DataFrame
    clock: Literal["ny", "utc"]
    as_of: datetime


def _check_input(asset: str, snap: Snapshot, cutoff: datetime) -> tuple[date, date, dict | None]:
    key = snap.key
    if not snap.complete or snap.observed_at > cutoff:
        raise ValueError("未完了または基準時刻より後の版です")
    info = json.loads(key.request_json or "{}")
    if asset in MACRO:
        if (
            (key.provider, key.dataset, key.interval, key.identity, key.currency, key.adjustment)
            != ("alfred", "macro", "daily", asset, MACRO[asset], "none")
            or info.get("series_id") != asset
            or info.get("seasonal_adjustment") != "nsa"
        ):
            raise ValueError("ALFREDの系列・頻度・単位・季節調整が一致しません")
    else:
        crypto = asset in CRYPTO
        symbol = f"{asset}-USD" if crypto else asset
        market = "CRYPTO" if crypto else ETF[asset]
        expected = (
            "coinbase" if crypto else "yfinance",
            "prices",
            "1h" if crypto else "1d",
            f"{market}:{symbol}",
            "USD",
            "raw",
        )
        if (
            key.provider,
            key.dataset,
            key.interval,
            key.identity,
            key.currency,
            key.adjustment,
        ) != expected or info.get("provider_symbol") != symbol:
            raise ValueError("価格の出典・商品・市場・時間足・通貨・調整方式が一致しません")
    try:
        first, last = (date.fromisoformat(info[k]) for k in ("start", "end"))
    except (ValueError, TypeError, KeyError):
        raise ValueError("取得期間が不明です") from None
    if first > last:
        raise ValueError("取得期間が逆転しています")
    calendar = info.get("calendar")
    return first, last, calendar if isinstance(calendar, dict) else None


def _check_ny_closes(
    calendar: dict, expected: dict[date, pd.Timestamp], start: date, end: date, cutoff: datetime
) -> None:
    """Compare actual sessions, including added/removed dates, not provider version labels."""
    saved = {}
    try:
        for row in calendar["sessions"]:
            d = date.fromisoformat(row["date"])
            if start <= d <= end:
                closed = _utc(datetime.fromisoformat(row["close"]), "close")
                if d in saved:
                    raise ValueError("duplicate session")
                if closed <= cutoff:
                    saved[d] = closed
    except (KeyError, ValueError, TypeError):
        raise ValueError("保存した取引日表を読み取れません") from None
    if saved != expected:
        raise ValueError(
            "保存時と現在の取引日またはNY引け時刻が異なります。別の版を選択してください"
        )


def _prices(
    store: ResearchStore,
    asset: str,
    snap: Snapshot,
    cutoff: datetime,
    expected: dict[date, pd.Timestamp],
    clock: str,
) -> tuple[dict, dict]:
    dataset = load_price_dataset(
        store, (snap.snapshot_id,), as_of=cutoff, currency="USD", adjustment="raw"
    )
    crypto = asset in CRYPTO
    values, reasons = {}, {}
    for bar in dataset.bars:
        midnight = bar.bar_end.time() == datetime.min.time()
        if crypto and midnight != (clock == "utc"):
            continue
        d = bar.bar_start.date() if crypto else bar.session_date
        if d not in expected:
            continue
        if bar.provider_symbol != bar.instrument.symbol or bar.instrument.timezone != (
            "UTC" if crypto else "America/New_York"
        ):
            raise ValueError("価格行の銘柄または時間帯が一致しません")
        if bar.bar_end != expected[d] or (
            crypto and bar.bar_end - bar.bar_start != timedelta(hours=1)
        ):
            reasons[d] = "終値時刻または足の長さが不一致"
        elif bar.quality != "ok":
            reasons[d] = "品質不良 " + ", ".join(bar.quality_reasons)
        elif bar.observed_at < bar.bar_end:
            reasons[d] = "確定時刻より前に取得"
        else:
            values[d] = bar.close
    for gap in dataset.gaps:
        reasons[gap.session_date] = gap.reason
    for item in dataset.exclusions:
        d = item.bar.bar_start.date() if crypto else item.bar.session_date
        reasons[d] = item.reason
    return values, reasons


def _macro(
    store: ResearchStore,
    asset: str,
    snap: Snapshot,
    cutoff: datetime,
    expected: dict[date, pd.Timestamp],
) -> tuple[dict, dict, dict]:
    table = macro_snapshot_table(store, snap.snapshot_id, as_of=cutoff).table
    if any(
        row.seasonal_adjustment != "nsa" or row.source_ref not in (None, asset)
        for row in store.snapshot_macro_view(snap, cutoff)
    ):
        raise ValueError("マクロ行の系列または季節調整が一致しません")
    table = table.loc[table.index.isin(list(expected))]
    values, reasons = {}, {}
    for d, value in table["value"].items():
        if asset == "DTWEXBGS" and value <= 0:
            reasons[d] = "ドル指数が非正"
        else:
            values[d] = value
    return values, reasons, table["release_at"].to_dict()


def build_panel(
    store: ResearchStore,
    ids: dict[str, tuple[str, ...]],
    *,
    start: date,
    end: date,
    as_of: datetime,
    clock: Literal["utc", "ny"],
    exclusions: dict[tuple[str, date], str] | None = None,
) -> Panel:
    """Build on the full time grid before differencing, retaining each gap's reason."""
    cutoff = _utc(as_of, "as_of")
    if clock not in ("utc", "ny") or set(ids).difference(ASSETS):
        raise ValueError("不明な時計または系列です")
    ends = close_grid(start, end)[f"{clock}_end"].dropna()
    ends = ends[ends <= cutoff]
    grid = ends.to_dict()
    index = pd.DatetimeIndex(ends, name="end")
    assets = [a for a in ASSETS if ids.get(a) and (clock == "ny" or a in CRYPTO)]
    levels = pd.DataFrame(index=index, columns=assets, dtype=float)
    sources, issues = [], []
    etf_coverage = {}
    for asset in assets:
        if asset in MACRO and len(ids[asset]) != 1:
            raise ValueError(f"{asset} は系列ごとに1版だけ選択してください")
        ranges = []
        slot = {}
        for sid in ids[asset]:
            try:
                snap = store.get_snapshot(sid)
                first, last, calendar = _check_input(asset, snap, cutoff)
                if any(first <= b and a <= last for a, b in ranges):
                    raise ValueError("取得期間が重複しています。期間ごとに1版を選択してください")
                ranges.append((first, last))
                expected = {day: t for day, t in grid.items() if first <= day <= last}
                releases = {}
                if asset in MACRO:
                    values, reasons, releases = _macro(store, asset, snap, cutoff, expected)
                else:
                    if clock == "ny" and calendar is not None:
                        _check_ny_closes(
                            calendar, expected, max(start, first), min(end, last), cutoff
                        )
                    values, reasons = _prices(store, asset, snap, cutoff, expected, clock)
            except ValueError as exc:
                raise ValueError(f"{asset} ({sid}): {exc}") from exc
            missing = "未公表または欠測" if asset in MACRO else "終値欠測"
            for day, t in expected.items():
                if day in values:
                    slot[t] = values[day]
                else:
                    slot[t] = np.nan
                    issues.append((asset, t, reasons.get(day, missing), sid))
            transform = "前日差 × 100 (bp)" if asset == "DFII10" else "対数差"
            for period, release in (releases or {None: None}).items():
                sources.append(
                    (
                        asset,
                        snap.key.provider,
                        sid,
                        snap.raw_hash,
                        snap.observed_at,
                        first,
                        last,
                        snap.key.currency,
                        period,
                        release,
                        transform,
                    )
                )
        for t in grid.values():
            if t not in slot:
                issues.append((asset, t, "選択した版の取得範囲外", None))
        if asset in ETF:
            etf_coverage[asset] = set(slot)
        levels[asset] = pd.Series(slot, dtype=float).reindex(index)
    changes = np.log(levels.drop(columns=["DFII10"], errors="ignore")).diff()
    if "DFII10" in assets:
        changes["DFII10"] = levels["DFII10"].diff() * 100
    for (asset, d), reason in (exclusions or {}).items():
        if (
            asset not in ETF
            or type(d) is not date
            or not isinstance(reason, str)
            or not reason.strip()
        ):
            raise ExclusionError(f"{asset} {d} の除外にはETF銘柄・営業日・理由が必要です")
        if asset not in etf_coverage:
            continue
        if d not in grid:
            raise ExclusionError(f"{asset} {d} は分析期間内のNY取引日ではありません")
        if grid[d] not in etf_coverage[asset]:
            raise ExclusionError(f"{asset} {d} は選択した版の取得期間外です")
        changes.at[grid[d], asset] = np.nan
        issues.append((asset, grid[d], f"区間除外　{reason}", None))
    return Panel(
        levels,
        changes.reindex(columns=assets),
        pd.DataFrame(
            sources,
            columns=[
                "asset",
                "provider",
                "snapshot_id",
                "raw_hash",
                "observed_at",
                "start",
                "end",
                "unit",
                "period_start",
                "release_at",
                "transform",
            ],
        ),
        pd.DataFrame(issues, columns=["asset", "end", "reason", "snapshot_id"]),
        clock,
        cutoff,
    )
