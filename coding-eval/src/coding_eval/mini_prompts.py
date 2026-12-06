"""mini-swe-agent's prompts, bash tool and observation format, rendered from the pinned package.

Each measured CLI runs as a "bare model": it gets mini-swe-agent's system prompt and instance
prompt, one MCP tool shaped exactly like mini's bash tool, and every tool result rendered the way
mini renders it. This module is that rendering layer.

Nothing is copied from mini. The templates come from its bundled config/mini.yaml (read with
importlib.resources), the tool from `BASH_TOOL`, and the command settings from
`LocalEnvironmentConfig`, all of the installed version, which pyproject.toml pins. Templates are
rendered with the Jinja2 settings mini uses. The few literals that mini keeps inline, and does not
export, are named below with the place they mirror; the tests compare every output with mini's own
code. External facts: docs/interfaces.md section 1.
"""

import copy
import functools
import os
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.resources import files
from types import SimpleNamespace
from typing import Any

import yaml
from jinja2 import StrictUndefined, Template

from coding_eval.config import RunSettings

# Importing minisweagent creates its global config directory and loads a .env from it. Keep both in
# the project's state directory (<data_root>/state/mini-swe-agent, under the default data_root,
# since this runs before any run.toml is read) rather than in ~/.config. A setting made before
# this import (the tests' temporary directory) wins, unless it is empty: mini itself takes an empty
# MSWEA_GLOBAL_CONFIG_DIR as unset and would fall back to ~/.config, so an empty value is replaced
# by the state directory too. This must run before the first import of minisweagent anywhere in
# coding_eval.
if not os.environ.get("MSWEA_GLOBAL_CONFIG_DIR"):
    os.environ["MSWEA_GLOBAL_CONFIG_DIR"] = str(RunSettings.data_root / "state" / "mini-swe-agent")
os.environ.setdefault("MSWEA_SILENT_STARTUP", "1")

import minisweagent
from minisweagent.environments.local import LocalEnvironmentConfig
from minisweagent.exceptions import FormatError
from minisweagent.models.utils.actions_toolcall import BASH_TOOL, parse_toolcall_actions

# Literals that mini keeps inline and does not export. Each comment names the place in the
# installed minisweagent package that holds the original.
# environments/local.py:48
SUBMIT_SENTINEL = "COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"
# models/utils/actions_toolcall.py:45
_NO_TOOL_CALL_ERROR = (
    "No tool calls found in the response. Every response MUST include at least one tool call."
)
# environments/local.py:38-39: what LocalEnvironment.execute reports for a command that raised
_COMMAND_ERROR_RETURNCODE = -1
_COMMAND_ERROR_PREFIX = "An error occurred while executing the command: "


@dataclass(frozen=True)
class MiniPrompts:
    """What the CLIs are given, as mini-swe-agent defines it. `load_mini_prompts` builds it."""

    version: str  # the installed mini-swe-agent
    system: str  # the system prompt, rendered
    tool_name: str  # mini's bash tool (a CLI adds its own prefix to the name of an MCP tool)
    tool_description: str
    tool_parameters: dict[str, Any]  # the argument schema, key order as in mini
    env: dict[str, str]  # variables mini adds to the environment of every command
    command_timeout_sec: int  # mini kills a command that runs longer
    submit_sentinel: str  # a successful command whose output starts with this line submits


@dataclass(frozen=True)
class _MiniConfig:
    """The parts of mini's bundled config this module uses."""

    system_template: str
    instance_template: str
    observation_template: str
    format_error_template: str
    env: dict[str, str]
    command_timeout_sec: int


@functools.cache
def _mini() -> _MiniConfig:
    """The bundled mini.yaml (what `mini -c mini` loads), read from the installed package."""
    text = (files("minisweagent") / "config" / "mini.yaml").read_text(encoding="utf-8")
    config = yaml.safe_load(text)
    # mini builds its LocalEnvironment from this section; the config class holds the defaults
    environment = LocalEnvironmentConfig(**config.get("environment", {}))
    return _MiniConfig(
        system_template=config["agent"]["system_template"],
        instance_template=config["agent"]["instance_template"],
        observation_template=config["model"]["observation_template"],
        format_error_template=config["model"]["format_error_template"],
        env=dict(environment.env),
        command_timeout_sec=environment.timeout,
    )


@functools.cache
def _compile(source: str) -> Template:
    # the Jinja2 settings mini renders every template with (agents/default.py:67)
    return Template(source, undefined=StrictUndefined)


def _render(source: str, **variables: Any) -> str:
    return _compile(source).render(**variables)


def load_mini_prompts(template_vars: Mapping[str, str]) -> MiniPrompts:
    """The system prompt, bash tool and command settings of the installed mini-swe-agent.

    `template_vars` are the values mini takes from the machine it runs on, `platform.uname()`:
    system, release, version and machine. The callers pass the task container's values.
    """
    mini = _mini()
    function = BASH_TOOL["function"]
    return MiniPrompts(
        version=minisweagent.__version__,
        system=_render(mini.system_template, **template_vars),
        tool_name=function["name"],
        tool_description=function["description"],
        tool_parameters=copy.deepcopy(function["parameters"]),
        env=dict(mini.env),
        command_timeout_sec=mini.command_timeout_sec,
        submit_sentinel=SUBMIT_SENTINEL,
    )


def render_instance(task: str, template_vars: Mapping[str, str]) -> str:
    """The first user message: mini's instance template with the task and the uname values.

    The task goes in unchanged, so one that ends with a newline leaves extra blank lines before the
    next paragraph, exactly as in mini (docs/interfaces.md section 1.3).
    """
    return _render(_mini().instance_template, **{**template_vars, "task": task})


def render_observation(returncode: int, output: str, exception_info: str | None = None) -> str:
    """The tool result for one finished command, as mini renders it.

    The template shows the output whole below 10,000 characters and, from 10,000 on, only its first
    and last 5,000 with a warning. `exception_info` is shown only when it is not empty.
    """
    result = {"output": output, "returncode": returncode, "exception_info": exception_info or ""}
    return _render(_mini().observation_template, output=result)


def render_timeout(command: str, output: str) -> str:
    """The tool result for a command that ran past `command_timeout_sec` and was killed.

    mini 2.4.6 has no template for this: a timeout is an ordinary observation with returncode -1
    and the exception text in `exception_info` (environments/local.py:28-43, 84-91). `output` is
    what the command printed before it was killed.
    """
    timed_out = subprocess.TimeoutExpired(command, _mini().command_timeout_sec)
    return render_command_error(str(timed_out), output)


def render_command_error(error: str, output: str = "") -> str:
    """The tool result for a command that raised an exception instead of finishing.

    `error` is the text of the exception. mini reports returncode -1 and the text behind a fixed
    prefix in `exception_info` (environments/local.py:28-43); a timeout is one such exception,
    see `render_timeout`. `output` is what the command printed before it failed, if the exception
    carried any.
    """
    return render_observation(_COMMAND_ERROR_RETURNCODE, output, f"{_COMMAND_ERROR_PREFIX}{error}")


def render_format_error(hit_output_limit: bool) -> str:
    """The user message that follows a response with no tool call.

    `hit_output_limit` is True when the response was cut off by the output-token limit. The template
    then asks for a shorter answer instead of repeating how to call the tool.
    """
    # the variables mini passes (models/utils/actions_toolcall.py:44-48); finish_reason is always
    # the API's, "stop" for a response that ended normally and "length" for one that was cut off
    return _render(
        _mini().format_error_template,
        error=_NO_TOOL_CALL_ERROR,
        actions=[],
        has_tool_calls=False,
        finish_reason="length" if hit_output_limit else "stop",
    )


def render_missing_command_error() -> str:
    """The user message that follows a call of the bash tool without a `command` argument.

    The text is made by mini's own parser, run on a call of `bash` with empty arguments
    (models/utils/actions_toolcall.py:63-72): the error sentence and the template are mini's, and
    nothing of them is copied here. mini hands the API's finish_reason to the template as well;
    "tool_calls" is what a response with a tool call has, and any value but "length" gives this
    text.
    """
    call = SimpleNamespace(
        id="call", function=SimpleNamespace(name=BASH_TOOL["function"]["name"], arguments="{}")
    )
    try:
        parse_toolcall_actions(
            [call],
            format_error_template=_mini().format_error_template,
            template_kwargs={"finish_reason": "tool_calls"},
        )
    except FormatError as error:
        return error.messages[0]["content"]
    raise RuntimeError("mini accepted a call of bash without a command")


def is_submission(output: str, returncode: int = 0) -> bool:
    """Whether a command result submits the task, as `LocalEnvironment._check_finished` decides.

    The first line of the output, after leading whitespace, must be the sentinel once stripped, and
    the command must have succeeded (environments/local.py:45-56). Pass the command's returncode:
    the default, 0, leaves only the output to judge.
    """
    lines = output.lstrip().splitlines(keepends=True)
    return bool(lines) and lines[0].strip() == SUBMIT_SENTINEL and returncode == 0
