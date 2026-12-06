"""Tests for the shared event types in coding_eval.events."""

from dataclasses import fields

import pytest
from coding_eval.events import (
    EventParser,
    ModelCall,
    RateLimit,
    SessionInit,
    TurnEnd,
    Usage,
)
from coding_eval.events_claude import ClaudeStreamParser
from coding_eval.events_codex import CodexJsonParser, CodexRolloutParser

OK = {
    "input_uncached": 1,
    "cache_read": 2,
    "cache_write_5m": 3,
    "cache_write_1h": 4,
    "output": 5,
    "reasoning": 6,
}


def test_usage_fields_are_the_ones_pricing_reads():
    # pricing.cost_usd prices exactly these five classes; `reasoning` is the part of `output`
    assert [f.name for f in fields(Usage)] == list(OK)


@pytest.mark.parametrize("name", list(OK))
def test_usage_rejects_a_negative_count(name):
    with pytest.raises(ValueError, match=name):
        Usage(**{**OK, name: -1})


def test_usage_accepts_zero_counts_and_reasoning_not_reported():
    usage = Usage(0, 0, 0, 0, 0, None)
    assert usage.prompt_tokens() == 0
    assert usage.reasoning is None


def test_usage_guard_leaves_a_valid_usage_unchanged():
    assert Usage(**OK).prompt_tokens() == 1 + 2 + 3 + 4


def test_model_call_has_no_notes_by_default():
    call = ModelCall("msg_1", None, "m", None, None)
    assert call.notes == ()
    assert call.usage is None  # a call whose usage is unknown says so; it is not a zero Usage


def test_events_are_frozen_values():
    for event in (
        ModelCall("c", "r", "m", Usage(1, 0, 0, 0, 1, None), "end_turn", ("assumed_write",)),
        RateLimit("seven_day", 50.0, None),
        SessionInit("s", None, None),
        TurnEnd(True, "cli_error"),
    ):
        with pytest.raises(AttributeError):
            event.extra = 1  # type: ignore[attr-defined]


@pytest.mark.parametrize("parser_class", [ClaudeStreamParser, CodexJsonParser, CodexRolloutParser])
def test_parsers_are_event_parsers(parser_class):
    parser = parser_class()
    assert isinstance(parser, EventParser)
    assert parser.feed("") == []
