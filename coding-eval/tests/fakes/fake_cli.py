"""A stand-in for Claude Code and Codex in the tests of the episode loop (tests/test_episode.py).

The loop starts it as it starts a CLI: argv and environment from the test's launcher, a working
directory, and a message on stdin, which it reads to the end first (a CLI starts its turn only once
its stdin is closed). What it does then comes from a scenario file: for each process of an episode
(the first launch, then each resume) a list of actions. It prints lines shaped like the recorded
fixtures (tests/fixtures/claude_stream: Claude Code's stream-json with partial messages;
tests/fixtures/codex_stream: Codex's --json events and its session rollout file), and it calls the
bridge's Unix socket once per bash command, as coding_eval.mcp_bash does: one line of JSON out, one
line back. A command the bridge never answers (a submission, a hold, a stop) leaves it waiting, as a
CLI waits for a tool result, until the loop stops it.

It imports nothing from coding_eval: it runs as a separate process, like the CLI it stands in for.

    python -I fake_cli.py <scenario.json> <process number> [--resume <session id>]

Environment:

    FAKE_CLI_DIR               where it records what it was given (process-<n>.json), the replies it
                               got (process-<n>.replies.jsonl) and the pid of a child it made
                               (process-<n>.child.pid)
    CODING_EVAL_BRIDGE_SOCKET  the bridge's socket
    CODEX_HOME                 (Codex) the rollout file is written under its sessions/ directory

The scenario is {"cli": "claude" | "codex", "processes": [[action, ...], ...]}. Each action is an
object with one key:

    init         {"session_id", "tools"?, "model"?}. Claude: the system/init line. Codex: the
                 rollout file (made, or found again by a resume), then thread.started, turn.started.
    call         {"id", "model"?, "commands"?, "stop_reason"?, "usage"?, "rate_limit"?, and the
                  keys below}: one model request.
                 Claude: message_start, an assistant line per content block, message_delta and
                 message_stop (then the rate_limit_event, if any), then each command on the bridge
                 and its tool_result line. With one of these keys the commands go to the bridge
                 first and the rest of the response follows, as the real stream can do (Claude Code
                 runs a tool as soon as its block closes):
                   "delta_delay"  that many seconds of silence before the message_delta;
                   "stream_for"   that many seconds of streaming (a content_block_delta every
                                  0.1 s, the model writing a later tool call) before it;
                   "delta_after"  a file name: the message_delta waits until the file exists.
                 Codex: turn_context (when the model changes), token_usage_record and token_count in
                 the rollout, then each command as an mcp_tool_call item.
                 Both: "send_after" (a file name) keeps the commands back until the file exists, and
                 "give_up_when" (a file name) ends a tool call that has no reply once the file
                 exists, as a CLI's MCP timeout does, with an error result instead.
    calls        {"count", ...a call}: `count` calls; "{n}" in the id, the commands and the file
                 names is the number of the call, from 1.
    rate_limit   {"five_hour"?, "seven_day"?, "five_hour_resets_at"?, "seven_day_resets_at"?}:
                 percentages and UNIX times. Claude: a rate_limit_event. Codex: a token_count.
    result       Claude: the result line, the given fields over those of a successful one (its usage
                 is the sum of the process's calls). Codex: turn.completed, or, with "is_error", an
                 error and turn.failed carrying "message".
    stdout       one line printed as it is;  stdout_lines: several;  partial: text with no newline
    stderr       text written to stderr
    ignore_term  ignore SIGTERM from now on
    spawn_child  {"ignore_term"?}: start a child in the same process group and wait until it runs
    sleep        seconds;  block: wait until killed
    exit         the exit code;  kill: the name of a signal it sends itself

After the last action it exits with 0.

The files named in a scenario are markers in FAKE_CLI_DIR, made by the test (or by its stand-in
executor) when something has happened, so that what the fake does next does not depend on how fast
the machine is.
"""

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

SOCKET_ENV = "CODING_EVAL_BRIDGE_SOCKET"
BASH_TOOL = "mcp__mini__bash"
CLAUDE_MODEL = "claude-opus-5-5"
CODEX_MODEL = "gpt-6.1-sol"
DEFAULT_RESETS = {"five_hour": 1793750400, "seven_day": 1794268800}  # the fixtures' synthetic ones
TIMED_OUT = object()

_print_lock = threading.Lock()


def emit(obj: dict) -> None:
    emit_text(json.dumps(obj))


def emit_text(text: str, newline: bool = True) -> None:
    with _print_lock:
        sys.stdout.write(text + ("\n" if newline else ""))
        sys.stdout.flush()


class Recorder:
    """What this process was given and got, in FAKE_CLI_DIR, for the tests to look at."""

    def __init__(self, directory: Path, number: int) -> None:
        self.prefix = directory / f"process-{number}"

    def write(self, suffix: str, value: object) -> None:
        Path(f"{self.prefix}.{suffix}").write_text(json.dumps(value), encoding="utf-8")

    def append(self, suffix: str, value: object) -> None:
        with open(f"{self.prefix}.{suffix}", "a", encoding="utf-8") as file:
            file.write(json.dumps(value) + "\n")


def marker(name: str) -> Path:
    """A marker file of the scenario (see the module docstring)."""
    return Path(os.environ["FAKE_CLI_DIR"]) / name


def wait_for(path: Path, limit: float = 60.0) -> None:
    """Wait until the marker exists; give up after `limit` seconds, so that a broken test ends."""
    deadline = time.monotonic() + limit
    while not path.exists():
        if time.monotonic() > deadline:
            raise SystemExit(f"fake_cli: the marker {path.name} never came")
        time.sleep(0.002)


def ask_bridge(command: str, give_up: Path | None = None) -> object:
    """One tool call as the MCP server makes it: the reply's text, None (the bridge closed the
    connection), or TIMED_OUT once the marker `give_up` exists with no reply yet."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.connect(os.environ[SOCKET_ENV])
        connection.sendall(json.dumps({"command": command}).encode() + b"\n")
        if give_up is not None:
            connection.settimeout(0.01)
        data = b""
        while not data.endswith(b"\n"):
            try:
                chunk = connection.recv(1 << 16)
            except TimeoutError:  # only with `give_up`
                if give_up is not None and give_up.exists():
                    return TIMED_OUT
                continue
            if not chunk:
                return None
            data += chunk
    return json.loads(data)["text"]


def give_up_marker(spec: dict) -> Path | None:
    return marker(spec["give_up_when"]) if "give_up_when" in spec else None


def numbered(spec: dict, n: int) -> dict:
    """A `calls` entry made into its n-th call."""
    call = {key: value for key, value in spec.items() if key != "count"}
    for key in ("id", "delta_after", "send_after", "give_up_when"):
        if key in spec:
            call[key] = spec[key].replace("{n}", str(n))
    call["commands"] = [c.replace("{n}", str(n)) for c in spec.get("commands", [])]
    return call


class Claude:
    """Claude Code's stream-json, with partial messages (the production argv)."""

    def __init__(self, recorder: Recorder) -> None:
        self.recorder = recorder
        self.session_id: str | None = None
        self.totals = {
            "input_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            "output_tokens": 0,
        }

    def init(self, spec: dict) -> None:
        self.session_id = spec["session_id"]
        emit(
            {
                "type": "system",
                "subtype": "init",
                "cwd": os.getcwd(),
                "session_id": self.session_id,
                "tools": spec.get("tools", [BASH_TOOL]),
                "mcp_servers": [{"name": "mini", "status": "connected", "source": "dynamic"}],
                "model": spec.get("model", CLAUDE_MODEL),
                "permissionMode": "default",
                "apiKeySource": "none",
            }
        )

    def call(self, spec: dict) -> None:
        message_id = spec["id"]
        model = spec.get("model", CLAUDE_MODEL)
        commands = spec.get("commands", [])
        stop_reason = spec.get("stop_reason", "tool_use" if commands else "end_turn")
        usage = {"input_tokens": 2, "cache_creation_input_tokens": 100}
        usage |= {"cache_read_input_tokens": 1000, "output_tokens": 50}
        usage |= spec.get("usage", {})
        for key in self.totals:
            self.totals[key] += usage[key]
        written = usage["cache_creation_input_tokens"]
        split = {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": written}
        inputs = {key: usage[key] for key in self.totals if key != "output_tokens"}
        start_usage = {**inputs, "cache_creation": split, "output_tokens": 1}
        message = {"model": model, "id": message_id, "type": "message", "role": "assistant"}
        self.stream(
            {
                "type": "message_start",
                "message": {**message, "content": [], "stop_reason": None, "usage": start_usage},
            },
            message_id,
        )
        tool_ids = [f"toolu_{message_id}_{k}" for k in range(len(commands))]
        blocks = [{"type": "text", "text": "Working on it."}] if not commands else []
        blocks += [
            {"type": "tool_use", "id": tool_id, "name": BASH_TOOL, "input": {"command": command}}
            for tool_id, command in zip(tool_ids, commands, strict=True)
        ]
        for block in blocks:
            emit(
                {
                    "type": "assistant",
                    "message": {
                        **message,
                        "content": [block],
                        "stop_reason": None,
                        "usage": start_usage,
                    },
                    "session_id": self.session_id,
                    "request_id": f"req_{message_id}",
                }
            )

        def finish() -> None:
            final = {
                **inputs,
                "output_tokens": usage["output_tokens"],
                "output_tokens_details": {"thinking_tokens": 0},
                "iterations": [
                    {
                        **inputs,
                        "output_tokens": usage["output_tokens"],
                        "cache_creation": split,
                        "type": "message",
                    }
                ],
            }
            delta = {"stop_reason": stop_reason, "stop_sequence": None}
            self.stream({"type": "message_delta", "delta": delta, "usage": final}, message_id)
            self.stream({"type": "message_stop"}, message_id)
            if "rate_limit" in spec:
                self.rate_limit(spec["rate_limit"])

        if not any(key in spec for key in ("delta_delay", "stream_for", "delta_after")):
            finish()
            self.run_tools(commands, tool_ids, spec)
            return
        worker = threading.Thread(target=self.run_tools, args=(commands, tool_ids, spec))
        worker.daemon = True
        worker.start()
        if "delta_delay" in spec:
            time.sleep(spec["delta_delay"])
        if "stream_for" in spec:
            self.keep_streaming(message_id, spec["stream_for"])
        if "delta_after" in spec:
            wait_for(marker(spec["delta_after"]))
        finish()
        worker.join()

    def keep_streaming(self, message_id: str, seconds: float) -> None:
        """The response goes on (the model writes a later tool call): a delta every 0.1 s."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            delta = {"type": "input_json_delta", "partial_json": "x"}
            self.stream({"type": "content_block_delta", "index": 1, "delta": delta}, message_id)
            time.sleep(0.1)

    def stream(self, event: dict, message_id: str) -> None:
        emit(
            {
                "type": "stream_event",
                "event": event,
                "session_id": self.session_id,
                "parent_tool_use_id": None,
                "api_message_id": message_id,
            }
        )

    def run_tools(self, commands: list[str], tool_ids: list[str], spec: dict) -> None:
        if commands and "send_after" in spec:
            wait_for(marker(spec["send_after"]))
        for command, tool_id in zip(commands, tool_ids, strict=True):
            reply = ask_bridge(command, give_up_marker(spec))
            if reply is None:
                os._exit(70)  # the bridge went away without a reply
            text = None if reply is TIMED_OUT else reply
            self.recorder.append("replies.jsonl", {"command": command, "text": text})
            if text is None:
                result = {
                    "type": "tool_result",
                    "content": 'MCP server "mini" tool "bash" timed out',
                    "is_error": True,
                    "tool_use_id": tool_id,
                }
            else:
                result = {
                    "tool_use_id": tool_id,
                    "type": "tool_result",
                    "content": [{"type": "text", "text": text}],
                }
            emit(
                {
                    "type": "user",
                    "message": {"role": "user", "content": [result]},
                    "parent_tool_use_id": None,
                    "session_id": self.session_id,
                }
            )

    def rate_limit(self, spec: dict) -> None:
        windows = {
            name: {
                "utilization": spec[name] / 100,
                "resetsAt": spec.get(f"{name}_resets_at", DEFAULT_RESETS[name]),
                "status": "allowed",
            }
            for name in ("five_hour", "seven_day")
            if name in spec
        }
        info = {"status": "allowed", "rateLimitType": "five_hour", "unifiedWindows": windows}
        emit({"type": "rate_limit_event", "rate_limit_info": info, "session_id": self.session_id})

    def result(self, spec: dict) -> None:
        line = {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "terminal_reason": "completed",
            "stop_reason": "end_turn",
            "session_id": self.session_id,
            "usage": dict(self.totals),
            "safety_stops": 0,
        }
        emit(line | spec)


class Codex:
    """Codex's --json stdout, and the session rollout file it writes under CODEX_HOME."""

    def __init__(self, recorder: Recorder, number: int) -> None:
        self.recorder = recorder
        self.turn_id = f"turn-{number}"
        self.thread_id: str | None = None
        self.rollout: Path | None = None
        self.ordinal = 0
        self.model: str | None = None
        self.items = 0
        self.totals = {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0}

    def init(self, spec: dict) -> None:
        self.thread_id = spec["session_id"]
        sessions = Path(os.environ["CODEX_HOME"]) / "sessions"
        found = sorted(sessions.glob(f"**/rollout-*-{self.thread_id}.jsonl"))
        if found:  # a resumed thread goes on in its own file
            self.rollout = found[-1]
            self.ordinal = len(self.rollout.read_text(encoding="utf-8").splitlines())
        else:
            name = f"rollout-2026-11-04T01-00-00-{self.thread_id}.jsonl"
            self.rollout = sessions / "2026" / "11" / "04" / name
            self.rollout.parent.mkdir(parents=True, exist_ok=True)
            self.write("session_meta", {"id": self.thread_id, "session_id": self.thread_id})
        self.write("event_msg", {"type": "task_started", "turn_id": self.turn_id})
        emit({"type": "thread.started", "thread_id": self.thread_id})
        emit({"type": "turn.started"})

    def write(self, kind: str, payload: dict) -> None:
        line = {
            "timestamp": "2026-11-03T16:00:00.000Z",
            "ordinal": self.ordinal,
            "type": kind,
            "payload": payload,
        }
        self.append_line(json.dumps(line))

    def append_line(self, text: str) -> None:
        assert self.rollout is not None, "init comes first"
        with self.rollout.open("a", encoding="utf-8") as file:
            file.write(text + "\n")
        self.ordinal += 1

    def call(self, spec: dict) -> None:
        model = spec.get("model", CODEX_MODEL)
        if model != self.model:
            self.write("turn_context", {"turn_id": self.turn_id, "model": model})
            self.model = model
        usage = {"input_tokens": 4000, "cached_input_tokens": 3000, "output_tokens": 50}
        usage |= spec.get("usage", {})
        for key in self.totals:
            self.totals[key] += usage[key]
        record = {
            "thread_id": self.thread_id,
            "turn_id": self.turn_id,
            "response_id": spec["id"],
            "usage": usage | {"cache_write_input_tokens": 0, "reasoning_output_tokens": 0},
        }
        self.write("token_usage_record", record)
        if "rate_limit" in spec:
            self.rate_limit(spec["rate_limit"])
        commands = spec.get("commands", [])
        if commands and "send_after" in spec:
            wait_for(marker(spec["send_after"]))
        for command in commands:
            item = {
                "id": f"item_{self.items}",
                "type": "mcp_tool_call",
                "server": "mini",
                "tool": "bash",
                "arguments": {"command": command},
                "result": None,
                "error": None,
                "status": "in_progress",
            }
            self.items += 1
            emit({"type": "item.started", "item": item})
            reply = ask_bridge(command, give_up_marker(spec))
            if reply is None:
                os._exit(70)
            text = None if reply is TIMED_OUT else reply
            self.recorder.append("replies.jsonl", {"command": command, "text": text})
            if text is None:
                done = item | {"error": {"message": "timed out awaiting tools/call"}}
                done["status"] = "failed"
            else:
                content = [{"type": "text", "text": text}]
                done = item | {"result": {"content": content, "structured_content": None}}
                done["status"] = "completed"
            emit({"type": "item.completed", "item": done})
        if not commands:
            message = {"id": f"item_{self.items}", "type": "agent_message", "text": "OK"}
            self.items += 1
            emit({"type": "item.completed", "item": message})

    def rate_limit(self, spec: dict) -> None:
        def window(name: str, minutes: int) -> dict | None:
            if name not in spec:
                return None
            resets_at = spec.get(f"{name}_resets_at", DEFAULT_RESETS[name])
            return {"used_percent": spec[name], "window_minutes": minutes, "resets_at": resets_at}

        limits = {
            "limit_id": "codex",
            "primary": window("seven_day", 10080),
            "secondary": window("five_hour", 300),
        }
        self.write("event_msg", {"type": "token_count", "info": None, "rate_limits": limits})

    def result(self, spec: dict) -> None:
        if spec.get("is_error"):
            message = spec.get("message", "stream disconnected before completion: reset")
            emit({"type": "error", "message": message})
            emit({"type": "turn.failed", "error": {"message": message}})
        else:
            usage = self.totals | {"cache_write_input_tokens": 0, "reasoning_output_tokens": 0}
            emit({"type": "turn.completed", "usage": usage})


def spawn_child(spec: dict, recorder: Recorder) -> None:
    """A child in this process group, as an MCP server is; it says when it is ready."""
    ready = Path(f"{recorder.prefix}.child.ready")
    code = "import pathlib, signal, sys, time\n"
    if spec.get("ignore_term"):
        code += "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    code += "pathlib.Path(sys.argv[1]).write_text('ready')\ntime.sleep(3600)\n"
    child = subprocess.Popen(
        [sys.executable, "-I", "-c", code, str(ready)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
    )
    recorder.write("child.pid", child.pid)
    deadline = time.monotonic() + 10
    while not ready.exists() and time.monotonic() < deadline:
        time.sleep(0.01)


def perform(cli: Claude | Codex, action: dict, recorder: Recorder) -> None:
    [(kind, value)] = action.items()
    if kind in ("init", "call", "rate_limit", "result"):
        getattr(cli, kind)(value)
    elif kind == "calls":
        for n in range(1, value["count"] + 1):
            cli.call(numbered(value, n))
    elif kind == "stdout":
        emit_text(value)
    elif kind == "stdout_lines":
        for line in value:
            emit_text(line)
    elif kind == "partial":
        emit_text(value, newline=False)
    elif kind == "stderr":
        sys.stderr.write(value + "\n")
        sys.stderr.flush()
    elif kind == "ignore_term":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    elif kind == "spawn_child":
        spawn_child(value, recorder)
    elif kind == "sleep":
        time.sleep(value)
    elif kind == "block":
        while True:
            time.sleep(3600)
    elif kind == "exit":
        sys.stdout.flush()
        os._exit(value)
    elif kind == "kill":
        sys.stdout.flush()
        os.kill(os.getpid(), getattr(signal, value))
        time.sleep(10)  # the signal arrives first
    else:
        raise SystemExit(f"fake_cli: unknown action {kind!r}")


def main() -> None:
    scenario_path, number = Path(sys.argv[1]), int(sys.argv[2])
    resume = sys.argv[sys.argv.index("--resume") + 1] if "--resume" in sys.argv else None
    stdin = sys.stdin.read()  # to its end: a CLI starts once its stdin is closed
    recorder = Recorder(Path(os.environ["FAKE_CLI_DIR"]), number)
    recorder.write(
        "json",
        {
            "argv": sys.argv[1:],
            "resume": resume,
            "stdin": stdin,
            "pid": os.getpid(),
            "pgid": os.getpgrp(),
            "cwd": os.getcwd(),
        },
    )
    scenario = json.loads(scenario_path.read_text(encoding="utf-8"))
    actions = scenario["processes"][number]
    cli = Claude(recorder) if scenario["cli"] == "claude" else Codex(recorder, number)
    for action in actions:
        perform(cli, action, recorder)
    sys.stdout.flush()


if __name__ == "__main__":
    main()
