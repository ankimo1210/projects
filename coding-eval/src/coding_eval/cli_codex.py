"""The Codex launch: the CODEX_HOME files and the argv and environment of one `codex exec` process.

Codex is started as a "bare model" (docs/interfaces.md section 5 and the 2b recipe in section 8,
X2 to X5). Its own tools and context are switched off in `config.toml` and in a hand-edited model
catalog (`model_catalog_json`), mini-swe-agent's system prompt replaces its instructions
(`model_instructions_file`), and the one MCP server, `mini`, is its only tool. The pieces:

- `codex_config` builds the config.toml of the isolated home, the same for every run of a
  condition. `write_codex_home` writes it into the Codex home directory, with the catalog and the
  system prompt it names. The home also holds the `auth.json` that the login made; this module
  neither reads nor writes it.
- `check_codex_home` finds out whether the home still is what `write_codex_home` wrote. Codex runs
  without a sandbox and without asking (there is no tool but the server's), so these files are all
  that keep it to the one tool, and `codex_launch` checks them at every launch.
- `codex_launch` builds the process: `codex exec --json`, the home as CODEX_HOME, an empty working
  directory and HOME. What belongs to one run (the bridge's socket, the tool spec) cannot be in a
  file that tasks running at the same time share, so the launch hands it to the MCP server in a
  `-c mcp_servers.mini.env=...` override, the form of X5.

Nothing here starts `codex`; the caller runs the returned `CliLaunch`.
"""

import copy
import json
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

from coding_eval.cli_common import (
    MAX_HOLD_SEC,
    MCP_SERVER_ARGS,
    OBSERVATION_TOKEN_LIMIT,
    CliLaunch,
    binary_arg,
    build_env,
    check_process_home,
    check_session_id,
    check_system_prompt_file,
    check_workdir,
    dump_toml,
    mcp_server_env,
    reject_personal_dir,
    require_absolute,
    require_cli,
    toml_value,
    write_system_prompt,
    write_text_atomic,
)
from coding_eval.config import Condition
from coding_eval.mcp_bash import SERVER_NAME

if TYPE_CHECKING:
    from coding_eval.mini_prompts import MiniPrompts

__all__ = [
    "CliLaunch",
    "check_codex_home",
    "codex_config",
    "codex_launch",
    "edit_catalog",
    "write_codex_home",
]

CONFIG_FILE = "config.toml"
CATALOG_FILE = "model_catalog.json"
INSTRUCTIONS_FILE = "system.txt"

# What Codex reads into the model's context from its home directory: the global instructions are
# AGENTS.override.md if it exists, else AGENTS.md. The isolated home has neither.
HOME_INSTRUCTION_FILES = ("AGENTS.md", "AGENTS.override.md")

# The features turned off in the minimal configuration (docs/interfaces.md section 5, "--disable
# shell_tool ほか"; section 8, X2): they take `exec_command`, `write_stdin`, `view_image`, the
# multi-agent tools and the rest of Codex's own tools away.
FEATURES_OFF = (
    "shell_tool",
    "unified_exec",
    "view_image",
    "multi_agent",
    "sleep_tool",
    "goals",
    "apps",
    "plugins",
    "hooks",
    "browser_use",
    "computer_use",
    "skill_search",
    "tool_suggest",
    "image_generation",
)

# The five values of a model's catalog entry that leave `exec`, `apply_patch`, search and the
# multi-agent tools out (R18, docs/interfaces.md section 5, "apply_patch などを外す方法"). No
# setting in config.toml does that.
CATALOG_EDIT: dict[str, Any] = {
    "tool_mode": None,
    "apply_patch_tool_type": None,
    "experimental_supported_tools": [],
    "supports_search_tool": False,
    "multi_agent_version": None,
}

_MISSING = object()


def edit_catalog(catalog: Any, slug: str) -> dict:
    """A copy of a model catalog (`codex debug models`) with the tools of model `slug` taken away.

    The five values of CATALOG_EDIT are set on the entry of the model. Everything else is left as it
    is.
    """
    if not isinstance(catalog, dict) or not isinstance(catalog.get("models"), list):
        raise ValueError("the model catalog has no 'models' list")
    edited = copy.deepcopy(catalog)
    entries = [m for m in edited["models"] if isinstance(m, dict) and m.get("slug") == slug]
    if len(entries) != 1:
        raise ValueError(f"the model catalog has {len(entries)} entries for {slug}, expected one")
    entries[0].update(copy.deepcopy(CATALOG_EDIT))
    return edited


def codex_config(
    cond: Condition, home: Path, python: str | Path, prompts: "MiniPrompts"
) -> dict[str, Any]:
    """The config.toml of the isolated Codex home `home` for `cond`, as the dict TOML would give.

    `write_codex_home` writes it and `check_codex_home` requires it, so that the two cannot differ.
    The configuration (section 5 and the X2 recipe of section 8): the model, and its reasoning
    effort, which the catalog would otherwise set to its own default (low); Codex's tools off; no
    approval before a tool call and no sandbox, as there is no tool but the server's; and the
    server `mini`, `required` so that a server that fails to start ends the run, with a result
    timeout of 8 days (R19; the default is 60 seconds) and a result size limit that lets mini's
    largest observation through (section 7). The catalog and the instructions are files in `home`.
    """
    return {
        "model": cond.model,
        "model_reasoning_effort": cond.effort,
        "model_catalog_json": str(home / CATALOG_FILE),
        "model_instructions_file": str(home / INSTRUCTIONS_FILE),
        "approval_policy": "never",
        "sandbox_mode": "danger-full-access",
        "features": {name: False for name in FEATURES_OFF},
        "skills": {"include_instructions": False, "bundled": {"enabled": False}},
        "mcp_servers": {
            SERVER_NAME: {
                "command": str(python),
                "args": list(MCP_SERVER_ARGS),
                "required": True,
                "tool_timeout_sec": MAX_HOLD_SEC,
                "tools": {prompts.tool_name: {"output_token_limit": OBSERVATION_TOKEN_LIMIT}},
            }
        },
    }


def write_codex_home(
    home: Path,
    cond: Condition,
    python: str | Path,
    *,
    prompts: "MiniPrompts",
    base_catalog: Path,
) -> None:
    """Write config.toml, the hand-edited model catalog and mini's system prompt into `home`.

    `home` is the CODEX_HOME, made if missing; `python` is the interpreter that has coding_eval
    installed, and `base_catalog` a model catalog as `codex debug models` prints it (the one
    fetched live is the one that counts, X1/X2). The system prompt is written to `<home>/system.txt`
    exactly as mini renders it, and config.toml names it as `model_instructions_file`: it lives in
    the home, which every run of the condition shares, and not with the files of one run. The files
    are the same for every run of the condition, so concurrent runs share one home; they are
    replaced atomically. The `auth.json` the login left in `home` is not touched.

    `codex_launch` requires `home` and `python` to be spelled as they are here: config.toml names
    the files of the home by path.
    """
    require_cli(cond, "codex")
    directory = require_absolute(home, "home")
    reject_personal_dir(directory, "home")
    interpreter = require_absolute(python, "python")
    base = require_absolute(base_catalog, "base_catalog")
    try:
        catalog = edit_catalog(json.loads(base.read_text(encoding="utf-8")), cond.model)
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot use the model catalog {base}: {error}") from error
    config_text = dump_toml(codex_config(cond, directory, interpreter, prompts))

    directory.mkdir(parents=True, exist_ok=True)
    write_system_prompt(directory / INSTRUCTIONS_FILE, prompts)
    write_text_atomic(directory / CATALOG_FILE, json.dumps(catalog) + "\n")
    write_text_atomic(directory / CONFIG_FILE, config_text)


def check_codex_home(
    home: Path, cond: Condition, python: str | Path, prompts: "MiniPrompts"
) -> None:
    """Refuse a Codex home that is not the isolated one `write_codex_home` writes for `cond`.

    Raises ValueError that names every difference found, in these four places:

    - config.toml must hold every key of `codex_config` with its value, of the same type. The
      tables `features`, `skills` and `mcp_servers` must be those and nothing more (another server
      or feature is another tool). Codex adds tables of its own to config.toml (`[projects]`), so
      a table that is not part of the configuration is let through; a key that is not a table is
      not, because it could be a setting.
    - model_catalog.json must have exactly one entry for the model, and it must carry the five
      values of CATALOG_EDIT: the unedited catalog gives Codex its own tools back.
    - system.txt, the `model_instructions_file`, must hold mini's system prompt exactly.
    - the home must hold no AGENTS.md or AGENTS.override.md.
    """
    require_cli(cond, "codex")
    directory = require_absolute(home, "home")
    interpreter = require_absolute(python, "python")
    problems = _config_problems(
        directory / CONFIG_FILE, codex_config(cond, directory, interpreter, prompts)
    )
    problems += _catalog_problems(directory / CATALOG_FILE, cond.model)
    try:
        check_system_prompt_file(directory / INSTRUCTIONS_FILE, prompts)
    except ValueError as error:
        problems.append(str(error))
    problems += [
        f"{name} exists in the home: Codex would read it into the model's context"
        for name in HOME_INSTRUCTION_FILES
        if (directory / name).exists()
    ]
    if problems:
        raise ValueError(
            f"the Codex home {directory} is not the one write_codex_home writes for {cond.id}: "
            + "; ".join(problems)
        )


def codex_launch(
    cond: Condition,
    message: str,
    resume_session: str | None,
    workdir: Path,
    home: Path,
    *,
    prompts: "MiniPrompts",
    python: str | Path,
    socket: Path,
    tool_spec: Path,
    process_home: Path | None,
    binary: str | Path = "codex",
) -> CliLaunch:
    """The launch of Codex for `cond`: a new session, or `resume_session` continued.

    `home` is the CODEX_HOME that `write_codex_home` wrote for this condition, and `prompts` and
    `python` are the ones it was given: the home is checked with `check_codex_home` at every
    launch, and a launch is refused (ValueError) when it is not the isolated home. `workdir` is an
    empty directory outside any project (see `check_workdir`). `socket` and `tool_spec` are this
    run's bridge socket and tool spec file. `process_home` is the empty directory that becomes
    HOME, or None to leave HOME as it is (2b's C5). `binary` is the program to run: production
    passes the pinned version's own executable.

    The first message goes to stdin (`codex exec ... -`), because the instruction is too long for
    argv (X3). A resumed session gets its message in argv (`codex exec resume <id> ... <message>`,
    X4); the message then is the short one that tells the model it made no tool call, and stdin
    is empty. Both forms print their events as JSON lines (`--json`), and `--skip-git-repo-check`
    lets Codex run in a directory that is not a repository.

    A launch that would let something of the user's setup reach the model raises ValueError instead.
    """
    require_cli(cond, "codex")
    if not message:
        raise ValueError("message is empty")
    session = None if resume_session is None else check_session_id(resume_session)
    if session is not None and message.startswith("-"):
        raise ValueError("a resume message in argv that starts with '-' would be read as an option")
    directory = require_absolute(home, "home")
    reject_personal_dir(directory, "home")
    interpreter = require_absolute(python, "python")
    program = binary_arg(binary)
    server_env = mcp_server_env(socket, tool_spec)
    check_workdir(workdir, fresh=session is None)
    if process_home is not None:
        check_process_home(process_home)
    check_codex_home(directory, cond, interpreter, prompts)

    override = f"mcp_servers.{SERVER_NAME}.env={toml_value(server_env)}"
    if session is None:
        argv = [program, "exec", "--json", "--skip-git-repo-check", "-c", override, "-"]
        stdin_text = message
    else:
        argv = [program, "exec", "resume", session]
        argv += ["--json", "--skip-git-repo-check", "-c", override, message]
        stdin_text = ""
    env = build_env({"CODEX_HOME": str(directory)}, process_home=process_home)
    return CliLaunch(argv=argv, env=env, cwd=Path(workdir), stdin_text=stdin_text)


def _config_problems(path: Path, expected: dict[str, Any]) -> list[str]:
    """What differs between the config.toml at `path` and the dict `expected`, as lines."""
    try:
        actual = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [f"{path.name} is missing"]
    except (OSError, ValueError) as error:  # tomllib.TOMLDecodeError is a ValueError
        return [f"{path.name} cannot be read: {error}"]
    problems = [
        problem
        for key, wanted in expected.items()
        for problem in _differences(wanted, actual.get(key, _MISSING), key)
    ]
    problems += [
        f"{key} is set, and is not part of the isolated configuration"
        for key, value in actual.items()
        if key not in expected and not isinstance(value, dict)
    ]
    return [f"{path.name}: {problem}" for problem in problems]


def _catalog_problems(path: Path, model: str) -> list[str]:
    """What is wrong with the catalog entry of `model` in the model_catalog.json at `path`."""
    try:
        catalog = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [f"{path.name} is missing"]
    except (OSError, ValueError) as error:
        return [f"{path.name} cannot be read: {error}"]
    models = catalog.get("models") if isinstance(catalog, dict) else None
    if not isinstance(models, list):
        return [f"{path.name} has no 'models' list"]
    entries = [entry for entry in models if isinstance(entry, dict) and entry.get("slug") == model]
    if len(entries) != 1:
        return [f"{path.name} has {len(entries)} entries for {model}, expected one"]
    return [
        f"{path.name} ({model}): {problem}"
        for key, wanted in CATALOG_EDIT.items()
        for problem in _differences(wanted, entries[0].get(key, _MISSING), key)
    ]


def _differences(wanted: Any, actual: Any, path: str) -> list[str]:
    """What differs between `actual` and `wanted`: one line per setting, named by its dotted path."""
    if actual is _MISSING:
        return [f"{path} is missing, expected {wanted!r}"]
    if isinstance(wanted, dict) and isinstance(actual, dict):
        problems = [
            problem
            for key, value in wanted.items()
            for problem in _differences(value, actual.get(key, _MISSING), f"{path}.{key}")
        ]
        problems += [
            f"{path}.{key} is set, and is not part of the isolated configuration"
            for key in actual
            if key not in wanted
        ]
        return problems
    return [] if _same(actual, wanted) else [f"{path} is {actual!r}, expected {wanted!r}"]


def _same(actual: Any, wanted: Any) -> bool:
    """Equal and of the same type: TOML's `false` is not `0`."""
    if isinstance(wanted, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(wanted)
            and all(_same(a, w) for a, w in zip(actual, wanted, strict=True))
        )
    return type(actual) is type(wanted) and actual == wanted
