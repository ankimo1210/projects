"""The host-side bridge between the model's bash tool and the task container.

A measured CLI calls one MCP tool, `bash`, served by `coding_eval.mcp_bash` as a subprocess of the
CLI. That server forwards each call, as one line of JSON, to the `BridgeServer` here over a Unix
socket; the bridge runs the command in the task container and answers with the tool result
mini-swe-agent would have shown (`coding_eval.mini_prompts`). The bridge lives in the host-side
Harbor agent process, which is the one that holds the container (`environment.exec`).

Protocol: a connection carries one request, `{"command": str}`, and one reply, `{"text": str}`,
each a line of JSON (at most `MAX_LINE_BYTES` long). A request that asks for no command is a tool
call the model made all the same, and is answered with mini's text for it:

- no `command`, or a request that is not a JSON object: what mini says to a call of the bash tool
  without a command (`render_missing_command_error`);
- a `command` that is not a string, or a line that is not JSON: mini's format-error text
  (`render_format_error`). mini would pass a non-string command on to `Popen`, which raises a
  TypeError that it shows as a command error; the bridge does not reproduce that.

Sequencing:

- Commands run one at a time, in the order they arrive, however many connections ask at once (a
  response may hold several tool calls). mini runs the commands of a response in turn too.
- A reply is held until `before_reply` returns. It is awaited after the command ran, once per
  reply, never by two replies at once, and may take days: that is how a run is paused (quota, night
  window) without the CLI noticing anything but a slow tool. Only replies queue behind a hold; the
  commands of the same response still run.
- When a command submits (`is_submission`, which needs returncode 0 as mini does), the bridge
  calls `on_submit()` and never replies, to that call or to any other: the CLI must not get
  another turn. Calls that arrive later are not run. The connections stay open until the CLI is
  gone or the bridge stops.
- A hook that raises (`before_reply`, `on_submit`) fails closed. A reply would be another model
  call, and so would a closed connection, which the MCP server turns into an error result. So the
  call is parked as a submission's is, with no reply and the connection left open. The exception
  is logged and kept as `failure` (the first one stays), and from then on the bridge runs and
  answers nothing, as after a submission: the harness is to look at `failure` and end the run. An
  error in the bridge itself, or in an executor that breaks its contract, is treated the same way.

What the model is shown is decided by mini and reproduced from the pinned package: the text a
command leaves behind is decoded and its line ends normalized the way mini's `LocalEnvironment` does
(see `normalize_output`), and a command that cannot be run, or outlives the limit, is reported as
mini reports it (`render_command_error`, `render_timeout`).
"""

import asyncio
import contextlib
import json
import logging
import os
import shlex
import signal
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from coding_eval.bridge_protocol import MAX_LINE_BYTES
from coding_eval.mini_prompts import (
    MiniPrompts,
    is_submission,
    render_command_error,
    render_format_error,
    render_missing_command_error,
    render_observation,
    render_timeout,
)

if TYPE_CHECKING:
    from harbor.environments.base import BaseEnvironment

logger = logging.getLogger(__name__)

# The exit status of an exec whose process was killed by SIGKILL, as `timeout -s KILL` is when it
# kills its own group at the limit: 128 plus the signal, which is what Docker reports for a killed
# process. Not yet seen with Docker itself: the Docker test of Task 11 is to confirm it.
_KILLED = 128 + signal.SIGKILL

# Harbor's own limit for `exec`, past the one in the container. It stops only the docker client on
# the host, not the processes in the container, so it must not be what ends a command: it is the
# backstop for an exec that `timeout` could not end.
_HARBOR_BACKSTOP_SEC = 10

# mini's returncode for a command that was killed at the limit, whatever killed it
_TIMEOUT_RETURNCODE = -1

# What runs in the container, as the argument of `bash -c` (see `container_command`).
# `/bin/sh -c "$1"` is mini's `Popen(command, shell=True)`. `2>&1 | cat` is its `stdout=PIPE,
# stderr=STDOUT` and the read of that pipe to its end: a background process that still holds the
# pipe keeps `cat` reading, and so the command running, as it keeps mini's read. The exit status
# is that of the shell, not of `cat`.
_CONTAINER_SCRIPT = '/bin/sh -c "$1" 2>&1 | cat; exit ${PIPESTATUS[0]}'


@dataclass(frozen=True)
class ExecOutcome:
    """What running one command in the task container came to.

    `output` is what the command printed, standard output and standard error in one stream,
    decoded as UTF-8 with undecodable bytes replaced, its line ends as they came: the bridge
    normalizes them. A command that outlived its limit and was killed has `timed_out` True and
    returncode -1 (mini's, whatever signal killed it); `output` is then what it printed first.
    """

    returncode: int
    output: str
    timed_out: bool = False


Executor = Callable[[str], Awaitable[ExecOutcome]]
BeforeReply = Callable[[], Awaitable[None]]
OnSubmit = Callable[[], None]


def normalize_output(text: str) -> str:
    """Python's universal newlines, which mini's `_run` applies to what a command printed.

    `Popen(text=True)` decodes all the bytes (UTF-8, undecodable ones replaced) and then turns CRLF
    and a lone CR into LF. Harbor's `exec` returns text decoded the same way, bytes with errors
    replaced, but leaves the line ends alone (harbor/environments/docker/docker.py,
    `_collect_buffered_output` and `_collect_streamed_output`; the tests run both against mini's
    own `_run`).
    """
    return text.replace("\r\n", "\n").replace("\r", "\n")


def container_command(command: str, timeout_sec: int) -> str:
    """The string Harbor runs in the container, as `bash -c <string>`, for one model command.

    mini runs a command as `/bin/sh -c <command>` in a new process group, reads its merged output
    to the end, and after `timeout_sec` kills the whole group (and keeps the output so far).
    Harbor's `exec` can kill only the docker client, so the container side does it:

        exec timeout -s KILL <timeout_sec> bash -c '<script>' bash '<command>'

    `timeout` makes its own process group, which holds the shell and everything it starts, and at
    the limit kills the group with SIGKILL (itself included: the exec then ends as a killed
    process does, which Docker reports as 137). It watches the nested `bash`, which waits for
    both the shell and `cat`: so a command that exits but leaves a background process holding the
    output is still on the clock, as in mini, where the read blocks until the pipe is closed. The
    command is the script's `$1`, quoted as one word. `exec` leaves no shell of Harbor's own
    around `timeout`.

    Where this differs from mini, as far as is known: a shell that is itself killed by a signal
    ends with 128 plus the signal here and with minus the signal in mini (`kill -9 $$`, or
    `pkill -f` matching the command's own text); a command whose quoted form passes about 128 KiB
    (the limit of one argument) fails to start with E2BIG, as in mini at 128 KiB unquoted, naming
    'docker' where mini's error names '/bin/sh'.

    The wrapper can also be seen by the command. `timeout`, the nested `bash` and `cat` show up in
    `ps`, and the command's text is on the command lines of `timeout` and `bash` as well as of the
    shell, so a `pgrep -f` or `pkill -f` pattern that matches the command's own text matches them
    too (in mini it matches the shell alone), and `pkill -f` then ends the wrapper with the shell.
    """
    return (
        f"exec timeout -s KILL {timeout_sec} bash -c {shlex.quote(_CONTAINER_SCRIPT)} "
        f"bash {shlex.quote(command)}"
    )


class _HarborExecutor:
    """The Executor `harbor_executor` returns; `timeout_sec` is the limit it kills commands at."""

    def __init__(
        self,
        environment: "BaseEnvironment",
        env: Mapping[str, str],
        timeout_sec: int,
        clock: Callable[[], float],
    ) -> None:
        self.timeout_sec = timeout_sec
        self._environment = environment
        self._env = dict(env)
        self._clock = clock
        self._harbor_timeout_sec = timeout_sec + _HARBOR_BACKSTOP_SEC

    async def __call__(self, command: str) -> ExecOutcome:
        started = self._clock()
        try:
            result = await self._environment.exec(
                container_command(command, self.timeout_sec),
                cwd=None,
                env=dict(self._env),
                timeout_sec=self._harbor_timeout_sec,
                user=None,
            )
        except RuntimeError as error:
            # Harbor 0.25.0 (docker.py `_collect_*_output`); pinned by a test
            if str(error) == f"Command timed out after {self._harbor_timeout_sec} seconds":
                return ExecOutcome(_TIMEOUT_RETURNCODE, "", True)
            raise
        output = result.stdout or ""
        if result.return_code == _KILLED and self._clock() - started >= self.timeout_sec:
            return ExecOutcome(_TIMEOUT_RETURNCODE, output, True)
        return ExecOutcome(result.return_code, output, False)


def harbor_executor(
    environment: "BaseEnvironment",
    env: Mapping[str, str],
    timeout_sec: int,
    *,
    clock: Callable[[], float] = time.monotonic,
) -> Executor:
    """An Executor that runs each command in the task container through `environment.exec`.

    It reproduces mini's `LocalEnvironment` (docs/interfaces.md section 1.4): the same shell
    (`/bin/sh -c`), output (stdout and stderr merged), environment variables (`env`, mini's
    `PAGER=cat` and the rest, over the container's own), working directory and user (the container
    exec's defaults, as for mini, which runs inside the container), and limit (`timeout_sec`, with
    a kill of the whole process group; see `container_command`). Verified without Docker against
    mini itself in the tests; the Docker test of Task 11 runs it for real.

    A command that outlived the limit is told apart from one that merely exited with status 137
    (or was killed by something else): `timeout` ends with 137 either way, so it counts as a
    timeout only if the exec also lasted the whole limit. A command that makes `exec` itself run
    out of Harbor's limit counts as one too, though its partial output is lost then.

    The limit must be mini's own (`MiniPrompts.command_timeout_sec`): the result of a timeout
    tells the model that number. `BridgeServer` checks it, through the executor's `timeout_sec`.
    """
    return _HarborExecutor(environment, env, timeout_sec, clock)


@dataclass(frozen=True)
class _Refusal:
    """A request that asks for no command, and the text it is answered with."""

    text: str


class BridgeServer:
    """Serves the bash tool's calls on a Unix socket, answering as mini-swe-agent would.

    `executor` runs a command in the task container; `prompts` are the mini settings the executor
    was built from: an executor that says what limit it kills commands at (`timeout_sec`, as
    `harbor_executor`'s does) must say mini's, `prompts.command_timeout_sec`, which the result of a
    timeout tells the model, or the bridge refuses it (ValueError). `before_reply` is awaited
    before each reply, and `on_submit` is called once the model has submitted: see the module
    docstring for the sequencing. `start` and `stop` open and close the socket (`stop` also ends
    every open connection, including held and unanswered ones, and removes the socket file). The
    path must be short enough for a socket address (108 bytes).

    `tool_calls` counts the calls served, commands and malformed calls alike but not the calls that
    arrived after a submission or a failure. `submitted` is True once the model has submitted.
    `failure` is None until a hook raises (or the bridge itself fails), then the first exception:
    from then on nothing is run or answered, and the harness is to end the run.
    """

    def __init__(
        self,
        socket_path: Path | str,
        executor: Executor,
        prompts: MiniPrompts,
        before_reply: BeforeReply,
        on_submit: OnSubmit,
    ) -> None:
        limit = getattr(executor, "timeout_sec", None)  # an executor may say what it times out at
        if limit is not None and limit != prompts.command_timeout_sec:
            raise ValueError(
                f"the executor kills commands after {limit} seconds, but the result of a timeout "
                f"tells the model {prompts.command_timeout_sec} (mini's limit)"
            )
        self.socket_path = Path(socket_path)
        self.prompts = prompts
        self.tool_calls = 0
        self.submitted = False
        self.failure: BaseException | None = None
        self._executor = executor
        self._before_reply = before_reply
        self._on_submit = on_submit
        self._server: asyncio.Server | None = None
        self._connections: set[asyncio.Task[None]] = set()
        self._run_lock = asyncio.Lock()
        self._reply_lock = asyncio.Lock()

    async def start(self) -> None:
        """Listen on the socket. A socket file left by a crashed run is replaced."""
        if self._server is not None:
            raise RuntimeError("the bridge is already started")
        server = await asyncio.start_unix_server(
            self._serve, path=str(self.socket_path), limit=MAX_LINE_BYTES
        )
        try:
            os.chmod(self.socket_path, 0o600)
        except BaseException:
            server.close()
            raise
        self._server = server

    async def stop(self) -> None:
        """Stop listening, end every connection (answered or not) and remove the socket file."""
        server, self._server = self._server, None
        if server is None:
            return
        server.close()
        connections = list(self._connections)
        for connection in connections:
            connection.cancel()
        await asyncio.gather(*connections, return_exceptions=True)
        await server.wait_closed()
        self.socket_path.unlink(missing_ok=True)

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One connection: read the request, and send the reply unless there is to be none."""
        connection = asyncio.current_task()
        assert connection is not None
        self._connections.add(connection)
        try:
            line = await reader.readline()
            if not line:
                return  # the client closed the connection without asking anything
            try:
                text = await self._answer(_request_of(line))
            except Exception as error:  # a bug here, or an executor that breaks its contract
                self._fail("the bridge", error)
                text = None
            if text is None:
                # No reply is ever to be sent (the model has submitted, or something failed): the
                # CLI is not answered, so it makes no further model call and waits here until it
                # is stopped. The connection stays open until then.
                await reader.read()
                return
            writer.write(json.dumps({"text": text}).encode() + b"\n")
            await writer.drain()
        except ConnectionError:
            pass  # the client went away; there is nobody to reply to
        finally:
            self._connections.discard(connection)
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    @property
    def _ended(self) -> bool:
        """Whether nothing is to be run or answered any more: the model has submitted, or it failed."""
        return self.submitted or self.failure is not None

    def _fail(self, source: str, error: Exception) -> None:
        """Something raised: log it, keep the first such error, and answer nothing more."""
        if self.failure is None:
            self.failure = error
        logger.error(
            "%s raised %r: the bridge runs and answers nothing more", source, error, exc_info=error
        )

    async def _answer(self, request: str | _Refusal) -> str | None:
        """The text to reply with, or None when no reply is ever to be sent (see the docstring)."""
        async with self._run_lock:
            if self._ended:
                return None
            self.tool_calls += 1
            if isinstance(request, _Refusal):
                text = request.text
            else:
                text, submits = await self._run(request)
                if submits:
                    self.submitted = True
                    try:
                        self._on_submit()
                    except Exception as error:
                        self._fail("on_submit", error)
                    return None
        async with self._reply_lock:
            if self._ended:
                return None
            try:
                await self._before_reply()
            except Exception as error:
                self._fail("before_reply", error)
                return None
        return None if self._ended else text

    async def _run(self, command: str) -> tuple[str, bool]:
        """Run the command; return the tool result for it and whether it submitted."""
        try:
            outcome = await self._executor(command)
        except Exception as error:  # as mini: a command that could not be run is a result
            return render_command_error(str(error)), False
        output = normalize_output(outcome.output)
        if outcome.timed_out:
            return render_timeout(command, output), False
        text = render_observation(outcome.returncode, output)
        return text, is_submission(output, outcome.returncode)


def _request_of(line: bytes) -> str | _Refusal:
    """The command a request line asks for, or the answer to a line that asks for none.

    mini treats arguments that are not an object like an object without `command`. It would pass
    a `command` that is not a string on to `Popen`, which raises a TypeError that mini shows as a
    command error (environments/local.py:24-43); the bridge answers it with the format error.
    """
    try:
        request = json.loads(line)
    except ValueError:  # not JSON, or not text (json.JSONDecodeError and UnicodeDecodeError)
        return _Refusal(render_format_error(hit_output_limit=False))
    if not isinstance(request, dict) or "command" not in request:
        return _Refusal(render_missing_command_error())
    command = request["command"]
    if not isinstance(command, str):
        return _Refusal(render_format_error(hit_output_limit=False))
    return command
