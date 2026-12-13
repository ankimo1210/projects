"""Versioned exchange of BTC assumptions only. No market observations or file references."""

from __future__ import annotations

import json
from dataclasses import asdict

from .valuation import Allocation, Scenario, allocation_total, evaluate

_UNITS = {
    "money": "USD",
    "rates": "fraction",
    "supply": "BTC",
    "years": "year",
}
_MAX_BYTES = 64 * 1024


def _check(s: Scenario, rows: tuple[Allocation, ...]) -> None:
    if not rows:
        raise ValueError("保有主体を入力してください。")
    # JSON escapes may decode to lone surrogates that cannot be rendered as UTF-8.
    for row in rows:
        row.name.encode("utf-8")
    allocation_total(rows)
    evaluate(1.0, s)


def dump_scenario(s: Scenario, rows: tuple[Allocation, ...]) -> bytes:
    _check(s, rows)
    data = {
        "version": 1,
        "units": _UNITS,
        "scenario": asdict(s),
        "allocations": [asdict(row) for row in rows],
    }
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2).encode()
    if len(raw) > _MAX_BYTES:
        raise ValueError("シナリオは64 KiB以内にしてください。")
    return raw


def _distinct_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("JSONに重複するキーがあります。")
    return data


def load_scenario(raw: bytes) -> tuple[Scenario, tuple[Allocation, ...]]:
    if not isinstance(raw, bytes) or len(raw) > _MAX_BYTES:
        raise ValueError("シナリオはUTF-8のJSONで64 KiB以内にしてください。")
    try:
        data = json.loads(raw.decode(), object_pairs_hook=_distinct_fields)
        if (
            not isinstance(data, dict)
            or set(data) != {"version", "units", "scenario", "allocations"}
            or type(data["version"]) is not int
            or data["version"] != 1
            or data["units"] != _UNITS
            or not isinstance(data["allocations"], list)
        ):
            raise ValueError("schema")
        s = Scenario(**data["scenario"])
        rows = tuple(Allocation(**r) for r in data["allocations"])
        _check(s, rows)
        return s, rows
    except (ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError("シナリオv1の形式、単位、入力範囲を確認してください。") from exc
