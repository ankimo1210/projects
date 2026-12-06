"""What the Claude Code launch and the Codex launch have in common.

A measured CLI is started as a "bare model": nothing of the user's own setup reaches it, it runs
with mini-swe-agent's system prompt, and its only tool is the MCP server `coding_eval.mcp_bash`.
This module holds the parts of that which do not depend on the CLI: the record of one launch, the
environment a CLI process gets, the TOML text written for Codex, the checks on the directories a
CLI is pointed at, and an atomic writer for the config files. The facts behind each choice are in
docs/interfaces.md (sections 4, 5 and 7, and the 2b recipes in section 8).

Nothing here starts a process: a launch is built and handed to the code that runs it.
"""

import contextlib
import json
import math
import os
import re
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from coding_eval import mcp_bash
from coding_eval.config import Condition

if TYPE_CHECKING:
    from coding_eval.mini_prompts import MiniPrompts

# Variables a CLI process takes from the environment of the harness; nothing else is inherited. The
# environment of the harness may hold the user's API keys and billing switches (a measured run is
# paid for by the subscription only) and the settings of the Claude Code session it is started from.
# No proxy or CA-bundle variable was set in the environment this was written in; if the network
# needs one, add it here.
INHERITED_ENV = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ")

# The longest the bridge withholds a tool result (R19): until the weekly quota returns, at most 8
# days. Every timeout on the tool path of a CLI must be at least this long.
MAX_HOLD_SEC = 8 * 24 * 3600  # 691,200
MAX_HOLD_MS = MAX_HOLD_SEC * 1000

# A cap on the size of a tool result, in tokens, above that of mini's largest observation: about
# 120,121 characters (docs/interfaces.md section 1.3), so more than one token per character. How a
# CLI counts the tokens of a result is not confirmed, and no 2b step sends one this large. Claude
# Code's default cap is 25,000 tokens and Codex's is 10,000 (sections 4 and 5).
OBSERVATION_TOKEN_LIMIT = 150_000

# How a CLI starts the MCP server: `<python> -I -m coding_eval.mcp_bash`. -I (isolated mode) keeps the
# environment and the working directory of the CLI out of the interpreter.
MCP_SERVER_ARGS = ("-I", "-m", mcp_bash.__name__)

# Files a CLI reads into the model's context from the working directory and every directory above it
# (docs/interfaces.md section 4, "CLAUDE.md を読む場所"; Codex reads AGENTS.md the same way).
INSTRUCTION_FILES = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENTS.override.md")

# The variables that hold a credential, by name: `CliLaunch.redacted()` hides their values. The list
# is explicit because a name that merely contains TOKEN or KEY is not a secret (MAX_MCP_OUTPUT_TOKENS
# is a size, and a log has to show it). The one credential a launch carries is the subscription's
# OAuth token; the API keys are listed so that a launch that was given one by mistake still does
# not print it. A launch builder that puts a credential in `env` under a new name adds it here.
SECRET_ENV_NAMES = frozenset(
    {
        "CLAUDE_CODE_OAUTH_TOKEN",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
    }
)
MASK = "***"


@dataclass(frozen=True, repr=False)
class CliLaunch:
    """What it takes to start one CLI process.

    `env` is the complete environment of the process (the process gets nothing else) and `cwd` its
    working directory. `stdin_text` is written to the process's stdin, which is then closed, also
    when it is empty: a CLI that reads stdin runs only once it sees the end of it.

    `env` holds the credential in clear, because the process needs it there, and so do `asdict` and
    `replace`. A launch is logged through `redacted()` only; `repr` and `str` print that.

    The builders take no parameter for a variant of a launch (the 2b probes with another server,
    another timeout or a debug file): such a variant is made from a built launch with
    `dataclasses.replace`.
    """

    argv: list[str]
    env: dict[str, str]
    cwd: Path
    stdin_text: str

    def redacted(self) -> dict[str, Any]:
        """The launch as plain data (argv, env, cwd, stdin_text) that is safe to log.

        The value of every variable named in SECRET_ENV_NAMES is replaced by `***`, and so is every
        copy of such a value, whether it sits in another variable, in argv, in cwd or in stdin_text.
        Nothing else changes, in particular not the value of a variable that is not a secret.
        """
        secrets = sorted(
            {
                value
                for name, value in self.env.items()
                if name.upper() in SECRET_ENV_NAMES and value
            },
            key=len,
            reverse=True,  # a secret that contains another one goes first
        )

        def scrub(text: str) -> str:
            for secret in secrets:
                text = text.replace(secret, MASK)
            return text

        return {
            "argv": [scrub(arg) for arg in self.argv],
            "env": {
                name: MASK if name.upper() in SECRET_ENV_NAMES else scrub(value)
                for name, value in self.env.items()
            },
            "cwd": scrub(str(self.cwd)),
            "stdin_text": scrub(self.stdin_text),
        }

    def __repr__(self) -> str:
        shown = self.redacted()
        return (
            f"CliLaunch(argv={shown['argv']!r}, env={shown['env']!r}, cwd={shown['cwd']!r}, "
            f"stdin_text={shown['stdin_text']!r})"
        )


def build_env(explicit: Mapping[str, str], *, process_home: Path | None) -> dict[str, str]:
    """The complete environment of a CLI process: the allowlist, HOME, and `explicit`.

    HOME is `process_home`, an empty directory the caller made, so that nothing under the real home
    can be read. With `process_home=None` the real HOME is passed on instead: isolation off, for the
    2b comparison (C5) and for a CLI that turns out not to run without a home. `explicit` wins over
    everything else.
    """
    env = {name: os.environ[name] for name in INHERITED_ENV if name in os.environ}
    if process_home is not None:
        env["HOME"] = str(process_home)
    elif "HOME" in os.environ:
        env["HOME"] = os.environ["HOME"]
    for name, value in explicit.items():
        if not isinstance(name, str) or not isinstance(value, str):  # the value may be a secret
            raise TypeError(f"environment variable {name!r} must be a string")
        env[name] = value
    return env


def mcp_server_env(socket: Path, tool_spec: Path) -> dict[str, str]:
    """The two variables the MCP server needs: the bridge's socket and the tool spec file."""
    return {
        mcp_bash.SOCKET_ENV: str(require_absolute(socket, "socket")),
        mcp_bash.TOOL_SPEC_ENV: str(require_absolute(tool_spec, "tool_spec")),
    }


def require_cli(cond: Condition, cli: str) -> None:
    if cond.cli != cli:
        raise ValueError(f"condition {cond.id!r} runs through {cond.cli}, not {cli}")


def require_absolute(path: str | os.PathLike[str], what: str) -> Path:
    """`path` as a Path. A relative one is refused: a CLI resolves it against its working directory."""
    result = Path(path)
    if not result.is_absolute():
        raise ValueError(
            f"{what} must be an absolute path (a CLI would resolve it against its empty working "
            f"directory), got {str(result)!r}"
        )
    return result


def binary_arg(binary: str | os.PathLike[str]) -> str:
    """The program to run: a bare command name, looked up on PATH, or an absolute path."""
    text = os.fspath(binary)
    if os.sep in text and not os.path.isabs(text):
        raise ValueError(f"binary must be a command name or an absolute path, got {text!r}")
    return text


def check_session_id(value: str) -> str:
    """A session id to resume. One that a CLI could take for an option or for two words is refused."""
    if not isinstance(value, str) or not value or value.startswith("-") or value.split() != [value]:
        raise ValueError(f"session id {value!r} is empty, has whitespace or starts with '-'")
    return value


def check_workdir(workdir: str | os.PathLike[str], *, fresh: bool) -> None:
    """Refuse a working directory from which a CLI would read anything into the model's context.

    It must be an existing directory, empty when a new session starts (`fresh`; a CLI may have
    left files there by the time it is resumed), and neither it nor any directory above it may hold
    a CLAUDE.md or AGENTS.md. docs/interfaces.md section 4 ("作業ディレクトリの置き場所") adds that
    no ancestor may be a git repository or hold .claude/, .codex/ or .agents/; production puts the
    directory under /var/tmp/coding-eval/cwd/, where none of them is. This does not test for those
    directories, because the directory the tests (and /tmp) live in holds some of them.
    """
    work = require_absolute(workdir, "workdir")
    if not work.is_dir():
        raise ValueError(f"workdir {work} is not a directory")
    if fresh and any(work.iterdir()):
        raise ValueError(f"workdir {work} is not empty: a new session starts in an empty directory")
    real = work.resolve()
    for directory in (real, *real.parents):
        for name in INSTRUCTION_FILES:
            if (directory / name).exists():
                raise ValueError(
                    f"{directory / name} exists: a CLI started in {work} would read it into the "
                    "model's context"
                )


def check_process_home(process_home: str | os.PathLike[str]) -> None:
    """The HOME given to a CLI process must be an existing directory, and not the real home."""
    home = require_absolute(process_home, "process_home")
    if not home.is_dir():
        raise ValueError(f"process_home {home} is not a directory (the caller makes it)")
    if home.resolve() == Path.home().resolve():
        raise ValueError(f"process_home {home} is the real home directory: nothing is isolated")


def reject_personal_dir(path: str | os.PathLike[str], what: str) -> None:
    """Refuse the user's own ~/.claude or ~/.codex, or anything inside them, as `path`."""
    resolved = Path(path).resolve()
    home = Path.home().resolve()
    for name in (".claude", ".codex"):
        personal = (home / name).resolve()
        if resolved == personal or personal in resolved.parents:
            raise ValueError(
                f"{what} {path} is inside the personal {name} directory {personal}: the measured "
                "CLI would run with the user's own settings"
            )


def write_system_prompt(path: Path, prompts: "MiniPrompts") -> None:
    """Write mini's system prompt to `path` exactly as rendered, without a newline at the end."""
    write_text_atomic(Path(path), prompts.system)


def check_system_prompt_file(path: str | os.PathLike[str], prompts: "MiniPrompts") -> None:
    """Refuse a system prompt file that does not hold exactly mini's system prompt."""
    file = require_absolute(path, "system prompt file")
    try:
        text = file.read_bytes().decode("utf-8")  # bytes: no newline translation
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"cannot read the system prompt file {file}: {error}") from error
    if text != prompts.system:
        raise ValueError(
            f"the system prompt file {file} does not hold mini's system prompt exactly (no newline "
            "at the end); write it with write_system_prompt"
        )


def write_text_atomic(path: Path, text: str) -> None:
    """Write `text` to `path` (UTF-8, no newline translation) so that a reader sees all or none.

    The config files of a CLI are read by every process that starts in them, while others may be
    writing them. The directory of `path` must exist.
    """
    path = Path(path)
    descriptor, temporary = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as file:
            file.write(text)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)
        raise


# --- TOML --------------------------------------------------------------------------------------
# The standard library reads TOML but does not write it. Codex's config files and `-c` overrides
# take only a few kinds of value, so they are written here instead of with a new dependency, and the
# tests read every text back with tomllib.

_BARE_KEY = re.compile("[A-Za-z0-9_-]+")


def toml_string(value: str) -> str:
    """`value` as a TOML basic string. JSON's string syntax is TOML's, but for DEL, which TOML bans."""
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def toml_key(key: str) -> str:
    if not isinstance(key, str):
        raise TypeError(f"TOML keys must be strings, got {key!r}")
    return key if _BARE_KEY.fullmatch(key) else toml_string(key)


def toml_value(value: Any) -> str:
    """`value` as TOML: a bool, int, float, str, list or tuple, or a mapping (as an inline table)."""
    if isinstance(value, bool):  # before int, which bool is a subclass of
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"cannot write {value!r} as a TOML value")
        return repr(value)
    if isinstance(value, str):
        return toml_string(value)
    if isinstance(value, Mapping):
        return "{" + ", ".join(f"{toml_key(k)} = {toml_value(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list | tuple):
        return "[" + ", ".join(toml_value(item) for item in value) + "]"
    raise TypeError(f"cannot write a {type(value).__name__} as a TOML value")


def dump_toml(table: Mapping[str, Any]) -> str:
    """A TOML document for `table`: its plain keys first, then each nested mapping as a [table]."""
    lines: list[str] = []
    _dump_table(table, (), lines)
    return "\n".join(lines).strip("\n") + "\n" if lines else ""


def _dump_table(table: Mapping[str, Any], path: tuple[str, ...], lines: list[str]) -> None:
    plain = [(key, value) for key, value in table.items() if not isinstance(value, Mapping)]
    nested = [(key, value) for key, value in table.items() if isinstance(value, Mapping)]
    if path and (plain or not nested):  # a table of tables needs no header of its own
        lines += ["", "[" + ".".join(toml_key(key) for key in path) + "]"]
    lines += [f"{toml_key(key)} = {toml_value(value)}" for key, value in plain]
    for key, value in nested:
        _dump_table(value, (*path, key), lines)
