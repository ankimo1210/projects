"""Shared event types: what the output of a CLI under measurement is parsed into.

`coding_eval.events_claude` and `coding_eval.events_codex` turn the lines Claude Code and Codex
print (and Codex's session rollout file) into the events defined here; `coding_eval.ledger` writes
the model calls down. One `ModelCall` is one request to the model, with the tokens it was billed
for. `RateLimit` is a reading of a subscription quota window, `SessionInit` the start of a CLI
session and `TurnEnd` the end of a turn.

Every parser is an `EventParser`: it is given the lines one at a time, keeps what it needs between
them, and returns the events a line completes.
"""

from dataclasses import dataclass, fields
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

# Flags on a ModelCall (copied to the ledger row): how its usage was obtained.
NOTE_NO_PARTIAL_MESSAGES = "no_partial_messages"  # Claude: no stream events, so no final usage
NOTE_WRITE_SPLIT_MISSING = "write_split_missing"  # Claude: cache writes put into the 1-hour class
NOTE_ASSUMED_WRITE = "assumed_write"  # Codex: uncached input booked as 30-minute cache writes
NOTE_USAGE_UNREADABLE = "usage_unreadable"  # the usage object was missing or inconsistent

# Why a turn ended in an error. "cli_error" is every error that is neither of the other two.
ErrorKind = Literal["rate_limited", "context_overflow", "cli_error"]


@dataclass(frozen=True)
class Usage:
    """Token counts of one model call, split by how each class of token is billed."""

    input_uncached: int
    cache_read: int
    cache_write_5m: int
    cache_write_1h: int
    output: int  # billed output, thinking / reasoning included
    reasoning: int | None  # the part of `output` spent on reasoning; None if not reported

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if value is not None and value < 0:
                raise ValueError(f"Usage.{field.name} must not be negative, got {value}")

    def prompt_tokens(self) -> int:
        """Size of the prompt: every input class, whether or not it was cached."""
        return self.input_uncached + self.cache_read + self.cache_write_5m + self.cache_write_1h


@dataclass(frozen=True)
class RateLimit:
    """One reading of a subscription quota window, as the CLI reported it."""

    window: Literal["five_hour", "seven_day"]
    used_pct: float  # share of the window's allowance used so far, in percent (0-100)
    resets_at: datetime | None  # when the window resets; None if the CLI does not say


@dataclass(frozen=True)
class ModelCall:
    """One request to the model, as the CLI reported it.

    `usage` is None when the CLI's output does not give the final usage of the request; it is
    never a made-up zero. `notes` flags how the usage was obtained (the NOTE_* constants).
    """

    call_id: str  # unique within a run: the API's message id (Claude) or response id (Codex)
    request_id: str | None
    model: str | None  # the model that answered (Claude) or the one asked for (Codex)
    usage: Usage | None
    stop_reason: str | None
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class SessionInit:
    """A CLI session started. `model` and `tools` are None where the CLI does not say."""

    session_id: str
    model: str | None
    tools: tuple[str, ...] | None


@dataclass(frozen=True)
class TurnEnd:
    """A turn ended. `error_kind` is None exactly when `is_error` is False."""

    is_error: bool
    error_kind: ErrorKind | None


Event = ModelCall | RateLimit | SessionInit | TurnEnd


@runtime_checkable
class EventParser(Protocol):
    """Turns the lines of a CLI's output into events, one line at a time.

    A parser is stateful: it makes one `ModelCall` per `call_id`, however many lines mention the
    call. It ignores blank, malformed and unknown lines (returns []), and it does not raise on
    them. Use one parser per CLI process.
    """

    def feed(self, line: str) -> list[Event]: ...
