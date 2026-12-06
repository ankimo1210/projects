"""Reading one line of CLI output: what the Claude Code and Codex parsers share.

Both CLIs print one JSON object per line. A line that is blank, cut short or not an object is not
an error, it is just not an event. Figures are read strictly: a token count is a non-negative
integer, a percentage a finite number, a reset time a UNIX timestamp in seconds. Anything else is
None, and the caller decides what a figure it could not read means (a missing token count is
never taken for 0).
"""

import json
import math
from datetime import UTC, datetime
from typing import Any


def json_object(line: str) -> dict[str, Any] | None:
    """The JSON object on `line`; None for a line that is blank, not JSON or not an object."""
    if not line.strip():
        return None
    try:
        value = json.loads(line)
    except (ValueError, RecursionError):  # a cut-off or garbled line
        return None
    return value if isinstance(value, dict) else None


def as_str(value: object) -> str | None:
    """`value` if it is a non-empty string, else None."""
    return value if isinstance(value, str) and value else None


def as_count(value: object) -> int | None:
    """`value` if it is a non-negative integer (a bool is not one), else None."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def as_number(value: object) -> float | None:
    """`value` as a float if it is a finite real number (a bool is not one), else None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        number = float(value)
    except OverflowError:  # an integer too large for a float
        return None
    return number if math.isfinite(number) else None


def as_utc(value: object) -> datetime | None:
    """The instant of a UNIX timestamp in seconds, as an aware UTC datetime; None if unusable.

    The timestamp is absolute: it is converted as it is, never added to the current time.
    """
    seconds = as_number(value)
    if seconds is None:
        return None
    try:
        return datetime.fromtimestamp(seconds, UTC)
    except (ValueError, OverflowError, OSError):  # outside the years a datetime can hold
        return None
