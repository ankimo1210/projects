"""Codex's `codex exec --json` output and session rollout file, parsed into events.

The facts are in docs/interfaces.md section 5. `--json` stdout carries the thread, the turn and the
errors, but no per-request usage and no model id, and its `turn.completed.usage` is cumulative over
a resumed thread; it is not used to make calls. Everything per request is in the session rollout
file (`$CODEX_HOME/sessions/<y>/<m>/<d>/rollout-<time>-<thread_id>.jsonl`), so there are two
parsers:

- `CodexJsonParser` reads stdout: `SessionInit` (the thread), `TurnEnd` (completed, or failed with
  the kind of failure).
- `CodexRolloutParser` reads the rollout as it is written: one `ModelCall` per
  `token_usage_record` (one per request) and `RateLimit` readings from `token_count` events.
"""

import re
from collections.abc import Mapping
from typing import Any, Literal

from coding_eval.events import (
    NOTE_ASSUMED_WRITE,
    NOTE_USAGE_UNREADABLE,
    ErrorKind,
    Event,
    ModelCall,
    RateLimit,
    SessionInit,
    TurnEnd,
    Usage,
)
from coding_eval.events_json import as_count, as_number, as_str, as_utc, json_object

# A quota window is named by its length, whichever of `primary` and `secondary` it is in.
_WINDOWS: dict[int, Literal["five_hour", "seven_day"]] = {300: "five_hour", 10080: "seven_day"}

# How the message of a failed turn is classified (TurnEnd.error_kind). The message is all there is:
# `turn.failed` has no status and no error code of its own.
#
# Observed (section 5; mock servers, the CLI's own sentences): the usage limit, "You've hit your
# usage limit. Try again at ..." (with U+2019), HTTP 500 ("We're currently experiencing high demand
# ..."), and a stream that broke ("stream disconnected before completion: ..."): the last two are
# "cli_error".
#
# NOT observed, so ASSUMED (the tests use synthetic lines marked "# synthetic"): the other forms of
# a rate limit, the error code `usage_limit_reached` (the body of the mock's 429) and the status
# text "429 Too Many Requests", wherever they stand in a message; and a context overflow, Codex's
# "Codex ran out of room in the model's context window ..." at the start of a message, or the API's
# "Your input exceeds the context window ..." and `context_length_exceeded`. If a real run words
# either differently it is "cli_error": the raw stdout is kept, and the fix is these patterns.
#
# The patterns are whole phrases, the CLI's sentence where a message begins or a code or status
# text, never the bare words: "this is not your usage limit" is no usage limit. (A wrong
# "rate_limited" invalidates a run.)
_APOSTROPHE = r"[\N{RIGHT SINGLE QUOTATION MARK}']"  # the CLI's sentences use the curly one
_USAGE_LIMIT_TEXT = re.compile(
    rf"^\s*you{_APOSTROPHE}ve hit your usage limit"
    r"|\busage_limit_reached\b"
    r"|\b429 too many requests\b",
    re.IGNORECASE,
)
_CONTEXT_WINDOW_TEXT = re.compile(
    rf"^\s*codex ran out of room in the model{_APOSTROPHE}s context window"
    r"|\byour input exceeds the context window\b|\bcontext_length_exceeded\b",
    re.IGNORECASE,
)


class CodexJsonParser:
    """Parses the stdout of one `codex exec --json` process. It makes no `ModelCall`."""

    def feed(self, line: str) -> list[Event]:
        obj = json_object(line)
        if obj is None:
            return []
        kind = obj.get("type")
        if kind == "thread.started":
            thread_id = as_str(obj.get("thread_id"))
            return [] if thread_id is None else [SessionInit(thread_id, None, None)]
        if kind == "turn.completed":
            return [TurnEnd(False, None)]
        if kind == "turn.failed":
            # `error` precedes it with the same message; only the failure of the turn ends it
            error = obj.get("error")
            message = as_str(error.get("message")) if isinstance(error, Mapping) else None
            return [TurnEnd(True, _error_kind(message))]
        return []  # turn.started, item.*, error


class CodexRolloutParser:
    """Parses a Codex session rollout file, line by line, as it is written.

    A `turn_context` line gives the model the following requests were made with (Codex's output has
    no model id of the response, only the one asked for). A rollout can hold several turns of one
    thread, and several parsers may read the same file from its start: the cumulative figures in a
    record (`turn_token_usage`, `thread_token_usage`) are never used, only the request's own.

    A call is identified by the `response_id` of its record. A record without one is identified by
    its thread and the `ordinal` of its rollout line ("<thread_id>:<ordinal>"), which is the
    line's number in the thread, so the same record has the same id however, and from wherever,
    the file is read. A line without a usable ordinal falls back on the position of its record
    among the records this parser has read ("<thread_id>:record<n>"), which is not stable.
    """

    def __init__(self) -> None:
        self._model: str | None = None
        self._thread_id: str | None = None
        self._records = 0  # token_usage_records seen, to number a record that has no id at all
        self._emitted: set[str] = set()

    def feed(self, line: str) -> list[Event]:
        obj = json_object(line)
        if obj is None:
            return []
        payload = obj.get("payload")
        if not isinstance(payload, Mapping):
            return []
        kind = obj.get("type")
        if kind == "session_meta":
            self._thread_id = as_str(payload.get("id")) or self._thread_id
        elif kind == "turn_context":
            self._model = as_str(payload.get("model")) or self._model
        elif kind == "token_usage_record":
            return self._on_usage_record(payload, as_count(obj.get("ordinal")))
        elif kind == "event_msg" and payload.get("type") == "token_count":
            return _rate_limits(payload)
        return []  # response_item, task_started, task_complete, other event_msg types

    def _on_usage_record(self, payload: Mapping[str, Any], ordinal: int | None) -> list[Event]:
        thread_id = as_str(payload.get("thread_id")) or self._thread_id or "unknown-thread"
        position = self._records
        self._records += 1
        call_id = as_str(payload.get("response_id"))
        if call_id is None:
            where = f"record{position}" if ordinal is None else str(ordinal)
            call_id = f"{thread_id}:{where}"
        if call_id in self._emitted:
            return []
        self._emitted.add(call_id)
        usage, notes = _request_usage(payload.get("usage"))
        return [ModelCall(call_id, None, self._model, usage, None, notes)]


def _request_usage(raw: object) -> tuple[Usage | None, tuple[str, ...]]:
    """The usage of one request from a token_usage_record, and the notes on how.

    `input_tokens` includes the cached part and, if the API reports any, the part written to the
    cache: every input token is in exactly one class. So what was neither read from the cache nor
    reported written is `input_tokens - cached_input_tokens - cache_write_input_tokens`.

    Codex sends no cache lifetime, so a written token can only be a 30-minute one (cache_write_5m)
    and the real service has always reported 0 writes (section 6). The API would have written, and
    billed, the prefix all the same, so for the API-equivalent cost a request that reports no writes
    has its uncached input booked as 30-minute writes (R43), with `assumed_write` as the flag. The
    reported figures are recoverable from the call: input = prompt_tokens(), cached = cache_read,
    and, under `assumed_write`, writes = 0. A request with nothing uncached (all of the input was
    read from the cache) has nothing to assume, so it is not flagged.

    The usage is unreadable (None, `usage_unreadable`) when a figure is missing or not a count, when
    more was cached and written than there was input, or when there are more reasoning tokens than
    output tokens (reasoning is a part of the output).
    """
    unreadable: tuple[Usage | None, tuple[str, ...]] = (None, (NOTE_USAGE_UNREADABLE,))
    if not isinstance(raw, Mapping):
        return unreadable
    input_tokens = as_count(raw.get("input_tokens"))
    cached = as_count(raw.get("cached_input_tokens"))
    output = as_count(raw.get("output_tokens"))
    written_raw = raw.get("cache_write_input_tokens")
    written = 0 if written_raw is None else as_count(written_raw)  # an older Codex has no field
    if input_tokens is None or cached is None or output is None or written is None:
        return unreadable
    uncached = input_tokens - cached - written
    if uncached < 0:
        return unreadable  # more cached and written than there was input: it cannot be split
    # `output_tokens` is the billed output with the reasoning tokens in it; reasoning is its part
    reasoning = as_count(raw.get("reasoning_output_tokens"))
    if reasoning is not None and reasoning > output:
        return unreadable
    if written > 0:
        return Usage(uncached, cached, written, 0, output, reasoning), ()
    if uncached == 0:
        return Usage(0, cached, 0, 0, output, reasoning), ()  # nothing was left to assume
    return Usage(0, cached, uncached, 0, output, reasoning), (NOTE_ASSUMED_WRITE,)


def _rate_limits(payload: Mapping[str, Any]) -> list[Event]:
    """The quota readings of a `token_count` event: `primary` and `secondary`, named by length.

    `used_percent` is already a percentage; `resets_at` is an absolute UNIX time in seconds. A
    window of another length, or a null one, is no reading. Neither is a `used_percent` outside
    0-100: it is dropped, never clipped, because the gate differences consecutive readings and one
    mis-scaled figure would throw off all that follow.
    """
    limits = payload.get("rate_limits")
    if not isinstance(limits, Mapping):
        return []
    readings: list[Event] = []
    for slot in ("primary", "secondary"):
        window = limits.get(slot)
        if not isinstance(window, Mapping):
            continue
        minutes = window.get("window_minutes")
        name = _WINDOWS.get(minutes) if isinstance(minutes, int | float) else None
        used = as_number(window.get("used_percent"))
        if name is None or used is None or not 0 <= used <= 100:
            continue
        readings.append(RateLimit(name, used, as_utc(window.get("resets_at"))))
    return readings


def _error_kind(message: str | None) -> ErrorKind:
    if message is not None:
        if _USAGE_LIMIT_TEXT.search(message):
            return "rate_limited"
        if _CONTEXT_WINDOW_TEXT.search(message):
            return "context_overflow"
    return "cli_error"
