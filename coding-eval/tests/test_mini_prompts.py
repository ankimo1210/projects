"""Tests for the mini-swe-agent rendering layer (coding_eval.mini_prompts).

Every expected value comes from mini-swe-agent's own code at the pinned version, not from a string
typed here: its bundled config loaded the way `mini -c mini` loads it, `DefaultAgent.run` for the
two prompts, the model's `format_observation_messages` for observations, `parse_toolcall_actions`
for format errors, and `LocalEnvironment` for command timeouts and the submission check. The only
typed values are inputs, plus the numbers docs/interfaces.md recorded from the Task 2a probe, which
are pinned in one test of their own.
"""

import dataclasses
import hashlib
import importlib.metadata
import json
import os
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path
from types import SimpleNamespace

import minisweagent
import pytest
from coding_eval.mini_prompts import (
    MiniPrompts,
    is_submission,
    load_mini_prompts,
    render_command_error,
    render_format_error,
    render_instance,
    render_missing_command_error,
    render_observation,
    render_timeout,
)
from jinja2 import UndefinedError
from minisweagent.agents.default import DefaultAgent
from minisweagent.config import builtin_config_dir, get_config_from_spec
from minisweagent.environments import local as mini_local
from minisweagent.environments.local import LocalEnvironment
from minisweagent.exceptions import FormatError, Submitted
from minisweagent.models.test_models import DeterministicToolcallModel
from minisweagent.models.utils import actions_toolcall_response as mini_responses
from minisweagent.models.utils.actions_toolcall import BASH_TOOL, parse_toolcall_actions

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"

# The five values the Task 2a probe used (docs/interfaces.md section 1.3).
LINUX = {
    "system": "Linux",
    "release": "6.18.33.2-microsoft-standard-WSL2",
    "version": "#1 SMP PREEMPT_DYNAMIC Thu Jun 18 21:54:43 UTC 2026",
    "machine": "x86_64",
}
# The instance template has a branch for macOS.
DARWIN = {
    "system": "Darwin",
    "release": "24.6.0",
    "version": "Darwin Kernel Version 24.6.0: Mon Jul 14 11:28:30 PDT 2025",
    "machine": "arm64",
}

# --- mini's own code, as the reference -----------------------------------------------------

# The config as `mini -c mini` loads it.
MINI_CONFIG = get_config_from_spec(builtin_config_dir / "mini.yaml")
OBSERVATION_TEMPLATE = MINI_CONFIG["model"]["observation_template"]
FORMAT_ERROR_TEMPLATE = MINI_CONFIG["model"]["format_error_template"]
ACTION = {"command": "unused", "tool_call_id": "call_1"}


class StopAfterPrompts(DeterministicToolcallModel):
    """mini's scripted test model, told to end the run at its first query.

    The agent has then rendered the two prompts and nothing else.
    """

    def query(self, messages, **kwargs):
        raise Submitted({"role": "exit", "content": "", "extra": {"exit_status": "x"}})


def mini_agent() -> DefaultAgent:
    """A DefaultAgent built from the bundled config, the way `mini -c mini` builds it."""
    model = StopAfterPrompts(outputs=[], observation_template=OBSERVATION_TEMPLATE)
    return DefaultAgent(
        model, LocalEnvironment(**MINI_CONFIG["environment"]), **MINI_CONFIG["agent"]
    )


def mini_prompts(task: str, uname: dict[str, str]) -> tuple[str, str]:
    """(system, instance) as `DefaultAgent.run` renders them for this task and uname values."""
    agent = mini_agent()
    agent.run(task, **uname)
    return agent.messages[0]["content"], agent.messages[1]["content"]


def mini_observation(output: dict) -> str:
    """The text of the tool message mini builds for one command result (`execute_actions`)."""
    agent = mini_agent()
    message = {"extra": {"actions": [ACTION]}}
    (observation,) = agent.model.format_observation_messages(
        message, [output], agent.get_template_vars()
    )
    return observation["content"]


def mini_observation_responses(output: dict) -> str:
    """The same, through mini's Responses API code path (used for GPT models)."""
    (observation,) = mini_responses.format_toolcall_observation_messages(
        actions=[ACTION],
        outputs=[output],
        observation_template=OBSERVATION_TEMPLATE,
        template_vars=mini_agent().get_template_vars(),
    )
    return observation["output"]


def mini_format_error(finish_reason: str) -> str:
    """The user message mini adds when a response has no tool call (chat completions)."""
    with pytest.raises(FormatError) as raised:
        parse_toolcall_actions(
            [],
            format_error_template=FORMAT_ERROR_TEMPLATE,
            template_kwargs={"finish_reason": finish_reason},
        )
    return raised.value.messages[0]["content"]


def mini_format_error_responses(response: dict) -> str:
    """The same, through mini's Responses API code path."""
    with pytest.raises(FormatError) as raised:
        mini_responses.parse_toolcall_actions_response(
            [],
            format_error_template=FORMAT_ERROR_TEMPLATE,
            template_kwargs={
                "finish_reason": mini_responses.finish_reason_from_responses_api(response)
            },
        )
    return raised.value.messages[0]["content"][0]["text"]


def mini_missing_command_error(arguments: str) -> str:
    """The user message mini adds for a call of bash without a command (chat completions)."""
    call = SimpleNamespace(id="call_1", function=SimpleNamespace(name="bash", arguments=arguments))
    with pytest.raises(FormatError) as raised:
        parse_toolcall_actions(
            [call],
            format_error_template=FORMAT_ERROR_TEMPLATE,
            template_kwargs={"finish_reason": "tool_calls"},
        )
    return raised.value.messages[0]["content"]


def mini_missing_command_error_responses(arguments: str) -> str:
    """The same, through mini's Responses API code path."""
    item = {"type": "function_call", "call_id": "call_1", "name": "bash", "arguments": arguments}
    with pytest.raises(FormatError) as raised:
        mini_responses.parse_toolcall_actions_response(
            [item],
            format_error_template=FORMAT_ERROR_TEMPLATE,
            template_kwargs={"finish_reason": "completed"},
        )
    return raised.value.messages[0]["content"][0]["text"]


def mini_submits(output: str, returncode: int) -> bool:
    """Whether mini's LocalEnvironment treats this command result as the submission."""
    result = {"output": output, "returncode": returncode, "exception_info": ""}
    try:
        LocalEnvironment()._check_finished(result)
    except Submitted:
        return True
    return False


@pytest.fixture
def mini_timeout(monkeypatch):
    """Returns f(command, partial_output): the observation text mini builds when `command`
    outlives the command timeout.

    mini's LocalEnvironment.execute runs as is; only the process is faked, by raising the
    TimeoutExpired that mini's `_run` raises after killing the process group.
    """

    def run(command: str, partial_output: str) -> str:
        def killed(command, cwd, env, timeout):
            raise subprocess.TimeoutExpired(command, timeout, output=partial_output)

        monkeypatch.setattr(mini_local, "_run", killed)
        env = LocalEnvironment(**MINI_CONFIG["environment"])
        return mini_observation(env.execute({"command": command}))

    return run


@pytest.fixture
def mini_failure(monkeypatch):
    """Returns f(command, error): the observation text mini builds when running `command` raises
    `error`, any exception but a timeout.

    mini's LocalEnvironment.execute runs as is; only the process is faked, by raising `error`
    where mini's `_run` would.
    """

    def run(command: str, error: Exception) -> str:
        def failed(command, cwd, env, timeout):
            raise error

        monkeypatch.setattr(mini_local, "_run", failed)
        env = LocalEnvironment(**MINI_CONFIG["environment"])
        return mini_observation(env.execute({"command": command}))

    return run


def sha256(data: str | bytes) -> str:
    return hashlib.sha256(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()


def pinned_mini_version() -> str:
    dependencies = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["dependencies"]
    (pin,) = [d for d in dependencies if d.startswith("mini-swe-agent==")]
    return pin.removeprefix("mini-swe-agent==")


# --- the two prompts -------------------------------------------------------------------------

PROMPT_CASES = [
    pytest.param("Fix the parser.", LINUX, id="plain"),
    pytest.param("Fix the parser.\n", LINUX, id="trailing-newline"),
    pytest.param("Fix the parser.\n\n", LINUX, id="two-trailing-newlines"),
    pytest.param(
        "Keep {{ braces }}, {% raw %} and ${shell} as they are.\n", LINUX, id="jinja-text"
    ),
    pytest.param("Use <b>x</b> & 'y' \"z\" `w`.\n", LINUX, id="html-special-characters"),
    pytest.param("日本語 é \U0001f600\r\nsecond line\n", LINUX, id="non-ascii-and-crlf"),
    pytest.param("", LINUX, id="empty-task"),
    pytest.param("Fix the parser.\n", DARWIN, id="darwin"),
]


@pytest.mark.parametrize(("task", "uname"), PROMPT_CASES)
def test_system_and_instance_match_mini_rendering(task, uname):
    system, instance = mini_prompts(task, uname)
    assert load_mini_prompts(uname).system == system
    assert render_instance(task, uname) == instance


def test_instance_carries_the_callers_uname_values():
    # the callers pass the task container's uname, which is not this process's: mini renders the
    # values it is given, and with none given the process's own
    assert render_instance("t", DARWIN) == mini_prompts("t", DARWIN)[1]
    assert render_instance("t", DARWIN) != mini_prompts("t", LINUX)[1]
    assert render_instance("t", DARWIN) != mini_prompts("t", {})[1]


def test_instance_inserts_the_task_unchanged_so_a_final_newline_adds_blank_lines():
    plain = render_instance("TASKBODY", LINUX)
    with_newline = render_instance("TASKBODY\n", LINUX)
    assert with_newline == plain.replace("TASKBODY", "TASKBODY\n", 1)
    assert render_instance("TASKBODY\n", LINUX).count("\n\n\n") > plain.count("\n\n\n")


def test_instance_fails_on_a_missing_uname_value_as_mini_does():
    with pytest.raises(UndefinedError):
        render_instance("t", {"system": "Linux"})


# --- observations ----------------------------------------------------------------------------

OBSERVATION_CASES = [
    pytest.param(0, "", None, id="empty-output"),
    pytest.param(0, "hello\n", None, id="plain"),
    pytest.param(2, "grep: nope: No such file or directory\n", None, id="nonzero-returncode"),
    pytest.param(0, "<b>&amp;</b> 'a' \"b\" back\\slash\ttab\r\n", None, id="html-and-quotes"),
    pytest.param(0, "日本語 é \U0001f600 \x00\x01\x1b[31m\x7f", None, id="non-ascii-and-control"),
    pytest.param(127, "sh: 1: nope: not found\n", "Error: boom", id="exception-info"),
    pytest.param(0, "x" * 9_999, None, id="9999-chars"),
    pytest.param(0, "x" * 10_000, None, id="10000-chars"),
    pytest.param(0, "x" * 10_001, "Error: boom", id="10001-chars-with-exception-info"),
    pytest.param(0, "あ" * 12_000, None, id="12000-non-ascii-chars"),
]


@pytest.mark.parametrize(("returncode", "output", "exception_info"), OBSERVATION_CASES)
def test_observation_matches_mini(returncode, output, exception_info):
    result = {"output": output, "returncode": returncode, "exception_info": exception_info or ""}
    rendered = render_observation(returncode, output, exception_info)
    assert rendered == mini_observation(result)
    assert rendered == mini_observation_responses(result)


def test_observation_without_exception_info_is_the_same_whether_omitted_none_or_empty():
    assert render_observation(0, "x") == render_observation(0, "x", None)
    assert render_observation(0, "x") == render_observation(0, "x", "")


@pytest.mark.parametrize(
    ("returncode", "output", "exception_info"),
    [(0, "hi\n", None), (1, "<&>", "Error: boom"), (0, "x" * 9_999, None)],
)
def test_observation_short_output_is_a_json_object_with_the_whole_output(
    returncode, output, exception_info
):
    shown = json.loads(render_observation(returncode, output, exception_info))
    assert shown["returncode"] == returncode
    assert shown["output"] == output
    assert shown.get("exception_info") == exception_info
    assert "output_head" not in shown


def test_observation_truncates_like_mini():
    output = "a" * 5_000 + "m" * 2_000 + "z" * 5_000  # 12_000 characters
    rendered = render_observation(0, output)
    assert rendered == mini_observation({"output": output, "returncode": 0, "exception_info": ""})
    shown = json.loads(rendered)
    assert shown["output_head"] == output[:5_000]
    assert shown["output_tail"] == output[-5_000:]
    assert shown["elided_chars"] == len(output) - 10_000
    assert shown["warning"] and "output" not in shown


# --- timeouts and format errors --------------------------------------------------------------

TIMEOUT_CASES = [
    pytest.param("sleep 99", "", id="no-output-yet"),
    pytest.param("echo partial; sleep 99", "partial\n", id="partial-output"),
    pytest.param("echo 'it''s' \"x\" <&>\nsleep 99\n", "日本語\n\x1b[0m", id="awkward-characters"),
    pytest.param("yes", "y\n" * 6_000, id="output-beyond-the-truncation-limit"),
]


@pytest.mark.parametrize(("command", "partial_output"), TIMEOUT_CASES)
def test_timeout_matches_mini(mini_timeout, command, partial_output):
    rendered = render_timeout(command, partial_output)
    assert rendered == mini_timeout(command, partial_output)
    shown = json.loads(rendered)
    assert shown["returncode"] == -1
    assert command in shown["exception_info"]
    assert str(load_mini_prompts(LINUX).command_timeout_sec) in shown["exception_info"]


COMMAND_ERROR_CASES = [
    pytest.param(OSError("boom"), "", id="os-error"),
    pytest.param(ValueError("embedded null byte"), "", id="value-error"),
    pytest.param(RuntimeError("日本語 <&> 'q' \"d\"\n"), "", id="awkward-characters"),
    pytest.param(OSError("x" * 12_000), "", id="message-beyond-the-truncation-limit"),
    pytest.param(
        subprocess.CalledProcessError(2, "x", output="partial\n"), "partial\n", id="carries-output"
    ),
]


@pytest.mark.parametrize(("error", "output"), COMMAND_ERROR_CASES)
def test_command_error_matches_mini(mini_failure, error, output):
    rendered = render_command_error(str(error), output)
    assert rendered == mini_failure("some command", error)
    shown = json.loads(rendered)
    assert shown["returncode"] == -1
    assert str(error) in shown["exception_info"]


def test_timeout_is_a_command_error_whose_text_is_the_timeout_exception():
    command, partial_output = "sleep 99", "partial\n"
    timed_out = subprocess.TimeoutExpired(command, load_mini_prompts(LINUX).command_timeout_sec)
    assert render_timeout(command, partial_output) == render_command_error(
        str(timed_out), partial_output
    )


FORMAT_ERROR_CASES = [
    pytest.param(False, "stop", {"status": "completed"}, id="no-tool-call"),
    pytest.param(
        True,
        "length",
        {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}},
        id="output-limit",
    ),
]


@pytest.mark.parametrize(("hit_output_limit", "finish_reason", "response"), FORMAT_ERROR_CASES)
def test_format_error_matches_mini(hit_output_limit, finish_reason, response):
    rendered = render_format_error(hit_output_limit)
    assert rendered == mini_format_error(finish_reason)
    assert rendered == mini_format_error_responses(response)


def test_format_error_differs_between_a_cut_off_response_and_a_plain_miss():
    assert render_format_error(True) != render_format_error(False)


# mini's parser says the same for a call whose arguments are an object without "command" and for
# arguments that are not an object at all
MISSING_COMMAND_ARGUMENTS = [
    pytest.param("{}", id="empty-object"),
    pytest.param('{"cmd": "ls"}', id="other-key"),
    pytest.param("[]", id="not-an-object"),
]


@pytest.mark.parametrize("arguments", MISSING_COMMAND_ARGUMENTS)
def test_missing_command_error_matches_mini(arguments):
    rendered = render_missing_command_error()
    assert rendered == mini_missing_command_error(arguments)
    assert rendered == mini_missing_command_error_responses(arguments)
    # the sentence the model is told (docs/interfaces.md section 1.6)
    assert "Missing 'command' argument in bash tool call." in rendered


def test_missing_command_error_is_not_the_no_tool_call_error():
    assert render_missing_command_error() != render_format_error(hit_output_limit=False)


# --- the tool, the sentinel, the settings ------------------------------------------------------


def test_tool_schema_matches_mini_bash_tool():
    prompts = load_mini_prompts(LINUX)
    function = BASH_TOOL["function"]
    assert prompts.tool_name == function["name"] == "bash"
    assert prompts.tool_description == function["description"]
    assert prompts.tool_parameters == function["parameters"]
    # byte for byte: the serialised schema, key order included
    assert json.dumps(prompts.tool_parameters) == json.dumps(function["parameters"])
    # the Responses API flavour (GPT models) is the same tool
    flat = mini_responses.BASH_TOOL_RESPONSE_API
    assert (prompts.tool_name, prompts.tool_description) == (flat["name"], flat["description"])
    assert json.dumps(prompts.tool_parameters) == json.dumps(flat["parameters"])


def test_loaded_prompts_are_copies_not_mini_s_own_objects():
    before = json.dumps(BASH_TOOL)
    prompts = load_mini_prompts(LINUX)
    prompts.tool_parameters["properties"]["command"]["description"] = "changed"
    prompts.env["PAGER"] = "changed"
    assert json.dumps(BASH_TOOL) == before
    again = load_mini_prompts(LINUX)
    assert again.tool_parameters == BASH_TOOL["function"]["parameters"]
    assert again.env == LocalEnvironment(**MINI_CONFIG["environment"]).config.env


def test_is_submission_first_line_only():
    assert is_submission("COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT\nrest")
    assert not is_submission("x\nCOMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT")


SUBMISSION_OUTPUTS = [
    "{S}\nthe patch\n",
    "{S}",
    "{S}\n",
    "\n \t{S}\nrest",  # leading whitespace is skipped
    "{S}  \r\nrest",  # the first line is stripped
    "{S}\x0crest",  # splitlines() breaks at more than \n
    "{S}\n" * 3,
    "x\n{S}",
    "{S} and more\n",
    "echo {S}\n",
    "pre{S}\n",
    "",
    "\n\n",
    "  ",
]


@pytest.mark.parametrize("template", SUBMISSION_OUTPUTS)
@pytest.mark.parametrize("returncode", [0, 1, 7, -1])
def test_is_submission_agrees_with_mini(template, returncode):
    output = template.format(S=load_mini_prompts(LINUX).submit_sentinel)
    assert is_submission(output, returncode) == mini_submits(output, returncode)


def test_is_submission_defaults_to_a_successful_command():
    sentinel = load_mini_prompts(LINUX).submit_sentinel
    assert is_submission(f"{sentinel}\n") == mini_submits(f"{sentinel}\n", 0) is True
    assert not is_submission(f"{sentinel}\n", 1)  # mini needs returncode 0 as well


def test_submit_sentinel_is_the_one_mini_acts_on_and_the_prompts_name():
    sentinel = load_mini_prompts(LINUX).submit_sentinel
    assert mini_submits(f"{sentinel}\n", 0)
    assert sentinel in render_instance("t", LINUX)
    assert sentinel in render_format_error(False)


def test_load_exposes_mini_command_settings():
    prompts = load_mini_prompts(LINUX)
    config = LocalEnvironment(**MINI_CONFIG["environment"]).config
    assert prompts.env == config.env
    assert prompts.command_timeout_sec == config.timeout


def test_load_records_mini_version():
    pinned = pinned_mini_version()
    assert load_mini_prompts(LINUX).version == pinned
    assert minisweagent.__version__ == pinned == importlib.metadata.version("mini-swe-agent")


def test_mini_prompts_has_the_fields_the_later_tasks_consume():
    # the names and order of the Task 6 interface; the MCP server and the CLI launchers read them
    assert [field.name for field in dataclasses.fields(MiniPrompts)] == [
        "version",
        "system",
        "tool_name",
        "tool_description",
        "tool_parameters",
        "env",
        "command_timeout_sec",
        "submit_sentinel",
    ]


def test_prompts_match_the_values_recorded_in_interfaces_md():
    # docs/interfaces.md sections 1.3 and 1.4, recorded by the Task 2a probe from the same inputs
    prompts = load_mini_prompts(LINUX)
    instance = render_instance("TASK-INSTRUCTION-TEXT", LINUX)
    mini_yaml = (builtin_config_dir / "mini.yaml").read_bytes()
    assert sha256(mini_yaml) == "b539a8965f5bf41dd0f32daafa5d2db22581923d13812fa378fd09569b9d6b0c"
    assert len(prompts.system) == 62
    assert (
        sha256(prompts.system) == "1c5d1622923d128240923e4695f21917b90c5058c1f48796de3ec2e60685f216"
    )
    assert len(instance) == 2904
    assert sha256(instance) == "7786f719fd83062c16c747c28fca0c47aa754e064a105a94d8ec12a0b8549eea"
    assert prompts.command_timeout_sec == 30


# --- importing the module must not touch the home directory -----------------------------------

STATE_SUBDIR = Path("projects/_data/coding-eval/state/mini-swe-agent")

# Runs in a fresh interpreter. mkdir and the .env load are recorded instead of performed, so the
# test never creates or reads anything in the real state directory.
IMPORT_SCRIPT = textwrap.dedent(
    """
    import json
    import os
    import pathlib

    import dotenv

    made, loaded = [], []
    pathlib.Path.mkdir = lambda self, *args, **kwargs: made.append(str(self))
    dotenv.load_dotenv = lambda *args, **kwargs: loaded.append(str(kwargs.get("dotenv_path")))

    import coding_eval.mini_prompts  # noqa: F401

    print(json.dumps({
        "made": made,
        "loaded": loaded,
        "config_dir": os.environ.get("MSWEA_GLOBAL_CONFIG_DIR"),
        "silent": os.environ.get("MSWEA_SILENT_STARTUP"),
    }))
    """
)


def import_in_fresh_interpreter(tmp_path: Path, **mswea_env: str) -> tuple[dict, Path]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("MSWEA_") and key != "XDG_CONFIG_HOME"
    }
    env.update(HOME=str(home), **mswea_env)
    done = subprocess.run(
        [sys.executable, "-I", "-c", IMPORT_SCRIPT],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1]), home


def test_importing_mini_prompts_creates_nothing_under_home_config(tmp_path):
    seen, home = import_in_fresh_interpreter(tmp_path)
    state_dir = str(home / STATE_SUBDIR)
    assert seen["config_dir"] == state_dir
    assert seen["silent"] == "1"
    # what mini-swe-agent creates and loads on import is aimed at the state directory ...
    assert state_dir in seen["made"]
    assert f"{state_dir}/.env" in seen["loaded"]
    # ... and nothing is created or loaded under the home directory, ~/.config included
    assert not [
        path for path in seen["made"] + seen["loaded"] if path.startswith(str(home / ".config"))
    ]
    assert not any(home.iterdir())


def test_a_preset_config_dir_wins_over_the_state_dir_default(tmp_path):
    preset = str(tmp_path / "preset")
    seen, home = import_in_fresh_interpreter(tmp_path, MSWEA_GLOBAL_CONFIG_DIR=preset)
    assert seen["config_dir"] == preset
    assert preset in seen["made"]
    assert str(home / STATE_SUBDIR) not in seen["made"]


def test_an_empty_config_dir_setting_counts_as_unset(tmp_path):
    # an empty value would send mini to ~/.config: an empty string is not a directory choice
    seen, home = import_in_fresh_interpreter(tmp_path, MSWEA_GLOBAL_CONFIG_DIR="")
    state_dir = str(home / STATE_SUBDIR)
    assert seen["config_dir"] == state_dir
    assert state_dir in seen["made"]
    assert not any(home.iterdir())
