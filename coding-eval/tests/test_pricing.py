"""Tests for the versioned price table, cost_usd and the pause counterfactual."""

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from coding_eval.events import Usage
from coding_eval.pricing import (
    Price,
    cost_usd,
    load_prices,
    overhead_usd,
    pause_counterfactual,
    price_on,
)

CONFIG = Path(__file__).resolve().parents[1] / "config"

# Every token class gets its own rate, so mixing two classes up changes the result.
# OPUS carries the Opus 5.5 rates confirmed on 2026-10-17 (docs/knowledge).
OPUS = Price(
    "claude-opus-5-5", date(2026, 10, 17), "x", date(2026, 10, 17), 4.0, 0.20, 5.0, 8.0, 20.0
)
SOL = Price("gpt-6.1-sol", date(2026, 11, 3), "x", date(2026, 11, 3), 2.00, 0.10, 2.50, 5.00, 10.00)

PRICE_TOML = """
[[price]]
model = "{model}"
effective = {effective}
source_url = "https://example.com/pricing"
retrieved = 2026-11-04
input = {input}
cache_read = 0.2
cache_write_5m = 5.0
cache_write_1h = 8.0
output = 20.0
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "prices.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_usage_prompt_tokens_sums_every_input_class():
    # output and reasoning are not part of the prompt
    assert Usage(1, 20, 300, 4_000, 50_000, 7).prompt_tokens() == 4_321


# --- the versioned table -----------------------------------------------------------------


def test_load_prices_reads_every_version_with_typed_dates(tmp_path):
    text = PRICE_TOML.format(model="m", effective="2026-11-03", input="4.0")
    text += PRICE_TOML.format(model="m", effective="2026-12-01", input="3.0")
    prices = load_prices(write(tmp_path, text))
    assert [(p.model, p.effective, p.input) for p in prices] == [
        ("m", date(2026, 11, 3), 4.0),
        ("m", date(2026, 12, 1), 3.0),
    ]
    first = prices[0]
    assert first.retrieved == date(2026, 11, 4)
    assert first.source_url == "https://example.com/pricing"
    assert (first.cache_read, first.cache_write_5m, first.cache_write_1h) == (0.2, 5.0, 8.0)
    assert first.output == 20.0


def test_load_prices_rejects_two_versions_with_the_same_effective_date(tmp_path):
    text = PRICE_TOML.format(model="m", effective="2026-11-03", input="4.0") * 2
    with pytest.raises(ValueError, match="duplicate price for 'm' effective 2026-11-03"):
        load_prices(write(tmp_path, text))


def test_prices_toml_records_the_official_prices():
    prices = load_prices(CONFIG / "prices.toml")
    day = date(2026, 11, 3)
    opus = price_on(prices, "claude-opus-5-5", day)
    assert opus.input == 4.0
    assert opus.cache_read == 0.20
    assert opus.cache_write_5m == 5.0
    assert opus.cache_write_1h == 8.0
    assert opus.output == 20.0
    # GPT-6.1 Sol: the 30-minute cache write is stored in cache_write_5m, the 12-hour one in
    # cache_write_1h (prices.toml says so in a comment).
    sol = price_on(prices, "gpt-6.1-sol", day)
    assert sol.input == 2.00
    assert sol.cache_read == 0.10
    assert sol.cache_write_5m == 2.50
    assert sol.cache_write_1h == 5.00
    assert sol.output == 10.00
    for price in (opus, sol):
        assert price.retrieved == day
        assert price.source_url.startswith("https://")


def test_price_on_picks_latest_effective_not_after_day():
    old = replace(OPUS, effective=date(2026, 10, 17), input=4.0)
    new = replace(OPUS, effective=date(2026, 12, 1), input=3.0)  # a later (hypothetical) price cut
    other_model = replace(SOL, effective=date(2026, 11, 20))  # must not interfere
    prices = [new, other_model, old]  # deliberately not sorted by date
    assert price_on(prices, "claude-opus-5-5", date(2026, 11, 30)) is old
    assert price_on(prices, "claude-opus-5-5", date(2026, 12, 1)) is new  # effective day counts
    assert price_on(prices, "claude-opus-5-5", date(2027, 3, 1)) is new
    assert price_on(prices, "claude-opus-5-5", date(2026, 10, 17)) is old  # first version's day


def test_price_on_unknown_model_raises_keyerror():
    with pytest.raises(KeyError, match="no-such-model"):
        price_on([OPUS, SOL], "no-such-model", date(2026, 11, 3))


def test_price_on_day_before_the_first_version_raises_keyerror():
    with pytest.raises(KeyError, match="2026-10-16"):
        price_on([OPUS], "claude-opus-5-5", date(2026, 10, 16))


# --- cost_usd ------------------------------------------------------------------------------


def test_cost_usd_opus_example():
    u = Usage(96, 5_089_246, 0, 230_193, 128_976, None)
    # the same breakdown as the interval in docs/knowledge/2026-10-17-claude-usage-api-equivalent.md
    assert cost_usd(u, OPUS) == pytest.approx(5.43930, abs=1e-4)


@pytest.mark.parametrize(
    ("token_class", "rate"),
    [
        ("input_uncached", 4.0),
        ("cache_read", 0.20),
        ("cache_write_5m", 5.0),
        ("cache_write_1h", 8.0),
        ("output", 20.0),
    ],
)
def test_cost_usd_prices_each_token_class_at_its_own_rate(token_class, rate):
    counts = dict.fromkeys(
        ("input_uncached", "cache_read", "cache_write_5m", "cache_write_1h", "output"), 0
    )
    counts[token_class] = 1_000_000
    assert cost_usd(Usage(**counts, reasoning=None), OPUS) == pytest.approx(rate)


def test_cost_usd_does_not_charge_reasoning_tokens_twice():
    # `output` already contains the reasoning tokens; `reasoning` is only the inner count.
    reported = Usage(0, 0, 0, 0, 1_000, 800)
    unreported = Usage(0, 0, 0, 0, 1_000, None)
    assert cost_usd(reported, OPUS) == cost_usd(unreported, OPUS) == pytest.approx(0.02)


def test_cost_usd_openai_usage_without_cache_writes():
    usage = Usage(10_000, 40_000, 0, 0, 2_000, 1_500)
    expected = (10_000 * 2.00 + 40_000 * 0.10 + 2_000 * 10.00) / 1_000_000
    assert cost_usd(usage, SOL) == pytest.approx(expected) == pytest.approx(0.044)


# --- the pause counterfactual ---------------------------------------------------------------


def test_pause_counterfactual_moves_rewrite_into_cache_read():
    adj, moved = pause_counterfactual(100_000, Usage(10, 0, 0, 100_500, 50, None))
    assert adj.cache_read == 100_000
    assert adj.cache_write_1h == 500
    assert moved.cache_write_1h == 100_000
    assert overhead_usd(moved, OPUS) == pytest.approx(0.78)  # 100k × ($8 − $0.20) / 1M


def test_pause_counterfactual_openai_moves_uncached_input():
    adj, moved = pause_counterfactual(50_000, Usage(60_000, 0, 0, 0, 10, 5))
    assert adj.cache_read == 50_000
    assert adj.input_uncached == 10_000
    assert moved.input_uncached == 50_000


def test_pause_counterfactual_moves_one_hour_writes_before_five_minute_writes():
    adj, moved = pause_counterfactual(80_000, Usage(0, 0, 30_000, 70_000, 50, 3))
    assert adj == Usage(0, 80_000, 20_000, 0, 50, 3)
    assert moved == Usage(0, 0, 10_000, 70_000, 0, None)
    expected = (10_000 * (5.0 - 0.2) + 70_000 * (8.0 - 0.2)) / 1_000_000
    assert overhead_usd(moved, OPUS) == pytest.approx(expected)


def test_pause_counterfactual_never_moves_uncached_input_of_anthropic_usage():
    # The uncached tail after Anthropic's last cache breakpoint was never cacheable. When the
    # writes cannot cover the previous prompt, the rest simply stays where it was.
    adj, moved = pause_counterfactual(100_000, Usage(10, 0, 0, 5_000, 1, None))
    assert adj == Usage(10, 5_000, 0, 0, 1, None)
    assert moved == Usage(0, 0, 0, 5_000, 0, None)


def test_pause_counterfactual_moves_only_the_part_not_already_read():
    # The cache survived for 20k tokens (e.g. a prefix another run keeps warm): the previous
    # prompt would have been read in full, so only the other 80k were rewritten.
    adj, moved = pause_counterfactual(100_000, Usage(10, 20_000, 0, 90_000, 5, None))
    assert adj == Usage(10, 100_000, 0, 10_000, 5, None)
    assert moved == Usage(0, 0, 0, 80_000, 0, None)


def test_pause_counterfactual_leaves_a_surviving_cache_alone():
    usage = Usage(10, 100_000, 0, 500, 5, None)  # new tokens written, old prefix still read
    adj, moved = pause_counterfactual(100_000, usage)
    assert adj == usage
    assert moved.prompt_tokens() == 0
    assert overhead_usd(moved, OPUS) == 0.0


def test_pause_counterfactual_without_a_previous_prompt_changes_nothing():
    usage = Usage(60_000, 0, 0, 0, 10, 5)
    adj, moved = pause_counterfactual(0, usage)
    assert adj == usage
    assert moved.prompt_tokens() == 0


PAUSE_CASES = [
    pytest.param(100_000, Usage(10, 0, 0, 100_500, 50, None), id="anthropic-1h-rewrite"),
    pytest.param(80_000, Usage(0, 0, 30_000, 70_000, 50, 3), id="anthropic-1h-then-5m"),
    pytest.param(100_000, Usage(10, 0, 0, 5_000, 1, None), id="anthropic-writes-too-small"),
    pytest.param(100_000, Usage(10, 20_000, 0, 90_000, 5, None), id="anthropic-cache-half-alive"),
    pytest.param(100_000, Usage(10, 100_000, 0, 500, 5, None), id="anthropic-cache-alive"),
    pytest.param(50_000, Usage(60_000, 0, 0, 0, 10, 5), id="openai-cold"),
    pytest.param(50_000, Usage(30_000, 20_000, 0, 0, 10, 5), id="openai-half-cached"),
    pytest.param(500_000, Usage(60_000, 0, 0, 0, 10, 5), id="openai-prompt-larger-than-input"),
    pytest.param(0, Usage(10, 0, 0, 100_500, 50, None), id="no-previous-call"),
]


@pytest.mark.parametrize(("prev_prompt_tokens", "usage"), PAUSE_CASES)
def test_pause_counterfactual_only_reclassifies_tokens_and_overhead_is_the_price_gap(
    prev_prompt_tokens, usage
):
    adj, moved = pause_counterfactual(prev_prompt_tokens, usage)
    # The same prompt and the same output; only the billing class of the moved tokens changes.
    assert adj.prompt_tokens() == usage.prompt_tokens()
    assert (adj.output, adj.reasoning) == (usage.output, usage.reasoning)
    assert min(adj.input_uncached, adj.cache_write_5m, adj.cache_write_1h) >= 0
    # `moved` holds exactly the tokens that became cache reads, as input classes only.
    assert (moved.cache_read, moved.output, moved.reasoning) == (0, 0, None)
    assert moved.prompt_tokens() == adj.cache_read - usage.cache_read
    # Never more cache reads than the previous prompt (or than the call already had).
    assert adj.cache_read <= max(prev_prompt_tokens, usage.cache_read)
    # What the run was billed minus what it would have cost = the overhead.
    for price in (OPUS, SOL):
        billed_minus_counterfactual = cost_usd(usage, price) - cost_usd(adj, price)
        assert billed_minus_counterfactual == pytest.approx(overhead_usd(moved, price))


def test_overhead_usd_openai_uncached_input_against_cache_read():
    moved = Usage(50_000, 0, 0, 0, 0, None)
    assert overhead_usd(moved, SOL) == pytest.approx(50_000 * (2.00 - 0.10) / 1_000_000)
    assert overhead_usd(moved, SOL) == pytest.approx(0.095)
