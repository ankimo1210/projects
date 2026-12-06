"""Tests for the host-side bridge (coding_eval.bridge).

The bridge runs the command the model asked for, in the task container, and answers with the
tool result mini-swe-agent would have shown for it. So the expected text of every reply comes from
mini or from the Task 6 renderers, which test_mini_prompts.py compares with mini's own code: what a
command leaves behind is taken from mini's `LocalEnvironment` (`_run`, `execute`), never typed.

Fake executors stand in for the container. `LocalBashEnvironment` stands in for Harbor's Docker
environment where `harbor_executor` is concerned: it runs `bash -c <command>` on this machine, as
`docker compose exec <service> bash -c <command>` does in the container. What Docker itself does
(exit status 137 for a process killed by SIGKILL, for one) is for the Docker test of Task 11.

The async scenarios are plain functions run with asyncio.run: the suite has no async test plugin.
"""

import asyncio
import contextlib
import json
import logging
import os
import random
import shlex
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest
from coding_eval.bridge import (
    BridgeServer,
    ExecOutcome,
    container_command,
    harbor_executor,
    normalize_output,
)
from coding_eval.mini_prompts import (
    SUBMIT_SENTINEL,
    load_mini_prompts,
    render_format_error,
    render_missing_command_error,
    render_observation,
    render_timeout,
)
from harbor.environments.base import ExecResult
from harbor.environments.docker.docker import DockerEnvironment
from minisweagent.environments import local as mini_local
from minisweagent.environments.local import LocalEnvironment

UNAME = {"system": "Linux", "release": "6.1.0", "version": "#1 SMP", "machine": "x86_64"}
PROMPTS = load_mini_prompts(UNAME)

# A reply can be far longer than asyncio's default 64 KiB line limit.
LINE_LIMIT = 2**24

needs_timeout_command = pytest.mark.skipif(
    shutil.which("timeout") is None, reason="needs coreutils timeout, as the task containers have"
)


def run(scenario):
    """Run one async scenario, with a limit so that a hang fails the test instead of the suite."""
    return asyncio.run(asyncio.wait_for(scenario, timeout=120))


# --- bridge fixtures and client helpers ------------------------------------------------------


class FakeExecutor:
    """An Executor that answers from `outcomes` (command -> outcome, or an exception to raise).

    A command that is not listed gets `default`. Every call is recorded; `running` counts the
    calls inside the executor at once, and `most_running` is the highest it reached.
    """

    def __init__(self, default=None, outcomes=None, delay=0.0):
        self.default = default or ExecOutcome(0, "", False)
        self.outcomes = outcomes or {}
        self.delay = delay
        self.calls: list[str] = []
        self.running = 0
        self.most_running = 0

    async def __call__(self, command: str) -> ExecOutcome:
        self.calls.append(command)
        self.running += 1
        self.most_running = max(self.most_running, self.running)
        try:
            await asyncio.sleep(self.delay)
            outcome = self.outcomes.get(command, self.default)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome
        finally:
            self.running -= 1


async def no_hold() -> None:
    return None


@contextlib.asynccontextmanager
async def serving(socket_path, executor, before_reply=no_hold, on_submit=lambda: None):
    bridge = BridgeServer(
        socket_path=socket_path,
        executor=executor,
        prompts=PROMPTS,
        before_reply=before_reply,
        on_submit=on_submit,
    )
    await bridge.start()
    try:
        yield bridge
    finally:
        await bridge.stop()


def request_line(command) -> bytes:
    return json.dumps({"command": command}).encode() + b"\n"


async def close(writer) -> None:
    writer.close()
    with contextlib.suppress(ConnectionError):
        await writer.wait_closed()


async def send(socket_path, line: bytes):
    """Open a connection, send one request line, and return (reader, writer) to read the reply."""
    reader, writer = await asyncio.open_unix_connection(str(socket_path), limit=LINE_LIMIT)
    writer.write(line)
    await writer.drain()
    return reader, writer


async def ask(socket_path, command) -> dict:
    """One request and its reply, the way the MCP server makes a call."""
    reader, writer = await send(socket_path, request_line(command))
    try:
        return json.loads(await asyncio.wait_for(reader.readline(), timeout=30))
    finally:
        await close(writer)


async def stays_silent(reader, seconds: float = 0.3) -> bool:
    """Whether nothing arrives on the connection for a while: no reply and no end of stream."""
    pending = asyncio.ensure_future(reader.read(1))
    done, _ = await asyncio.wait({pending}, timeout=seconds)
    pending.cancel()
    return not done


# --- what mini makes of the bytes a command wrote ----------------------------------------------


def mini_stdout(raw: bytes, workdir: Path) -> str:
    """The `stdout` mini's own `_run` returns for a command that writes exactly `raw`."""
    path = workdir / "raw.bin"
    path.write_bytes(raw)
    done = mini_local._run(f"cat {shlex.quote(str(path))}", str(workdir), dict(os.environ), 30)
    return done.stdout


def harbor_text(raw: bytes) -> str:
    """The `stdout` Harbor's `exec` returns for them: the decoding of its output collection."""
    return raw.decode(errors="replace")


# --- replies are mini's tool results -----------------------------------------------------------

REPLY_CASES = [
    pytest.param(0, "", id="empty-output"),
    pytest.param(0, "hello\n", id="plain"),
    pytest.param(2, "grep: nope: No such file or directory\n", id="nonzero-returncode"),
    pytest.param(0, "日本語 é \U0001f600 <b>&amp;</b> 'a' \"b\"\n", id="non-ascii-and-html"),
    pytest.param(0, "x" * 10_000, id="10000-chars"),
    pytest.param(1, "y\n" * 6_000, id="beyond-the-truncation-limit"),
]


@pytest.mark.parametrize(("returncode", "output"), REPLY_CASES)
def test_reply_is_mini_observation(socket_path, returncode, output):
    executor = FakeExecutor(ExecOutcome(returncode, output, False))

    async def scenario():
        async with serving(socket_path, executor) as bridge:
            reply = await ask(socket_path, "echo hello")
            assert (bridge.tool_calls, bridge.submitted) == (1, False)
        return reply

    assert run(scenario()) == {"text": render_observation(returncode, output)}
    assert executor.calls == ["echo hello"]


def test_the_command_reaches_the_executor_unchanged(socket_path):
    command = "printf '%s\\n' \"日本語 \U0001f600\" 'it'\"'\"'s' <&> $HOME `id`\nsleep 1\n\t# tab"
    executor = FakeExecutor()

    async def scenario():
        async with serving(socket_path, executor):
            await ask(socket_path, command)

    run(scenario())
    assert executor.calls == [command]


# --- holding the reply -------------------------------------------------------------------------


def test_before_reply_blocks_until_released(socket_path):
    executor = FakeExecutor(ExecOutcome(0, "hi\n", False))
    entered, release = asyncio.Event(), asyncio.Event()

    async def hold():
        entered.set()
        await release.wait()

    async def scenario():
        async with serving(socket_path, executor, before_reply=hold):
            reader, writer = await send(socket_path, request_line("echo hi"))
            await asyncio.wait_for(entered.wait(), timeout=10)
            reply = asyncio.ensure_future(reader.readline())
            done, _ = await asyncio.wait({reply}, timeout=0.3)
            assert not done  # nothing is sent while the hold lasts
            assert executor.calls == ["echo hi"]  # the command itself already ran
            release.set()
            line = await asyncio.wait_for(reply, timeout=10)
            await close(writer)
            return json.loads(line)

    assert run(scenario()) == {"text": render_observation(0, "hi\n")}


def test_before_reply_is_never_awaited_twice_at_once(socket_path):
    # a hold that logs its pause need not guard against a second reply arriving meanwhile
    active, overlapped, entries = 0, False, 0

    async def hold():
        nonlocal active, overlapped, entries
        entries += 1
        overlapped = overlapped or active > 0
        active += 1
        await asyncio.sleep(0.05)
        active -= 1

    async def scenario():
        async with serving(socket_path, FakeExecutor(), before_reply=hold):
            await asyncio.gather(ask(socket_path, "one"), ask(socket_path, "two"))

    run(scenario())
    assert entries == 2
    assert not overlapped


# --- submission --------------------------------------------------------------------------------


def test_submission_calls_on_submit_and_never_replies(socket_path):
    executor = FakeExecutor(ExecOutcome(0, f"{SUBMIT_SENTINEL}\nthe patch\n", False))
    submitted = asyncio.Event()
    notified = []

    def on_submit():
        notified.append(True)
        submitted.set()

    async def scenario():
        async with serving(socket_path, executor, on_submit=on_submit) as bridge:
            reader, writer = await send(socket_path, request_line("echo " + SUBMIT_SENTINEL))
            await asyncio.wait_for(submitted.wait(), timeout=10)
            assert bridge.submitted is True
            # no reply, and the connection stays open: the CLI is stopped, not answered
            assert await stays_silent(reader)
            # a call that arrives later is neither run nor answered
            late_reader, late_writer = await send(socket_path, request_line("echo more"))
            assert await stays_silent(late_reader)
            assert executor.calls == ["echo " + SUBMIT_SENTINEL]
            assert bridge.tool_calls == 1
            await close(late_writer)
            await close(writer)
        assert notified == [True]

    run(scenario())


def test_submission_needs_a_successful_command(socket_path):
    # mini submits only when the returncode is 0: a failing command that prints the line is a result
    executor = FakeExecutor(ExecOutcome(1, f"{SUBMIT_SENTINEL}\n", False))
    notified = []

    async def scenario():
        async with serving(socket_path, executor, on_submit=lambda: notified.append(True)) as b:
            reply = await ask(socket_path, "echo SENTINEL; false")
            assert b.submitted is False
        return reply

    assert run(scenario()) == {"text": render_observation(1, f"{SUBMIT_SENTINEL}\n")}
    assert notified == []


def test_a_timed_out_command_never_submits(socket_path):
    command = "echo SENTINEL; sleep 99"
    executor = FakeExecutor(ExecOutcome(-1, f"{SUBMIT_SENTINEL}\n", True))
    notified = []

    async def scenario():
        async with serving(socket_path, executor, on_submit=lambda: notified.append(True)):
            return await ask(socket_path, command)

    assert run(scenario()) == {"text": render_timeout(command, f"{SUBMIT_SENTINEL}\n")}
    assert notified == []


def test_replies_held_while_another_call_submits_are_never_sent(socket_path):
    # three calls of one response: the first is held, the second waits behind it, the third
    # submits; none is answered, and the hold is not entered again for a reply that cannot be sent
    executor = FakeExecutor(outcomes={"submit": ExecOutcome(0, f"{SUBMIT_SENTINEL}\n", False)})
    release, submitted = asyncio.Event(), asyncio.Event()
    holds = 0

    async def hold():
        nonlocal holds
        holds += 1
        await release.wait()

    async def scenario():
        async with serving(
            socket_path, executor, before_reply=hold, on_submit=submitted.set
        ) as bridge:
            waiting = []
            for command in ("first", "second", "submit"):
                waiting.append(await send(socket_path, request_line(command)))
                while command not in executor.calls:
                    await asyncio.sleep(0.01)
            await asyncio.wait_for(submitted.wait(), timeout=10)
            release.set()
            for reader, _ in waiting:
                assert await stays_silent(reader)
            assert bridge.submitted
            assert holds == 1
            for _, writer in waiting:
                await close(writer)

    run(scenario())


# --- hooks that raise --------------------------------------------------------------------------
# A hook that fails must not let the CLI go on. A reply would be another model call, and so would a
# closed connection, which the MCP server turns into an error result. So the call is parked as a
# submission's is, the failure is recorded for the harness, and the bridge answers nothing more.


def failures_logged(caplog) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if record.name == "coding_eval.bridge" and record.levelno >= logging.ERROR
    ]


def test_a_failing_before_reply_parks_the_call_and_is_recorded(socket_path, caplog):
    error = RuntimeError("the gate could not read the quota")
    executor = FakeExecutor(ExecOutcome(0, "hi\n", False))
    raised = asyncio.Event()

    async def broken_gate():
        raised.set()
        raise error

    async def scenario():
        async with serving(socket_path, executor, before_reply=broken_gate) as bridge:
            reader, writer = await send(socket_path, request_line("echo hi"))
            await asyncio.wait_for(raised.wait(), timeout=10)
            # neither a reply nor an end of the stream: the CLI is not given another turn
            assert await stays_silent(reader)
            assert bridge.failure is error
            assert (bridge.submitted, bridge.tool_calls) == (False, 1)
            assert executor.calls == ["echo hi"]  # the command itself ran
            await close(writer)

    run(scenario())
    (record,) = failures_logged(caplog)
    assert "before_reply" in record.getMessage()
    assert record.exc_info[1] is error


def test_a_failing_on_submit_still_never_replies_and_is_recorded(socket_path, caplog):
    error = RuntimeError("the harness could not stop the CLI")
    executor = FakeExecutor(ExecOutcome(0, f"{SUBMIT_SENTINEL}\nthe patch\n", False))
    raised = asyncio.Event()

    def broken_on_submit():
        raised.set()
        raise error

    async def scenario():
        async with serving(socket_path, executor, on_submit=broken_on_submit) as bridge:
            reader, writer = await send(socket_path, request_line("submit"))
            await asyncio.wait_for(raised.wait(), timeout=10)
            assert await stays_silent(reader)
            assert bridge.failure is error
            assert bridge.submitted is True  # the model did submit
            await close(writer)

    run(scenario())
    (record,) = failures_logged(caplog)
    assert "on_submit" in record.getMessage()
    assert record.exc_info[1] is error


def test_after_a_failed_hold_nothing_is_run_or_answered(socket_path):
    # the first call is held and its hold fails; the second has run and waits for its reply behind it
    executor = FakeExecutor()
    entered, release = asyncio.Event(), asyncio.Event()
    holds = 0

    async def failing_gate():
        nonlocal holds
        holds += 1
        entered.set()
        await release.wait()
        raise RuntimeError("the gate broke")

    async def scenario():
        async with serving(socket_path, executor, before_reply=failing_gate) as bridge:
            waiting = []
            for command in ("first", "second"):
                waiting.append(await send(socket_path, request_line(command)))
                while command not in executor.calls:
                    await asyncio.sleep(0.01)
            await asyncio.wait_for(entered.wait(), timeout=10)
            release.set()
            for reader, _ in waiting:
                assert await stays_silent(reader)
            assert holds == 1  # the second reply was not held for: it can no longer be sent
            assert isinstance(bridge.failure, RuntimeError)
            # a call that arrives after the failure is neither run nor counted nor answered
            late_reader, late_writer = await send(socket_path, request_line("third"))
            assert await stays_silent(late_reader)
            assert executor.calls == ["first", "second"]
            assert bridge.tool_calls == 2
            await close(late_writer)
            for _, writer in waiting:
                await close(writer)

    run(scenario())


def test_the_first_failure_is_the_one_recorded(socket_path, caplog):
    submit_error = RuntimeError("on_submit broke")
    gate_error = RuntimeError("before_reply broke")
    executor = FakeExecutor(outcomes={"submit": ExecOutcome(0, f"{SUBMIT_SENTINEL}\n", False)})
    entered, release, submit_raised = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def gate():
        entered.set()
        await release.wait()
        raise gate_error

    def on_submit():
        submit_raised.set()
        raise submit_error

    async def scenario():
        async with serving(socket_path, executor, before_reply=gate, on_submit=on_submit) as bridge:
            held = await send(socket_path, request_line("held"))
            await asyncio.wait_for(entered.wait(), timeout=10)
            submitting = await send(socket_path, request_line("submit"))
            await asyncio.wait_for(submit_raised.wait(), timeout=10)
            release.set()  # now the hold that is under way fails as well
            while len(failures_logged(caplog)) < 2:
                await asyncio.sleep(0.01)
            assert bridge.failure is submit_error
            for _, writer in (held, submitting):
                await close(writer)

    run(scenario())
    assert [record.exc_info[1] for record in failures_logged(caplog)] == [submit_error, gate_error]


def test_an_executor_that_breaks_its_contract_fails_closed_too(socket_path, caplog):
    # the bridge's own code can fail as well, on an executor that does not return an ExecOutcome
    calls = []

    async def broken_executor(command):
        calls.append(command)

    async def scenario():
        async with serving(socket_path, broken_executor) as bridge:
            reader, writer = await send(socket_path, request_line("echo hi"))
            while not calls:
                await asyncio.sleep(0.01)
            assert await stays_silent(reader)
            assert isinstance(bridge.failure, AttributeError)
            late_reader, late_writer = await send(socket_path, request_line("echo more"))
            assert await stays_silent(late_reader)
            assert calls == ["echo hi"]
            await close(late_writer)
            await close(writer)

    run(scenario())
    assert len(failures_logged(caplog)) == 1


# --- parallel calls ----------------------------------------------------------------------------


def test_parallel_calls_execute_one_at_a_time_in_the_order_they_arrive(socket_path):
    outcomes = {
        "one": ExecOutcome(0, "first\n", False),
        "two": ExecOutcome(3, "second\n", False),
        "three": ExecOutcome(0, "third\n", False),
    }
    executor = FakeExecutor(outcomes=outcomes, delay=0.2)

    async def scenario():
        async with serving(socket_path, executor) as bridge:
            connections = []
            for command in outcomes:
                connections.append(await send(socket_path, request_line(command)))
                await asyncio.sleep(0.1)  # the bridge has this request before the next one comes
            replies = []
            for reader, writer in connections:
                replies.append(json.loads(await asyncio.wait_for(reader.readline(), timeout=30)))
                await close(writer)
            return replies, bridge.tool_calls

    replies, tool_calls = run(scenario())
    assert executor.most_running == 1
    assert tool_calls == 3
    assert executor.calls == ["one", "two", "three"]  # first come, first served
    assert replies == [
        {"text": render_observation(outcome.returncode, outcome.output)}
        for outcome in outcomes.values()
    ]


# --- what a command leaves behind --------------------------------------------------------------

# bytes a command might write: CRLF and lone CR, invalid UTF-8, a truncated multi-byte sequence,
# surrogate code points, control characters, NUL
DECODE_CASES = [
    pytest.param(b"a\r\nb\rc\xffd\n", id="crlf-cr-and-invalid-byte"),
    pytest.param(b"\r\r\n\n\r", id="only-line-ends"),
    pytest.param(b"\xe3\x81\n\xe3\x81", id="truncated-sequences"),
    pytest.param(b"caf\xc3\xa9 \xf0\x9f\x98\x80 \xed\xa0\x80 \xf4\x90\x80\x80\n", id="mixed"),
    pytest.param(b"\x00\x01\x1b[31m\x7f\x80\xfe\xff", id="control-and-high-bytes"),
    pytest.param(b"", id="nothing"),
]


@pytest.mark.parametrize("raw", DECODE_CASES)
def test_output_is_decoded_like_mini(socket_path, tmp_path, raw):
    expected = mini_stdout(raw, tmp_path)
    executor = FakeExecutor(ExecOutcome(0, harbor_text(raw), False))

    async def scenario():
        async with serving(socket_path, executor):
            return await ask(socket_path, "cat file")

    assert normalize_output(harbor_text(raw)) == expected
    assert run(scenario()) == {"text": render_observation(0, expected)}


def test_a_timeout_shows_the_partial_output_decoded_like_mini(socket_path, tmp_path):
    raw = b"partial\r\nline\rend \xff"
    executor = FakeExecutor(ExecOutcome(-1, harbor_text(raw), True))

    async def scenario():
        async with serving(socket_path, executor):
            return await ask(socket_path, "echo partial; sleep 99")

    expected = render_timeout("echo partial; sleep 99", mini_stdout(raw, tmp_path))
    assert run(scenario()) == {"text": expected}


def test_huge_binary_output_is_truncated_and_decoded(socket_path, tmp_path):
    raw = random.Random(20261103).randbytes(2 * 1024 * 1024)  # almost all of it is not UTF-8
    expected_output = mini_stdout(raw, tmp_path)
    assert "�" in expected_output
    executor = FakeExecutor(ExecOutcome(0, harbor_text(raw), False))

    async def scenario():
        async with serving(socket_path, executor):
            return await ask(socket_path, "head -c 2097152 /dev/urandom")

    reply = run(scenario())
    assert reply == {"text": render_observation(0, expected_output)}
    shown = json.loads(reply["text"])
    assert shown["output_head"] == expected_output[:5_000]
    assert shown["elided_chars"] == len(expected_output) - 10_000
    assert len(reply["text"]) < 100_000  # mini's truncation, not 2 MB, goes back to the model


def test_a_reply_beyond_the_default_line_limit_arrives(socket_path):
    # non-BMP characters make the observation longest: each one is escaped to 12 characters
    output = "\U0001f600" * 12_000
    executor = FakeExecutor(ExecOutcome(0, output, False))

    async def scenario():
        async with serving(socket_path, executor):
            return await ask(socket_path, "echo emoji")

    reply = run(scenario())
    assert len(reply["text"]) > 2**16
    assert reply == {"text": render_observation(0, output)}


def test_a_command_beyond_the_default_line_limit_arrives(socket_path):
    command = "echo " + "a" * 300_000
    executor = FakeExecutor()

    async def scenario():
        async with serving(socket_path, executor):
            await ask(socket_path, command)

    run(scenario())
    assert executor.calls == [command]


def test_timeout_uses_mini_timeout_text(socket_path):
    command = "echo partial; sleep 99"
    executor = FakeExecutor(ExecOutcome(-1, "partial\n", True))

    async def scenario():
        async with serving(socket_path, executor) as bridge:
            return await ask(socket_path, command), bridge.submitted

    reply, submitted = run(scenario())
    assert reply == {"text": render_timeout(command, "partial\n")}
    shown = json.loads(reply["text"])
    assert shown["returncode"] == -1  # mini's: the signal the process died of is not shown
    assert str(PROMPTS.command_timeout_sec) in shown["exception_info"]
    assert submitted is False


# --- a command that cannot be run --------------------------------------------------------------

EXECUTOR_ERRORS = [
    pytest.param(OSError("[Errno 7] Argument list too long: 'docker'"), id="os-error"),
    pytest.param(ValueError("embedded null byte"), id="value-error"),
    pytest.param(RuntimeError("Docker compose command failed\n日本語 <&>"), id="runtime-error"),
]


@pytest.mark.parametrize("error", EXECUTOR_ERRORS)
def test_a_failing_executor_gives_mini_command_error_observation(socket_path, monkeypatch, error):
    # what mini's LocalEnvironment.execute makes of a command whose launch raised the same error
    def failed(command, cwd, env, timeout):
        raise error

    monkeypatch.setattr(mini_local, "_run", failed)
    mini = LocalEnvironment(timeout=PROMPTS.command_timeout_sec).execute({"command": "boom"})
    assert mini["returncode"] == -1
    executor = FakeExecutor(outcomes={"boom": error})

    async def scenario():
        async with serving(socket_path, executor) as bridge:
            first = await ask(socket_path, "boom")
            second = await ask(socket_path, "fine")  # the bridge keeps serving
            return first, second, bridge.tool_calls, bridge.submitted

    first, second, tool_calls, submitted = run(scenario())
    assert first == {"text": render_observation(-1, mini["output"], mini["exception_info"])}
    assert second == {"text": render_observation(0, "")}
    assert (tool_calls, submitted) == (2, False)


# --- requests that are not a command -----------------------------------------------------------

# No "command" at all, or arguments that are not an object: mini's parser says the same for both.
NO_COMMAND_REQUESTS = [
    pytest.param(b"{}\n", id="empty-object"),
    pytest.param(b'{"nope": 1}\n', id="other-key"),
    pytest.param(b"[1, 2]\n", id="not-an-object"),
    pytest.param(b'"ls"\n', id="a-string"),
]

# A command that is not a string: mini would hand it to Popen, which raises a TypeError that mini
# shows as a command error. The bridge answers with the generic format error instead. A line that
# is not JSON (the MCP server never sends one) gets it too.
NOT_A_COMMAND_REQUESTS = [
    pytest.param(b'{"command": 5}\n', id="command-not-a-string"),
    pytest.param(b'{"command": null}\n', id="command-null"),
    pytest.param(b'{"command": ["ls"]}\n', id="command-a-list"),
    pytest.param(b"not json\n", id="not-json"),
    pytest.param(b"\xff\xfe\n", id="not-text"),
]


def reply_to_a_request_that_runs_nothing(socket_path, line: bytes) -> dict:
    executor = FakeExecutor()

    async def scenario():
        async with serving(socket_path, executor) as bridge:
            reader, writer = await send(socket_path, line)
            reply = json.loads(await asyncio.wait_for(reader.readline(), timeout=10))
            await close(writer)
            return reply, bridge.tool_calls

    reply, tool_calls = run(scenario())
    assert executor.calls == []
    assert tool_calls == 1  # it is a tool call the model made
    return reply


@pytest.mark.parametrize("line", NO_COMMAND_REQUESTS)
def test_a_request_without_a_command_gets_minis_missing_command_text(socket_path, line):
    reply = reply_to_a_request_that_runs_nothing(socket_path, line)
    assert reply == {"text": render_missing_command_error()}


@pytest.mark.parametrize("line", NOT_A_COMMAND_REQUESTS)
def test_a_command_that_is_not_a_string_gets_the_format_error(socket_path, line):
    reply = reply_to_a_request_that_runs_nothing(socket_path, line)
    assert reply == {"text": render_format_error(hit_output_limit=False)}


def test_the_empty_command_is_a_command(socket_path):
    executor = FakeExecutor(ExecOutcome(0, "", False))

    async def scenario():
        async with serving(socket_path, executor):
            return await ask(socket_path, "")

    assert run(scenario()) == {"text": render_observation(0, "")}
    assert executor.calls == [""]


# --- life cycle --------------------------------------------------------------------------------


def test_a_new_bridge_has_not_served_submitted_or_failed(socket_path):
    async def scenario():
        async with serving(socket_path, FakeExecutor()) as bridge:
            assert (bridge.tool_calls, bridge.submitted, bridge.failure) == (0, False, None)
            assert socket_path.exists()

    run(scenario())


def test_stop_removes_the_socket_and_ends_open_connections(socket_path):
    submit = ExecOutcome(0, f"{SUBMIT_SENTINEL}\n", False)

    async def scenario():
        async with serving(socket_path, FakeExecutor(submit)):
            reader, writer = await send(socket_path, request_line("submit"))
            assert await stays_silent(reader)  # parked: submitted, never answered
        assert not socket_path.exists()
        assert await asyncio.wait_for(reader.read(), timeout=10) == b""  # the end of the stream
        await close(writer)

    run(scenario())


def test_stop_ends_a_reply_that_is_still_held(socket_path):
    entered = asyncio.Event()

    async def hold_forever():
        entered.set()
        await asyncio.Event().wait()

    async def scenario():
        async with serving(socket_path, FakeExecutor(), before_reply=hold_forever):
            reader, writer = await send(socket_path, request_line("echo hi"))
            await asyncio.wait_for(entered.wait(), timeout=10)
        assert await asyncio.wait_for(reader.read(), timeout=10) == b""
        await close(writer)

    run(scenario())


def test_stop_while_a_command_is_running_abandons_it_and_ends_the_connection(socket_path):
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def endless(command):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    async def scenario():
        bridge = BridgeServer(socket_path, endless, PROMPTS, no_hold, lambda: None)
        await bridge.start()
        reader, writer = await send(socket_path, request_line("sleep 999"))
        await asyncio.wait_for(started.wait(), timeout=10)
        await asyncio.wait_for(bridge.stop(), timeout=10)  # it does not wait for the command
        assert cancelled.is_set()
        assert not socket_path.exists()
        # no result for a command that did not finish: only the end of the stream
        assert await asyncio.wait_for(reader.read(), timeout=10) == b""
        assert (bridge.submitted, bridge.failure) == (False, None)
        await close(writer)

    run(scenario())


def test_a_client_that_goes_away_during_a_hold_does_not_disturb_the_bridge(socket_path):
    executor = FakeExecutor(ExecOutcome(0, "hi\n", False))
    entered, release = asyncio.Event(), asyncio.Event()
    problems = []

    async def hold():
        entered.set()
        await release.wait()

    async def scenario():
        # what asyncio reports to the event loop, such as an unhandled error in a connection
        asyncio.get_running_loop().set_exception_handler(
            lambda loop, context: problems.append(context)
        )
        async with serving(socket_path, executor, before_reply=hold) as bridge:
            _, writer = await send(socket_path, request_line("echo hi"))
            await asyncio.wait_for(entered.wait(), timeout=10)
            await close(writer)  # the CLI is gone, the hold goes on
            release.set()  # and ends: the reply has nobody to go to
            await asyncio.sleep(0.3)
            # the bridge serves the next client as usual
            reply = await ask(socket_path, "echo again")
            assert reply == {"text": render_observation(0, "hi\n")}
            assert (bridge.tool_calls, bridge.submitted, bridge.failure) == (2, False, None)

    run(scenario())
    assert problems == []
    assert executor.calls == ["echo hi", "echo again"]


def test_a_socket_left_by_a_crashed_run_does_not_block_start(socket_path):
    stale = socket.socket(socket.AF_UNIX)
    stale.bind(str(socket_path))
    stale.close()  # the file stays, nothing listens
    assert socket_path.exists()

    async def scenario():
        async with serving(socket_path, FakeExecutor(ExecOutcome(0, "ok\n", False))):
            return await ask(socket_path, "echo ok")

    assert run(scenario()) == {"text": render_observation(0, "ok\n")}


def test_the_socket_is_private_to_the_user(socket_path):
    async def scenario():
        async with serving(socket_path, FakeExecutor()):
            return socket_path.stat().st_mode & 0o777

    assert run(scenario()) == 0o600


# --- harbor_executor: the command that runs in the container -----------------------------------


class RecordingEnvironment:
    """Stands in for Harbor's environment: records `exec` calls and returns a canned result.

    `error` is an exception to raise, or a function of the `timeout_sec` it was given that makes
    one.
    """

    def __init__(self, result=None, error=None):
        self.result = result or ExecResult(stdout="", return_code=0)
        self.error = error
        self.calls: list[dict] = []

    async def exec(self, command, cwd=None, env=None, timeout_sec=None, user=None):
        self.calls.append(
            {"command": command, "cwd": cwd, "env": env, "timeout_sec": timeout_sec, "user": user}
        )
        if self.error is not None:
            raise self.error(timeout_sec) if callable(self.error) else self.error
        return self.result


class SlowEnvironment(RecordingEnvironment):
    """A recording environment whose `exec` takes `seconds` of the (fake) clock `now`."""

    def __init__(self, now, seconds, result):
        super().__init__(result)
        self.now = now
        self.seconds = seconds

    async def exec(self, *args, **kwargs):
        self.now[0] += self.seconds
        return await super().exec(*args, **kwargs)


def test_container_command_is_sh_c_in_a_pipe_under_timeout_kill():
    script = "'/bin/sh -c \"$1\" 2>&1 | cat; exit ${PIPESTATUS[0]}'"
    assert container_command("echo hi", 30) == (
        f"exec timeout -s KILL 30 bash -c {script} bash 'echo hi'"
    )
    # the command is one quoted word: nothing in it is the wrapper's to interpret
    assert container_command('it\'s $HOME; `id` "q"\n', 7) == (
        f"exec timeout -s KILL 7 bash -c {script} bash 'it'\"'\"'s $HOME; `id` \"q\"\n'"
    )
    assert container_command("", 30) == f"exec timeout -s KILL 30 bash -c {script} bash ''"


def test_harbor_executor_calls_exec_like_mini_runs_a_command():
    environment = RecordingEnvironment(ExecResult(stdout="hi\n", return_code=0))
    execute = harbor_executor(environment, PROMPTS.env, PROMPTS.command_timeout_sec)

    outcome = asyncio.run(execute("echo hi"))

    assert outcome == ExecOutcome(0, "hi\n", False)
    (call,) = environment.calls
    assert call["command"] == container_command("echo hi", PROMPTS.command_timeout_sec)
    assert call["command"].startswith("exec timeout -s KILL 30 bash -c ")
    assert call["env"] == PROMPTS.env  # mini's PAGER=cat and the rest
    assert call["cwd"] is None  # the container's own working directory, as for mini
    assert call["user"] is None  # the container's own user
    # Harbor's own limit only stops the docker client: it is a backstop after the one in the container
    assert call["timeout_sec"] > PROMPTS.command_timeout_sec


def test_harbor_executor_says_what_limit_it_kills_commands_at():
    assert harbor_executor(RecordingEnvironment(), {}, 30).timeout_sec == 30


def test_the_bridge_refuses_an_executor_whose_limit_is_not_the_one_the_model_is_told(socket_path):
    # the observation of a timeout says "after 30 seconds": another limit would make it untrue
    def bridge_with(limit):
        executor = harbor_executor(RecordingEnvironment(), PROMPTS.env, limit)
        return BridgeServer(socket_path, executor, PROMPTS, no_hold, lambda: None)

    bridge_with(PROMPTS.command_timeout_sec)
    for limit in (PROMPTS.command_timeout_sec - 20, PROMPTS.command_timeout_sec + 30):
        with pytest.raises(ValueError, match=str(limit)):
            bridge_with(limit)


def test_harbor_executor_keeps_its_own_copy_of_the_environment_variables():
    environment = RecordingEnvironment()
    env = {"PAGER": "cat"}
    execute = harbor_executor(environment, env, 30)
    env["PAGER"] = "changed"

    asyncio.run(execute("true"))
    environment.calls[0]["env"]["PAGER"] = "also changed"
    asyncio.run(execute("true"))

    assert environment.calls[1]["env"] == {"PAGER": "cat"}


def test_harbor_executor_turns_missing_output_into_empty_text():
    environment = RecordingEnvironment(ExecResult(stdout=None, return_code=4))
    outcome = asyncio.run(harbor_executor(environment, {}, 30)("exit 4"))
    assert outcome == ExecOutcome(4, "", False)


def test_a_kill_that_took_the_whole_limit_is_a_timeout_and_one_before_it_is_not():
    # `timeout -s KILL` ends with the status of a killed process, 137, and so does a command that
    # exits 137 or is killed by something else (the OOM killer): only a run that lasted the whole
    # limit timed out
    result = ExecResult(stdout="partial\n", return_code=137)
    now = [100.0]

    def execute(seconds):
        environment = SlowEnvironment(now, seconds, result)
        executor = harbor_executor(environment, {}, 30, clock=lambda: now[0])
        return asyncio.run(executor("sleep 99"))

    assert execute(30.0) == ExecOutcome(-1, "partial\n", True)  # -1: mini's returncode
    assert execute(31.5) == ExecOutcome(-1, "partial\n", True)
    assert execute(29.9) == ExecOutcome(137, "partial\n", False)
    assert execute(0.0) == ExecOutcome(137, "partial\n", False)


@pytest.mark.parametrize("code", [0, 1, 124, 136, 138, 143])
def test_only_a_kill_status_can_be_a_timeout(code):
    now = [0.0]
    environment = SlowEnvironment(now, 100, ExecResult(stdout="x", return_code=code))
    executor = harbor_executor(environment, {}, 30, clock=lambda: now[0])
    assert asyncio.run(executor("slow")) == ExecOutcome(code, "x", False)


def test_harbors_own_timeout_is_a_timeout_too():
    # Harbor raises this when `timeout` could not end the exec; the partial output is lost with it
    environment = RecordingEnvironment(
        error=lambda seconds: RuntimeError(f"Command timed out after {seconds} seconds")
    )
    outcome = asyncio.run(harbor_executor(environment, {}, 30)("daemonize"))
    assert outcome == ExecOutcome(-1, "", True)


def test_another_runtime_error_is_not_a_timeout():
    environment = RecordingEnvironment(error=RuntimeError("Docker compose command failed"))
    with pytest.raises(RuntimeError, match="Docker compose command failed"):
        asyncio.run(harbor_executor(environment, {}, 30)("true"))


@pytest.mark.parametrize("streamed", [False, True], ids=["buffered", "streamed"])
def test_harbor_raises_the_timeout_text_the_executor_recognises(streamed):
    # pin Harbor's own message (0.25.0), which harbor_executor matches, using Harbor's real code

    async def scenario():
        process = await asyncio.create_subprocess_exec(
            "sleep", "30", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
        )
        try:
            if streamed:

                async def sink(text, stream):
                    return None

                await DockerEnvironment._collect_streamed_output(
                    process, timeout_sec=1, on_output=sink
                )
            else:
                await DockerEnvironment._collect_buffered_output(process, timeout_sec=1)
        finally:
            if process.returncode is None:
                process.kill()
            await process.wait()

    with pytest.raises(RuntimeError) as raised:
        asyncio.run(scenario())
    assert str(raised.value) == "Command timed out after 1 seconds"


@pytest.mark.parametrize("streamed", [False, True], ids=["buffered", "streamed"])
@pytest.mark.parametrize("raw", DECODE_CASES)
def test_harbors_decoding_agrees_with_mini(tmp_path, raw, streamed):
    # normalize_output makes up for the one thing Harbor does not do: Python's universal newlines
    path = tmp_path / "raw.bin"
    path.write_bytes(raw)

    async def harbor_collects() -> str:
        process = await asyncio.create_subprocess_exec(
            "cat", str(path), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
        )
        if streamed:

            async def sink(text, stream):
                return None

            result = await DockerEnvironment._collect_streamed_output(
                process, timeout_sec=30, on_output=sink
            )
        else:
            result = await DockerEnvironment._collect_buffered_output(process, timeout_sec=30)
        return result.stdout or ""

    assert normalize_output(asyncio.run(harbor_collects())) == mini_stdout(raw, tmp_path)


# --- harbor_executor against mini, with bash standing in for the container ---------------------


class LocalBashEnvironment:
    """Runs `bash -c <command>` here, as `docker compose exec <service> bash -c <command>` does in
    the container: the output is one stream, the exit status of a process killed by a signal is
    128 plus the signal, and the call returns only when every holder of the output has closed it.
    """

    def __init__(self, cwd: Path):
        self.cwd = cwd

    async def exec(self, command, cwd=None, env=None, timeout_sec=None, user=None):
        process = await asyncio.create_subprocess_exec(
            "bash",
            "-c",
            command,
            cwd=cwd or self.cwd,
            env={**os.environ, **(env or {})},
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        stdout, _ = await process.communicate()
        code = process.returncode
        return ExecResult(
            stdout=harbor_text(stdout) or None, return_code=128 - code if code < 0 else code
        )


def mini_result(command: str, cwd: Path, timeout: int) -> tuple[int, str, bool]:
    """(returncode, output, timed_out) as mini's own `_run` gives them."""
    try:
        done = mini_local._run(command, str(cwd), os.environ | PROMPTS.env, timeout)
    except subprocess.TimeoutExpired as expired:
        return -1, expired.output, True
    return done.returncode, done.stdout, False


async def container_result(command: str, cwd: Path, timeout: int) -> tuple[int, str, bool]:
    """The same, from harbor_executor over a bash that stands in for the container."""
    execute = harbor_executor(LocalBashEnvironment(cwd), PROMPTS.env, timeout)
    outcome = await execute(command)
    return outcome.returncode, normalize_output(outcome.output), outcome.timed_out


def both_results(command: str, cwd: Path, timeout: int):
    """mini's result and the container's, for the same command (run side by side)."""

    async def scenario():
        return await asyncio.gather(
            asyncio.to_thread(mini_result, command, cwd, timeout),
            container_result(command, cwd, timeout),
        )

    return asyncio.run(scenario())


SAME_AS_MINI = [
    pytest.param("echo out; echo err >&2; echo out2", id="stderr-in-order-with-stdout"),
    pytest.param("exit 3", id="exit-status"),
    pytest.param("false", id="false"),
    pytest.param("true", id="true"),
    pytest.param("exit 137", id="exit-137-is-not-a-timeout"),
    pytest.param("printf 'a\\r\\nb\\rc\\377d\\n'", id="crlf-cr-and-invalid-byte"),
    pytest.param("printenv PAGER MANPAGER LESS PIP_PROGRESS_BAR TQDM_DISABLE", id="mini-env"),
    pytest.param('echo "it\'s" \'q\' "x" $((1 + 2)) `echo tick` $0', id="quoting-and-dollar-zero"),
    pytest.param("cat <<'EOF'\nline one\n  line two\nEOF\necho done\n", id="multi-line-command"),
    pytest.param("pwd; cd / && pwd; pwd", id="working-directory-and-cd"),
    pytest.param("yes | head -c 300000", id="large-output"),
    pytest.param("echo '日本語 \U0001f600'", id="utf-8"),
    pytest.param("nosuchcommand_xyz", id="command-not-found"),
    pytest.param("(exit 9); echo after $?", id="subshell"),
    pytest.param("sleep 5 >/dev/null 2>&1 &\necho started", id="background-with-output-closed"),
]


@needs_timeout_command
@pytest.mark.parametrize("command", SAME_AS_MINI)
def test_harbor_executor_result_is_mini_result(tmp_path, command):
    expected, got = both_results(command, tmp_path, 30)
    assert expected[2] is False
    assert got == expected


@needs_timeout_command
@pytest.mark.parametrize(
    "command",
    [
        pytest.param("printf 'a\\r\\nb\\377\\n'; sleep 60", id="partial-output-decoded"),
        pytest.param("trap '' TERM; echo ignores-term; sleep 60", id="ignoring-sigterm"),
        pytest.param("echo bg; sleep 60 &", id="child-holds-the-output-open"),
    ],
)
def test_a_timeout_looks_like_minis(tmp_path, command):
    expected, got = both_results(command, tmp_path, 1)
    assert expected[2] is True
    assert got == expected  # returncode -1, the output up to the kill, timed out


@needs_timeout_command
def test_a_timeout_kills_every_process_of_the_command(tmp_path):
    pid_file = tmp_path / "child.pid"
    command = f"sleep 300 & echo $! > {shlex.quote(str(pid_file))}; wait"
    started = time.monotonic()
    _, _, timed_out = asyncio.run(container_result(command, tmp_path, 1))
    assert timed_out
    assert 1 <= time.monotonic() - started < 15
    child = int(pid_file.read_text())
    for _ in range(100):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        os.kill(child, 9)
        pytest.fail("the command's background process outlived the timeout")
