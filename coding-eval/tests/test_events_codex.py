"""Tests for the Codex parsers (coding_eval.events_codex).

`codex exec --json` stdout carries the thread, the turn and the errors, but no per-request usage
and no model id; the per-request usage and the quota readings are in the session rollout file
(docs/interfaces.md section 5). So there are two parsers: `CodexJsonParser` for stdout and
`CodexRolloutParser` for the rollout.

All files under tests/fixtures/codex_stream are synthetic examples for
Codex 0.164.0. They cover normal turns, tool calls, errors and resumed
rollouts. Individual tests construct additional cases such as 5-hour windows,
cache writes and reasoning tokens.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from coding_eval.events import Event, ModelCall, RateLimit, SessionInit, TurnEnd, Usage
from coding_eval.events_codex import CodexJsonParser, CodexRolloutParser

FIXTURES = Path(__file__).parent / "fixtures" / "codex_stream"
ALL_FIXTURES = sorted(p.name for p in FIXTURES.glob("*.jsonl"))
ROLLOUT_FIXTURES = [n for n in ALL_FIXTURES if n.startswith("rollout_")]
STDOUT_FIXTURES = [n for n in ALL_FIXTURES if not n.startswith("rollout_")]
THREAD = "00000000-0000-7000-8000-000000000777"
WEEK_RESET = datetime(2026, 11, 10, tzinfo=UTC)  # 1794268800, the fixtures' synthetic instant


def fixture_lines(name: str) -> list[str]:
    # split on "\n" only: str.splitlines() would also split on U+2028 inside a JSON string
    return [ln for ln in (FIXTURES / name).read_text(encoding="utf-8").split("\n") if ln]


def feed_all(parser: CodexJsonParser | CodexRolloutParser, lines: list[str]) -> list[Event]:
    return [event for line in lines for event in parser.feed(line)]


def stdout_events(name: str) -> list[Event]:
    return feed_all(CodexJsonParser(), fixture_lines(name))


def rollout_events(name: str) -> list[Event]:
    return feed_all(CodexRolloutParser(), fixture_lines(name))


def calls_of(events: list[Event]) -> list[ModelCall]:
    return [e for e in events if isinstance(e, ModelCall)]


def turn_completed_usage(name: str) -> dict:
    last = json.loads(fixture_lines(name)[-1])
    assert last["type"] == "turn.completed"
    return last["usage"]


# --- builders for the synthetic lines ---------------------------------------------------------


def rollout_line(kind: str, payload: dict, ordinal: int | None = 0) -> str:
    """A rollout line: its `ordinal` is the line's number in the thread (None leaves it out)."""
    stamp = "2026-11-03T12:00:00.000Z"
    line = {"timestamp": stamp, "type": kind, "payload": payload}
    if ordinal is not None:
        line["ordinal"] = ordinal
    return json.dumps(line)


def turn_context(model: str) -> str:
    return rollout_line("turn_context", {"turn_id": "t1", "model": model})


def reported(input_tokens, cached, writes, output, reasoning=0) -> dict:
    """The usage object of a token_usage_record, in the form Codex 0.164.0 writes it."""
    return {
        "input_tokens": input_tokens,
        "cached_input_tokens": cached,
        "cache_write_input_tokens": writes,
        "output_tokens": output,
        "reasoning_output_tokens": reasoning,
        "total_tokens": input_tokens + output,
    }


def usage_record(
    usage: dict | None, response_id: str | None = "resp_synthetic_1", ordinal: int | None = 0
) -> str:
    # the cumulative totals are decoys: a call must carry its own request's usage
    huge = reported(999_999, 888_888, 0, 777_777)
    payload = {
        "thread_id": THREAD,
        "turn_id": "t1",
        "turn_token_usage": huge,
        "thread_token_usage": huge,
    }
    if response_id is not None:
        payload["response_id"] = response_id
    if usage is not None:
        payload["usage"] = usage
    return rollout_line("token_usage_record", payload, ordinal)


def token_count(rate_limits: dict | None) -> str:
    payload: dict = {"type": "token_count", "info": None}
    if rate_limits is not None:
        payload["rate_limits"] = rate_limits
    return rollout_line("event_msg", payload)


def only_call(*lines: str) -> ModelCall:
    calls = calls_of(feed_all(CodexRolloutParser(), list(lines)))
    assert len(calls) == 1
    return calls[0]


def only_call_from(parser: CodexRolloutParser, line: str) -> ModelCall:
    [call] = parser.feed(line)
    assert isinstance(call, ModelCall)
    return call


# --- stdout: the thread and the turn ----------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "thread_id"),
    [
        ("tool_calls.jsonl", "00000000-0000-7000-8000-000000000084"),
        ("no_tool_call.jsonl", "00000000-0000-7000-8000-000000000085"),
        ("sol_tool_calls.jsonl", "00000000-0000-7000-8000-000000000086"),
        ("resume.jsonl", "00000000-0000-7000-8000-000000000085"),  # the same thread, resumed
        ("mcp_tool_timeout.jsonl", "00000000-0000-7000-8000-000000000087"),
    ],
)
def test_codex_json_parser_reports_the_thread_and_the_turn_and_no_model_calls(name, thread_id):
    # no per-request usage and no model id on stdout (section 5): nothing here is a ModelCall.
    # A failed MCP tool call (mcp_tool_timeout) does not end the turn: it completes.
    assert stdout_events(name) == [
        SessionInit(session_id=thread_id, model=None, tools=None),
        TurnEnd(is_error=False, error_kind=None),
    ]


@pytest.mark.parametrize(
    ("name", "thread_id", "kind"),
    [
        # the CLI's own wording; the 429 body was scripted, the sentence is the CLI's (section 5)
        ("error_usage_limit.jsonl", "00000000-0000-7000-8000-000000000089", "rate_limited"),
        ("error_http500.jsonl", "00000000-0000-7000-8000-000000000088", "cli_error"),
        ("error_stream_failed.jsonl", "00000000-0000-7000-8000-000000000090", "cli_error"),
    ],
)
def test_codex_json_parser_failed_turn_is_classified_by_its_message(name, thread_id, kind):
    assert stdout_events(name) == [
        SessionInit(thread_id, None, None),
        TurnEnd(is_error=True, error_kind=kind),
    ]


def test_codex_json_parser_the_error_event_alone_ends_nothing():
    # the `error` line is followed by `turn.failed`, which carries the same message; only the
    # latter ends the turn
    lines = fixture_lines("error_usage_limit.jsonl")
    assert json.loads(lines[2])["type"] == "error"
    assert CodexJsonParser().feed(lines[2]) == []


@pytest.mark.parametrize(
    "message",
    [
        "Codex ran out of room in the model's context window. Start a new thread or clear earlier history before retrying.",
        "Your input exceeds the context window of this model. Please adjust your input and try again.",
        "error code context_length_exceeded",
    ],
)
def test_codex_json_parser_context_window_error_is_context_overflow(message):
    # synthetic: no context-overflow error was observed; the wordings are assumed (as remembered
    # from Codex's and the API's messages), see the note above the patterns in events_codex.py
    line = json.dumps({"type": "turn.failed", "error": {"message": message}})
    assert CodexJsonParser().feed(line) == [TurnEnd(True, "context_overflow")]


@pytest.mark.parametrize(
    "message",
    [
        "The context window is large enough for this request",
        "Not a context_length problem",
        "This does not exceed the context window",
        "Your context windows are fine",
    ],
)
def test_codex_json_parser_a_message_that_only_mentions_the_context_is_a_cli_error(message):
    # synthetic: the patterns take a whole phrase of an overflow message (or its error code), not
    # the words "context window" wherever they occur
    line = json.dumps({"type": "turn.failed", "error": {"message": message}})
    assert CodexJsonParser().feed(line) == [TurnEnd(True, "cli_error")]


@pytest.mark.parametrize(
    "message",
    [
        # an example with U+2019 and a synthetic reset time
        "You’ve hit your usage limit. Try again at Nov 10th, 2026 9:00 AM.",
        # the others are assumed forms of the same error
        "You've hit your usage limit. Upgrade to Pro or try again later.",
        "unexpected status 429: usage_limit_reached",
        '{"error":{"type":"usage_limit_reached","message":"The usage limit has been reached"}}',
        "unexpected status 429 Too Many Requests: Rate limit reached, url: https://api.example/v1",
        "429 Too Many Requests",
    ],
)
def test_codex_json_parser_usage_limit_wording_is_rate_limited(message):
    # synthetic: the CLI's sentence at the start of the message, the `usage_limit_reached` error
    # code, or the HTTP status text of a 429
    line = json.dumps({"type": "turn.failed", "error": {"message": message}})
    assert CodexJsonParser().feed(line) == [TurnEnd(True, "rate_limited")]


@pytest.mark.parametrize(
    "message",
    [
        "This is not your usage limit",
        "You haven't hit your usage limit, but the connection failed",
        "Check whether you've hit your usage limit in the settings",
        "usage limit",
        "Rate limit headers were missing",
        "took 429 ms, too many requests were not the cause",
    ],
)
def test_codex_json_parser_a_message_that_only_mentions_a_limit_is_a_cli_error(message):
    # synthetic: a mention of a limit somewhere in a message is no usage limit; a wrong
    # "rate_limited" would invalidate a run
    line = json.dumps({"type": "turn.failed", "error": {"message": message}})
    assert CodexJsonParser().feed(line) == [TurnEnd(True, "cli_error")]


@pytest.mark.parametrize(
    "error",
    [
        {"message": "We’re currently experiencing high demand, which may cause temporary errors."},
        {"message": ""},
        {"message": None},
        {},
        "boom",
        None,
    ],
)
def test_codex_json_parser_any_other_failed_turn_is_a_cli_error(error):
    # synthetic
    line = json.dumps({"type": "turn.failed", "error": error})
    assert CodexJsonParser().feed(line) == [TurnEnd(True, "cli_error")]


def test_codex_json_parser_a_failed_turn_without_an_error_is_a_cli_error():
    # synthetic
    assert CodexJsonParser().feed('{"type": "turn.failed"}') == [TurnEnd(True, "cli_error")]


def test_codex_json_parser_only_the_thread_and_the_turn_lines_make_events():
    parser = CodexJsonParser()
    produced = {
        json.loads(line)["type"]: parser.feed(line) for line in fixture_lines("tool_calls.jsonl")
    }
    assert {kind for kind, events in produced.items() if events} == {
        "thread.started",
        "turn.completed",
    }


@pytest.mark.parametrize("name", STDOUT_FIXTURES)
def test_codex_json_parser_reads_every_fixture_stream(name):
    events = stdout_events(name)
    assert isinstance(events[0], SessionInit)
    assert isinstance(events[-1], TurnEnd)
    assert len(events) == 2


@pytest.mark.parametrize(
    "line",
    [
        "",
        "   ",
        "\n",
        "not json",
        "{",
        '{"type": "turn.completed"',  # a line cut short
        "[]",
        "42",
        "null",
        "{}",
        '{"type": 5}',
        '{"type": "no_such_event"}',
        '{"type": "turn.started"}',
        '{"type": "item.completed", "item": {"id": "item_0", "type": "agent_message", "text": "OK"}}',
        '{"type": "thread.started"}',  # no thread id
        '{"type": "thread.started", "thread_id": 7}',
        '{"type": "thread.started", "thread_id": ""}',
    ],
)
def test_codex_json_parser_ignores_unknown_and_blank_lines(line):
    assert CodexJsonParser().feed(line) == []


def test_codex_json_parser_turn_completed_does_not_derive_calls_from_its_usage():
    # synthetic: turn.completed.usage is cumulative over a resumed thread (section 5); it is not
    # a request's usage and must never become a ModelCall
    line = json.dumps({"type": "turn.completed", "usage": reported(10_657, 3_328, 0, 37)})
    assert CodexJsonParser().feed(line) == [TurnEnd(False, None)]


# --- rollout: one ModelCall per token_usage_record ---------------------------------------------


def test_codex_rollout_parser_gives_one_model_call_per_token_usage_record():
    lines = fixture_lines("rollout_tool_calls.jsonl")
    assert sum(json.loads(ln)["type"] == "token_usage_record" for ln in lines) == 4
    calls = calls_of(rollout_events("rollout_tool_calls.jsonl"))
    assert [c.call_id for c in calls] == [f"resp_sanitized_{n:04d}" for n in (1, 2, 3, 4)]
    assert {c.model for c in calls} == {"gpt-6-luna"}  # the turn_context's model
    assert all(c.stop_reason is None and c.request_id is None for c in calls)


def test_codex_rollout_parser_books_uncached_input_as_30_minute_writes():
    # R43: all four requests report 0 cache writes, so the input that was neither cached nor
    # written is booked as a 30-minute write (cache_write_5m) and flagged `assumed_write`
    calls = calls_of(rollout_events("rollout_tool_calls.jsonl"))
    assert [c.usage for c in calls] == [
        Usage(0, 0, 100, 0, 5, 0),
        Usage(0, 20, 180, 0, 10, 0),
        Usage(0, 40, 260, 0, 15, 0),
        Usage(0, 60, 340, 0, 20, 0),
    ]
    assert all(c.notes == ("assumed_write",) for c in calls)


def test_codex_rollout_parser_calls_add_up_to_the_turns_usage():
    # the same run (x3-exec): the four requests' figures are the turn's, which on stdout is their sum
    calls = calls_of(rollout_events("rollout_tool_calls.jsonl"))
    total = turn_completed_usage("tool_calls.jsonl")
    assert total["input_tokens"] == 1000
    # input_tokens counts the cached input too: every class of the call adds up to it
    assert sum(c.usage.prompt_tokens() for c in calls) == total["input_tokens"]
    assert sum(c.usage.cache_read for c in calls) == total["cached_input_tokens"]
    assert sum(c.usage.output for c in calls) == total["output_tokens"]


def test_codex_rollout_parser_resumed_thread_gives_per_request_usage_not_cumulative_totals():
    calls = calls_of(rollout_events("rollout_resume.jsonl"))
    assert [c.call_id for c in calls] == [f"resp_sanitized_{n:04d}" for n in (5, 6, 7)]
    assert [c.usage.prompt_tokens() for c in calls] == [100, 200, 300]  # each request's own
    assert [c.usage.output for c in calls] == [5, 10, 15]
    assert [c.usage.cache_read for c in calls] == [0, 20, 40]
    # the thread's cumulative figures (600 input at the last request) appear in no call; they
    # are what `exec resume` reports on stdout, and they are the calls' sum
    total = turn_completed_usage("resume.jsonl")
    assert total["input_tokens"] == 600
    assert sum(c.usage.prompt_tokens() for c in calls) == total["input_tokens"]
    assert sum(c.usage.output for c in calls) == total["output_tokens"]
    assert sum(c.usage.cache_read for c in calls) == total["cached_input_tokens"]


def test_codex_rollout_parser_emits_the_weekly_reading_after_each_request():
    events = rollout_events("rollout_tool_calls.jsonl")
    limits = [e for e in events if isinstance(e, RateLimit)]
    # used_percent is already a percentage; the primary window is 10080 minutes: the week.
    # The fixture's 50.0 and instant are synthetic (R48). One reading per token_count event.
    assert limits == [RateLimit("seven_day", 50.0, WEEK_RESET)] * 4
    # each reading comes right after its request's usage record
    kinds = [type(e).__name__ for e in events]
    assert kinds == ["ModelCall", "RateLimit"] * 4


def test_codex_rollout_parser_reports_no_five_hour_reading_for_a_one_window_plan():
    # `secondary` is null in the rollout examples: only the week is reported
    limits = [e for e in rollout_events("rollout_resume.jsonl") if isinstance(e, RateLimit)]
    assert {e.window for e in limits} == {"seven_day"}
    assert len(limits) == 3


def test_codex_rollout_parser_reads_five_hour_and_seven_day_windows_by_their_length():
    # synthetic: the window is named by its length, not
    # by whether it is `primary` or `secondary`
    both = {
        "primary": {"used_percent": 12.5, "window_minutes": 300, "resets_at": 1793750400},
        "secondary": {"used_percent": 40.0, "window_minutes": 10080, "resets_at": 1794268800},
    }
    swapped = {"primary": both["secondary"], "secondary": both["primary"]}
    expected = [
        RateLimit("five_hour", 12.5, datetime(2026, 11, 4, tzinfo=UTC)),
        RateLimit("seven_day", 40.0, WEEK_RESET),
    ]
    assert CodexRolloutParser().feed(token_count(both)) == expected
    assert CodexRolloutParser().feed(token_count(swapped)) == expected[::-1]


@pytest.mark.parametrize(
    "rate_limits",
    [
        None,
        {},
        {"primary": None, "secondary": None},
        {"primary": {"used_percent": 5.0, "window_minutes": 60, "resets_at": 1794268800}},
        {"primary": {"used_percent": 5.0, "window_minutes": None, "resets_at": 1794268800}},
        {"primary": {"used_percent": 5.0, "window_minutes": [300], "resets_at": 1794268800}},
        {"primary": {"used_percent": 5.0, "window_minutes": True, "resets_at": 1794268800}},
        {"primary": {"window_minutes": 10080, "resets_at": 1794268800}},  # no used_percent
        {"primary": {"used_percent": None, "window_minutes": 10080}},
        {"primary": {"used_percent": "50", "window_minutes": 10080}},
        {"primary": {"used_percent": -1.0, "window_minutes": 10080}},
        {"primary": {"used_percent": float("nan"), "window_minutes": 10080}},
        {"primary": "week"},
    ],
)
def test_codex_rollout_parser_skips_windows_it_cannot_read(rate_limits):
    # synthetic: null and other windows give nothing
    assert CodexRolloutParser().feed(token_count(rate_limits)) == []


@pytest.mark.parametrize("used", [100.01, 100.5, 101.0, 250.0, 1e9])
def test_codex_rollout_parser_a_reading_above_100_percent_is_dropped_not_clipped(used):
    # synthetic: used_percent is a percentage; one outside 0-100 would be differenced by the gate
    # against the readings around it. It is no reading, and not 100 either
    window = {"used_percent": used, "window_minutes": 10080, "resets_at": 1794268800}
    assert CodexRolloutParser().feed(token_count({"primary": window})) == []


def test_codex_rollout_parser_a_full_window_is_a_reading():
    # synthetic: exactly 100 is a reading
    window = {"used_percent": 100.0, "window_minutes": 10080, "resets_at": 1794268800}
    assert CodexRolloutParser().feed(token_count({"primary": window})) == [
        RateLimit("seven_day", 100.0, WEEK_RESET)
    ]


def test_codex_rollout_parser_drops_only_the_window_that_is_out_of_range():
    # synthetic
    limits = {
        "primary": {"used_percent": 400.0, "window_minutes": 300, "resets_at": 1793750400},
        "secondary": {"used_percent": 40.0, "window_minutes": 10080, "resets_at": 1794268800},
    }
    assert CodexRolloutParser().feed(token_count(limits)) == [
        RateLimit("seven_day", 40.0, WEEK_RESET)
    ]


def test_codex_rollout_parser_keeps_a_reading_whose_reset_time_is_missing():
    # synthetic
    window = {"used_percent": 7.5, "window_minutes": 10080}
    assert CodexRolloutParser().feed(token_count({"primary": window})) == [
        RateLimit("seven_day", 7.5, None)
    ]


def test_codex_rollout_parser_reset_is_the_absolute_instant_it_names():
    # synthetic: an instant long past; "now + x" would not give 2001-09-09
    window = {"used_percent": 1.0, "window_minutes": 10080, "resets_at": 1_000_000_000}
    [event] = CodexRolloutParser().feed(token_count({"primary": window}))
    assert event.resets_at == datetime(2001, 9, 9, 1, 46, 40, tzinfo=UTC)


# --- the model of a call --------------------------------------------------------------------------


def test_codex_rollout_parser_a_call_takes_the_model_of_the_latest_turn_context():
    # synthetic: a resumed thread can run another model in its next turn
    usage = reported(100, 0, 0, 10)
    parser = CodexRolloutParser()
    lines = [
        usage_record(usage, "r0"),  # before any turn_context: the model is not known
        turn_context("gpt-6-luna"),
        usage_record(usage, "r1"),
        usage_record(usage, "r2"),
        turn_context("gpt-6.1-sol"),
        usage_record(usage, "r3"),
    ]
    assert [(c.call_id, c.model) for c in calls_of(feed_all(parser, lines))] == [
        ("r0", None),
        ("r1", "gpt-6-luna"),
        ("r2", "gpt-6-luna"),
        ("r3", "gpt-6.1-sol"),
    ]


def test_codex_rollout_parser_a_turn_context_without_a_model_keeps_the_current_one():
    # synthetic
    usage = reported(100, 0, 0, 10)
    parser = CodexRolloutParser()
    feed_all(parser, [turn_context("gpt-6-luna"), rollout_line("turn_context", {"model": None})])
    assert only_call_from(parser, usage_record(usage)).model == "gpt-6-luna"


# --- call ids --------------------------------------------------------------------------------------


def test_codex_rollout_parser_without_a_response_id_uses_thread_and_line_ordinal():
    # synthetic: "<thread_id>:<ordinal>", the ordinal being the number of the rollout line itself
    usage = reported(100, 0, 0, 10)
    lines = [
        usage_record(usage, None, 13),
        usage_record(usage, "resp_x", 22),
        usage_record(usage, None, 29),
    ]
    calls = calls_of(feed_all(CodexRolloutParser(), lines))
    assert [c.call_id for c in calls] == [f"{THREAD}:13", "resp_x", f"{THREAD}:29"]


def test_codex_rollout_parser_a_record_without_an_id_keeps_its_id_whenever_it_is_read():
    # synthetic: the id comes from the line, not from how many records this parser has seen, so a
    # re-read of the file, or a parser that starts at a later line (a resumed thread), gives the
    # same id to the same record and the ledger can drop the duplicate
    usage = reported(100, 0, 0, 10)
    lines = [
        usage_record(usage, None, 13),
        usage_record(usage, None, 22),
        usage_record(usage, None, 29),
    ]
    parser = CodexRolloutParser()
    first = [c.call_id for c in calls_of(feed_all(parser, lines))]
    assert first == [f"{THREAD}:13", f"{THREAD}:22", f"{THREAD}:29"]
    assert calls_of(feed_all(parser, lines)) == []  # read again: nothing new
    later = [c.call_id for c in calls_of(feed_all(CodexRolloutParser(), lines[1:]))]
    assert later == first[1:]


def test_codex_rollout_parser_the_ordinals_of_a_resumed_rollout_make_distinct_stable_ids():
    # the rollout_resume.jsonl example continues the numbering of its thread across the resume (one
    # request at line 13 before it, two at 24 and 29 after). With the response ids taken out, the
    # ids made from the ordinals differ, and a parser that starts after the resume gives the same
    # ids to the same records
    thread = "00000000-0000-7000-8000-000000000085"
    lines = []
    for ln in fixture_lines("rollout_resume.jsonl"):
        raw = json.loads(ln)
        if raw["type"] == "token_usage_record":
            del raw["payload"]["response_id"]
        lines.append(json.dumps(raw))
    whole = [c.call_id for c in calls_of(feed_all(CodexRolloutParser(), lines))]
    assert whole == [f"{thread}:13", f"{thread}:24", f"{thread}:29"]
    after_resume = next(i for i, ln in enumerate(lines) if json.loads(ln)["ordinal"] == 18)
    later = [c.call_id for c in calls_of(feed_all(CodexRolloutParser(), lines[after_resume:]))]
    assert later == whole[1:]


@pytest.mark.parametrize("ordinal", [None, "7", -1, 1.5, True])
def test_codex_rollout_parser_a_line_without_a_usable_ordinal_is_numbered_by_position(ordinal):
    # synthetic: the last resort, when neither the record nor its line gives an id: the position of
    # the record among those this parser has read. It says so ("record"), because it is not stable
    # over a re-read and must not be taken for an ordinal
    raw = json.loads(usage_record(reported(100, 0, 0, 10), None, None))
    raw["ordinal"] = ordinal
    parser = CodexRolloutParser()
    ids = [c.call_id for c in calls_of(feed_all(parser, [json.dumps(raw), json.dumps(raw)]))]
    assert ids == [f"{THREAD}:record0", f"{THREAD}:record1"]


def test_codex_rollout_parser_a_line_with_no_ordinal_at_all_is_numbered_by_position():
    # synthetic
    line = usage_record(reported(100, 0, 0, 10), None, None)
    assert "ordinal" not in json.loads(line)
    [call] = calls_of(CodexRolloutParser().feed(line))
    assert call.call_id == f"{THREAD}:record0"


def test_codex_rollout_parser_takes_the_thread_from_session_meta_when_a_record_has_none():
    # synthetic
    payload = {"turn_id": "t1", "usage": reported(100, 0, 0, 10)}
    lines = [
        rollout_line("session_meta", {"id": THREAD, "cli_version": "0.164.0"}, 0),
        rollout_line("token_usage_record", payload, 15),
    ]
    assert [c.call_id for c in calls_of(feed_all(CodexRolloutParser(), lines))] == [f"{THREAD}:15"]


def test_codex_rollout_parser_emits_a_call_once_however_often_its_line_repeats():
    # synthetic: the same record fed twice (a re-read of the file) is one call
    line = usage_record(reported(100, 0, 0, 10), "resp_dup")
    parser = CodexRolloutParser()
    assert len(calls_of(feed_all(parser, [line, line]))) == 1


def test_codex_rollout_parser_replaying_the_whole_file_adds_no_call():
    # a parser that is given the file again (a tail restarted from its start) keeps its calls
    lines = fixture_lines("rollout_tool_calls.jsonl")
    parser = CodexRolloutParser()
    assert len(calls_of(feed_all(parser, lines))) == 4
    assert calls_of(feed_all(parser, lines)) == []


# --- the usage mapping (R43) ------------------------------------------------------------------------


def test_codex_rollout_parser_uses_reported_cache_writes_when_there_are_some():
    # synthetic: the example explicitly reports 123 written tokens
    call = only_call(usage_record(reported(5000, 3000, 123, 80)))
    assert call.usage == Usage(
        input_uncached=1877,
        cache_read=3000,
        cache_write_5m=123,
        cache_write_1h=0,
        output=80,
        reasoning=0,
    )
    assert call.notes == ()  # nothing was assumed


@pytest.mark.parametrize(
    ("input_tokens", "cached", "write_5m"),
    [(1000, 400, 600), (1000, 0, 1000), (1000, 999, 1)],
)
def test_codex_rollout_parser_assumes_the_writes_when_none_are_reported(
    input_tokens, cached, write_5m
):
    # synthetic: input_tokens counts the cached part (and the written part, if any): what is
    # neither cached nor reported written is booked as a 30-minute write, with input_uncached 0
    call = only_call(usage_record(reported(input_tokens, cached, 0, 50)))
    assert call.usage == Usage(0, cached, write_5m, 0, 50, 0)
    assert call.notes == ("assumed_write",)
    assert call.usage.prompt_tokens() == input_tokens  # every input token is in one class


@pytest.mark.parametrize(("cached", "writes"), [(1000, 0), (700, 300)])
def test_codex_rollout_parser_assumes_nothing_when_no_input_was_left_uncached(cached, writes):
    # synthetic: everything was read from the cache (or the reported writes cover the rest):
    # nothing is booked as written on an assumption, so the call is not flagged `assumed_write`
    call = only_call(usage_record(reported(1000, cached, writes, 50)))
    assert call.usage == Usage(0, cached, writes, 0, 50, 0)
    assert call.notes == ()


def test_codex_rollout_parser_a_usage_without_the_writes_field_is_the_none_reported_case():
    # synthetic: an older Codex without cache_write_input_tokens
    usage = reported(1000, 400, 0, 50)
    del usage["cache_write_input_tokens"]
    call = only_call(usage_record(usage))
    assert call.usage == Usage(0, 400, 600, 0, 50, 0)
    assert call.notes == ("assumed_write",)


def test_codex_rollout_parser_output_includes_the_reasoning_tokens():
    # synthetic: when the example supplies a reasoning count, `output` is
    # what is billed, reasoning included, and `reasoning` is the part of it spent thinking
    call = only_call(usage_record(reported(1000, 0, 0, 100, reasoning=60)))
    assert call.usage.output == 100
    assert call.usage.reasoning == 60


def test_codex_rollout_parser_all_of_the_output_may_be_reasoning():
    # synthetic: reasoning equal to the output is the limit of what is possible, not a contradiction
    call = only_call(usage_record(reported(1000, 0, 0, 100, reasoning=100)))
    assert call.usage is not None
    assert (call.usage.output, call.usage.reasoning) == (100, 100)
    assert call.notes == ("assumed_write",)


def test_codex_rollout_parser_reasoning_is_none_when_not_reported():
    # synthetic
    usage = reported(1000, 0, 0, 100)
    del usage["reasoning_output_tokens"]
    call = only_call(usage_record(usage))
    assert call.usage.output == 100
    assert call.usage.reasoning is None


@pytest.mark.parametrize(
    "usage",
    [
        None,  # no usage object
        "lots",
        {},
        reported(1000, 1200, 0, 10),  # more cached than input: cannot be split
        reported(1000, 900, 200, 10),  # cached and written together exceed the input
        {**reported(1000, 0, 0, 10), "input_tokens": None},
        {**reported(1000, 0, 0, 10), "cached_input_tokens": "0"},
        {**reported(1000, 0, 0, 10), "output_tokens": -1},
        {**reported(1000, 0, 0, 10), "output_tokens": 1.5},
        {**reported(1000, 0, 0, 10), "cache_write_input_tokens": "x"},
        # the reasoning tokens are a part of the output tokens: more of them than the output is a
        # contradiction, and none of the figures is used
        reported(1000, 0, 0, 10, reasoning=11),
        reported(1000, 400, 100, 0, reasoning=1),
    ],
)
def test_codex_rollout_parser_unreadable_usage_is_none_and_flagged(usage):
    # synthetic: the call still happened; its usage is unknown, and stays unknown
    call = only_call(usage_record(usage))
    assert call.usage is None
    assert call.notes == ("usage_unreadable",)


# --- lines that are not events -------------------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "",
        "   ",
        "\n",
        "not json",
        "{",
        '{"type": "token_usage_record", "payload": {"usage"',  # a line cut short
        "[]",
        "42",
        "null",
        "{}",
        '{"type": 5}',
        '{"type": "no_such_type", "payload": {}}',
        '{"type": "response_item", "payload": {"type": "function_call"}}',
        '{"type": "event_msg", "payload": {"type": "task_started"}}',
        '{"type": "event_msg", "payload": {"type": "task_complete"}}',
        '{"type": "event_msg", "payload": "x"}',
        '{"type": "event_msg"}',
        '{"type": "token_usage_record"}',
        '{"type": "token_usage_record", "payload": "x"}',
        '{"type": "turn_context"}',
        '{"type": "session_meta", "payload": {}}',
    ],
)
def test_codex_rollout_parser_ignores_unknown_and_blank_lines(line):
    assert CodexRolloutParser().feed(line) == []


def test_codex_rollout_parser_token_count_events_alone_make_no_calls():
    # the token_count events repeat each request's usage (info.last_token_usage); counting them as
    # well would double every call
    calls = calls_of(rollout_events("rollout_tool_calls.jsonl"))
    counts = [
        ln for ln in fixture_lines("rollout_tool_calls.jsonl") if '"type":"token_count"' in ln
    ]
    assert len(counts) == len(calls) == 4
    assert calls_of(feed_all(CodexRolloutParser(), counts)) == []


@pytest.mark.parametrize("name", STDOUT_FIXTURES)
def test_codex_rollout_parser_has_nothing_to_read_in_the_stdout_streams(name):
    assert feed_all(CodexRolloutParser(), fixture_lines(name)) == []


@pytest.mark.parametrize("name", ROLLOUT_FIXTURES)
def test_codex_json_parser_has_nothing_to_read_in_the_rollouts(name):
    assert feed_all(CodexJsonParser(), fixture_lines(name)) == []
