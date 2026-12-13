import json

import pytest
from market_research.research.crypto.scenario_io import dump_scenario, load_scenario
from market_research.research.crypto.valuation import Allocation, Scenario

BASE = Scenario(14e12, 0.20, 0.70, 0, 21e6, 5, 0.10)
ROWS = (Allocation("個人", 10e12, 0.20, 0.1), Allocation("年金", 100e12, 0.1, 0.05))


def test_scenario_round_trip_contains_only_input_units_and_assumptions():
    raw = dump_scenario(BASE, ROWS)
    assert load_scenario(raw) == (BASE, ROWS)
    payload = json.loads(raw)
    assert set(payload) == {"version", "units", "scenario", "allocations"}
    assert payload["units"]["money"] == "USD"
    assert payload["units"]["rates"] == "fraction"
    assert payload["scenario"]["probability"] == 0.7
    assert payload["allocations"][1]["name"] == "年金"


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", 2),
        ("version", True),
        ("units", {"money": "JPY"}),
        ("price", 47700),
        ("scenario", {}),
        ("allocations", []),
        ("allocations", [1]),
    ],
)
def test_unknown_version_wrong_units_and_unexpected_shape(field, value):
    data = json.loads(dump_scenario(BASE, ROWS))
    data[field] = value
    with pytest.raises(ValueError):
        load_scenario(json.dumps(data).encode())


@pytest.mark.parametrize(
    "field,value",
    [
        ("gold_usd", 0),
        ("years", True),
        ("share", float("inf")),
        ("share", "0.1"),
        ("discount", -1),
        ("probability", float("nan")),
        ("discount", 1e300),
    ],
)
def test_reject_invalid_assumptions_on_import(field, value):
    data = json.loads(dump_scenario(BASE, ROWS))
    data["scenario"][field] = value
    with pytest.raises(ValueError):
        load_scenario(json.dumps(data).encode())


def test_reject_an_owner_counted_twice():
    with pytest.raises(ValueError):
        dump_scenario(BASE, ROWS * 2)


def test_reject_malformed_unicode_and_duplicate_json_keys():
    data = json.loads(dump_scenario(BASE, ROWS))
    data["allocations"][0]["name"] = "\ud800"
    with pytest.raises(ValueError):
        load_scenario(json.dumps(data).encode())
    with pytest.raises(ValueError):
        load_scenario(
            dump_scenario(BASE, ROWS).replace(b'"version": 1', b'"version": 2, "version": 1')
        )


@pytest.mark.parametrize("raw", [b"null", b"not json", b"\xff", b"[" * 1100, b"0" * 200000])
def test_reject_malformed_input(raw):
    with pytest.raises(ValueError):
        load_scenario(raw)
