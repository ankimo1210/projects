"""The Claude Code launches: argv, environment and config files of one `claude -p` process.

Claude Code is started as a "bare model" (docs/interfaces.md section 4 and the 2b recipe in
section 8, `cc.sh`): no built-in tool (`--tools ""`), no MCP server but the one in `--mcp-config`
(`--strict-mcp-config`), mini-swe-agent's system prompt in place of its own, and nothing of the
user's CLAUDE.md, memory, hooks, plugins or skills. That takes three things together:

- a configuration directory of its own (`CLAUDE_CONFIG_DIR`) holding only the isolated
  `settings.json` that `write_claude_settings` writes, and `--setting-sources user` so that no
  project or local settings are read;
- environment variables that switch off the context Claude Code adds around the system prompt;
- an empty working directory, and an empty HOME (docs/interfaces.md section 4, C5).

It runs on the subscription: the OAuth token the caller passes is the only credential in the
environment. Nothing here starts `claude`; the caller runs the returned `CliLaunch`.

There are two launches. `claude_launch` runs the model of an episode; its stream carries the
partial-message events, the only place that holds the final usage and the stop reason of each
request (R42). `claude_quota_probe_launch` is a one-line request to a small model that the runner
starts now and then to read the subscription's quota afresh, because the stream's rate_limit_event
does not come with every request (R44). It is isolated in the same way and has the same environment.
"""

import json
from pathlib import Path
from typing import TYPE_CHECKING

from coding_eval.cli_common import (
    MAX_HOLD_MS,
    MCP_SERVER_ARGS,
    OBSERVATION_TOKEN_LIMIT,
    CliLaunch,
    binary_arg,
    build_env,
    check_process_home,
    check_session_id,
    check_system_prompt_file,
    check_workdir,
    mcp_server_env,
    reject_personal_dir,
    require_absolute,
    require_cli,
    write_text_atomic,
)
from coding_eval.config import Condition
from coding_eval.mcp_bash import SERVER_NAME

if TYPE_CHECKING:
    from coding_eval.mini_prompts import MiniPrompts

__all__ = [
    "CLAUDE_SETTINGS",
    "QUOTA_PROBE_MESSAGE",
    "QUOTA_PROBE_MODEL",
    "SETTINGS_FILE",
    "CliLaunch",
    "claude_launch",
    "claude_quota_probe_launch",
    "write_claude_mcp_config",
    "write_claude_settings",
]

SETTINGS_FILE = "settings.json"

# The quota probe (R44): a small model and a request that costs next to nothing.
QUOTA_PROBE_MODEL = "claude-haiku-5-5"
QUOTA_PROBE_MESSAGE = "Reply with OK."

# The settings of the isolated configuration directory (docs/interfaces.md section 8,
# cc-home/settings.json). switchModelsOnFlag false: a request the safety classifier flags ends with
# an error instead of being run again on another model (R20, C6). The other keys are the ones of
# "文脈を外す設定" that are settings and not variables. fallbackModel is not set (C6).
CLAUDE_SETTINGS = {
    "switchModelsOnFlag": False,
    "includeGitInstructions": False,
    "attribution": {"commit": "", "pr": ""},
    "autoMemoryEnabled": False,
}


def write_claude_settings(config_dir: Path) -> Path:
    """Write the isolated settings.json into `config_dir` (made if missing) and return its path.

    Claude Code reads it as the user settings of that directory. The file is the same for every
    run, so concurrent runs share one `config_dir`; it is replaced atomically.
    """
    directory = require_absolute(config_dir, "config_dir")
    reject_personal_dir(directory, "config_dir")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / SETTINGS_FILE
    write_text_atomic(path, json.dumps(CLAUDE_SETTINGS, indent=2) + "\n")
    return path


def write_claude_mcp_config(path: Path, python: str | Path, socket: Path, tool_spec: Path) -> None:
    """Write the `--mcp-config` file: one stdio server, `mini`, running coding_eval.mcp_bash.

    `python` is the interpreter that has coding_eval installed, `socket` the bridge's Unix socket
    and `tool_spec` the file `coding_eval.mcp_bash.write_tool_spec` wrote; all absolute, because
    the server starts in the empty working directory. The server's `timeout` is the 8-day hold of
    R19: it takes precedence over MCP_TOOL_TIMEOUT (docs/interfaces.md section 4, C4 e/f). The
    directory of `path` is made if missing, as `write_claude_settings` does for its own.
    """
    env = mcp_server_env(socket, tool_spec)
    command = str(require_absolute(python, "python"))
    config = {
        "mcpServers": {
            SERVER_NAME: {
                "type": "stdio",
                "command": command,
                "args": list(MCP_SERVER_ARGS),
                "env": env,
                "timeout": MAX_HOLD_MS,
            }
        }
    }
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(target, json.dumps(config, indent=2) + "\n")


def claude_launch(
    cond: Condition,
    prompts: "MiniPrompts",
    message: str,
    resume_session: str | None,
    workdir: Path,
    config_dir: Path,
    oauth_token: str,
    mcp_config: Path,
    *,
    system_prompt_file: Path,
    process_home: Path | None,
    binary: str | Path = "claude",
) -> CliLaunch:
    """The launch of Claude Code for `cond`: a new session, or `resume_session` continued.

    `message` goes to stdin: the instruction is too long for argv. `workdir` is an empty directory
    outside any project (see `check_workdir`); Claude Code keeps a session under its working
    directory (docs/interfaces.md section 4, `-p` と `--resume`), so a resumed session needs the
    `workdir` it started in. `config_dir` is the caller's isolated configuration directory
    (production: under _data/coding-eval/cli-home/), which must hold the settings.json that
    `write_claude_settings` writes. `oauth_token` comes from `claude setup-token`.
    `mcp_config` is the file `write_claude_mcp_config` wrote (see `_check_mcp_config`) and
    `system_prompt_file` the one `write_system_prompt` wrote. `process_home` is the empty directory
    that becomes HOME, or None to leave HOME as it is (2b's C5, if the CLI cannot run without a
    home). `binary` is the program to run: production passes the pinned version's own executable
    (R21) and DISABLE_AUTOUPDATER keeps it that way.

    `--include-partial-messages` makes the stream carry each request's final usage and stop reason
    in its message_delta events; the assistant lines hold provisional values (R42, section 4).

    A launch that would let something of the user's setup reach the model raises ValueError instead.
    """
    require_cli(cond, "claude")
    if not message:
        raise ValueError("message is empty")
    session = None if resume_session is None else check_session_id(resume_session)
    mcp = require_absolute(mcp_config, "mcp_config")
    _check_mcp_config(mcp)
    program, system_file, env = _isolated_process(
        prompts,
        workdir,
        config_dir,
        oauth_token,
        system_prompt_file,
        process_home,
        binary,
        fresh=session is None,
    )

    # the cc.sh of docs/interfaces.md section 8 in its order, then the per-run options of C1 and C2
    argv = [program, "-p"]
    argv += ["--setting-sources", "user"]  # only the user settings of config_dir
    argv += ["--system-prompt-file", str(system_file)]
    argv += ["--tools", ""]  # no built-in tool
    argv += ["--strict-mcp-config"]  # and no MCP server but the one in mcp_config
    # its one tool is allowed without a prompt: nobody answers one in -p mode
    argv += ["--allowedTools", f"mcp__{SERVER_NAME}__{prompts.tool_name}"]
    argv += ["--output-format", "stream-json", "--verbose"]
    argv += ["--include-partial-messages"]  # R42: the final usage and stop reason of each request
    if session is not None:
        argv += ["--resume", session]
    argv += ["--model", cond.model, "--mcp-config", str(mcp), "--effort", cond.effort]
    return CliLaunch(argv=argv, env=env, cwd=Path(workdir), stdin_text=message)


def claude_quota_probe_launch(
    prompts: "MiniPrompts",
    workdir: Path,
    config_dir: Path,
    oauth_token: str,
    *,
    system_prompt_file: Path,
    process_home: Path | None,
    model: str = QUOTA_PROBE_MODEL,
    binary: str | Path = "claude",
) -> CliLaunch:
    """The launch of a one-line request to a small model, to read the subscription's quota afresh.

    A running Claude process reports the quota itself: its rate_limit_event follows a response
    whenever the rounded utilization, the reset time or the status of a window has changed since the
    last one (R44a). The probe is for when no running process can report, and the runner starts it
    only then (R44a): before the first admission of a night, while a provider hold waits for a reset
    instant that has passed, and before an admission when no Claude process has been alive for 30
    minutes. The runner reads the event from the probe's stream. The request is
    `QUOTA_PROBE_MESSAGE` on stdin, to `model`, in a new session each time.

    The probe is isolated like `claude_launch` and applies the same checks (the settings.json of
    R20, the system prompt file, the configuration directory, HOME and the working directory, which
    must be empty), and its environment is the same, variable for variable. Its argv has no MCP
    server, no tool, no effort and no partial messages: only what a reply needs.
    """
    if not model or model.startswith("-") or model.split() != [model]:
        raise ValueError(f"model {model!r} is empty, has whitespace or starts with '-'")
    program, system_file, env = _isolated_process(
        prompts,
        workdir,
        config_dir,
        oauth_token,
        system_prompt_file,
        process_home,
        binary,
        fresh=True,
    )
    argv = [program, "-p"]
    argv += ["--setting-sources", "user"]
    argv += ["--system-prompt-file", str(system_file)]
    argv += ["--tools", ""]
    argv += ["--strict-mcp-config"]  # with no --mcp-config: no MCP server at all
    argv += ["--output-format", "stream-json", "--verbose"]
    argv += ["--model", model]
    return CliLaunch(argv=argv, env=env, cwd=Path(workdir), stdin_text=QUOTA_PROBE_MESSAGE)


def _isolated_process(
    prompts: "MiniPrompts",
    workdir: Path,
    config_dir: Path,
    oauth_token: str,
    system_prompt_file: Path,
    process_home: Path | None,
    binary: str | Path,
    *,
    fresh: bool,
) -> tuple[str, Path, dict[str, str]]:
    """What the two launches have in common: the checks, and the environment.

    Returns the program to run, the system prompt file and the environment. `fresh` is whether a
    new session starts, which needs an empty working directory.
    """
    token = oauth_token.strip()
    if not token or token.split() != [token]:
        raise ValueError("oauth_token is empty or has whitespace inside")
    directory = require_absolute(config_dir, "config_dir")
    reject_personal_dir(directory, "config_dir")
    system_file = require_absolute(system_prompt_file, "system_prompt_file")
    program = binary_arg(binary)
    check_workdir(workdir, fresh=fresh)
    if process_home is not None:
        check_process_home(process_home)
    _check_isolated_settings(directory)
    check_system_prompt_file(system_file, prompts)

    env = build_env(
        {
            "CLAUDE_CONFIG_DIR": str(directory),
            "CLAUDE_CODE_OAUTH_TOKEN": token,
            # the context Claude Code adds outside the system prompt (section 4, "文脈を外す設定")
            "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
            "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
            "CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS": "1",
            "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
            # the MCP tool is in the first request, not behind ToolSearch
            "ENABLE_TOOL_SEARCH": "false",
            # mini never summarises the conversation; and the binary stays the pinned one
            "DISABLE_AUTO_COMPACT": "1",
            "DISABLE_AUTOUPDATER": "1",
            # a hold lasts up to 8 days (R19): no wall-clock or idle cut-off on a tool call
            "MCP_TOOL_TIMEOUT": str(MAX_HOLD_MS),
            "CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT": "0",
            # a tool result is passed whole (section 4: the default cap is 25,000 tokens)
            "MAX_MCP_OUTPUT_TOKENS": str(OBSERVATION_TOKEN_LIMIT),
        },
        process_home=process_home,
    )
    return program, system_file, env


def _check_isolated_settings(config_dir: Path) -> None:
    """The directory must hold the isolated settings.json, and nothing else in its place."""
    path = config_dir / SETTINGS_FILE
    expected = (
        f"{path} must be the settings.json that write_claude_settings writes; without it Claude "
        "Code may run a flagged request again on another model (switchModelsOnFlag, R20)"
    )
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"{expected}; it is missing") from None
    except (OSError, ValueError) as error:
        raise ValueError(f"{expected}; it cannot be read: {error}") from error
    if found != CLAUDE_SETTINGS:
        raise ValueError(f"{expected}; it holds other settings")


def _check_mcp_config(path: Path) -> None:
    """The MCP config must define the one server `mini`, and let it hold a call for 8 days.

    A stale or probe mcp.json (the 2b recipes write several, with short timeouts) would otherwise
    cut a hold off without a sign: the server's `timeout` takes precedence over MCP_TOOL_TIMEOUT
    (section 4, R19). The command, arguments and environment of the server are the run's own, and
    are not checked here.
    """
    expected = f"mcp_config {path} must be the file that write_claude_mcp_config writes"
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"{expected}; it does not exist") from None
    except (OSError, ValueError) as error:
        raise ValueError(f"{expected}; it cannot be read: {error}") from error
    servers = config.get("mcpServers") if isinstance(config, dict) else None
    if not isinstance(servers, dict) or list(servers) != [SERVER_NAME]:
        found = sorted(servers) if isinstance(servers, dict) else servers
        raise ValueError(
            f"{expected}; it must define exactly one server, {SERVER_NAME!r}, not {found!r}"
        )
    server = servers[SERVER_NAME]
    timeout = server.get("timeout") if isinstance(server, dict) else None
    if isinstance(timeout, bool) or timeout != MAX_HOLD_MS:
        raise ValueError(
            f"{expected}; the timeout of server {SERVER_NAME!r} is {timeout!r}, not {MAX_HOLD_MS} "
            "ms (8 days, R19): a shorter one cuts a held tool call off"
        )
