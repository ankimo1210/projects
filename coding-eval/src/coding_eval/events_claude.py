"""Claude Code's `--output-format stream-json` output, parsed into events.

The facts are in docs/interfaces.md section 4. The production argv carries
`--include-partial-messages`, which is what makes per-request usage readable:

- An `assistant` line carries a provisional `output_tokens` (4 where the final figure is 71) and a
  `stop_reason` that is always null, so nothing is taken from its usage. There is one such line per
  content block, so a request with text and two tool calls shows up as three lines with one
  message id.
- The `stream_event` lines carry the real figures. `message_start` has the request's message id,
  model and input-class usage; `message_delta` has the final `output_tokens`, the `stop_reason` and
  (as recorded) the input-class figures again. A request is closed at its `message_delta`, and a
  `ModelCall` is made then, once per message id. The tool_result `user` line of a request can come
  before that request's `message_delta`, so calls are grouped by message id and never closed on a
  `user` line.
- A call closes at its FIRST `message_delta`. A second one for the same id is ignored: a request
  that sent a later, cumulative delta would keep the figures of the first, and `totals_check` is
  where that shows. A `message_delta` without an `api_message_id` closes the open call only when
  exactly one is open; with several open it cannot be told which one it belongs to, so it is
  dropped (and `totals_check` shows that too).
- A stream recorded without partial messages has no `message_start`. Each message id then gives one
  `ModelCall` with no usage (`usage` None, flagged `no_partial_messages`).
- An `assistant` line whose `message.model` is `<synthetic>` is a message the CLI made itself (the
  text of an API error such as an invalid model name, or of a local command): no request reached a
  model and nothing was billed, so it gives no `ModelCall` in either kind of stream (R51). The
  failure is visible in the `TurnEnd`.

Use one parser per CLI process. `result.usage` covers the process it comes from (under `--resume`,
only the resumed process; `modelUsage` is cumulative over the session and is not used), so at
`result` the parser compares it with the sum of the usages it emitted: `totals_check`.
"""

import re
from collections.abc import Mapping
from typing import Any, Literal

from coding_eval.events import (
    NOTE_NO_PARTIAL_MESSAGES,
    NOTE_USAGE_UNREADABLE,
    NOTE_WRITE_SPLIT_MISSING,
    ErrorKind,
    Event,
    ModelCall,
    RateLimit,
    SessionInit,
    TurnEnd,
    Usage,
)
from coding_eval.events_json import as_count, as_number, as_str, as_utc, json_object

TotalsCheck = Literal["ok", "mismatch", "no_usage"]

_WINDOWS: tuple[Literal["five_hour", "seven_day"], ...] = ("five_hour", "seven_day")

# The usage fields of a message_delta that restate the request's input classes. Where the delta
# has them (not null) they are the final figures and replace those of the message_start.
_INPUT_FIELDS = (
    "input_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
    "cache_creation",
)

# How a result that is an error is classified (TurnEnd.error_kind). Only `is_error` says whether the
# turn failed: `subtype` never does (an invalid model name has subtype "success").
#
# Structured fields first, text last.
#
# Observed (tests/fixtures/claude_stream/invalid_model.jsonl, docs/interfaces.md section 4): the
# CLI's own message for an API error is an assistant line with `message.model` "<synthetic>" and,
# on the line itself, `is_api_error_message` true, `error` "model_not_found" and
# `api_error_status` 404. Its result has subtype "success", is_error true, terminal_reason
# "api_error" and api_error_status 404. `--max-turns` gives subtype "error_max_turns",
# terminal_reason "max_turns" and no status. Both are "cli_error".
#
# NOT observed, so ASSUMED (the tests use synthetic lines marked "# synthetic"): a usage limit is an
# HTTP 429, so `api_error_status` 429 (which decides first) and an `error` of "rate_limit" on the
# CLI's message; a context overflow has terminal_reason "prompt_too_long", or is a 400 whose message
# begins "Prompt is too long" or "Context limit reached". The text patterns are the CLI's sentences
# as remembered from its interactive messages, not seen in stream-json. If a real run words either
# differently it is classified "cli_error": the raw stdout is kept, and the fix is these patterns.
#
# The texts are read only for a result that is an API error (terminal_reason "api_error", or an
# api_error_status) and not an `error_*` subtype: the text of error_max_turns or
# error_during_execution is about the turn, not about the API. A status that is not 429 is no rate
# limit, whatever the text says, and one that is not 400 is no context overflow. A pattern has to
# match where a message begins (after an optional "API Error:"), as the CLI's own sentences do,
# not anywhere in it: "this is not your usage limit" is no usage limit. (A wrong "rate_limited"
# invalidates a run.)
_RATE_LIMIT_TEXT = re.compile(
    r"\s*(?:API Error:\s*)?(?:"
    r"claude(?: ai)? usage limit reached"
    r"|you[\N{RIGHT SINGLE QUOTATION MARK}']ve hit your (?:\w+ )?limit"
    r"|(?:5-hour|weekly|session) limit reached"
    r"|rate limit (?:exceeded|reached)"
    r")",
    re.IGNORECASE,
)
_CONTEXT_TEXT = re.compile(
    r"\s*(?:API Error:\s*)?(?:"
    r"prompt is too long"
    r"|context (?:limit|window|length) (?:reached|exceeded)"
    r")",
    re.IGNORECASE,
)
_SYNTHETIC_MODEL = "<synthetic>"  # the model of a message the CLI made itself


class _OpenCall:
    """A request whose message_start has been seen and whose message_delta has not."""

    def __init__(self, model: str | None, start_usage: Mapping[str, Any]) -> None:
        self.model = model
        self.start_usage = dict(start_usage)
        self.request_id: str | None = None  # from the assistant lines of the message


class ClaudeStreamParser:
    """Parses the stdout of one `claude -p --output-format stream-json` process.

    `totals_check` is None until a `result` line arrives. Then it says whether the usages of the
    `ModelCall`s emitted so far add up to `result.usage`: "ok", "mismatch" (a figure differs: a
    request without its message_delta, a changed figure), or "no_usage" (nothing to compare: no
    emitted call has a usage, as in a stream without partial messages, or the result has none).

    `refusal_seen` becomes True when a request ended with stop_reason "refusal" (even one whose
    call could not be built) or the result reports one (its `stop_reason` is "refusal", or its
    `safety_stops` is above 0), and stays True. The real form of a refusal has not been observed
    (R33), so it is surfaced by this flag, not by an error kind; the episode loop reads it when the
    process ends.

    `open_calls` is the number of requests whose message_start has been seen and whose
    message_delta has not: responses still streaming. Claude Code runs a tool as soon as its block
    closes, so the request that called a tool can still be open when the tool's result comes back.
    """

    def __init__(self) -> None:
        self.totals_check: TotalsCheck | None = None
        self.refusal_seen = False
        self._open: dict[str, _OpenCall] = {}
        self._emitted: set[str] = set()  # message ids that have given their ModelCall
        self._usages: list[Usage] = []  # the usage of every ModelCall emitted that has one
        self._error_label: str | None = None  # `error` of the CLI's latest API-error message

    @property
    def open_calls(self) -> int:
        """Requests started (message_start) and not yet closed (message_delta); see the class."""
        return len(self._open)

    def feed(self, line: str) -> list[Event]:
        obj = json_object(line)
        if obj is None:
            return []
        kind = obj.get("type")
        if kind == "stream_event":
            return self._on_stream_event(obj)
        if kind == "assistant":
            return self._on_assistant(obj)
        if kind == "system":
            return _on_system(obj)
        if kind == "rate_limit_event":
            return _rate_limits(obj)
        if kind == "result":
            return self._on_result(obj)
        return []  # user, tool_progress and whatever else a later version adds

    def _on_stream_event(self, obj: Mapping[str, Any]) -> list[Event]:
        event = obj.get("event")
        if not isinstance(event, Mapping):
            return []
        kind = event.get("type")
        if kind == "message_start":
            self._open_call(event)
        elif kind == "message_delta":
            return self._close_call(obj, event)
        return []  # content blocks, message_stop

    def _open_call(self, event: Mapping[str, Any]) -> None:
        message = event.get("message")
        if not isinstance(message, Mapping):
            return
        call_id = as_str(message.get("id"))
        if call_id is None or call_id in self._open or call_id in self._emitted:
            return
        usage = message.get("usage")
        self._open[call_id] = _OpenCall(
            as_str(message.get("model")), usage if isinstance(usage, Mapping) else {}
        )
        # a request that starts after an API-error message shows that the error did not end the turn
        self._error_label = None

    def _close_call(self, obj: Mapping[str, Any], event: Mapping[str, Any]) -> list[Event]:
        delta = event.get("delta")
        stop_reason = as_str(delta.get("stop_reason")) if isinstance(delta, Mapping) else None
        if stop_reason == "refusal":
            self.refusal_seen = True  # a refusal is seen even if its call cannot be built
        call_id = as_str(obj.get("api_message_id"))
        if call_id is None and len(self._open) == 1:
            call_id = next(iter(self._open))  # no id on the line: the one request that is open
        if call_id is None or call_id not in self._open:
            # a delta of a message whose start was not seen, one that is closed already, or one
            # that cannot be told from several open calls: nothing to build a call on
            return []
        call = self._open.pop(call_id)
        usage, notes = _final_usage(call.start_usage, event.get("usage"))
        self._emitted.add(call_id)
        if usage is not None:
            self._usages.append(usage)
        return [ModelCall(call_id, call.request_id, call.model, usage, stop_reason, notes)]

    def _on_assistant(self, obj: Mapping[str, Any]) -> list[Event]:
        if obj.get("is_api_error_message") is True:
            self._error_label = as_str(obj.get("error"))
        message = obj.get("message")
        if not isinstance(message, Mapping):
            return []
        call_id = as_str(message.get("id"))
        if call_id is None:
            return []
        request_id = as_str(obj.get("request_id"))
        call = self._open.get(call_id)
        if call is not None:
            if call.request_id is None:
                call.request_id = request_id
            return []  # the call is made at its message_delta
        if call_id in self._emitted:
            return []
        if as_str(message.get("model")) == _SYNTHETIC_MODEL:
            # the CLI's own message (an API error, a local command): no request reached a model
            # and nothing was billed, so it is no call, with or without partial messages (R51)
            return []
        # An id that never had a message_start (a stream recorded without partial messages): the
        # assistant line is all there is of a real request. Its usage is provisional, so it is not
        # used.
        self._emitted.add(call_id)
        notes = (NOTE_NO_PARTIAL_MESSAGES,)
        return [ModelCall(call_id, request_id, as_str(message.get("model")), None, None, notes)]

    def _on_result(self, obj: Mapping[str, Any]) -> list[Event]:
        self.totals_check = self._compare_totals(obj.get("usage"))
        refused = as_str(obj.get("stop_reason")) == "refusal"
        if refused or (as_count(obj.get("safety_stops")) or 0) > 0:
            self.refusal_seen = True
        # Only `is_error` says whether the turn failed. A result that does not say is taken to have
        # failed: an unreadable answer must not count as a success.
        is_error = obj.get("is_error") is not False
        return [TurnEnd(is_error, _error_kind(obj, self._error_label) if is_error else None)]

    def _compare_totals(self, usage: object) -> TotalsCheck:
        if not isinstance(usage, Mapping) or not self._usages:
            return "no_usage"
        summed = {
            "input_tokens": sum(u.input_uncached for u in self._usages),
            "cache_read_input_tokens": sum(u.cache_read for u in self._usages),
            # cache writes are one figure in result.usage, whichever way they were split
            "cache_creation_input_tokens": sum(
                u.cache_write_5m + u.cache_write_1h for u in self._usages
            ),
            "output_tokens": sum(u.output for u in self._usages),
        }
        reported = {key: as_count(usage.get(key)) for key in summed}
        if None in reported.values():
            return "no_usage"
        return "ok" if summed == reported else "mismatch"


def _on_system(obj: Mapping[str, Any]) -> list[Event]:
    if obj.get("subtype") != "init":
        return []  # status, thinking_tokens, api_retry, ...
    session_id = as_str(obj.get("session_id"))
    if session_id is None:
        return []
    tools = obj.get("tools")
    return [
        SessionInit(
            session_id,
            as_str(obj.get("model")),
            tuple(t for t in tools if isinstance(t, str)) if isinstance(tools, list) else None,
        )
    ]


def _rate_limits(obj: Mapping[str, Any]) -> list[Event]:
    """One reading per five_hour / seven_day window in `rate_limit_info.unifiedWindows`.

    `utilization` is a fraction (0.25 is 25 %). `resetsAt` is an absolute UNIX time in seconds.
    Without `unifiedWindows` (the form the docs describe, never observed) there is no reading. A
    `utilization` outside 0-1 is no reading either: it is dropped, never clipped, because the gate
    differences consecutive readings and one mis-scaled figure would throw off all that follow.
    """
    info = obj.get("rate_limit_info")
    windows = info.get("unifiedWindows") if isinstance(info, Mapping) else None
    if not isinstance(windows, Mapping):
        return []
    readings: list[Event] = []
    for name in _WINDOWS:
        window = windows.get(name)
        if not isinstance(window, Mapping):
            continue
        utilization = as_number(window.get("utilization"))
        if utilization is None or utilization < 0:
            continue
        # round: 100 * 0.29 is 28.999999999999996, and the CLI says 29 percent (it reports
        # whole percents). 9 decimals is far below the CLI's resolution.
        used_pct = round(100.0 * utilization, 9)
        if used_pct > 100.0:
            continue
        readings.append(RateLimit(name, used_pct, as_utc(window.get("resetsAt"))))
    return readings


def _final_usage(start: Mapping[str, Any], delta: object) -> tuple[Usage | None, tuple[str, ...]]:
    """A request's usage from the usage objects of its message_start and message_delta.

    `output_tokens` is final only in the message_delta (the one in the message_start is provisional
    and is not used even when the delta has none: the usage is then unreadable). The input-class
    figures are the message_start's, replaced by the message_delta's where it has them. The
    cache-write split is the final one (see `_cache_writes`). Returns (None, (usage_unreadable,))
    when a figure that is needed is missing or not a count, or when the figures contradict each
    other (more thinking tokens than output tokens: thinking is a part of the output).
    """
    unreadable: tuple[Usage | None, tuple[str, ...]] = (None, (NOTE_USAGE_UNREADABLE,))
    if not isinstance(delta, Mapping):
        return unreadable
    merged = dict(start)
    for key in _INPUT_FIELDS:
        if delta.get(key) is not None:
            merged[key] = delta[key]
    output = as_count(delta.get("output_tokens"))
    input_uncached = as_count(merged.get("input_tokens"))
    cache_read = as_count(merged.get("cache_read_input_tokens"))
    writes = _cache_writes(merged, _final_split(delta))
    if output is None or input_uncached is None or cache_read is None or writes is None:
        return unreadable
    (write_5m, write_1h), notes = writes
    details = delta.get("output_tokens_details")
    reasoning = as_count(details.get("thinking_tokens")) if isinstance(details, Mapping) else None
    if reasoning is not None and reasoning > output:
        return unreadable
    return Usage(input_uncached, cache_read, write_5m, write_1h, output, reasoning), notes


def _final_split(delta: Mapping[str, Any]) -> object:
    """The cache-write split in the final usage: that of the request's one `message` iteration.

    The API sends the split of a finished request only inside `usage.iterations`, never at the top
    level of the message_delta usage. The entry of type "message" is the request itself; with none
    or several there is no telling which one is, so there is no final split.
    """
    iterations = delta.get("iterations")
    if not isinstance(iterations, list):
        return None
    messages = [i for i in iterations if isinstance(i, Mapping) and i.get("type") == "message"]
    return messages[0].get("cache_creation") if len(messages) == 1 else None


def _cache_writes(
    usage: Mapping[str, Any], final_split: object
) -> tuple[tuple[int, int], tuple[str, ...]] | None:
    """The cache writes as (5-minute, 1-hour), with the notes on how; None if they are unreadable.

    The `cache_creation` object splits them. The split is the final one (`final_split`, from the
    message_delta) where that is usable, else the one in `usage` (the message_start's, or a
    message_delta's own at the top level). A split is usable when both of its counts are counts and,
    if the total is known, they add up to `cache_creation_input_tokens`. Without a usable split all
    of the writes go to the 1-hour class: Claude Code writes only 1-hour entries (section 4), and
    the call is flagged `write_split_missing`.
    """
    total = as_count(usage.get("cache_creation_input_tokens"))
    for split in (final_split, usage.get("cache_creation")):
        counts = _split_counts(split, total)
        if counts is not None:
            return counts, ()
    if total is None:
        return None
    return (0, total), (NOTE_WRITE_SPLIT_MISSING,)


def _split_counts(split: object, total: int | None) -> tuple[int, int] | None:
    if not isinstance(split, Mapping):
        return None
    write_5m = as_count(split.get("ephemeral_5m_input_tokens"))
    write_1h = as_count(split.get("ephemeral_1h_input_tokens"))
    if write_5m is None or write_1h is None:
        return None
    if total is not None and write_5m + write_1h != total:
        return None
    return write_5m, write_1h


def _error_kind(obj: Mapping[str, Any], label: str | None) -> ErrorKind:
    """Why a result that is an error failed; see the note on the patterns above.

    `label` is the `error` of the CLI's own API-error message that came before the result, if any.
    """
    status = as_count(obj.get("api_error_status"))
    if status == 429:
        return "rate_limited"  # first: the status the API gave settles it
    terminal_reason = as_str(obj.get("terminal_reason"))
    if terminal_reason == "prompt_too_long":
        return "context_overflow"
    subtype = as_str(obj.get("subtype")) or ""
    if (terminal_reason != "api_error" and status is None) or subtype.startswith("error_"):
        return "cli_error"  # not an API error (a turn limit, an execution error): no text is read
    if label == "rate_limit":
        return "rate_limited"
    texts = _error_texts(obj)
    if status in (None, 400) and any(_CONTEXT_TEXT.match(text) for text in texts):
        return "context_overflow"
    if status is None and any(_RATE_LIMIT_TEXT.match(text) for text in texts):
        return "rate_limited"
    return "cli_error"


def _error_texts(obj: Mapping[str, Any]) -> list[str]:
    """The texts of a result that is an error: `result`, and each entry of `errors`."""
    texts = [obj.get("result")]
    errors = obj.get("errors")
    if isinstance(errors, list):
        texts.extend(errors)
    return [t for t in texts if isinstance(t, str)]
