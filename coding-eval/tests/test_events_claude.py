"""Tests for the Claude Code stream-json parser (coding_eval.events_claude).

The synthetic fixtures model Claude Code 2.1.317. The partial-message
examples include per-request usage and intermediate content blocks. The
remaining examples cover CLI events without partial-message reporting.
Individual tests construct additional cases such as refusals, incomplete
requests and missing usage fields.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from coding_eval.events import (
    Event,
    ModelCall,
    RateLimit,
    SessionInit,
    TurnEnd,
    Usage,
)
from coding_eval.events_claude import ClaudeStreamParser

FIXTURES = Path(__file__).parent / "fixtures" / "claude_stream"
ALL_FIXTURES = sorted(p.name for p in FIXTURES.glob("*.jsonl"))
SESSION = "00000000-0000-4000-8000-000000000999"
WEEK_RESET = datetime(2026, 11, 10, tzinfo=UTC)  # 1794268800


def fixture_lines(name: str) -> list[str]:
    # split on "\n" only: str.splitlines() would also split on U+2028 inside a JSON string
    return [ln for ln in (FIXTURES / name).read_text(encoding="utf-8").split("\n") if ln]


def feed_all(parser: ClaudeStreamParser, lines: list[str]) -> list[Event]:
    return [event for line in lines for event in parser.feed(line)]


def parse(name: str) -> tuple[ClaudeStreamParser, list[Event]]:
    parser = ClaudeStreamParser()
    return parser, feed_all(parser, fixture_lines(name))


def calls_of(events: list[Event]) -> list[ModelCall]:
    return [e for e in events if isinstance(e, ModelCall)]


def line_type(line: str) -> str:
    return json.loads(line)["type"]


# fixtures modeling --include-partial-messages: the ones that carry per-call usage
PARTIAL_FIXTURES = [
    name
    for name in ALL_FIXTURES
    if any(line_type(ln) == "stream_event" for ln in fixture_lines(name))
]


# --- builders for the synthetic lines ---------------------------------------------------------


def stream_event(event: dict, message_id: str | None) -> str:
    line = {
        "type": "stream_event",
        "event": event,
        "session_id": SESSION,
        "parent_tool_use_id": None,
    }
    if message_id is not None:
        line["api_message_id"] = message_id
    return json.dumps(line)


def message_start(message_id: str, usage: dict | None, model: str = "claude-haiku-5-5") -> str:
    message = {"id": message_id, "type": "message", "role": "assistant", "model": model}
    if usage is not None:
        message["usage"] = usage
    return stream_event({"type": "message_start", "message": message}, message_id)


def message_delta(
    message_id: str | None, usage: dict | None, stop_reason: str | None = "end_turn"
) -> str:
    event = {"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None}}
    if usage is not None:
        event["usage"] = usage
    return stream_event(event, message_id)


def assistant(message_id: str, request_id: str | None = "req_synthetic_1") -> str:
    # usage is the provisional one an assistant line carries (output_tokens 1): it must never
    # reach a ModelCall
    line = {
        "type": "assistant",
        "message": {
            "id": message_id,
            "model": "claude-haiku-5-5",
            "stop_reason": None,
            "usage": {"input_tokens": 99, "output_tokens": 1},
            "content": [{"type": "text", "text": "hi"}],
        },
        "session_id": SESSION,
    }
    if request_id is not None:
        line["request_id"] = request_id
    return json.dumps(line)


def result(**fields) -> str:
    line = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "terminal_reason": "completed",
        "stop_reason": "end_turn",
        "api_error_status": None,
        "result": "OK",
        "errors": None,
        "usage": {
            "input_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            "output_tokens": 0,
        },
    }
    line.update(fields)
    return json.dumps(line)


def error_result(**fields) -> str:
    """A result line of a turn that ended in an error: is_error true, terminal_reason api_error."""
    return result(**{"is_error": True, "terminal_reason": "api_error", **fields})


def rate_limit_event(windows: dict | None) -> str:
    info = {"status": "allowed", "resetsAt": 1793750400, "rateLimitType": "five_hour"}
    if windows is not None:
        info["unifiedWindows"] = windows
    return json.dumps({"type": "rate_limit_event", "rate_limit_info": info, "session_id": SESSION})


CLI_MESSAGE_ID = "00000000-0000-4000-8000-000000000555"  # the CLI's own messages have a UUID id


def cli_message(message_id: str = CLI_MESSAGE_ID, **fields) -> str:
    """The CLI's own assistant line for an API error, in the shape of invalid_model.jsonl line 2.

    Model `<synthetic>`, every usage figure 0, and the structured fields (`error`,
    `is_api_error_message`, `api_error_status`) on the line itself, not in `message`. `fields`
    replace top-level keys.
    """
    line = {
        "type": "assistant",
        "message": {
            "id": message_id,
            "model": "<synthetic>",
            "stop_reason": "stop_sequence",
            "usage": {"input_tokens": 0, "output_tokens": 0},
            "content": [{"type": "text", "text": "There's an issue with the selected model (x)."}],
        },
        "session_id": SESSION,
        "error": "model_not_found",
        "is_api_error_message": True,
        "api_error_status": 404,
        "request_id": "req_synthetic_cli",
    }
    line.update(fields)
    return json.dumps(line)


def only_call(lines: list[str]) -> ModelCall:
    calls = calls_of(feed_all(ClaudeStreamParser(), lines))
    assert len(calls) == 1
    return calls[0]


# a message_start usage and the message_delta usage that closes it: the delta carries only what the
# final figures change, as in the fixtures where it repeats the input classes
START = {
    "input_tokens": 3,
    "cache_creation_input_tokens": 100,
    "cache_read_input_tokens": 50,
    "cache_creation": {"ephemeral_5m_input_tokens": 40, "ephemeral_1h_input_tokens": 60},
    "output_tokens": 1,
}
DELTA = {"output_tokens": 9, "output_tokens_details": {"thinking_tokens": 4}}
# what result.usage says of a process that made exactly the one call START + DELTA describe
TOTAL = {
    "input_tokens": 3,
    "cache_creation_input_tokens": 100,
    "cache_read_input_tokens": 50,
    "output_tokens": 9,
}


# --- one ModelCall per message id ---------------------------------------------------------------


def test_claude_parser_dedups_repeated_message_lines():
    lines = fixture_lines("partial_tool_calls.jsonl")
    # seven assistant lines (one per content block) and many stream events share four message ids
    assert sum(line_type(ln) == "assistant" for ln in lines) == 7
    _, events = parse("partial_tool_calls.jsonl")
    calls = calls_of(events)
    assert [c.call_id for c in calls] == [f"msg_sanitized_{n:04d}" for n in (14, 15, 16, 17)]
    # the request id comes from the assistant lines of the message, between its start and its delta
    assert [c.request_id for c in calls] == [f"req_sanitized_{n:04d}" for n in (15, 16, 17, 18)]
    assert {c.model for c in calls} == {"claude-haiku-5-5"}


def test_claude_parser_emits_a_call_at_its_message_delta_and_never_at_a_user_line():
    lines = fixture_lines("partial_tool_calls.jsonl")
    parser = ClaudeStreamParser()
    emitted_at = [i for i, ln in enumerate(lines) if calls_of(parser.feed(ln))]
    delta_at = [
        i
        for i, ln in enumerate(lines)
        if line_type(ln) == "stream_event" and json.loads(ln)["event"]["type"] == "message_delta"
    ]
    assert emitted_at == delta_at and len(delta_at) == 4
    # the tool_result `user` line of the second request comes before that request's message_delta
    user_at = [i for i, ln in enumerate(lines) if line_type(ln) == "user"]
    assert any(u + 1 == d for u in user_at for d in delta_at)
    assert not set(user_at) & set(emitted_at)


@pytest.mark.parametrize(
    ("name", "ids"),
    [
        ("tool_calls.jsonl", [f"msg_sanitized_{n:04d}" for n in (1, 2, 3, 4)]),
        ("quota_probe.jsonl", ["msg_sanitized_0018"]),
    ],
)
def test_claude_parser_without_partial_messages_gives_one_call_per_id_without_usage(name, ids):
    lines = fixture_lines(name)
    assert not any(line_type(ln) == "stream_event" for ln in lines)
    _, events = parse(name)
    calls = calls_of(events)
    assert [c.call_id for c in calls] == ids
    for call in calls:
        # the assistant lines' usage is provisional: it is not used, and not turned into a 0
        assert call.usage is None
        assert call.stop_reason is None
        assert call.notes == ("no_partial_messages",)
        assert call.model == "claude-haiku-5-5"
        assert call.request_id is not None


# --- usage ------------------------------------------------------------------------------------


def test_claude_parser_reads_usage_categories():
    _, events = parse("partial_tool_calls.jsonl")
    calls = calls_of(events)
    # 1-hour writes land in cache_write_1h (Claude Code writes only 1-hour entries, section 4);
    # reasoning is the message_delta's thinking_tokens, 0 here
    assert [c.usage for c in calls] == [
        Usage(3, 0, 0, 10, 12, 0),
        Usage(6, 20, 0, 20, 24, 0),
        Usage(9, 40, 0, 30, 36, 0),
        Usage(12, 60, 0, 40, 48, 0),
    ]
    assert [c.stop_reason for c in calls] == ["tool_use", "tool_use", "tool_use", "end_turn"]
    assert all(c.notes == () for c in calls)


def test_claude_parser_takes_output_from_the_message_delta_not_the_assistant_line():
    lines = fixture_lines("partial_messages.jsonl")
    provisional = next(json.loads(ln) for ln in lines if line_type(ln) == "assistant")
    assert provisional["message"]["usage"]["output_tokens"] == 1  # the assistant line says 1
    _, events = parse("partial_messages.jsonl")
    [call] = calls_of(events)
    assert call.usage == Usage(3, 0, 0, 10, 12, 0)
    assert call.stop_reason == "end_turn"


def test_claude_parser_splits_5m_and_1h_cache_writes():
    # synthetic: exercise both durations independently
    call = only_call([message_start("m1", START), message_delta("m1", DELTA)])
    assert call.usage == Usage(
        input_uncached=3, cache_read=50, cache_write_5m=40, cache_write_1h=60, output=9, reasoning=4
    )
    assert call.notes == ()


def test_claude_parser_message_delta_input_fields_replace_the_message_start_ones():
    # synthetic: the final input-class figures win over the ones the message started with
    final = {
        "input_tokens": 7,
        "cache_read_input_tokens": 20,
        "cache_creation_input_tokens": 30,
        "cache_creation": {"ephemeral_5m_input_tokens": 10, "ephemeral_1h_input_tokens": 20},
        "output_tokens": 9,
    }
    call = only_call([message_start("m1", START), message_delta("m1", final)])
    assert call.usage == Usage(7, 20, 10, 20, 9, None)


def test_claude_parser_null_delta_input_fields_do_not_replace_the_message_start_ones():
    # synthetic: the API has sent message_delta usage with its input-class fields null
    nulls = {
        "input_tokens": None,
        "cache_read_input_tokens": None,
        "cache_creation_input_tokens": None,
        "cache_creation": None,
        "output_tokens": 9,
    }
    call = only_call([message_start("m1", START), message_delta("m1", nulls)])
    assert call.usage == Usage(3, 50, 40, 60, 9, None)


def test_claude_parser_puts_writes_without_a_split_into_1h_and_says_so():
    # synthetic: no `cache_creation` object, only the total
    start = {k: v for k, v in START.items() if k != "cache_creation"}
    call = only_call([message_start("m1", start), message_delta("m1", DELTA)])
    assert call.usage == Usage(3, 50, 0, 100, 9, 4)
    assert call.notes == ("write_split_missing",)


def test_claude_parser_does_not_trust_a_split_that_disagrees_with_the_final_total():
    # synthetic: the delta moves the total to 80 but the split from the start still adds up to 100
    delta = {**DELTA, "cache_creation_input_tokens": 80}
    call = only_call([message_start("m1", START), message_delta("m1", delta)])
    assert call.usage == Usage(3, 50, 0, 80, 9, 4)
    assert call.notes == ("write_split_missing",)


def final_usage(split: dict | None, **fields) -> dict:
    """The usage of a message_delta in the form the API sends it (partial_tool_calls.jsonl).

    The cache-write split is only inside the one `message` iteration, never at the top level.
    """
    iteration = {
        "input_tokens": 3,
        "output_tokens": 9,
        "cache_read_input_tokens": 50,
        "cache_creation_input_tokens": 100,
        "type": "message",
    }
    if split is not None:
        iteration["cache_creation"] = split
    return {
        "input_tokens": 3,
        "cache_creation_input_tokens": 100,
        "cache_read_input_tokens": 50,
        "output_tokens": 9,
        "output_tokens_details": {"thinking_tokens": 4},
        "iterations": [iteration],
        **fields,
    }


SPLIT_60_40 = {"ephemeral_5m_input_tokens": 60, "ephemeral_1h_input_tokens": 40}  # START says 40/60


def test_claude_parser_takes_the_write_split_of_the_final_iteration_over_the_start_one():
    # synthetic: the split is the same total at the start (40/60) and at the end (60/40). Only the
    # final figures count, and the sum check cannot see a split that moved at an unchanged total
    call = only_call([message_start("m1", START), message_delta("m1", final_usage(SPLIT_60_40))])
    assert call.usage == Usage(3, 50, 60, 40, 9, 4)
    assert call.notes == ()


def test_claude_parser_reads_the_write_split_from_the_iteration_when_the_start_has_none():
    # synthetic: a delta may carry the split only in iterations[0] (no top-level
    # `cache_creation`), so a start without it is complete all the same
    start = {k: v for k, v in START.items() if k != "cache_creation"}
    call = only_call([message_start("m1", start), message_delta("m1", final_usage(SPLIT_60_40))])
    assert call.usage == Usage(3, 50, 60, 40, 9, 4)
    assert call.notes == ()


@pytest.mark.parametrize(
    "iterations",
    [
        None,
        "iterations",
        [],
        [None],
        [{"type": "message"}],  # no split in it
        [{"type": "message", "cache_creation": None}],
        # the one iteration is not a message
        [{"type": "compaction", "cache_creation": SPLIT_60_40}],
        # two messages: which of them is the request's?
        [
            {"type": "message", "cache_creation": SPLIT_60_40},
            {"type": "message", "cache_creation": SPLIT_60_40},
        ],
        # a split that does not add up to the final total of 100
        [
            {
                "type": "message",
                "cache_creation": {
                    "ephemeral_5m_input_tokens": 10,
                    "ephemeral_1h_input_tokens": 10,
                },
            }
        ],
        # a split that cannot be read
        [
            {
                "type": "message",
                "cache_creation": {
                    "ephemeral_5m_input_tokens": None,
                    "ephemeral_1h_input_tokens": 100,
                },
            }
        ],
    ],
)
def test_claude_parser_an_unusable_final_iteration_leaves_the_start_split_in_use(iterations):
    # synthetic
    usage = final_usage(None, iterations=iterations)
    call = only_call([message_start("m1", START), message_delta("m1", usage)])
    assert call.usage == Usage(3, 50, 40, 60, 9, 4)  # the split of the start (40/60)
    assert call.notes == ()


def test_claude_parser_other_kinds_of_iteration_do_not_hide_the_message_one():
    # synthetic: exactly one iteration of type "message" is the request's, whatever else is listed
    other = {"type": "compaction", "cache_creation": {"ephemeral_5m_input_tokens": 1}}
    usage = final_usage(SPLIT_60_40)
    usage["iterations"] = [other, *usage["iterations"]]
    call = only_call([message_start("m1", START), message_delta("m1", usage)])
    assert call.usage == Usage(3, 50, 60, 40, 9, 4)


def test_claude_parser_reasoning_is_none_when_thinking_tokens_are_not_reported():
    # synthetic: no output_tokens_details (or a null one, as an API error message has)
    for details in ({}, {"output_tokens_details": None}):
        usage = {"output_tokens": 9, **details}
        call = only_call([message_start("m1", START), message_delta("m1", usage)])
        assert call.usage is not None
        assert call.usage.reasoning is None
        assert call.usage.output == 9


def test_claude_parser_thinking_tokens_are_a_part_of_the_output_tokens():
    # resume_thinking.jsonl reports 83 thinking tokens of 316 output tokens. A synthetic delta may
    # say all of the output was thinking, but never more than the output
    all_thinking = {"output_tokens": 9, "output_tokens_details": {"thinking_tokens": 9}}
    call = only_call([message_start("m1", START), message_delta("m1", all_thinking)])
    assert call.usage is not None
    assert (call.usage.output, call.usage.reasoning) == (9, 9)


def test_claude_parser_more_thinking_than_output_is_unreadable_and_does_not_crash():
    # synthetic: the figures contradict each other, so none of them is used (the call is
    # recorded, flagged, with no usage)
    usage = {"output_tokens": 5, "output_tokens_details": {"thinking_tokens": 6}}
    call = only_call([message_start("m1", START), message_delta("m1", usage)])
    assert call.usage is None
    assert call.notes == ("usage_unreadable",)
    assert call.stop_reason == "end_turn"


@pytest.mark.parametrize(
    "delta_usage",
    [
        None,  # no usage at all
        {},  # no output_tokens: the start's provisional value must not stand in for it
        {"output_tokens": None},
        {"output_tokens": -3},
        {"output_tokens": "9"},
        {"output_tokens": 9, "input_tokens": "many"},
    ],
)
def test_claude_parser_unreadable_final_usage_is_none_and_flagged(delta_usage):
    # synthetic
    call = only_call([message_start("m1", START), message_delta("m1", delta_usage)])
    assert call.usage is None
    assert call.notes == ("usage_unreadable",)
    assert call.stop_reason == "end_turn"  # the rest of the call is still recorded


def test_claude_parser_reads_the_final_usage_when_the_start_has_none():
    # synthetic: a message_start without usage; the delta repeats the input classes (as the real
    # ones do), so the call is still complete
    full = {**START, "output_tokens": 9}
    call = only_call([message_start("m1", None), message_delta("m1", full)])
    assert call.usage == Usage(3, 50, 40, 60, 9, None)


# --- stop reasons -------------------------------------------------------------------------------


def test_claude_parser_marks_refusal():
    # synthetic: for the refusal case (R33), `refusal` is the documented API
    # stop reason, and a message_delta is where docs/interfaces.md section 4 says it would appear
    call = only_call(
        [message_start("m1", START), message_delta("m1", DELTA, stop_reason="refusal")]
    )
    assert call.stop_reason == "refusal"
    assert call.usage is not None  # a refused request is billed: its usage is recorded as usual


def test_claude_parser_stop_reason_is_none_when_the_delta_gives_none():
    # synthetic
    call = only_call([message_start("m1", START), message_delta("m1", DELTA, stop_reason=None)])
    assert call.stop_reason is None


# --- refusals are seen through `refusal_seen` (R53) -------------------------------------------------


def test_claude_parser_refusal_seen_is_false_until_a_refusal_shows():
    assert ClaudeStreamParser().refusal_seen is False


@pytest.mark.parametrize("name", ALL_FIXTURES)
def test_claude_parser_no_fixture_stream_has_a_refusal(name):
    parser, _ = parse(name)
    assert parser.refusal_seen is False


def test_claude_parser_refusal_seen_when_a_call_ends_with_a_refusal():
    # synthetic: for the refusal case (R33), `refusal` is the documented API
    # stop reason of a message_delta
    parser = ClaudeStreamParser()
    events = feed_all(
        parser, [message_start("m1", START), message_delta("m1", DELTA, stop_reason="refusal")]
    )
    assert [c.stop_reason for c in calls_of(events)] == ["refusal"]
    assert parser.refusal_seen is True


def test_claude_parser_refusal_seen_even_when_the_delta_has_no_call_to_close():
    # synthetic: a refusal is not lost because its call cannot be built (no message_start seen)
    parser = ClaudeStreamParser()
    assert parser.feed(message_delta("ghost", DELTA, stop_reason="refusal")) == []
    assert parser.refusal_seen is True


@pytest.mark.parametrize(
    "fields", [{"stop_reason": "refusal"}, {"safety_stops": 1}, {"safety_stops": 3}]
)
def test_claude_parser_refusal_seen_from_the_result_alone(fields):
    # synthetic: no call carried a refusal; the result says there was one (docs/interfaces.md
    # section 4 lists `stop_reason` and `safety_stops` of the result as places it could appear)
    parser = ClaudeStreamParser()
    assert parser.feed(result(**fields)) == [TurnEnd(False, None)]
    assert parser.refusal_seen is True


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"stop_reason": "end_turn", "safety_stops": 0},
        {"stop_reason": None, "safety_stops": None},
        {"safety_stops": "1"},  # not a count
        {"safety_stops": True},
        {"safety_stops": -1},
    ],
)
def test_claude_parser_refusal_seen_stays_false_for_a_result_that_says_none(fields):
    # synthetic
    parser = ClaudeStreamParser()
    parser.feed(result(**fields))
    assert parser.refusal_seen is False


def test_claude_parser_refusal_seen_stays_true_once_set():
    # synthetic: a later request that ends normally does not clear it
    parser = ClaudeStreamParser()
    feed_all(
        parser,
        [
            message_start("m1", START),
            message_delta("m1", DELTA, stop_reason="refusal"),
            message_start("m2", START),
            message_delta("m2", DELTA),
            result(),
        ],
    )
    assert parser.refusal_seen is True


# --- messages the CLI made itself are no calls (R51) ------------------------------------------------


def test_claude_parser_a_cli_made_message_after_a_real_call_is_no_second_call():
    # synthetic: a real request with partial messages, then the CLI's own message for an API error
    # (model `<synthetic>`, every usage figure 0). Every message of this kind used to become a
    # ModelCall with no usage and the note `no_partial_messages`, which the stream had not earned
    parser = ClaudeStreamParser()
    events = feed_all(
        parser,
        [
            message_start("m1", START),
            assistant("m1"),
            message_delta("m1", DELTA),
            cli_message(),
            error_result(usage=TOTAL),
        ],
    )
    assert [c.call_id for c in calls_of(events)] == ["m1"]
    assert events[-1] == TurnEnd(True, "cli_error")
    assert parser.totals_check == "ok"


def test_claude_parser_a_cli_made_message_before_a_real_call_is_no_call_either():
    # synthetic
    lines = [cli_message(), message_start("m1", START), message_delta("m1", DELTA)]
    assert [c.call_id for c in calls_of(feed_all(ClaudeStreamParser(), lines))] == ["m1"]


def test_claude_parser_a_cli_made_message_in_a_stream_without_partial_messages_is_no_call():
    # synthetic: the fallback for an id that never had a message_start stays for a real model
    # (tool_calls.jsonl, quota_probe.jsonl) and is not made for `<synthetic>`
    lines = [assistant("m1"), cli_message(), cli_message(), assistant("m1")]
    [call] = calls_of(feed_all(ClaudeStreamParser(), lines))
    assert (call.call_id, call.model, call.notes) == (
        "m1",
        "claude-haiku-5-5",
        ("no_partial_messages",),
    )


@pytest.mark.parametrize(
    "fields",
    [
        {},
        # a local command's output, say, has none of the structured API-error fields: the model
        # name `<synthetic>` alone says the message is the CLI's
        {"error": None, "is_api_error_message": None, "api_error_status": None},
    ],
)
def test_claude_parser_the_synthetic_model_alone_makes_a_message_the_clis(fields):
    # synthetic
    assert ClaudeStreamParser().feed(cli_message(**fields)) == []


# --- keeping the calls apart ----------------------------------------------------------------------


def test_claude_parser_keeps_interleaved_messages_apart_by_api_message_id():
    # synthetic: two messages open at once; each delta closes the message it names
    other = {**START, "input_tokens": 11}
    parser = ClaudeStreamParser()
    events = feed_all(
        parser,
        [
            message_start("a", START),
            message_start("b", other),
            message_delta("b", {"output_tokens": 20}),
            message_delta("a", {"output_tokens": 10}),
        ],
    )
    assert [(c.call_id, c.usage.input_uncached, c.usage.output) for c in calls_of(events)] == [
        ("b", 11, 20),
        ("a", 3, 10),
    ]


def test_claude_parser_a_delta_without_an_id_closes_the_open_message():
    # synthetic: no api_message_id on the stream event
    call = only_call([message_start("m1", START), message_delta(None, DELTA)])
    assert call.call_id == "m1"
    assert call.usage is not None


def test_claude_parser_a_delta_without_an_id_is_dropped_when_two_messages_are_open():
    # synthetic: which of the two it belongs to is not known, and the latest one would be given the
    # usage that was meant for the other. The delta is dropped, and the totals show what is missing
    other = {**START, "input_tokens": 11}
    both = {
        "input_tokens": 3 + 11,
        "cache_creation_input_tokens": 100 + 100,
        "cache_read_input_tokens": 50 + 50,
        "output_tokens": 10 + 20,
    }
    parser = ClaudeStreamParser()
    events = feed_all(
        parser,
        [
            message_start("a", START),
            message_start("b", other),
            message_delta(None, {"output_tokens": 20}),
            message_delta("a", {"output_tokens": 10}),
            result(usage=both),
        ],
    )
    assert [(c.call_id, c.usage.output) for c in calls_of(events)] == [("a", 10)]
    assert parser.totals_check == "mismatch"  # b never closed


def test_claude_parser_a_delta_without_an_id_is_dropped_when_no_message_is_open():
    # synthetic
    assert feed_all(ClaudeStreamParser(), [message_delta(None, DELTA)]) == []


def test_claude_parser_ignores_a_delta_for_a_message_it_never_saw_start():
    # synthetic
    assert feed_all(ClaudeStreamParser(), [message_delta("ghost", DELTA)]) == []


def test_claude_parser_a_call_closes_at_its_first_delta_and_a_second_one_is_ignored():
    # synthetic: a request that sent a second, cumulative message_delta would keep the figures of
    # the first. Nothing is guessed from the second; result.usage is what shows the difference
    parser = ClaudeStreamParser()
    events = feed_all(
        parser,
        [
            message_start("m1", START),
            message_delta("m1", {"output_tokens": 9}),
            message_delta("m1", {"output_tokens": 25}),
            result(usage={**TOTAL, "output_tokens": 25}),
        ],
    )
    assert [c.usage.output for c in calls_of(events)] == [9]
    assert parser.totals_check == "mismatch"


def test_claude_parser_emits_a_call_once_however_often_its_lines_repeat():
    # synthetic: a repeated start, delta and late assistant line add nothing
    lines = [
        message_start("m1", START),
        assistant("m1"),
        message_delta("m1", DELTA),
        message_start("m1", START),
        message_delta("m1", DELTA),
        assistant("m1"),
    ]
    assert [c.call_id for c in calls_of(feed_all(ClaudeStreamParser(), lines))] == ["m1"]


@pytest.mark.parametrize("name", ["partial_tool_calls.jsonl", "tool_calls.jsonl"])
def test_claude_parser_replaying_a_whole_stream_adds_no_call(name):
    # the parser keeps one ModelCall per message id for as long as it lives, whether the calls
    # were made at a message_delta or, without partial messages, at an assistant line
    lines = fixture_lines(name)
    parser = ClaudeStreamParser()
    assert len(calls_of(feed_all(parser, lines))) == 4
    assert calls_of(feed_all(parser, lines)) == []


def test_claude_parser_request_id_is_none_when_no_assistant_line_was_seen():
    # synthetic
    assert only_call([message_start("m1", START), message_delta("m1", DELTA)]).request_id is None
    with_id = only_call(
        [message_start("m1", START), assistant("m1", "req_x"), message_delta("m1", DELTA)]
    )
    assert with_id.request_id == "req_x"


def test_claude_parser_a_started_message_without_a_delta_emits_nothing():
    # synthetic: a stream that broke off; there is no final usage to record, and the totals check
    # is where it shows
    parser = ClaudeStreamParser()
    events = feed_all(parser, [message_start("m1", START), assistant("m1"), result()])
    assert events == [TurnEnd(False, None)]
    assert parser.totals_check == "no_usage"


# --- requests still open -------------------------------------------------------------------------


def test_claude_parser_open_calls_counts_the_requests_started_and_not_yet_closed():
    # synthetic
    parser = ClaudeStreamParser()
    assert parser.open_calls == 0
    counts = []
    for line in [
        message_start("a", START),
        assistant("a"),
        message_start("b", START),
        message_delta("a", DELTA),
        message_delta("b", DELTA),
    ]:
        parser.feed(line)
        counts.append(parser.open_calls)
    assert counts == [1, 1, 2, 1, 0]
    with pytest.raises(AttributeError):
        parser.open_calls = 0  # read-only


def test_claude_parser_open_calls_ignores_a_repeated_start_and_a_stranger_delta():
    # synthetic: a start seen twice is one request, a delta of a message never started closes
    # nothing, and a request that has given its call is not opened again
    parser = ClaudeStreamParser()
    counts = []
    for line in [
        message_start("a", START),
        message_start("a", START),
        message_delta("ghost", DELTA),
        message_delta("a", DELTA),
        message_start("a", START),
    ]:
        parser.feed(line)
        counts.append(parser.open_calls)
    assert counts == [1, 1, 1, 0, 0]


def test_claude_parser_a_request_is_still_open_when_the_result_of_its_tool_comes():
    # Claude Code runs a tool as soon as its block closes: in the fixture, the
    # tool_result of the 2nd and 3rd requests comes before their message_delta (interfaces.md
    # section 4), so the request that called the tool is still open then
    parser = ClaudeStreamParser()
    open_at_tool_results = []
    for line in fixture_lines("partial_tool_calls.jsonl"):
        parser.feed(line)
        if line_type(line) == "user":
            open_at_tool_results.append(parser.open_calls)
    assert open_at_tool_results == [0, 1, 1]
    assert parser.open_calls == 0


@pytest.mark.parametrize("name", ALL_FIXTURES)
def test_claude_parser_every_fixture_stream_ends_with_no_request_open(name):
    parser, _ = parse(name)
    assert parser.open_calls == 0


# --- session, rate limits ------------------------------------------------------------------------


def test_claude_parser_init_reports_tools_and_session():
    _, events = parse("partial_tool_calls.jsonl")
    assert events[0] == SessionInit(
        session_id="00000000-0000-4000-8000-000000000101",
        model="claude-haiku-5-5",
        tools=("mcp__mini__bash",),  # the MCP bash and nothing else
    )
    assert sum(isinstance(e, SessionInit) for e in events) == 1


@pytest.mark.parametrize(
    ("name", "session_id", "model", "tools"),
    [
        ("quota_probe.jsonl", "00000000-0000-4000-8000-000000000193", "claude-haiku-5-5", ()),
        # a --resume example: the init names the session that is being continued
        (
            "resume_thinking.jsonl",
            "00000000-0000-4000-8000-000000000001",
            "claude-haiku-5-5",
            ("mcp__mini__bash",),
        ),
        # an invalid model name is reported as asked for; the assistant line is what says <synthetic>
        (
            "invalid_model.jsonl",
            "00000000-0000-4000-8000-000000000079",
            "claude-no-such-model-9",
            ("mcp__mini__bash",),
        ),
        (
            "opus_tool_calls.jsonl",
            "00000000-0000-4000-8000-000000000043",
            "claude-opus-5-5",
            ("mcp__mini__bash",),
        ),
    ],
)
def test_claude_parser_init_of_the_other_fixtures(name, session_id, model, tools):
    _, events = parse(name)
    assert events[0] == SessionInit(session_id, model, tools)


def test_claude_parser_emits_rate_limits():
    _, events = parse("partial_tool_calls.jsonl")
    # utilization 0.25 / 0.1 are fractions: 25 % / 10 %. The fixture values are synthetic (R48).
    assert [e for e in events if isinstance(e, RateLimit)] == [
        RateLimit("five_hour", 25.0, datetime(2026, 11, 4, tzinfo=UTC)),
        RateLimit("seven_day", 10.0, datetime(2026, 11, 10, tzinfo=UTC)),
    ]


def test_claude_parser_quota_probe_events_come_in_stream_order():
    # the reading comes after the first response (after the assistant line), before the result
    _, events = parse("quota_probe.jsonl")
    assert [type(e).__name__ for e in events] == [
        "SessionInit",
        "ModelCall",
        "RateLimit",
        "RateLimit",
        "TurnEnd",
    ]


def test_claude_parser_rate_limit_reset_is_the_absolute_instant_it_names():
    # synthetic: an instant long past; "now + x" would not give 2001-09-09
    line = rate_limit_event({"five_hour": {"utilization": 0.5, "resetsAt": 1_000_000_000}})
    [event] = ClaudeStreamParser().feed(line)
    assert event == RateLimit("five_hour", 50.0, datetime(2001, 9, 9, 1, 46, 40, tzinfo=UTC))
    assert event.resets_at.tzinfo is not None


def test_claude_parser_rate_limit_percent_has_no_float_noise():
    # synthetic: 100 * 0.29 is 28.999999999999996 in floating point; the CLI says 29 percent
    line = rate_limit_event({"seven_day": {"utilization": 0.29, "resetsAt": 1794268800}})
    [event] = ClaudeStreamParser().feed(line)
    assert event.used_pct == 29.0


@pytest.mark.parametrize("utilization", [1.0001, 1.01, 1.5, 25, 1e9])
def test_claude_parser_rate_limit_above_100_percent_is_dropped_not_clipped(utilization):
    # synthetic: a reading outside 0-100 (a percentage in place of a fraction: 25 for 0.25) would
    # be differenced by the gate against the readings around it. It is no reading: not clipped to
    # 100, which would be a figure the CLI never gave
    line = rate_limit_event({"five_hour": {"utilization": utilization, "resetsAt": 1793750400}})
    assert ClaudeStreamParser().feed(line) == []


@pytest.mark.parametrize("utilization", [1.0, 1.0000000000000002])
def test_claude_parser_rate_limit_of_exactly_100_percent_is_kept(utilization):
    # synthetic: a full window is a reading; the float noise past 1.0 is rounded away first
    line = rate_limit_event({"five_hour": {"utilization": utilization, "resetsAt": 1793750400}})
    [event] = ClaudeStreamParser().feed(line)
    assert event.used_pct == 100.0


def test_claude_parser_rate_limit_drops_only_the_window_that_is_out_of_range():
    # synthetic
    line = rate_limit_event(
        {
            "five_hour": {"utilization": 25, "resetsAt": 1793750400},
            "seven_day": {"utilization": 0.1, "resetsAt": 1794268800},
        }
    )
    assert ClaudeStreamParser().feed(line) == [RateLimit("seven_day", 10.0, WEEK_RESET)]


def test_claude_parser_rate_limit_ignores_other_windows():
    # synthetic: only five_hour and seven_day are readings the gate uses
    line = rate_limit_event(
        {
            "five_hour": {"utilization": 0.25, "resetsAt": 1793750400},
            "seven_day_opus": {"utilization": 0.9, "resetsAt": 1794268800},
            "overage": {"utilization": 1.0, "resetsAt": 1794268800},
        }
    )
    assert [e.window for e in ClaudeStreamParser().feed(line)] == ["five_hour"]


def test_claude_parser_rate_limit_without_unified_windows_emits_nothing():
    # synthetic: the form docs/interfaces.md section 4 lists from the docs, with a top-level
    # utilization; it was never observed
    docs_form = json.dumps(
        {
            "type": "rate_limit_event",
            "rate_limit_info": {"status": "allowed", "resetsAt": 1793750400, "utilization": 0.4},
        }
    )
    parser = ClaudeStreamParser()
    assert parser.feed(docs_form) == []
    assert parser.feed(rate_limit_event(None)) == []
    assert parser.feed(rate_limit_event({})) == []
    assert parser.feed(json.dumps({"type": "rate_limit_event"})) == []


@pytest.mark.parametrize(
    "window",
    [
        {"resetsAt": 1793750400},  # no utilization
        {"utilization": None, "resetsAt": 1793750400},
        {"utilization": "0.5", "resetsAt": 1793750400},
        {"utilization": True, "resetsAt": 1793750400},
        {"utilization": -0.1, "resetsAt": 1793750400},
        {"utilization": float("nan"), "resetsAt": 1793750400},
        {"utilization": float("inf"), "resetsAt": 1793750400},
        "five_hour",
        None,
    ],
)
def test_claude_parser_rate_limit_skips_a_window_without_a_usable_utilization(window):
    # synthetic
    assert ClaudeStreamParser().feed(rate_limit_event({"five_hour": window})) == []


@pytest.mark.parametrize("resets_at", [None, "soon", 1e30, -1e30, float("nan"), True])
def test_claude_parser_rate_limit_keeps_the_reading_when_the_reset_time_is_unusable(resets_at):
    # synthetic: `resets_at` is None when the CLI does not say; the reading itself still counts
    window = {"utilization": 0.25}
    if resets_at is not None:
        window["resetsAt"] = resets_at
    [event] = ClaudeStreamParser().feed(rate_limit_event({"five_hour": window}))
    assert event == RateLimit("five_hour", 25.0, None)


# --- the end of the turn ---------------------------------------------------------------------------


def test_claude_parser_success_result_is_not_an_error():
    _, events = parse("partial_tool_calls.jsonl")
    assert events[-1] == TurnEnd(is_error=False, error_kind=None)


def test_claude_parser_invalid_model_is_an_error_although_the_subtype_says_success():
    lines = fixture_lines("invalid_model.jsonl")
    final = json.loads(lines[-1])
    assert (final["subtype"], final["is_error"], final["terminal_reason"]) == (
        "success",
        True,
        "api_error",
    )
    parser, events = parse("invalid_model.jsonl")
    # the assistant line is the CLI's own message (model `<synthetic>`, error "model_not_found"):
    # no request reached a model and nothing was billed, so it is no ModelCall (R51). The failure
    # is visible in the TurnEnd alone.
    assert calls_of(events) == []
    assert [type(e).__name__ for e in events] == ["SessionInit", "TurnEnd"]
    assert events[-1] == TurnEnd(is_error=True, error_kind="cli_error")
    assert parser.totals_check == "no_usage"  # no call has a usage to compare


@pytest.mark.parametrize(
    "name",
    ["mcp_timeout_max_turns.jsonl", "mcp_idle_timeout_max_turns.jsonl", "opus_tool_calls.jsonl"],
)
def test_claude_parser_max_turns_result_is_a_cli_error(name):
    final = json.loads(fixture_lines(name)[-1])
    assert (final["subtype"], final["is_error"]) == ("error_max_turns", True)
    _, events = parse(name)
    assert events[-1] == TurnEnd(is_error=True, error_kind="cli_error")


def test_claude_parser_429_result_is_rate_limited():
    # synthetic: no rate-limited result has been observed. api_error_status 429 is what an HTTP
    # 429 from the API carries (the invalid-model result carries its 404 the same way)
    line = error_result(api_error_status=429, result="API Error: 429 Too Many Requests")
    assert ClaudeStreamParser().feed(line) == [TurnEnd(True, "rate_limited")]


@pytest.mark.parametrize(
    "fields",
    [
        {"result": "Prompt is too long"},
        {"subtype": "error_during_execution", "terminal_reason": "completed", "result": "x"},
        {"subtype": "error_max_turns", "terminal_reason": "max_turns"},
        {"terminal_reason": "prompt_too_long"},
    ],
)
def test_claude_parser_the_429_status_is_checked_first_whatever_else_the_result_says(fields):
    # synthetic: the status the API gave decides before any text, terminal_reason or subtype
    line = error_result(api_error_status=429, **fields)
    assert ClaudeStreamParser().feed(line) == [TurnEnd(True, "rate_limited")]


def test_claude_parser_the_error_label_of_the_cli_made_message_is_read_with_the_result():
    # synthetic: the CLI's own API-error message names the kind of error in `error`. The only
    # value observed is "model_not_found" (invalid_model.jsonl); "rate_limit" is an ASSUMED value
    # for a 429, and counts when the result has no status and words the error in no way the
    # patterns know
    lines = [
        cli_message(error="rate_limit", api_error_status=None),
        error_result(result="Throttled"),
    ]
    assert feed_all(ClaudeStreamParser(), lines)[-1] == TurnEnd(True, "rate_limited")


@pytest.mark.parametrize("label", ["model_not_found", "server_error", "invalid_request", None])
def test_claude_parser_any_other_error_label_is_no_rate_limit(label):
    # synthetic: "model_not_found" is the observed one; the others are plausible, unobserved values
    lines = [cli_message(error=label, api_error_status=None), error_result(result="Throttled")]
    assert feed_all(ClaudeStreamParser(), lines)[-1] == TurnEnd(True, "cli_error")


def test_claude_parser_an_error_label_is_not_read_for_a_result_that_is_not_an_api_error():
    # synthetic: the label says why an API call failed, not why a turn hit its turn limit
    lines = [
        cli_message(error="rate_limit"),
        result(is_error=True, subtype="error_max_turns", terminal_reason="max_turns"),
    ]
    assert feed_all(ClaudeStreamParser(), lines)[-1] == TurnEnd(True, "cli_error")


def test_claude_parser_a_request_after_the_error_message_means_the_turn_went_on():
    # synthetic: the label belongs to the error that ended the turn. A request that starts after
    # the message shows it did not, so an old "rate_limit" cannot classify a later failure
    lines = [
        cli_message(error="rate_limit", api_error_status=None),
        message_start("m1", START),
        message_delta("m1", DELTA),
        error_result(result="Throttled", usage=TOTAL),
    ]
    assert feed_all(ClaudeStreamParser(), lines)[-1] == TurnEnd(True, "cli_error")


@pytest.mark.parametrize(
    "text",
    [
        "Claude usage limit reached. Your limit will reset at 3pm (Asia/Tokyo).",
        "5-hour limit reached ∙ resets 3pm",
        "Weekly limit reached ∙ resets Nov 10",
        "You've hit your limit · resets 3pm",
        "You’ve hit your session limit · resets 3pm",
        "API Error: Rate limit exceeded",
    ],
)
def test_claude_parser_usage_limit_text_is_rate_limited(text):
    # synthetic: the wording of a usage-limit result has not been observed in stream-json; these are
    # the phrasings of the CLI's interactive messages as remembered. The patterns take a message
    # that begins with the phrase (after an optional "API Error:"), and the result has no status
    line = error_result(result=text)
    assert ClaudeStreamParser().feed(line) == [TurnEnd(True, "rate_limited")]


@pytest.mark.parametrize(
    "text",
    [
        "This is not your usage limit",
        "You haven't hit your limit yet",
        "Not a rate limit error: the connection was reset",
        "The rate limit headers were missing",
        "Check that the weekly limit reached in the settings is right",
        "usage limit",
        "rate limit",
    ],
)
def test_claude_parser_a_text_that_only_mentions_a_limit_is_a_cli_error(text):
    # synthetic: the patterns recognise the CLI's own sentence where a message begins, not a
    # mention of a limit somewhere in it: "not your usage limit" is no usage limit
    line = error_result(result=text)
    assert ClaudeStreamParser().feed(line) == [TurnEnd(True, "cli_error")]


@pytest.mark.parametrize("status", [400, 404, 500, 529])
@pytest.mark.parametrize(
    "text",
    [
        "Rate limit exceeded",  # the CLI's phrase: but a status that is not 429 is no rate limit
        "Invalid request: the rate limit setting is not valid",
    ],
)
def test_claude_parser_a_status_other_than_429_is_never_a_rate_limit_by_its_text(status, text):
    # synthetic: a 400 whose message says "rate limit" is a bad request, not a rate-limited one
    line = error_result(api_error_status=status, result=text)
    assert ClaudeStreamParser().feed(line) == [TurnEnd(True, "cli_error")]


@pytest.mark.parametrize(
    "fields",
    [
        {"api_error_status": 400, "result": "Prompt is too long"},
        {"api_error_status": 400, "result": "prompt is too long: 250001 tokens > 200000 maximum"},
        {
            "api_error_status": None,
            "result": "Context limit reached · /compact or /clear to continue",
        },
        {"terminal_reason": "prompt_too_long", "result": "something unforeseen"},
        {"result": None, "errors": ["Prompt is too long"]},
    ],
)
def test_claude_parser_prompt_too_long_is_context_overflow(fields):
    # synthetic: a context overflow has not been observed; the wording is an assumption (see the
    # note above the patterns in events_claude.py)
    line = error_result(**fields)
    assert ClaudeStreamParser().feed(line) == [TurnEnd(True, "context_overflow")]


@pytest.mark.parametrize(
    "fields",
    [
        {"api_error_status": 500, "result": "Prompt is too long"},  # only a 400 says so
        {"api_error_status": 529, "result": "Prompt is too long"},
        {"api_error_status": 400, "result": "Not a prompt is too long error"},
        {"api_error_status": 400, "result": "The context window setting is not valid"},
        {"result": "The context length is fine", "errors": ["Context limit is not reached"]},
    ],
)
def test_claude_parser_a_text_that_only_mentions_the_context_is_a_cli_error(fields):
    # synthetic: the same two rules as for a rate limit: the phrase is where the message begins,
    # and the status, if there is one, has to be the one the API gives for it
    line = error_result(**fields)
    assert ClaudeStreamParser().feed(line) == [TurnEnd(True, "cli_error")]


@pytest.mark.parametrize(
    "fields",
    [
        {"api_error_status": 500, "result": "API Error: 500 Internal Server Error"},
        {"api_error_status": 529, "result": "API Error: Overloaded"},
        {"api_error_status": 404, "result": "There's an issue with the selected model"},
        {"result": None, "errors": ["Reached maximum number of turns (2)"]},
        {"result": None, "errors": None},
        {"result": 5, "errors": "not a list"},
    ],
)
def test_claude_parser_any_other_error_is_a_cli_error(fields):
    # synthetic
    line = error_result(**fields)
    assert ClaudeStreamParser().feed(line) == [TurnEnd(True, "cli_error")]


@pytest.mark.parametrize(
    "fields",
    [
        # an execution error whose text says "context length": the CLI's failure, not a context
        # overflow (the reviewer's reproduction)
        {
            "subtype": "error_during_execution",
            "terminal_reason": "completed",
            "result": None,
            "errors": ["Tool failed: context length exceeded"],
        },
        {
            "subtype": "error_during_execution",
            "terminal_reason": "completed",
            "result": "Context limit reached",
        },
        # even one that calls itself an api_error: an error_* subtype is not read for its text
        {
            "subtype": "error_during_execution",
            "terminal_reason": "api_error",
            "errors": ["Prompt is too long"],
        },
        {
            "subtype": "error_during_execution",
            "terminal_reason": "api_error",
            "errors": ["Rate limit exceeded"],
        },
        {
            "subtype": "error_max_turns",
            "terminal_reason": "max_turns",
            "errors": ["Rate limit exceeded"],
        },
        {
            "subtype": "error_max_turns",
            "terminal_reason": "max_turns",
            "result": "Prompt is too long",
        },
        # no terminal_reason and no status: nothing says the API failed
        {"terminal_reason": None, "result": "Claude usage limit reached."},
        {"terminal_reason": "completed", "result": "Prompt is too long"},
    ],
)
def test_claude_parser_the_text_of_a_result_that_is_not_an_api_error_is_not_read(fields):
    # synthetic: the patterns are applied to API errors (terminal_reason "api_error" or an
    # api_error_status) that are not an `error_*` subtype, and to nothing else
    line = result(is_error=True, **fields)
    assert ClaudeStreamParser().feed(line) == [TurnEnd(True, "cli_error")]


def test_claude_parser_a_result_that_does_not_say_is_error_counts_as_an_error():
    # synthetic: an answer that cannot be read is not taken for a success
    line = json.dumps({"type": "result", "subtype": "success", "result": "OK"})
    assert ClaudeStreamParser().feed(line) == [TurnEnd(True, "cli_error")]


def test_claude_parser_error_kind_is_none_for_a_success_whatever_the_text_says():
    # synthetic: the model may write about limits; only an error result is classified
    line = result(result="Handled the usage limit and the prompt is too long cases.")
    assert ClaudeStreamParser().feed(line) == [TurnEnd(False, None)]


# --- the sum check against result.usage ----------------------------------------------------------


def test_claude_parser_totals_check_is_none_until_a_result_arrives():
    lines = fixture_lines("partial_tool_calls.jsonl")
    parser = ClaudeStreamParser()
    assert parser.totals_check is None
    feed_all(parser, lines[:-1])
    assert parser.totals_check is None
    parser.feed(lines[-1])
    assert parser.totals_check == "ok"


def test_claude_parser_calls_add_up_to_result_usage():
    parser, events = parse("partial_tool_calls.jsonl")
    calls = calls_of(events)
    total = json.loads(fixture_lines("partial_tool_calls.jsonl")[-1])["usage"]
    assert (total["input_tokens"], total["cache_read_input_tokens"]) == (30, 120)
    assert (total["cache_creation_input_tokens"], total["output_tokens"]) == (100, 120)
    assert sum(c.usage.input_uncached for c in calls) == total["input_tokens"]
    assert sum(c.usage.cache_read for c in calls) == total["cache_read_input_tokens"]
    assert sum(c.usage.cache_write_5m + c.usage.cache_write_1h for c in calls) == 100
    assert sum(c.usage.output for c in calls) == total["output_tokens"]
    assert parser.totals_check == "ok"


def test_claude_parser_totals_check_is_ok_for_the_non_tool_partial_fixture_too():
    parser, _ = parse("partial_messages.jsonl")
    assert parser.totals_check == "ok"


def test_claude_parser_totals_check_flags_a_call_that_never_closed():
    lines = fixture_lines("partial_tool_calls.jsonl")
    first_delta = next(
        i
        for i, ln in enumerate(lines)
        if line_type(ln) == "stream_event" and json.loads(ln)["event"]["type"] == "message_delta"
    )
    parser = ClaudeStreamParser()
    events = feed_all(parser, lines[:first_delta] + lines[first_delta + 1 :])
    assert len(calls_of(events)) == 3  # the first message's delta is gone: it is not recorded
    assert parser.totals_check == "mismatch"


def test_claude_parser_totals_check_flags_a_changed_result_figure():
    lines = fixture_lines("partial_tool_calls.jsonl")
    final = json.loads(lines[-1])
    final["usage"]["output_tokens"] += 1
    parser = ClaudeStreamParser()
    feed_all(parser, [*lines[:-1], json.dumps(final)])
    assert parser.totals_check == "mismatch"


@pytest.mark.parametrize("name", ["tool_calls.jsonl", "resume_thinking.jsonl"])
def test_claude_parser_totals_check_is_no_usage_when_no_call_has_usage(name):
    parser, events = parse(name)
    assert calls_of(events)
    assert all(c.usage is None for c in calls_of(events))
    assert parser.totals_check == "no_usage"


def test_claude_parser_totals_check_is_no_usage_when_the_result_has_none():
    # synthetic
    parser = ClaudeStreamParser()
    feed_all(parser, [message_start("m1", START), message_delta("m1", DELTA)])
    parser.feed(result(usage=None))
    assert parser.totals_check == "no_usage"
    parser.feed(result(usage={"input_tokens": 1}))  # missing figures: nothing to compare
    assert parser.totals_check == "no_usage"


def test_claude_parser_totals_check_of_a_resumed_process_uses_result_usage_only():
    # synthetic: under --resume result.usage covers the resumed process alone, while modelUsage is
    # cumulative over the whole session (section 4); a fresh parser per process matches the first
    lines = [
        message_start("m1", START),
        message_delta("m1", DELTA),
        result(
            usage={
                "input_tokens": 3,
                "cache_creation_input_tokens": 100,
                "cache_read_input_tokens": 50,
                "output_tokens": 9,
            },
            modelUsage={
                "claude-haiku-5-5": {
                    "inputTokens": 14,
                    "outputTokens": 742,
                    "cacheReadInputTokens": 10659,
                    "cacheCreationInputTokens": 2855,
                }
            },
        ),
    ]
    parser = ClaudeStreamParser()
    feed_all(parser, lines)
    assert parser.totals_check == "ok"


# --- lines that are not events -------------------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "",
        "   ",
        "\n",
        "not json",
        "{",
        '{"type": "stream_event"',  # a line cut short
        "[]",
        "42",
        "null",
        '"text"',
        "{}",
        '{"type": 5}',
        '{"type": "no_such_type"}',
        '{"type": "system", "subtype": "status", "status": "requesting"}',
        '{"type": "system", "subtype": "thinking_tokens", "estimated_tokens": 4}',
        '{"type": "system", "subtype": "init"}',  # an init without a session id
        '{"type": "tool_progress", "tool_name": "mcp__mini__bash", "elapsed_time_seconds": 29}',
        '{"type": "user", "message": {"content": []}}',
        '{"type": "stream_event"}',
        '{"type": "stream_event", "event": "x"}',
        '{"type": "stream_event", "event": {"type": "content_block_delta"}}',
        '{"type": "stream_event", "event": {"type": "message_stop"}}',
        '{"type": "stream_event", "event": {"type": "message_start"}}',
        '{"type": "stream_event", "event": {"type": "message_start", "message": {"id": 5}}}',
        '{"type": "stream_event", "event": {"type": "message_start", "message": {"id": ""}}}',
        '{"type": "assistant"}',
        '{"type": "assistant", "message": "x"}',
        '{"type": "assistant", "message": {"id": 7}}',
    ],
)
def test_claude_parser_ignores_unknown_and_blank_lines(line):
    assert ClaudeStreamParser().feed(line) == []


@pytest.mark.parametrize("name", ALL_FIXTURES)
def test_claude_parser_reads_every_fixture_stream(name):
    parser, events = parse(name)
    assert isinstance(events[0], SessionInit)
    assert isinstance(events[-1], TurnEnd)
    assert sum(isinstance(e, SessionInit) for e in events) == 1
    assert sum(isinstance(e, TurnEnd) for e in events) == 1
    ids = [c.call_id for c in calls_of(events)]
    assert len(ids) == len(set(ids))  # one ModelCall per message id
    assert parser.totals_check in {"ok", "mismatch", "no_usage"}
    for event in events:
        if isinstance(event, ModelCall) and event.usage is not None:
            assert event.usage.prompt_tokens() >= 0
        if isinstance(event, RateLimit):
            assert event.resets_at is not None and event.resets_at.tzinfo is not None


@pytest.mark.parametrize("name", PARTIAL_FIXTURES)
def test_claude_parser_every_fixture_stream_with_partial_messages_adds_up(name):
    parser, events = parse(name)
    assert all(c.usage is not None and c.notes == () for c in calls_of(events))
    assert parser.totals_check == "ok"
