"""The MCP server a measured CLI talks to: one tool, `bash`, forwarded to the bridge.

Claude Code and Codex are each started as a "bare model" with this server as their only tool. The
CLI runs it as a subprocess (`python -m coding_eval.mcp_bash`) and speaks MCP to it over stdio. The
server does no work of its own: every call is passed, as one line of JSON, to the
`coding_eval.bridge.BridgeServer` in the host-side harness process on a Unix socket, and the text
that comes back is the call's result (docs/interfaces.md section 2). The harness runs the command
in the task container and renders the result the way mini-swe-agent does; this server never
sees mini, which is why it must not import `minisweagent` or `coding_eval.mini_prompts`: it runs in
the CLI's process tree, and mini would create its config directory and read a .env on import.

The tool the server exposes is read from a JSON file, so that its name, description and argument
schema are mini's bash tool exactly as `load_mini_prompts` gives them, and so that this module need
not know them. The file is the tool as MCP puts it on the wire (`name`, `description`,
`inputSchema` and the client metadata `_meta`) and is written by `write_tool_spec`.

Environment of the server process:

    CODING_EVAL_BRIDGE_SOCKET   path of the bridge's Unix socket
    CODING_EVAL_TOOL_SPEC       path of the tool spec file
"""

import asyncio
import contextlib
import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

import mcp.types as types
from mcp import MCPError, stdio_server
from mcp.server import Server, ServerRequestContext

from coding_eval import __version__
from coding_eval.bridge_protocol import MAX_LINE_BYTES

if TYPE_CHECKING:
    from coding_eval.mini_prompts import MiniPrompts

SOCKET_ENV = "CODING_EVAL_BRIDGE_SOCKET"
TOOL_SPEC_ENV = "CODING_EVAL_TOOL_SPEC"

# The name the CLIs show for the tool's server: mcp__mini__bash in Claude Code, mcp__mini.bash in
# Codex, so the model sees the tool under mini's own name, `bash`, behind a prefix.
SERVER_NAME = "mini"

# Claude Code saves a tool result of more than 50,000 characters to a file and hands the model its
# path instead, unless the tool raises that limit in its metadata; 500,000 is the most it takes.
# mini's observation can reach about 120,000 characters (docs/interfaces.md sections 4 and 7). The
# metadata belongs to the client: the model is not shown it.
MAX_RESULT_SIZE_KEY = "anthropic/maxResultSizeChars"
MAX_RESULT_SIZE_CHARS = 500_000


def write_tool_spec(path: Path, prompts: "MiniPrompts") -> None:
    """Write the tool spec file: mini's bash tool, and the result size limit for Claude Code."""
    spec = {
        "name": prompts.tool_name,
        "description": prompts.tool_description,
        "inputSchema": prompts.tool_parameters,
        "_meta": {MAX_RESULT_SIZE_KEY: MAX_RESULT_SIZE_CHARS},
    }
    path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")


def read_tool_spec(path: Path) -> types.Tool:
    """The tool a spec file describes. A file that is missing or not a tool ends the process."""
    try:
        return types.Tool.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except ValueError as error:  # not JSON, or not a tool (pydantic's errors are ValueErrors)
        raise SystemExit(f"{TOOL_SPEC_ENV}: {path} is not a tool spec: {error}") from error
    except OSError as error:
        raise SystemExit(f"{TOOL_SPEC_ENV}: cannot read {path}: {error}") from error


def build_server(socket_path: str, tool: types.Tool) -> Server[Any]:
    """An MCP server with exactly one tool, `tool`, whose calls go to the bridge on `socket_path`."""

    async def on_list_tools(
        ctx: ServerRequestContext[Any], params: types.PaginatedRequestParams | None
    ) -> types.ListToolsResult:
        return types.ListToolsResult(tools=[tool])

    async def on_call_tool(
        ctx: ServerRequestContext[Any], params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        # the SDK does not check the name or the arguments against the tool
        if params.name != tool.name:
            raise MCPError(types.INVALID_PARAMS, f"Unknown tool: {params.name}")
        text = await ask_bridge(socket_path, params.arguments)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=text)], is_error=False
        )

    return Server(
        SERVER_NAME, version=__version__, on_list_tools=on_list_tools, on_call_tool=on_call_tool
    )


async def ask_bridge(socket_path: str, arguments: Mapping[str, Any] | None) -> str:
    """Send one call to the bridge and wait for its reply, however long the bridge holds it.

    The request carries the call's `command`, whatever it is, and nothing else; a call without one
    is a request without one. It is the bridge that knows what mini says to a call like that.
    """
    request = {"command": arguments["command"]} if arguments and "command" in arguments else {}
    reader, writer = await asyncio.open_unix_connection(socket_path, limit=MAX_LINE_BYTES)
    try:
        writer.write(json.dumps(request).encode() + b"\n")
        await writer.drain()
        line = await reader.readline()
    finally:
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
    if not line:
        raise ConnectionError(f"the bridge at {socket_path} closed the connection without a reply")
    return json.loads(line)["text"]


def _required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"{name} is not set: the server needs it to find the bridge and the tool")
    return value


async def _serve(server: Server[Any]) -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    """Serve the bash tool over stdio until the CLI that started the server closes the pipe."""
    socket_path = _required_env(SOCKET_ENV)
    tool = read_tool_spec(Path(_required_env(TOOL_SPEC_ENV)))
    asyncio.run(_serve(build_server(socket_path, tool)))


if __name__ == "__main__":
    main()
