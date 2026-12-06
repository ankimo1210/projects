"""The versioned API price table, and the cost rules built on it.

Costs are API-equivalent estimates: what a run would have cost on the API. The runs go through
subscription CLIs, so nothing is actually paid and no bill can be compared against.
"""

import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from coding_eval.events import Usage

_MTOK = 1_000_000  # prices are USD per million tokens


@dataclass(frozen=True)
class Price:
    """One version of a model's price, in USD per 1,000,000 tokens."""

    model: str
    effective: date  # the version applies from this day until a later version takes over
    source_url: str
    retrieved: date  # the day the price was read from `source_url`
    input: float
    cache_read: float
    cache_write_5m: float
    cache_write_1h: float
    output: float


def load_prices(path: Path) -> list[Price]:
    """Read the `[[price]]` blocks, in file order.

    Raises ValueError if two versions of a model have the same `effective` date.
    """
    with Path(path).open("rb") as f:
        rows = tomllib.load(f)["price"]
    prices = [Price(**row) for row in rows]
    seen: set[tuple[str, date]] = set()
    for p in prices:
        if (p.model, p.effective) in seen:
            raise ValueError(f"{path}: duplicate price for {p.model!r} effective {p.effective}")
        seen.add((p.model, p.effective))
    return prices


def price_on(prices: Iterable[Price], model: str, day: date) -> Price:
    """The version of `model`'s price in force on `day`: the latest one effective on or before it.

    Raises KeyError for a model with no price, and for a day before the model's first version.
    """
    versions = [p for p in prices if p.model == model]
    if not versions:
        raise KeyError(f"no price for model {model!r}")
    in_force = [p for p in versions if p.effective <= day]
    if not in_force:
        first = min(p.effective for p in versions)
        raise KeyError(f"no price for model {model!r} on {day} (first version is from {first})")
    return max(in_force, key=lambda p: p.effective)


def cost_usd(usage: Usage, price: Price) -> float:
    """API-equivalent cost of one call's tokens, each class at its own rate.

    `usage.output` is the billed output and already contains the reasoning tokens, so
    `usage.reasoning` is not charged again. Surcharges for very long prompts are not modelled
    (see prices.toml); callers that need them have to flag such calls.
    """
    return (
        usage.input_uncached * price.input
        + usage.cache_read * price.cache_read
        + usage.cache_write_5m * price.cache_write_5m
        + usage.cache_write_1h * price.cache_write_1h
        + usage.output * price.output
    ) / _MTOK


def pause_counterfactual(prev_prompt_tokens: int, usage: Usage) -> tuple[Usage, Usage]:
    """The first call after a pause, as it would have been billed had the cache survived.

    A pause outlasts the cache, so the call after it pays again for the prompt that the previous
    call had already cached. Without the pause, the first `prev_prompt_tokens` tokens of this
    prompt would have been cache reads. Of those, the ones already billed as cache reads stay;
    the rest move from the cache writes (1 hour before 5 minutes) into `cache_read`, or, when the
    usage reports no cache writes at all (OpenAI), from the uncached input. With cache writes
    reported (Anthropic), the uncached input is only the tail after the last cache breakpoint,
    which was never cacheable, so it stays.

    Returns (adjusted, moved). `moved` holds the tokens that were reclassified, still in the
    classes they were billed under, as input classes only (output 0, reasoning None), so that
    `overhead_usd` can price what the pause cost.
    """
    to_move = max(0, prev_prompt_tokens - usage.cache_read)
    if usage.cache_write_5m + usage.cache_write_1h > 0:
        from_1h = min(to_move, usage.cache_write_1h)
        from_5m = min(to_move - from_1h, usage.cache_write_5m)
        from_uncached = 0
    else:
        from_1h = from_5m = 0
        from_uncached = min(to_move, usage.input_uncached)
    adjusted = Usage(
        input_uncached=usage.input_uncached - from_uncached,
        cache_read=usage.cache_read + from_uncached + from_5m + from_1h,
        cache_write_5m=usage.cache_write_5m - from_5m,
        cache_write_1h=usage.cache_write_1h - from_1h,
        output=usage.output,
        reasoning=usage.reasoning,
    )
    moved = Usage(
        input_uncached=from_uncached,
        cache_read=0,
        cache_write_5m=from_5m,
        cache_write_1h=from_1h,
        output=0,
        reasoning=None,
    )
    return adjusted, moved


def overhead_usd(moved: Usage, price: Price) -> float:
    """What the pause added to the cost.

    The moved tokens at the price of the classes they were billed under, minus the same tokens at
    the cache-read price. `moved` is the second value of `pause_counterfactual`.
    """
    return cost_usd(moved, price) - moved.prompt_tokens() * price.cache_read / _MTOK
