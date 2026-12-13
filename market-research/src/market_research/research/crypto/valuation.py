"""Conditional BTC terminal-value scenarios. Monetary amounts are nominal USD."""

from __future__ import annotations

import math
from dataclasses import dataclass
from numbers import Real


def _finite(value: float) -> bool:
    if isinstance(value, bool) or not isinstance(value, Real):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _amount(value: float, *, positive: bool = False) -> float:
    if not _finite(value) or value < 0 or (positive and value == 0):
        raise ValueError("金額・数量の範囲を確認してください。")
    return float(value)


def _fraction(value: float) -> None:
    if not _finite(value) or not 0 <= value <= 1:
        raise ValueError("確率・採用率・配分率は0〜100%で指定してください。")


@dataclass(frozen=True, slots=True)
class Scenario:
    gold_usd: float
    share: float
    probability: float
    failure_usd: float
    supply: float
    years: int
    discount: float

    def __post_init__(self) -> None:
        _amount(self.gold_usd, positive=True)
        _amount(self.supply, positive=True)
        _amount(self.failure_usd)
        _amount(self.share)
        _fraction(self.probability)
        if type(self.years) is not int or self.years <= 0:
            raise ValueError("評価年数には正の整数を指定してください。")
        if not _finite(self.discount) or self.discount <= -1:
            raise ValueError("割引率は−100%を超える有限の値を指定してください。")

    @property
    def success_usd(self) -> float:
        return _amount(float(self.gold_usd) * self.share)


@dataclass(frozen=True, slots=True)
class Valuation:
    value: float
    required_total: float | None
    required_share: float | None
    required_probability: float | None
    required_discount: float | None
    reasons: dict[str, str]


def _unit_solution(raw: float) -> float | None:
    # Permit arithmetic noise at exactly zero or full adoption.
    if -1e-14 <= raw <= 1 + 1e-14:
        return min(1.0, max(0.0, raw))
    return None


def evaluate(price: float, s: Scenario) -> Valuation:
    """Solve for one unknown at a time, fixing every other input."""
    price = _amount(price, positive=True)
    success, failure, p = s.success_usd, float(s.failure_usd), s.probability
    expected = _amount(p * success + (1 - p) * failure)
    try:
        denominator = _amount(s.supply * (1.0 + s.discount) ** s.years, positive=True)
    except OverflowError as exc:
        raise ValueError("割引係数が計算範囲を超えました。") from exc
    value = _amount(expected / denominator)
    target = _amount(price * denominator, positive=True)
    reasons = {}
    total = share = probability = discount = None
    if not p:
        reasons["required_total"] = "定着確率が0%のため、定着時の必要額を特定できません。"
    else:
        net = target - (1 - p) * failure
        if net < 0 and not math.isclose(target, (1 - p) * failure, rel_tol=1e-14):
            reasons["required_total"] = "非定着時の価値だけで現値を上回り、必要額が負になります。"
        else:
            total = _amount(max(net, 0.0) / p)
            share = _amount(total / s.gold_usd)
    if total is None:
        reasons["required_share"] = reasons["required_total"]

    if success == failure:
        reasons["required_probability"] = "定着時と非定着時の評価額が等しく、確率を特定できません。"
    else:
        probability = _unit_solution((target - failure) / (success - failure))
        if probability is None:
            reasons["required_probability"] = "必要な定着確率が0〜100%の範囲を外れます。"

    if not expected:
        reasons["required_discount"] = "期待終価がゼロのため、現値に一致する割引率はありません。"
    else:
        ratio = _amount(expected / _amount(price * s.supply, positive=True), positive=True)
        discount = ratio ** (1 / s.years) - 1
    return Valuation(value, total, share, probability, discount, reasons)


@dataclass(frozen=True, slots=True)
class Allocation:
    name: str
    assets: float
    adoption: float
    weight: float

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("保有主体の名前が必要です。")
        object.__setattr__(self, "name", self.name.strip())
        _amount(self.assets)
        _fraction(self.adoption)
        _fraction(self.weight)

    @property
    def holdings(self) -> float:
        return float(self.assets) * self.adoption * self.weight


def allocation_total(rows: tuple[Allocation, ...]) -> float:
    """Total terminal holdings across distinct, non-overlapping owner groups."""
    if len({r.name for r in rows}) != len(rows):
        raise ValueError("保有主体が重複しています。")
    return _amount(sum(r.holdings for r in rows))


def required_weight(total: float, rows: tuple[Allocation, ...], name: str) -> float | None:
    total = _amount(total)
    allocation_total(rows)
    owner = next((r for r in rows if r.name == name), None)
    if owner is None:
        raise ValueError("指定した保有主体が見つかりません。")
    adopted = float(owner.assets) * owner.adoption
    if not adopted:
        return None
    others = sum(r.holdings for r in rows if r.name != name)
    return _unit_solution((total - others) / adopted)


def settlement_balance(annual_usd: float, days: float) -> float:
    """Average transactional balance, independent of investment scenarios."""
    return _amount(_amount(annual_usd) * (_amount(days) / 365))
