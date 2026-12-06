"""The synthetic CLI examples are checked for identifying data and secret-like values.

The files model Claude Code and Codex event streams. Each example uses synthetic
message bodies, timestamps, token counts, quota fields and identifiers. The same
event order can exercise resumed turns and repeated messages without recording a session.

What counts as secret-like (R5): `sk-` and `sk-ant-` keys, long token strings, e-mail addresses and
home paths. The bare word "oauth" does not: it is part of the name of the variable that carries the
token (CLAUDE_CODE_OAUTH_TOKEN) and of beta names, and the name is not the token.
"""

import getpass
import json
import os
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
CLAUDE_DIR = FIXTURES / "claude_stream"
CODEX_DIR = FIXTURES / "codex_stream"
# Harbor tasks written for the agent's tests (tests/test_harbor_agent_docker.py): no CLI events
TASK_DIR = FIXTURES / "tasks"
DOC = Path(__file__).parent.parent / "docs" / "interfaces.md"

# Each public stream is a synthetic protocol example.
PROVENANCE = {
    "claude_stream/tool_calls.jsonl": "synthetic",
    "claude_stream/no_tool_call.jsonl": "synthetic",
    "claude_stream/partial_messages.jsonl": "synthetic",
    "claude_stream/partial_tool_calls.jsonl": "synthetic",
    "claude_stream/quota_probe.jsonl": "synthetic",
    "claude_stream/resume_thinking.jsonl": "synthetic",
    "claude_stream/opus_tool_calls.jsonl": "synthetic",
    "claude_stream/mcp_timeout_max_turns.jsonl": "synthetic",
    "claude_stream/mcp_idle_timeout_max_turns.jsonl": "synthetic",
    "claude_stream/long_tool_call_heartbeat.jsonl": "synthetic",
    "claude_stream/invalid_model.jsonl": "synthetic",
    "codex_stream/tool_calls.jsonl": "synthetic",
    "codex_stream/no_tool_call.jsonl": "synthetic",
    "codex_stream/sol_tool_calls.jsonl": "synthetic",
    "codex_stream/resume.jsonl": "synthetic",
    "codex_stream/rollout_tool_calls.jsonl": "synthetic",
    "codex_stream/rollout_resume.jsonl": "synthetic",
    "codex_stream/mcp_tool_timeout.jsonl": "synthetic",
    "codex_stream/error_http500.jsonl": "synthetic",
    "codex_stream/error_usage_limit.jsonl": "synthetic",
    "codex_stream/error_stream_failed.jsonl": "synthetic",
}
CLAUDE_VERSION = "2.1.317"
CODEX_VERSION = "0.164.0"

# The quota numbers of the fixtures are synthetic (R48). The CLIs print the account's real usage and
# the instants its windows reset at, which say when and how much the user works. One value per
# field, the same on every line, so that the real data's "the instant is fixed" still shows; the
# instants lie after every event of the fixtures (generated before the example reset instants).
SYNTHETIC_FIVE_HOUR_RESETS_AT = 1793750400  # 2026-11-04T00:00:00Z
SYNTHETIC_SEVEN_DAY_RESETS_AT = 1794268800  # 2026-11-10T00:00:00Z
SYNTHETIC_CODEX_RESETS_AT = 1794268800  # 2026-11-10T00:00:00Z, a 10080-minute window
SYNTHETIC_FIVE_HOUR_UTILIZATION = 0.25
SYNTHETIC_SEVEN_DAY_UTILIZATION = 0.1
SYNTHETIC_CODEX_USED_PERCENT = 50.0
PLAN_PLACEHOLDER = "<plan>"  # the real plan name says which subscription the user pays for (R47)
JST = timezone(timedelta(hours=9), "JST")  # the zone the CLIs ran in; Japan has no summer time

SK_KEY = re.compile(r"(?<![A-Za-z0-9])sk-(?:ant-)?[A-Za-z0-9_-]{10,}")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
HOME_PATH = re.compile(r"/home/[A-Za-z0-9_.-]+|/Users/[A-Za-z0-9_.-]+")
# Keep the self-test independent of the account running pytest.
USER_NAME_TEXT = "example-fixture-" + "owner"
USER_NAME = re.compile(rf"(?<![\w-]){re.escape(USER_NAME_TEXT)}(?![\w-])", re.IGNORECASE)


def owner_pattern(login: str) -> re.Pattern[str]:
    # A login such as "user" or "codex" also appears in ordinary protocol fields.
    # Match a labeled identity or the owner column of a Unix directory listing.
    context = r"""(?:\b(?:user|username|owner|login)["']?\s*[:=]\s*["']?|(?<!\S)[-dl][rwxstST-]{9}[+@.]?\s+\d+\s+)"""
    return re.compile(rf"{context}{re.escape(login)}(?![\w.-])", re.IGNORECASE)


LOCAL_OWNER = (
    owner_pattern(getpass.getuser()) if os.getenv("CODING_EVAL_SCAN_LOCAL_LOGIN") == "1" else None
)
# 40 or more URL-safe base64 characters that mix letters and digits. Snake_case names have no
# digits; UUIDs are taken out first (a prefixed UUID such as fco_<uuid> would otherwise be 40 long).
LONG_TOKEN = re.compile(
    r"(?<![A-Za-z0-9+/=_-])(?=[A-Za-z0-9+/=_-]*\d)(?=[A-Za-z0-9+/=_-]*[A-Za-z])[A-Za-z0-9+/=_-]{40,}"
)
ANY_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
PLACEHOLDER_UUID = re.compile(r"00000000-0000-[47]000-8000-\d{12}")
# the ids of the two APIs: a real one has 16 or more letters and digits after the prefix
API_ID = re.compile(
    r"(?<![A-Za-z0-9])(?:req|msg|toolu|resp|fc|fco|rs|call)_[0-9A-Za-z]{16,}(?![0-9A-Za-z])"
)
# 32 hex digits that are not part of a longer run: an id written without dashes (a trace id, a
# device id, an account id). A 64-digit hash is a longer run and is not this.
HEX32 = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{32}(?![0-9A-Fa-f])")
# the ids of a user, an organization and a workspace: the prefix, then 16 or more letters and digits
ACCOUNT_ID = re.compile(r"(?<![A-Za-z0-9])(?:user-|org-|ws_)[A-Za-z0-9]{16,}(?![A-Za-z0-9])")

# The kinds interfaces.md is held to: what must never be written down, in any document. Not the
# others: the notes quote id formats, and the sha256 of the pinned binaries is a legitimate 64-digit
# run.
DOC_KINDS = ("sk key", "e-mail address", "home path", "user name")

Finding = tuple[str, str]  # (kind, what was found)


def secret_findings(text: str, kinds: tuple[str, ...] | None = None) -> list[Finding]:
    """What in `text` looks like a secret or identifies the user or the account, as (kind, detail).

    `text` is scanned as it is. Use `jsonl_findings` for JSON lines.
    """
    found: list[Finding] = []
    found += [("sk key", m.group(0)[:12] + "...") for m in SK_KEY.finditer(text)]
    found += [("e-mail address", m.group(0)) for m in EMAIL.finditer(text)]
    found += [("home path", m.group(0)) for m in HOME_PATH.finditer(text)]
    found += [("user name", m.group(0)) for m in USER_NAME.finditer(text)]
    if LOCAL_OWNER is not None and LOCAL_OWNER.search(text):
        found.append(("user name", "local login in an ownership field"))
    found += [
        ("long token", m.group(0)[:12] + "...") for m in LONG_TOKEN.finditer(ANY_UUID.sub("", text))
    ]
    found += [("api id", m.group(0)) for m in API_ID.finditer(text)]
    found += [("account id", m.group(0)) for m in ACCOUNT_ID.finditer(text)]
    found += [("32-hex id", m.group(0)) for m in HEX32.finditer(text)]
    found += [
        ("uuid that is not a placeholder", u)
        for u in ANY_UUID.findall(text)
        if not PLACEHOLDER_UUID.fullmatch(u)
    ]
    return [f for f in found if kinds is None or f[0] in kinds]


def json_strings(value: object) -> Iterator[str]:
    """Every string in a parsed JSON value, keys included, and in strings that hold JSON."""
    if isinstance(value, str):
        yield value
        if value[:1] in "{[":
            try:
                inner = json.loads(value)
            except ValueError:
                return
            yield from json_strings(inner)
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from json_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from json_strings(item)


def jsonl_findings(text: str) -> list[Finding]:
    """`secret_findings` of JSON lines: of the text as written, and of every string in it decoded.

    As written, a newline inside a string is a backslash and the letter n, so a key or an id that
    starts a line of the string follows a letter, and the rules, which want a non-letter before it,
    would not see where it starts. Decoded, it follows a newline.
    """
    found = secret_findings(text)
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        for string in json_strings(value):
            found += secret_findings(string)
    return list(dict.fromkeys(found))


def doc_findings(text: str) -> list[Finding]:
    """What interfaces.md must not hold: a key, an e-mail address, a home path, the user name."""
    return secret_findings(text, DOC_KINDS)


def fixture_files() -> list[Path]:
    return sorted([*CLAUDE_DIR.glob("*.jsonl"), *CODEX_DIR.glob("*.jsonl")])


def read_events(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def kinds_of(findings: list[Finding]) -> set[str]:
    return {kind for kind, _ in findings}


@pytest.mark.parametrize("login", ["user", "test", "codex", "claude"])
def test_local_login_check_requires_identity_context(login):
    pattern = owner_pattern(login)
    assert pattern.search(f'{{"owner": "{login}"}}')
    assert pattern.search(f"drwxr-xr-x 2 {login} staff 4096 Jan 1 .")
    assert not pattern.search(f'{{"role": "{login}", "tool": "{login}"}}')


def test_no_secrets_in_fixtures():
    files = fixture_files()
    assert files, "no fixture found: tests/fixtures/{claude_stream,codex_stream}/*.jsonl"
    problems = {}
    for path in files:
        found = jsonl_findings(path.read_text(encoding="utf-8"))
        if found:
            problems[str(path.relative_to(FIXTURES))] = found[:5]
    assert not problems, f"fixtures hold secret-like or identifying values: {problems}"


# The samples are built in parts where they look like a key or a name, because the repository's
# secrets hook flags a literal key and this file must not hold the user's name. Each is caught by
# the one kind named: a rule that is dropped or loosened fails its own samples, and no other rule
# can cover for it.
SK = "sk-"
CAUGHT = [
    ("sk key", SK + "ant-abcdefghijkl"),
    ("sk key", SK + "proj-abcdefghij1234567890"),  # an OpenAI key
    ("e-mail address", "someone@example.com"),
    ("home path", "/home/anyone/.codex/auth.json"),
    ("home path", "/Users/anyone/Library/Preferences"),
    ("user name", f"owner: {USER_NAME_TEXT}"),
    ("user name", f"drwxr-xr-x 2 {USER_NAME_TEXT} {USER_NAME_TEXT} 4096 Nov 3 ."),
    (
        "long token",
        "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9" + "Zm9vYmFyMTIzNDU2" * 2,
    ),  # a JWT-like text
    ("api id", "toolu_019v6hbZoi6Hop4CFpJk8JuB"),
    ("api id", "resp_" + "0123456789abcdefAB"),
    ("account id", "user-" + "AbCdEfGhIjKlMnOpQrSt"),
    ("account id", "org-" + "AbCdEfGhIjKlMnOpQrSt"),
    ("account id", "ws_" + "AbCdEfGhIjKlMnOpQrSt"),
    ("32-hex id", "3f2b9c4d5e6a7b8c9d0e1f2a3b4c5d6e"),
    ("uuid that is not a placeholder", "6f1c3a52-9b7e-4d0a-8c11-2e5d7a9b0c34"),
]


@pytest.mark.parametrize(("kind", "text"), CAUGHT)
def test_the_check_catches_what_it_is_for(kind, text):
    assert kinds_of(secret_findings(text)) == {kind}, text


@pytest.mark.parametrize(
    ("kind", "payload"),
    [
        ("sk key", {"text": "first line\n" + SK + "ant-abcdefghijkl"}),
        ("sk key", {"text": "first\tcolumn\t" + SK + "proj-abcdefghij1234567890"}),
        ("api id", {"text": "first line\nmsg_01AbCdEfGhIjKlMnOpQrStUv"}),
        ("api id", {"nested": json.dumps({"id": "line\ntoolu_019v6hbZoi6Hop4CFpJk8JuB"})}),
    ],
)
def test_the_check_sees_a_key_that_follows_a_json_escape(kind, payload):
    # {"text": "first line\nsk-..."} has a backslash and an n before the key, so the rule that wants
    # a non-letter there would miss it in the text as written
    line = json.dumps(payload)
    assert kinds_of(jsonl_findings(line)) == {kind}, line


@pytest.mark.parametrize(
    "text",
    [
        "CLAUDE_CODE_OAUTH_TOKEN is set",  # the bare word (R5): the name of the variable, not the token
        "oauth-2025-04-20",
        "task-2b and disk-usage are words that contain sk-",
        "internal_chat_message_metadata_passthrough",  # a long snake_case key has no digits
        "fco_00000000-0000-7000-8000-000000000012",
        "00000000-0000-4000-8000-000000000001",
        "req_sanitized_0001 msg_sanitized_0001 toolu_sanitized_0001",
        "SIGNATURE_REDACTED",
        "/var/tmp/coding-eval-2b/cwd",
        "user-sanitized",
        "user-agent, org-chart, ws_connect and user_question are words",
        PLAN_PLACEHOLDER,
    ],
)
def test_the_check_leaves_placeholders_and_names_alone(text):
    assert secret_findings(text) == [], text
    assert jsonl_findings(json.dumps({"text": "line\n" + text})) == [], text


BINARY_SHA256 = "eb224419e344575faa4a1f39b290b649425a10cd5ee2ef1d003480cd9ae57eb0"


def test_the_doc_check_leaves_a_binary_hash_alone():
    # a 64-digit hash is a legitimate value in the notes (the sha256 of a pinned binary) ...
    assert doc_findings(f"sha256 {BINARY_SHA256}") == []
    # ... though a fixture, which holds no such value, would be held to it
    assert kinds_of(secret_findings(BINARY_SHA256)) == {"long token"}


@pytest.mark.parametrize(("kind", "text"), [c for c in CAUGHT if c[0] in DOC_KINDS])
def test_the_doc_check_catches_keys_addresses_home_paths_and_the_name(kind, text):
    assert kinds_of(doc_findings(text)) == {kind}, text


def test_the_notes_hold_no_key_address_home_path_or_user_name():
    findings = doc_findings(DOC.read_text(encoding="utf-8"))
    assert not findings, f"docs/interfaces.md holds {findings[:5]}"


@pytest.mark.parametrize("path", [DOC, Path(__file__)], ids=lambda p: p.name)
def test_neither_the_notes_nor_this_guard_hold_the_user_name(path):
    assert not USER_NAME.search(path.read_text(encoding="utf-8")), path.name


def test_expected_fixtures_exist():
    claude = {p.stem for p in CLAUDE_DIR.glob("*.jsonl")}
    codex = {p.stem for p in CODEX_DIR.glob("*.jsonl")}
    # the cases Task 5's parsers need (the 2b notes): a normal run with tool calls, a run that ends
    # without a tool call, the rate_limit_event and result lines, the stream with partial messages
    # that holds each request's final usage, the quota probe, and, for Codex, the thread, turn and
    # item events with usage, a resume, errors, and the per-call usage of the rollout file
    assert {
        "tool_calls",
        "no_tool_call",
        "partial_messages",
        "partial_tool_calls",
        "quota_probe",
        "resume_thinking",
        "invalid_model",
    } <= claude
    assert {
        "tool_calls",
        "no_tool_call",
        "resume",
        "mcp_tool_timeout",
        "rollout_tool_calls",
    } <= codex


def test_every_fixture_has_a_provenance():
    on_disk = {
        p.relative_to(FIXTURES).as_posix()
        for p in FIXTURES.rglob("*")
        if p.is_file() and TASK_DIR not in p.parents
    }
    assert on_disk - set(PROVENANCE) == set(), (
        "a fixture without a provenance: add it to PROVENANCE"
    )
    assert set(PROVENANCE) - on_disk == set(), "PROVENANCE names a fixture that does not exist"
    assert set(PROVENANCE.values()) == {"synthetic"}


def doc_fixture_rows() -> dict[str, list[str]]:
    """The rows of the fixture table of interfaces.md section 8, by fixture path: the cells."""
    rows = {}
    for line in DOC.read_text(encoding="utf-8").splitlines():
        if line.startswith(("| claude_stream/", "| codex_stream/")):
            cells = [cell.strip() for cell in line.strip().strip("|").split(" | ")]
            rows[cells[0]] = cells
    return rows


def test_the_fixture_table_of_the_notes_matches_the_provenance_and_the_cli_versions():
    rows = doc_fixture_rows()
    assert set(rows) == set(PROVENANCE), "the fixture table of interfaces.md and PROVENANCE differ"
    for path, cells in rows.items():
        fixture, _run, kind, cli, _content = cells
        assert kind.startswith(PROVENANCE[path]), f"{fixture}: the table says {kind!r}"
        wanted = (
            f"Claude Code {CLAUDE_VERSION}"
            if path.startswith("claude")
            else f"Codex {CODEX_VERSION}"
        )
        assert cli == wanted, f"{fixture}: the table says {cli!r}"


def test_the_versions_the_fixtures_carry_are_the_ones_the_notes_name():
    for path in sorted(CLAUDE_DIR.glob("*.jsonl")):
        init = read_events(path)[0]
        assert init["claude_code_version"] == CLAUDE_VERSION, path.name
    for path in sorted(CODEX_DIR.glob("rollout_*.jsonl")):
        meta = read_events(path)[0]["payload"]
        assert meta["cli_version"] == CODEX_VERSION, path.name


@pytest.mark.parametrize("path", fixture_files(), ids=lambda p: f"{p.parent.name}/{p.name}")
def test_every_line_is_a_json_object(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines and all(lines), f"{path.name} has an empty line or no line"
    for line in lines:
        assert isinstance(json.loads(line), dict)


@pytest.mark.parametrize("path", sorted(CLAUDE_DIR.glob("*.jsonl")), ids=lambda p: p.name)
def test_claude_streams_start_with_init_and_end_with_result(path):
    events = read_events(path)
    assert (events[0]["type"], events[0].get("subtype")) == ("system", "init")
    assert events[-1]["type"] == "result"


def test_claude_normal_run_shows_what_the_parser_must_handle():
    events = read_events(CLAUDE_DIR / "tool_calls.jsonl")
    assert events[0]["tools"] == ["mcp__mini__bash"]
    # one assistant line per content block: a message with text and a tool call is two lines with
    # the same message id (the parser counts it once), and the stop reason is not on them
    assistants = [e for e in events if e["type"] == "assistant"]
    ids = [e["message"]["id"] for e in assistants]
    assert len(ids) > len(set(ids))
    assert all(e["message"]["stop_reason"] is None for e in assistants)
    # One event can carry both window readings.
    limits = [e for e in events if e["type"] == "rate_limit_event"]
    assert len(limits) == 1
    assert set(limits[0]["rate_limit_info"]["unifiedWindows"]) == {"five_hour", "seven_day"}
    result = events[-1]
    assert (result["subtype"], result["is_error"], result["terminal_reason"]) == (
        "success",
        False,
        "completed",
    )


USAGE_FIELDS = (
    "input_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "output_tokens",
)


def message_deltas(events: list[dict]) -> dict[str, dict]:
    """The `message_delta` of each request, by message id (R42): its final usage and stop reason."""
    current = None
    found = {}
    for e in events:
        inner = e["event"] if e["type"] == "stream_event" else {}
        if inner.get("type") == "message_start":
            current = inner["message"]["id"]
        elif inner.get("type") == "message_delta":
            found[current] = {"usage": inner["usage"], "stop_reason": inner["delta"]["stop_reason"]}
    return found


def test_claude_partial_stream_holds_the_final_usage_and_stop_reason_of_each_request():
    events = read_events(CLAUDE_DIR / "partial_tool_calls.jsonl")
    deltas = message_deltas(events)
    assert [d["stop_reason"] for d in deltas.values()] == [
        "tool_use",
        "tool_use",
        "tool_use",
        "end_turn",
    ]
    tool_uses = [
        block
        for e in events
        if e["type"] == "assistant"
        for block in e["message"]["content"]
        if block["type"] == "tool_use"
    ]
    assert len(tool_uses) == 3
    # the final usages of the requests add up to the result's usage ...
    result = events[-1]["usage"]
    for field in USAGE_FIELDS:
        assert sum(d["usage"][field] for d in deltas.values()) == result[field], field
    # ... and the assistant lines carry only the value taken while the response streamed
    provisional = {
        e["message"]["id"]: e["message"]["usage"]["output_tokens"]
        for e in events
        if e["type"] == "assistant"
    }
    assert set(provisional) == set(deltas)
    assert all(provisional[i] < deltas[i]["usage"]["output_tokens"] for i in deltas)


def test_claude_quota_probe_is_one_short_request_that_carries_the_rate_limit_event():
    events = read_events(CLAUDE_DIR / "quota_probe.jsonl")
    assert [e["type"] for e in events] == ["system", "assistant", "rate_limit_event", "result"]
    assert events[0]["tools"] == [] and events[0]["mcp_servers"] == []
    assert (events[-1]["result"], events[-1]["num_turns"], events[-1]["is_error"]) == (
        "OK",
        1,
        False,
    )
    assert set(events[2]["rate_limit_info"]["unifiedWindows"]) == {"five_hour", "seven_day"}


def test_claude_error_runs_end_as_recorded():
    timeout = read_events(CLAUDE_DIR / "mcp_timeout_max_turns.jsonl")
    tool_result = next(e for e in timeout if e["type"] == "user")["message"]["content"][0]
    assert tool_result["is_error"] is True and "timed out after 5s" in tool_result["content"]
    assert (timeout[-1]["subtype"], timeout[-1]["terminal_reason"]) == (
        "error_max_turns",
        "max_turns",
    )
    invalid = read_events(CLAUDE_DIR / "invalid_model.jsonl")[-1]
    # an unusable model name ends as an api_error whose subtype is still "success"
    assert (invalid["subtype"], invalid["is_error"], invalid["terminal_reason"]) == (
        "success",
        True,
        "api_error",
    )
    assert invalid["api_error_status"] == 404


def test_codex_streams_follow_the_thread_turn_item_events():
    for path in sorted(CODEX_DIR.glob("*.jsonl")):
        if path.stem.startswith("rollout"):
            continue
        events = read_events(path)
        assert [e["type"] for e in events[:2]] == ["thread.started", "turn.started"], path.name
        assert events[-1]["type"] in {"turn.completed", "turn.failed"}, path.name
    calls = [
        e for e in read_events(CODEX_DIR / "tool_calls.jsonl") if e["type"] == "item.completed"
    ]
    mcp = [e["item"] for e in calls if e["item"]["type"] == "mcp_tool_call"]
    assert mcp and all((i["server"], i["tool"]) == ("mini", "bash") for i in mcp)
    usage = read_events(CODEX_DIR / "tool_calls.jsonl")[-1]["usage"]
    assert set(usage) == {
        "input_tokens",
        "cached_input_tokens",
        "cache_write_input_tokens",
        "output_tokens",
        "reasoning_output_tokens",
    }


def test_codex_rollout_extracts_hold_the_per_call_usage_and_the_rate_limits():
    events = read_events(CODEX_DIR / "rollout_tool_calls.jsonl")
    records = [e["payload"] for e in events if e["type"] == "token_usage_record"]
    assert len(records) == 4  # one per model request; the stream's turn.completed has only the sum
    stream = read_events(CODEX_DIR / "tool_calls.jsonl")[-1]["usage"]
    assert sum(r["usage"]["input_tokens"] for r in records) == stream["input_tokens"]
    assert sum(r["usage"]["output_tokens"] for r in records) == stream["output_tokens"]
    limits = [
        e["payload"]["rate_limits"]
        for e in events
        if e.get("payload", {}).get("type") == "token_count"
    ]
    assert limits and all(set(x) >= {"primary", "secondary", "plan_type"} for x in limits)


def test_codex_resume_usage_is_cumulative_over_the_thread():
    resumed = read_events(CODEX_DIR / "resume.jsonl")[-1]["usage"]
    records = [
        e["payload"]
        for e in read_events(CODEX_DIR / "rollout_resume.jsonl")
        if e["type"] == "token_usage_record"
    ]
    # the stream's turn.completed carries the running total of the whole thread, not the resumed turn's own
    assert resumed["input_tokens"] == records[-1]["thread_token_usage"]["input_tokens"]
    assert resumed["input_tokens"] != records[-1]["turn_token_usage"]["input_tokens"]
    # and the per-request usages of both turns add up to it
    assert sum(r["usage"]["input_tokens"] for r in records) == resumed["input_tokens"]


def test_claude_assistant_lines_hold_provisional_output_tokens():
    events = read_events(CLAUDE_DIR / "tool_calls.jsonl")
    seen = {
        e["message"]["id"]: e["message"]["usage"]["output_tokens"]
        for e in events
        if e["type"] == "assistant"
    }
    # each line carries the value taken while the response was still streaming (a few tokens), so the
    # per-request final usage is not in them: the run's total in the result is far larger
    assert len(seen) == 4
    assert sum(seen.values()) < events[-1]["usage"]["output_tokens"] / 10


def walk(value: object) -> Iterator[tuple[str, object]]:
    """Every (key, value) pair of a parsed JSON value, at any depth."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield key, item
            yield from walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item)


def test_quota_numbers_in_the_fixtures_are_the_synthetic_ones():
    """R48: a fixture holds no real utilization, reset instant or plan name."""
    readings = {"claude": 0, "codex": 0}
    for path in fixture_files():
        for event in read_events(path):
            for key, value in walk(event):
                if key == "rate_limit_info":
                    readings["claude"] += 1
                    windows = value["unifiedWindows"]
                    assert windows["five_hour"]["utilization"] == SYNTHETIC_FIVE_HOUR_UTILIZATION
                    assert windows["five_hour"]["resetsAt"] == SYNTHETIC_FIVE_HOUR_RESETS_AT
                    assert windows["seven_day"]["utilization"] == SYNTHETIC_SEVEN_DAY_UTILIZATION
                    assert windows["seven_day"]["resetsAt"] == SYNTHETIC_SEVEN_DAY_RESETS_AT
                    # the top level is the representative window's (five_hour in every capture)
                    assert value["rateLimitType"] == "five_hour"
                    assert value["resetsAt"] == SYNTHETIC_FIVE_HOUR_RESETS_AT
                elif key == "rate_limits":
                    readings["codex"] += 1
                    assert value["primary"]["used_percent"] == SYNTHETIC_CODEX_USED_PERCENT
                    assert value["primary"]["resets_at"] == SYNTHETIC_CODEX_RESETS_AT
                    assert value["secondary"] is None
                    assert value["plan_type"] == PLAN_PLACEHOLDER
    assert readings["claude"] and readings["codex"], f"no quota reading was found: {readings}"


def test_the_synthetic_reset_instants_lie_after_every_event():
    last_event = datetime(
        2026, 11, 3, 23, 59, 59, tzinfo=UTC
    )  # upper bound for the synthetic timeline
    for instant in (
        SYNTHETIC_FIVE_HOUR_RESETS_AT,
        SYNTHETIC_SEVEN_DAY_RESETS_AT,
        SYNTHETIC_CODEX_RESETS_AT,
    ):
        assert datetime.fromtimestamp(instant, UTC) > last_event
    stamped = 0
    for path in fixture_files():
        for event in read_events(path):
            if "timestamp" in event:  # the assistant lines of Claude, every line of a rollout
                stamped += 1
                assert datetime.fromisoformat(event["timestamp"]) <= last_event, path.name
    assert stamped, "no event carries a timestamp"


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def codex_reset_text(instant: int) -> str:
    """The reset time as the Codex CLI words it in its usage-limit message: local time (JST here),
    "Nov 10th, 2026 9:00 AM"."""
    moment = datetime.fromtimestamp(instant, JST)
    day = moment.day
    suffix = "th" if 11 <= day % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    hour = moment.hour % 12 or 12
    meridiem = "AM" if moment.hour < 12 else "PM"
    month = MONTHS[moment.month - 1]
    return f"{month} {day}{suffix}, {moment.year} {hour}:{moment.minute:02d} {meridiem}"


def test_the_usage_limit_message_is_the_cli_s_wording_of_the_synthetic_reset_time():
    events = read_events(CODEX_DIR / "error_usage_limit.jsonl")
    wanted = (
        f"You’ve hit your usage limit. Try again at {codex_reset_text(SYNTHETIC_CODEX_RESETS_AT)}."
    )
    assert [e["message"] for e in events if e["type"] == "error"] == [wanted]
    assert [e["error"]["message"] for e in events if e["type"] == "turn.failed"] == [wanted]
