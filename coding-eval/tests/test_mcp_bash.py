"""Tests for the single-tool MCP bash server (coding_eval.mcp_bash).

The server is started the way a CLI starts it, as a subprocess that speaks MCP over stdio, and is
driven by the SDK's own client. The bridge it forwards to is the real `BridgeServer`, with a fake
executor in place of the task container, so that what the client gets back is what a CLI would
hand to the model. Expected texts come from the Task 6 renderers (compared with mini's own code in
test_mini_prompts.py), the expected tool from mini's `BASH_TOOL`.

The async scenarios are plain functions run with asyncio.run: the suite has no async test plugin.
"""

import asyncio
import contextlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from coding_eval.bridge import BridgeServer, ExecOutcome
from coding_eval.mcp_bash import (
    MAX_RESULT_SIZE_CHARS,
    SERVER_NAME,
    SOCKET_ENV,
    TOOL_SPEC_ENV,
    ask_bridge,
    write_tool_spec,
)
from coding_eval.mini_prompts import (
    SUBMIT_SENTINEL,
    load_mini_prompts,
    render_format_error,
    render_missing_command_error,
    render_observation,
)
from mcp import Client, MCPError, StdioServerParameters
from mcp.types import TextContent
from minisweagent.models.utils.actions_toolcall import BASH_TOOL

UNAME = {"system": "Linux", "release": "6.1.0", "version": "#1 SMP", "machine": "x86_64"}
PROMPTS = load_mini_prompts(UNAME)
MINI_TOOL = BASH_TOOL["function"]


def run(scenario):
    """Run one async scenario, with a limit so that a hang fails the test instead of the suite."""
    return asyncio.run(asyncio.wait_for(scenario, timeout=120))


class FakeExecutor:
    """An Executor that answers each command with `outcome` and records the commands."""

    def __init__(self, outcome=None, delay=0.0):
        self.outcome = outcome or ExecOutcome(0, "", False)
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
            return self.outcome
        finally:
            self.running -= 1


async def no_hold() -> None:
    return None


@contextlib.asynccontextmanager
async def mcp_session(
    socket_path, spec_path, executor=None, before_reply=no_hold, on_submit=lambda: None
):
    """A client connected to the MCP server, which is wired to a bridge unless `executor` is None.

    The server subprocess is started as a CLI would start it: the interpreter, `-m`, and the two
    environment variables.
    """
    async with contextlib.AsyncExitStack() as stack:
        if executor is not None:
            bridge = BridgeServer(socket_path, executor, PROMPTS, before_reply, on_submit)
            await bridge.start()
            stack.push_async_callback(bridge.stop)
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "coding_eval.mcp_bash"],
            env={SOCKET_ENV: str(socket_path), TOOL_SPEC_ENV: str(spec_path)},
        )
        client = await stack.enter_async_context(Client(server, mode="legacy"))
        yield client


@pytest.fixture
def spec_path(tmp_path) -> Path:
    path = tmp_path / "tool.json"
    write_tool_spec(path, PROMPTS)
    return path


def text_of(result) -> str:
    (content,) = result.content
    assert isinstance(content, TextContent)
    return content.text


# --- the tool list -----------------------------------------------------------------------------


def test_mcp_server_lists_exactly_one_bash_tool(socket_path, spec_path):
    async def scenario():
        async with mcp_session(socket_path, spec_path) as client:  # no bridge is needed to list
            return (
                await client.list_tools(),
                client.server_info,
                client.server_capabilities,
                client.instructions,
            )

    listed, server_info, capabilities, instructions = run(scenario())
    (tool,) = listed.tools
    assert tool.name == MINI_TOOL["name"] == "bash"
    assert tool.description == MINI_TOOL["description"]
    assert tool.input_schema == MINI_TOOL["parameters"]
    assert tool.meta == {"anthropic/maxResultSizeChars": 500_000}
    assert (tool.title, tool.annotations, tool.output_schema, tool.icons) == (None,) * 4
    assert listed.next_cursor is None
    # nothing else is on offer, and nothing is said about the server that a CLI could show
    assert server_info.name == SERVER_NAME == "mini"
    assert capabilities.tools is not None
    assert (capabilities.resources, capabilities.prompts) == (None, None)
    assert (capabilities.logging, capabilities.completions) == (None, None)
    assert instructions is None


def test_the_tool_is_what_the_spec_file_says(socket_path, tmp_path):
    # the server exposes whatever tool the spec describes, not a copy of mini's
    spec = {
        "name": "other",
        "description": "Another description",
        "inputSchema": {"type": "object", "properties": {"x": {"type": "integer"}}},
        "_meta": {"anthropic/maxResultSizeChars": 123},
    }
    path = tmp_path / "other.json"
    path.write_text(json.dumps(spec), encoding="utf-8")

    async def scenario():
        async with mcp_session(socket_path, path) as client:
            return await client.list_tools()

    (tool,) = run(scenario()).tools
    assert (tool.name, tool.description) == ("other", "Another description")
    assert tool.input_schema == spec["inputSchema"]
    assert tool.meta == spec["_meta"]


# --- calls -------------------------------------------------------------------------------------


def test_a_call_returns_the_bridge_text_as_one_plain_text_result(socket_path, spec_path):
    executor = FakeExecutor(ExecOutcome(2, "grep: nope: No such file or directory\n", False))

    async def scenario():
        async with mcp_session(socket_path, spec_path, executor) as client:
            return await client.call_tool("bash", {"command": "grep nope x"})

    result = run(scenario())
    assert text_of(result) == render_observation(2, "grep: nope: No such file or directory\n")
    assert result.is_error is False  # mini's observations are plain tool results, errors included
    assert result.structured_content is None
    assert executor.calls == ["grep nope x"]


def call_that_runs_nothing(socket_path, spec_path, arguments):
    executor = FakeExecutor()

    async def scenario():
        async with mcp_session(socket_path, spec_path, executor) as client:
            return await client.call_tool("bash", arguments)

    result = run(scenario())
    assert result.is_error is False
    assert executor.calls == []
    return text_of(result)


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param({}, id="no-arguments"),
        pytest.param(None, id="arguments-null"),
        pytest.param({"cmd": "ls"}, id="wrong-name"),
    ],
)
def test_a_call_without_a_command_gets_minis_missing_command_text(
    socket_path, spec_path, arguments
):
    text = call_that_runs_nothing(socket_path, spec_path, arguments)
    assert text == render_missing_command_error()


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param({"command": 5}, id="command-not-a-string"),
        pytest.param({"command": None}, id="command-null"),
        pytest.param({"command": ["ls"]}, id="command-a-list"),
    ],
)
def test_a_command_that_is_not_a_string_gets_the_format_error(socket_path, spec_path, arguments):
    # mini would hand it to Popen and show the TypeError; the bridge answers with the generic text
    text = call_that_runs_nothing(socket_path, spec_path, arguments)
    assert text == render_format_error(hit_output_limit=False)


def test_an_unknown_tool_name_is_an_mcp_error(socket_path, spec_path):
    executor = FakeExecutor()

    async def scenario():
        async with mcp_session(socket_path, spec_path, executor) as client:
            with pytest.raises(MCPError, match="python"):
                await client.call_tool("python", {"command": "ls"})
            # the server keeps working
            return await client.call_tool("bash", {"command": "ls"})

    assert text_of(run(scenario())) == render_observation(0, "")
    assert executor.calls == ["ls"]


def test_a_large_observation_arrives_intact(socket_path, spec_path):
    # non-BMP characters make the observation longest, more than 120,000 characters
    output = "\U0001f600" * 12_000
    executor = FakeExecutor(ExecOutcome(0, output, False))

    async def scenario():
        async with mcp_session(socket_path, spec_path, executor) as client:
            return await client.call_tool("bash", {"command": "echo emoji"})

    text = text_of(run(scenario()))
    assert len(text) > 100_000
    assert text == render_observation(0, output)
    assert len(text) < MAX_RESULT_SIZE_CHARS  # under the limit the tool announces in its _meta


def test_a_long_command_arrives_intact(socket_path, spec_path):
    command = "printf '%s' " + "日本語\U0001f600" * 20_000
    executor = FakeExecutor()

    async def scenario():
        async with mcp_session(socket_path, spec_path, executor) as client:
            await client.call_tool("bash", {"command": command})

    run(scenario())
    assert executor.calls == [command]


def test_parallel_calls_are_answered_and_run_in_turn(socket_path, spec_path):
    executor = FakeExecutor(ExecOutcome(0, "ok\n", False), delay=0.1)

    async def scenario():
        async with mcp_session(socket_path, spec_path, executor) as client:
            return await asyncio.gather(
                client.call_tool("bash", {"command": "one"}),
                client.call_tool("bash", {"command": "two"}),
            )

    first, second = run(scenario())
    assert text_of(first) == text_of(second) == render_observation(0, "ok\n")
    assert sorted(executor.calls) == ["one", "two"]
    assert executor.most_running == 1


def test_a_call_waits_as_long_as_the_bridge_holds_the_reply(socket_path, spec_path):
    executor = FakeExecutor(ExecOutcome(0, "late\n", False))
    entered, release = asyncio.Event(), asyncio.Event()

    async def hold():
        entered.set()
        await release.wait()

    async def scenario():
        async with mcp_session(socket_path, spec_path, executor, before_reply=hold) as client:
            call = asyncio.ensure_future(client.call_tool("bash", {"command": "echo late"}))
            await asyncio.wait_for(entered.wait(), timeout=30)
            done, _ = await asyncio.wait({call}, timeout=0.5)
            assert not done  # no error, no answer: the call just waits
            release.set()
            return await asyncio.wait_for(call, timeout=30)

    assert text_of(run(scenario())) == render_observation(0, "late\n")


def test_a_submission_leaves_the_call_unanswered(socket_path, spec_path):
    executor = FakeExecutor(ExecOutcome(0, f"{SUBMIT_SENTINEL}\nthe patch\n", False))
    submitted = asyncio.Event()

    async def scenario():
        async with mcp_session(socket_path, spec_path, executor, on_submit=submitted.set) as client:
            call = asyncio.ensure_future(client.call_tool("bash", {"command": "submit"}))
            await asyncio.wait_for(submitted.wait(), timeout=30)
            done, _ = await asyncio.wait({call}, timeout=0.5)
            assert not done  # the CLI is stopped by the harness, not answered
            call.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await call

    run(scenario())


def test_ask_bridge_sends_the_command_alone_and_returns_the_text_as_it_is(socket_path):
    requests = []

    async def stand_in(reader, writer):
        requests.append(json.loads(await reader.readline()))
        writer.write(json.dumps({"text": "  padded\n\ttext \n"}).encode() + b"\n")
        await writer.drain()
        writer.close()

    cases = [
        ({"command": "ls -l", "timeout": 5}, {"command": "ls -l"}),  # nothing but the command
        ({"command": 5}, {"command": 5}),  # whatever the command is: the bridge judges it
        ({"command": None}, {"command": None}),
        ({"cmd": "ls"}, {}),  # no command: a request without one, for mini's text on that
        ({}, {}),
        (None, {}),
    ]

    async def scenario():
        server = await asyncio.start_unix_server(stand_in, path=str(socket_path))
        try:
            return [await ask_bridge(str(socket_path), arguments) for arguments, _ in cases]
        finally:
            server.close()
            await server.wait_closed()

    assert run(scenario()) == ["  padded\n\ttext \n"] * len(cases)
    assert requests == [request for _, request in cases]


def test_a_bridge_that_is_gone_is_an_mcp_error(socket_path, spec_path):
    async def scenario():
        async with mcp_session(socket_path, spec_path) as client:  # nothing listens on the socket
            with pytest.raises(MCPError):
                await client.call_tool("bash", {"command": "ls"})

    run(scenario())


# --- the tool spec file ------------------------------------------------------------------------


def test_write_tool_spec_writes_minis_bash_tool_and_the_result_size(tmp_path):
    path = tmp_path / "spec.json"
    write_tool_spec(path, PROMPTS)

    spec = json.loads(path.read_text(encoding="utf-8"))
    assert spec == {
        "name": MINI_TOOL["name"],
        "description": MINI_TOOL["description"],
        "inputSchema": MINI_TOOL["parameters"],
        "_meta": {"anthropic/maxResultSizeChars": 500_000},
    }
    # the schema is mini's byte for byte, key order included
    assert json.dumps(spec["inputSchema"]) == json.dumps(MINI_TOOL["parameters"])
    assert MAX_RESULT_SIZE_CHARS == 500_000  # the documented maximum (docs/interfaces.md section 4)


def test_write_tool_spec_replaces_an_earlier_file(tmp_path):
    path = tmp_path / "spec.json"
    path.write_text("x" * 10_000, encoding="utf-8")
    write_tool_spec(path, PROMPTS)
    assert json.loads(path.read_text(encoding="utf-8"))["name"] == "bash"


# --- starting the server -----------------------------------------------------------------------


def start_server(env: dict[str, str]) -> subprocess.CompletedProcess:
    """`python -m coding_eval.mcp_bash` with only `env` set, stdin closed; it must exit by itself."""
    return subprocess.run(
        [sys.executable, "-m", "coding_eval.mcp_bash"],
        env={"PATH": os.environ["PATH"], **env},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.mark.parametrize("value", [None, ""], ids=["unset", "empty"])
def test_a_missing_environment_variable_is_named(tmp_path, spec_path, value):
    # whatever a CLI's config gives the server: a variable set to nothing is as good as absent
    complete = {SOCKET_ENV: str(tmp_path / "s.sock"), TOOL_SPEC_ENV: str(spec_path)}
    for name in complete:
        env = {key: given for key, given in complete.items() if key != name}
        if value is not None:
            env[name] = value
        done = start_server(env)
        assert done.returncode != 0
        assert name in done.stderr
        assert "Traceback" not in done.stderr  # a message, not a stack trace


@pytest.mark.parametrize(
    "content", ["not json", '{"name": "bash"}', '["bash"]'], ids=["not-json", "no-schema", "list"]
)
def test_a_broken_tool_spec_is_named(tmp_path, content):
    path = tmp_path / "broken.json"
    path.write_text(content, encoding="utf-8")
    done = start_server({SOCKET_ENV: str(tmp_path / "s.sock"), TOOL_SPEC_ENV: str(path)})
    assert done.returncode != 0
    assert str(path) in done.stderr
    assert "Traceback" not in done.stderr


def test_a_missing_tool_spec_file_is_named(tmp_path):
    path = tmp_path / "missing.json"
    done = start_server({SOCKET_ENV: str(tmp_path / "s.sock"), TOOL_SPEC_ENV: str(path)})
    assert done.returncode != 0
    assert str(path) in done.stderr
    assert "Traceback" not in done.stderr


def test_the_server_ends_when_its_input_closes(tmp_path, spec_path):
    # a CLI that exits closes the pipe: the server must not linger as an orphan
    done = start_server({SOCKET_ENV: str(tmp_path / "s.sock"), TOOL_SPEC_ENV: str(spec_path)})
    assert done.returncode == 0


async def send_rpc(process, message: dict) -> None:
    process.stdin.write(json.dumps(message).encode() + b"\n")
    await process.stdin.drain()


def test_the_server_ends_when_its_input_closes_with_a_call_in_flight(socket_path, spec_path):
    # After a submission the harness stops the CLI, and its call has never been answered: the
    # server must go with the CLI, not wait for a reply that is not coming. The MCP messages are
    # written by hand so that the exit is the server's own, not the SDK client's kill.
    entered = asyncio.Event()

    async def hold_forever():
        entered.set()
        await asyncio.Event().wait()

    async def scenario():
        bridge = BridgeServer(socket_path, FakeExecutor(), PROMPTS, hold_forever, lambda: None)
        await bridge.start()
        process = None
        try:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "coding_eval.mcp_bash",
                env={
                    "PATH": os.environ["PATH"],
                    SOCKET_ENV: str(socket_path),
                    TOOL_SPEC_ENV: str(spec_path),
                },
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await send_rpc(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {},
                        "clientInfo": {"name": "test", "version": "0"},
                    },
                },
            )
            await asyncio.wait_for(process.stdout.readline(), timeout=30)  # the server's answer
            await send_rpc(process, {"jsonrpc": "2.0", "method": "notifications/initialized"})
            await send_rpc(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "bash", "arguments": {"command": "echo hi"}},
                },
            )
            await asyncio.wait_for(entered.wait(), timeout=30)  # the call is held in the bridge
            process.stdin.close()
            code = await asyncio.wait_for(process.wait(), timeout=30)
            stderr = (await process.stderr.read()).decode()
            await process.stdout.read()
            return code, stderr
        finally:
            if process is not None and process.returncode is None:
                process.kill()
                await process.wait()
            await bridge.stop()

    code, stderr = run(scenario())
    assert code == 0
    assert "Traceback" not in stderr


def test_the_server_imports_neither_mini_nor_the_prompt_renderer():
    # it runs inside the CLI's process tree: mini would create its config directory and load a .env
    script = (
        "import sys, coding_eval.mcp_bash\n"
        "heavy = [m for m in ('minisweagent', 'coding_eval.mini_prompts', 'coding_eval.bridge',"
        " 'harbor') if m in sys.modules]\n"
        "assert not heavy, heavy\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", script], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
