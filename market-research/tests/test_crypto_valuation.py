from dataclasses import replace

import pytest
from market_research.research.crypto.valuation import (
    Allocation,
    Scenario,
    allocation_total,
    evaluate,
    required_weight,
    settlement_balance,
)

BASE = Scenario(14e12, 0.20, 0.70, 0, 21e6, 5, 0.10)


def test_gold_reference_sizes_are_not_priced_as_inflows():
    result = evaluate(47700, BASE)
    assert result.value == pytest.approx(57952.65682)
    assert result.required_total == pytest.approx(2304639810000)
    assert result.required_share == pytest.approx(0.164617129)
    assert result.required_probability == pytest.approx(0.5761599525)
    assert result.required_discount == pytest.approx(0.14367777)
    assert not result.reasons
    private = evaluate(47700, replace(BASE, gold_usd=8.5e12))
    assert private.required_total == result.required_total
    assert private.required_share == pytest.approx(0.271134095)
    assert private.value == pytest.approx(35185.5416)


@pytest.mark.parametrize("probability", [0.7, 1])
def test_round_trip_preserves_recovery_value_and_allows_share_above_one(probability):
    s = replace(BASE, failure_usd=1.25e12, share=1.2, probability=probability)
    current = evaluate(47700, s).value
    result = evaluate(current, s)
    assert result.required_total == pytest.approx(16.8e12)
    assert result.required_share == pytest.approx(1.2)
    assert result.required_probability == pytest.approx(probability)
    assert result.required_discount == pytest.approx(0.10)


def test_impossible_probability_and_negative_required_value():
    high = evaluate(47700, replace(BASE, share=0.05))
    assert high.required_probability is None
    assert "required_probability" in high.reasons
    low = evaluate(1, replace(BASE, failure_usd=1e12))
    assert low.required_total is low.required_share is low.required_probability is None
    assert low.reasons.keys() >= {"required_total", "required_share", "required_probability"}


def test_zero_probability_and_zero_payoff_have_distinct_undefined_fields():
    zero = evaluate(47700, replace(BASE, probability=0))
    assert zero.value == 0
    assert zero.required_total is zero.required_share is zero.required_discount is None
    assert zero.required_probability == pytest.approx(0.5761599525)
    assert zero.reasons.keys() == {"required_total", "required_share", "required_discount"}
    equal = evaluate(47700, replace(BASE, failure_usd=2.8e12))
    assert equal.required_probability is None
    assert "required_probability" in equal.reasons


@pytest.mark.parametrize(
    "field,value",
    [
        ("years", 0),
        ("years", 1.5),
        ("supply", 0),
        ("discount", -1),
        ("probability", -1),
        ("probability", 1.0001),
        ("gold_usd", 0),
        ("share", -1),
        ("failure_usd", -1),
        ("supply", True),
        ("share", float("nan")),
        ("gold_usd", float("inf")),
    ],
)
def test_invalid_assumptions(field, value):
    with pytest.raises(ValueError):
        replace(BASE, **{field: value})


@pytest.mark.parametrize("price", [0, True, -1, "47700", float("nan"), float("inf")])
def test_invalid_market_price(price):
    with pytest.raises(ValueError):
        evaluate(price, BASE)


def test_holding_balance_net_of_other_owners():
    pension = Allocation("年金", 100e12, 0.5, 0.05)
    retail = Allocation("個人", 5e12, 0.2, 0.1)
    assert allocation_total((pension,)) == 2.5e12
    assert allocation_total((pension, retail)) == pytest.approx(2.6e12)
    assert required_weight(2304639810000, (pension,), "年金") == pytest.approx(0.0460927962)
    assert required_weight(2304639810000, (pension, retail), "年金") == pytest.approx(0.0440927962)
    assert required_weight(0, (pension, retail), "年金") is None
    assert required_weight(3e12, (pension, retail), "個人") == pytest.approx(0.5)
    assert required_weight(4e12, (pension, retail), "個人") is None
    assert required_weight(0, (replace(retail, adoption=0),), "個人") is None
    with pytest.raises(ValueError):
        allocation_total((retail, replace(retail, name=" 個人 ")))
    with pytest.raises(ValueError):
        required_weight(1, (pension,), "個人")
    assert settlement_balance(1e12, 1) == pytest.approx(1e12 / 365)
    with pytest.raises(ValueError):
        settlement_balance(1e12, -1)


@pytest.mark.parametrize(
    "args", [("", 10, 0.5, 0.2), ("x", -1, 0.2, 0.5), ("x", 1, 1.1, 0.5), ("x", 1, 0.5, -0.01)]
)
def test_invalid_allocation(args):
    with pytest.raises(ValueError):
        Allocation(*args)
