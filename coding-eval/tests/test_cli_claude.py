"""Tests for the Claude Code launch (coding_eval.cli_claude).

Nothing here starts `claude`: a launch is built and inspected, never run. The expected argv,
environment variables and settings are the 2b recipe in docs/interfaces.md section 8 (`cc.sh`,
`settings.json`, `mcp.json`) plus the rows of section 4 it cites, written out as literals so that a
change to the module cannot change its own expectation. The one process the tests do start is the
MCP server itself (python -m coding_eval.mcp_bash), to see that the config written for it works.

The async scenario is a plain function run with asyncio.run: the suite has no async test plugin.
"""

import asyncio
import dataclasses
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from coding_eval.cli_claude import (
    CLAUDE_SETTINGS,
    QUOTA_PROBE_MESSAGE,
    QUOTA_PROBE_MODEL,
    claude_launch,
    claude_quota_probe_launch,
    write_claude_mcp_config,
    write_claude_settings,
)
from coding_eval.cli_common import CliLaunch, write_system_prompt
from coding_eval.config import Condition, load_conditions
from coding_eval.mcp_bash import SERVER_NAME, write_tool_spec
from coding_eval.mini_prompts import load_mini_prompts
from mcp import Client, StdioServerParameters
from minisweagent.models.utils.actions_toolcall import BASH_TOOL

CONFIG = Path(__file__).resolve().parents[1] / "config"
CONDITIONS = load_conditions(CONFIG / "conditions.toml")
OPUS = CONDITIONS["opus-5.5-high"]
SOL = CONDITIONS["gpt-6.1-sol-high"]

UNAME = {"system": "Linux", "release": "6.1.0", "version": "#1 SMP", "machine": "x86_64"}
PROMPTS = load_mini_prompts(UNAME)

TOKEN = "dummy-oauth-token-for-tests"
MESSAGE = (
    "Please solve this issue: make it work\n\n\nYou can execute bash commands.\n日本語 \U0001f600"
)
SESSION = "3b2c6f0e-8d1a-4f7e-9c55-0a6b7d8e9f10"
PYTHON = "/opt/coding-eval/.venv/bin/python"

# the values 2b records as the secrets-free environment of every Claude Code run (cc.sh and
# section 4), plus the 8-day hold (R19) and the unabridged observation (section 7)
BASE_ENV = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
    "CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS": "1",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "ENABLE_TOOL_SEARCH": "false",
    "DISABLE_AUTO_COMPACT": "1",
    "DISABLE_AUTOUPDATER": "1",
    "MCP_TOOL_TIMEOUT": "691200000",
    "CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT": "0",
}


def run(scenario):
    """Run one async scenario, with a limit so that a hang fails the test instead of the suite."""
    return asyncio.run(asyncio.wait_for(scenario, timeout=120))


@pytest.fixture
def shell(monkeypatch, tmp_path):
    """The environment of the process that builds the launch: only PATH, LANG and a real HOME."""
    for name in ("LC_ALL", "LC_CTYPE", "TZ"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("LANG", "C.UTF-8")
    real_home = tmp_path / "real-home"
    real_home.mkdir()
    monkeypatch.setenv("HOME", str(real_home))
    return SimpleNamespace(real_home=real_home)


@pytest.fixture
def world(shell, tmp_path) -> SimpleNamespace:
    """Everything a launch points at, laid out as production lays it out.

    A launch refuses a working directory that has a CLAUDE.md or AGENTS.md in it or above it, and
    `tmp_path` is such a directory: if pytest's basetemp sits under a directory that holds one,
    every launch test fails with "would read it into the model's context".
    """
    config_dir = tmp_path / "cli-home" / "claude"
    write_claude_settings(config_dir)
    process_home = tmp_path / "cli-home" / "home"
    process_home.mkdir(parents=True)
    workdir = tmp_path / "cwd"
    workdir.mkdir()
    system_prompt_file = tmp_path / "run" / "system.txt"
    system_prompt_file.parent.mkdir()
    write_system_prompt(system_prompt_file, PROMPTS)
    tool_spec = tmp_path / "run" / "tool.json"
    write_tool_spec(tool_spec, PROMPTS)
    socket = tmp_path / "run" / "bridge.sock"
    mcp_config = tmp_path / "run" / "mcp.json"
    write_claude_mcp_config(mcp_config, PYTHON, socket, tool_spec)
    return SimpleNamespace(
        config_dir=config_dir,
        process_home=process_home,
        workdir=workdir,
        system_prompt_file=system_prompt_file,
        tool_spec=tool_spec,
        socket=socket,
        mcp_config=mcp_config,
        real_home=shell.real_home,
    )


def build(world, **overrides) -> CliLaunch:
    arguments = {
        "cond": OPUS,
        "prompts": PROMPTS,
        "message": MESSAGE,
        "resume_session": None,
        "workdir": world.workdir,
        "config_dir": world.config_dir,
        "oauth_token": TOKEN,
        "mcp_config": world.mcp_config,
        "system_prompt_file": world.system_prompt_file,
        "process_home": world.process_home,
    }
    arguments.update(overrides)
    return claude_launch(**arguments)


def probe(world, **overrides) -> CliLaunch:
    arguments = {
        "prompts": PROMPTS,
        "workdir": world.workdir,
        "config_dir": world.config_dir,
        "oauth_token": TOKEN,
        "system_prompt_file": world.system_prompt_file,
        "process_home": world.process_home,
    }
    arguments.update(overrides)
    return claude_quota_probe_launch(**arguments)


def option(argv: list[str], flag: str) -> str:
    """The value that follows `flag` in argv."""
    return argv[argv.index(flag) + 1]


def expected_env(world, **extra) -> dict[str, str]:
    return {
        **BASE_ENV,
        "HOME": str(world.process_home),
        "CLAUDE_CONFIG_DIR": str(world.config_dir),
        "CLAUDE_CODE_OAUTH_TOKEN": TOKEN,
        "MAX_MCP_OUTPUT_TOKENS": str(150_000),
        **extra,
    }


# --- the launch --------------------------------------------------------------------------------


def test_claude_launch_isolates_and_restricts(world, shell):
    launch = build(world)
    assert isinstance(launch, CliLaunch)
    assert "--bare" not in launch.argv and "--fallback-model" not in launch.argv
    assert option(launch.argv, "--tools") == ""  # no built-in tool at all
    assert "--strict-mcp-config" in launch.argv  # no MCP server but ours
    assert option(launch.argv, "--effort") == "high"
    assert option(launch.argv, "--model") == "claude-opus-5-5"
    assert option(launch.argv, "--setting-sources") == "user"  # no project or local settings
    # the configuration directory is the caller's (production: under _data/.../cli-home/)
    assert launch.env["CLAUDE_CONFIG_DIR"] == str(world.config_dir)
    assert launch.env["HOME"] != os.environ["HOME"]  # the real HOME is not handed over
    assert launch.env["HOME"] == str(world.process_home)
    assert launch.cwd == world.workdir
    assert launch.cwd.is_dir() and not any(launch.cwd.iterdir())  # an empty working directory
    assert launch.stdin_text == MESSAGE  # the long instruction is not in argv


def test_claude_launch_argv_is_the_2b_recipe(world):
    # cc.sh: -p --setting-sources user --system-prompt-file ... --tools "" --strict-mcp-config
    # --allowedTools mcp__mini__bash --output-format stream-json --verbose, then R42's
    # --include-partial-messages, then the arguments C1/C3 add: --model and --mcp-config (C2 puts
    # --resume before them), and the effort of the condition (section 4: "thinking と effort")
    cc_sh = [
        "claude",
        "-p",
        "--setting-sources",
        "user",
        "--system-prompt-file",
        str(world.system_prompt_file),
        "--tools",
        "",
        "--strict-mcp-config",
        "--allowedTools",
        "mcp__mini__bash",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
    ]
    per_run = ["--model", "claude-opus-5-5", "--mcp-config", str(world.mcp_config)]
    effort = ["--effort", "high"]
    assert build(world).argv == [*cc_sh, *per_run, *effort]
    resumed = build(world, resume_session=SESSION, message="Tool call error: try again")
    assert resumed.argv == [*cc_sh, "--resume", SESSION, *per_run, *effort]


def test_claude_launch_asks_for_partial_messages_right_after_verbose(world):
    # R42: a request's final usage and stop_reason are only in the stream_event lines
    # (message_start, message_delta); the assistant lines hold provisional output_tokens and a
    # null stop_reason (section 4, "リクエストごとの最終の usage の取り方")
    for launch in (build(world), build(world, resume_session=SESSION)):
        argv = launch.argv
        assert argv.count("--include-partial-messages") == 1
        assert argv.index("--include-partial-messages") == argv.index("--verbose") + 1
        assert option(argv, "--output-format") == "stream-json"


def test_claude_launch_env_is_exactly_the_documented_set(world):
    launch = build(world)
    assert launch.env == expected_env(world)
    # the four variables that keep context out (section 4, "文脈を外す設定")
    for name in (
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS",
        "CLAUDE_CODE_DISABLE_ATTACHMENTS",
        "CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY",
    ):
        assert launch.env[name] == "1"


def test_claude_launch_does_not_inherit_the_environment(world, monkeypatch):
    polluted = {
        "ANTHROPIC_API_KEY": "dummy-anthropic-key",
        "ANTHROPIC_AUTH_TOKEN": "dummy-anthropic-auth",
        "ANTHROPIC_BASE_URL": "https://example.invalid/anthropic",
        "ANTHROPIC_MODEL": "claude-haiku-5-5",
        "OPENAI_API_KEY": "dummy-openai-key",
        "CODEX_API_KEY": "dummy-codex-key",
        "CLAUDE_CODE_USE_BEDROCK": "1",
        "CLAUDE_CODE_USE_VERTEX": "1",
        "CLAUDE_CODE_USE_FOUNDRY": "1",
        "AWS_ACCESS_KEY_ID": "dummy-aws-id",
        "GOOGLE_APPLICATION_CREDENTIALS": "/dummy/credentials.json",
        "CLAUDE_CODE_OAUTH_TOKEN": "dummy-token-from-the-shell",
        "CLAUDE_CONFIG_DIR": "/dummy/real/.claude",
        "CLAUDE_CODE_EFFORT_LEVEL": "low",  # would override --effort (section 4)
        "CLAUDE_EFFORT": "low",
        "MAX_THINKING_TOKENS": "1",
        "CLAUDECODE": "1",
        "CLAUDE_CODE_ENTRYPOINT": "cli",
        "CLAUDE_CODE_SIMPLE": "1",
        "CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK": "1",
        "CODEX_HOME": "/dummy/real/.codex",
        "PYTHONPATH": "/dummy/pythonpath",
        "VIRTUAL_ENV": "/dummy/venv",
        "XDG_CONFIG_HOME": "/dummy/xdg",
        "TMPDIR": "/dummy/tmp",
        "DISABLE_AUTO_COMPACT": "0",
        "MCP_TOOL_TIMEOUT": "1000",
    }
    for name, value in polluted.items():
        monkeypatch.setenv(name, value)
    launch = build(world)
    assert launch.env == expected_env(world)  # nothing of the above got in, or changed anything
    assert not (set(polluted) - set(expected_env(world))) & set(launch.env)
    for name, value in launch.env.items():
        assert not value.startswith("dummy-") or name == "CLAUDE_CODE_OAUTH_TOKEN"
    assert launch.env["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN  # the caller's, not the shell's


def test_claude_launch_never_sets_api_or_billing_variables(world):
    names = set(build(world).env) | set(build(world, resume_session=SESSION).env)
    for forbidden in (
        "API_KEY",
        "ANTHROPIC_AUTH",
        "BASE_URL",
        "BEDROCK",
        "VERTEX",
        "FOUNDRY",
        "AWS_",
    ):
        assert not [n for n in names if forbidden in n], forbidden
    assert "CLAUDE_CODE_OAUTH_TOKEN" in names  # the subscription's token is the one credential


def test_claude_resume_adds_resume_flag(world):
    first = build(world)
    second = build(world, resume_session=SESSION, message="Tool call error: try again")
    assert "--resume" not in first.argv
    assert option(second.argv, "--resume") == SESSION
    without_resume = [arg for arg in second.argv if arg not in ("--resume", SESSION)]
    assert without_resume == first.argv  # the same launch, continuing the same session
    assert second.env == first.env
    assert second.stdin_text == "Tool call error: try again"  # the next input still goes to stdin


def test_claude_launch_disables_autocompact_and_raises_tool_timeout(world):
    env = build(world).env
    assert env["DISABLE_AUTO_COMPACT"] == "1"  # section 4: 文脈の自動要約の無効化
    assert env["DISABLE_AUTOUPDATER"] == "1"  # the pinned binary stays as it is
    assert env["MCP_TOOL_TIMEOUT"] == "691200000"  # 8 days in ms (R19)
    assert env["CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT"] == "0"  # 0 switches the idle cut-off off
    # the server's own setting takes precedence over MCP_TOOL_TIMEOUT (C4 e/f): it is the same
    server = json.loads(world.mcp_config.read_text(encoding="utf-8"))["mcpServers"]["mini"]
    assert server["timeout"] == 691_200_000


def test_claude_launch_loads_the_mcp_tool_up_front_and_lets_the_result_through(world):
    env = build(world).env
    assert env["ENABLE_TOOL_SEARCH"] == "false"  # not deferred behind ToolSearch (section 4)
    assert int(env["MAX_MCP_OUTPUT_TOKENS"]) >= 120_121  # section 7: the largest observation


def test_claude_launch_allows_only_the_mini_bash_tool(world):
    # the model sees mcp__<server>__<tool>; the server is "mini" and the tool is mini's `bash`
    assert SERVER_NAME == "mini" and PROMPTS.tool_name == BASH_TOOL["function"]["name"] == "bash"
    assert option(build(world).argv, "--allowedTools") == "mcp__mini__bash"


def test_claude_launch_allows_the_tool_the_server_is_given(world):
    other = dataclasses.replace(PROMPTS, tool_name="other")  # the spec file names the tool
    assert option(build(world, prompts=other).argv, "--allowedTools") == "mcp__mini__other"


def test_claude_launch_message_goes_to_stdin_not_argv(world):
    long_message = "Please solve this issue: " + "x" * 200_000 + "\n日本語\n"
    launch = build(world, message=long_message)
    assert launch.stdin_text == long_message
    assert all(len(arg) < 1_000 for arg in launch.argv)
    assert not any(long_message[:50] in arg for arg in launch.argv)


def test_claude_launch_adds_none_of_the_flags_the_design_rules_out(world):
    argv = build(world, resume_session=SESSION).argv
    for flag in (
        "--bare",  # reads no OAuth token (section 4)
        "--fallback-model",  # C6
        "--safe-mode",
        "--restricted",
        "--max-turns",  # the step limit is counted by the runner
        "--max-budget-usd",  # C9: no cost limit
        "--exclude-dynamic-system-prompt-sections",
        "--dangerously-skip-permissions",
        "--settings",  # the settings live in the configuration directory (R20)
    ):
        assert flag not in argv, flag
    assert argv.count("--model") == 1 and argv.count("--mcp-config") == 1
    assert argv[0] == "claude" and argv[1] == "-p"


def test_claude_launch_binary_is_a_parameter(world):
    pinned = Path("/home/someone/.local/share/claude/versions/2.1.316")
    assert build(world, binary=pinned).argv[0] == str(pinned)
    assert build(world, binary="claude").argv[0] == "claude"
    assert build(world).argv[0] == "claude"


def test_claude_launch_isolates_home_by_default_and_can_stop_doing_so(world):
    isolated = build(world)
    assert isolated.env["HOME"] == str(world.process_home) != str(world.real_home)
    shared = build(world, process_home=None)  # 2b's C5: if the CLI cannot run with an empty HOME
    assert shared.env["HOME"] == str(world.real_home)
    assert {k: v for k, v in shared.env.items() if k != "HOME"} == {
        k: v for k, v in isolated.env.items() if k != "HOME"
    }
    assert shared.argv == isolated.argv


def test_claude_launch_takes_model_and_effort_from_the_condition(world):
    other = Condition(
        id="opus-5.5-max",
        provider="anthropic",
        cli="claude",
        model="claude-opus-5-5",
        effort="max",
        label="Claude Opus 5.5 (max)",
    )
    argv = build(world, cond=other).argv
    assert option(argv, "--effort") == "max" and option(argv, "--model") == "claude-opus-5-5"


def test_claude_launch_rejects_a_codex_condition(world):
    with pytest.raises(ValueError, match="claude"):
        build(world, cond=SOL)


def test_claude_launch_token_is_cleaned_and_required(world):
    assert build(world, oauth_token=TOKEN + "\n").env["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN
    for bad in ("", "  \n", "two words", "line\nbreak"):
        with pytest.raises(ValueError, match="oauth_token") as raised:
            build(world, oauth_token=bad)
        assert bad.strip() == "" or bad not in str(raised.value)  # the value is never echoed


def test_claude_launch_repr_hides_the_token(world):
    launch = build(world)
    for text in (repr(launch), str(launch), f"{launch}"):
        assert TOKEN not in text
        assert "CLAUDE_CODE_OAUTH_TOKEN" in text and "MCP_TOOL_TIMEOUT" in text
        assert "691200000" in text  # only the secrets are masked
        assert "'MAX_MCP_OUTPUT_TOKENS': '150000'" in text  # TOKENS in a name is not a secret


def test_claude_launch_redacted_hides_the_token_and_shows_the_rest(world):
    for launch in (build(world), build(world, resume_session=SESSION), probe(world)):
        shown = launch.redacted()
        assert TOKEN not in json.dumps(shown) and TOKEN not in repr(shown)
        assert shown["env"] == {**launch.env, "CLAUDE_CODE_OAUTH_TOKEN": "***"}
        assert shown["env"]["MAX_MCP_OUTPUT_TOKENS"] == "150000"
        assert shown["argv"] == launch.argv and shown["stdin_text"] == launch.stdin_text
        assert shown["cwd"] == str(world.workdir)
        assert launch.env["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN  # the process still gets the token


def test_claude_launch_needs_an_empty_directory_for_a_new_session_only(world):
    (world.workdir / "left-behind").write_text("x")
    with pytest.raises(ValueError, match="not empty"):
        build(world)
    resumed = build(world, resume_session=SESSION)  # the CLI may have written there since
    assert resumed.cwd == world.workdir
    with pytest.raises(ValueError, match="not a directory"):
        build(world, workdir=world.workdir / "missing")


def test_claude_launch_refuses_a_directory_under_instruction_files(world, tmp_path):
    project = tmp_path / "project"
    (project / "work").mkdir(parents=True)
    (project / "AGENTS.md").write_text("the workspace guide")
    with pytest.raises(ValueError, match=r"AGENTS\.md"):
        build(world, workdir=project / "work")


def test_claude_launch_requires_the_isolated_settings(world):
    settings = world.config_dir / "settings.json"
    settings.write_text(
        json.dumps({**CLAUDE_SETTINGS, "switchModelsOnFlag": True}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="switchModelsOnFlag"):  # R20: no automatic model switch
        build(world)
    settings.write_text(json.dumps({**CLAUDE_SETTINGS, "fallbackModel": "x"}), encoding="utf-8")
    with pytest.raises(ValueError, match=r"settings\.json"):
        build(world)
    settings.write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError, match=r"settings\.json"):
        build(world)
    settings.unlink()
    with pytest.raises(ValueError, match="write_claude_settings"):
        build(world)
    write_claude_settings(world.config_dir)
    build(world)


def test_claude_launch_requires_the_system_prompt_file_to_match_mini(world):
    world.system_prompt_file.write_text(PROMPTS.system + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="system prompt"):
        build(world)
    world.system_prompt_file.unlink()
    with pytest.raises(ValueError, match="system prompt"):
        build(world)


def test_claude_launch_requires_absolute_paths(world):
    relative = {
        "workdir": Path("cwd"),
        "config_dir": Path("cli-home/claude"),
        "mcp_config": Path("mcp.json"),
        "system_prompt_file": Path("system.txt"),
        "process_home": Path("home"),
    }
    for name, path in relative.items():
        with pytest.raises(ValueError, match="absolute"):
            build(world, **{name: path})
    with pytest.raises(ValueError, match="absolute"):
        build(world, binary=Path("relative/claude"))


def test_claude_launch_requires_an_mcp_config_that_exists(world):
    world.mcp_config.unlink()
    with pytest.raises(ValueError, match="mcp_config"):
        build(world)


def rewrite_mcp_config(world, edit) -> None:
    """Change the mcp.json of the world: `edit` is given the parsed JSON and changes it in place."""
    config = json.loads(world.mcp_config.read_text(encoding="utf-8"))
    edit(config)
    world.mcp_config.write_text(json.dumps(config), encoding="utf-8")


@pytest.mark.parametrize("session", [None, SESSION])
@pytest.mark.parametrize(
    "timeout",
    [
        5_000,  # a short probe value, as in the C4 variants
        100_000_000,  # the default of MCP_TOOL_TIMEOUT, 28 hours
        691_199_999,
        691_200_001,  # it is the 8-day value that is required
        0,
        691_200_000.5,
        "691200000",
        True,
    ],
)
def test_claude_launch_requires_the_mcp_server_to_hold_a_call_for_eight_days(
    world, session, timeout
):
    # the server's own timeout takes precedence over MCP_TOOL_TIMEOUT (R19), so a stale or probe
    # mcp.json would cut a held tool call off without any sign
    rewrite_mcp_config(world, lambda c: c["mcpServers"]["mini"].update(timeout=timeout))
    with pytest.raises(ValueError, match=r"timeout of server 'mini' is .*not 691200000 ms"):
        build(world, resume_session=session)


def test_claude_launch_rejects_an_mcp_server_without_a_timeout(world):
    rewrite_mcp_config(world, lambda c: c["mcpServers"]["mini"].pop("timeout"))
    with pytest.raises(ValueError, match=r"timeout of server 'mini' is None"):
        build(world)


@pytest.mark.parametrize("session", [None, SESSION])
def test_claude_launch_rejects_an_mcp_config_with_a_second_server(world, session):
    rewrite_mcp_config(world, lambda c: c["mcpServers"].update(other=dict(c["mcpServers"]["mini"])))
    with pytest.raises(ValueError, match=r"exactly one server, 'mini', not \['mini', 'other'\]"):
        build(world, resume_session=session)


def test_claude_launch_requires_the_mcp_server_to_be_named_mini(world):
    server = json.loads(world.mcp_config.read_text(encoding="utf-8"))["mcpServers"]["mini"]
    for servers in ({}, {"bash": server}, {"Mini": server}):
        world.mcp_config.write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
        with pytest.raises(ValueError, match="exactly one server"):
            build(world)


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "",
        "[]",
        '"text"',
        "{}",
        '{"mcpServers": []}',
        '{"mcpServers": null}',
        '{"mcpServers": {"mini": "text"}}',
        '{"mcpServers": {"mini": null}}',
    ],
)
def test_claude_launch_rejects_an_mcp_config_that_is_not_the_one_written(world, content):
    world.mcp_config.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=r"mcp_config .* write_claude_mcp_config"):
        build(world)


def test_claude_launch_accepts_an_mcp_config_that_was_written_again(world):
    rewrite_mcp_config(world, lambda c: c["mcpServers"]["mini"].update(timeout=1_000))
    with pytest.raises(ValueError, match="timeout"):
        build(world)
    write_claude_mcp_config(world.mcp_config, PYTHON, world.socket, world.tool_spec)
    assert option(build(world).argv, "--mcp-config") == str(world.mcp_config)


def test_claude_launch_refuses_the_users_own_configuration(world):
    personal = world.real_home / ".claude"
    personal.mkdir()
    (personal / "settings.json").write_text(json.dumps(CLAUDE_SETTINGS), encoding="utf-8")
    with pytest.raises(ValueError, match="personal"):  # even with isolated-looking settings in it
        build(world, config_dir=personal)
    with pytest.raises(ValueError, match="real home"):
        build(world, process_home=world.real_home)


def test_claude_launch_rejects_an_empty_message_and_a_bad_session_id(world):
    with pytest.raises(ValueError, match="message"):
        build(world, message="")
    for bad in ("", "--last", "two words"):
        with pytest.raises(ValueError, match="session id"):
            build(world, resume_session=bad)


# --- settings.json -----------------------------------------------------------------------------


def test_write_claude_settings_writes_the_documented_keys(tmp_path):
    config_dir = tmp_path / "does" / "not" / "exist" / "yet"
    path = write_claude_settings(config_dir)
    assert path == config_dir / "settings.json"
    # interfaces.md section 8, cc-home/settings.json: R20 and the keys of "文脈を外す設定"
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "switchModelsOnFlag": False,
        "includeGitInstructions": False,
        "attribution": {"commit": "", "pr": ""},
        "autoMemoryEnabled": False,
    }
    assert json.loads(path.read_text(encoding="utf-8")) == CLAUDE_SETTINGS
    assert "fallbackModel" not in CLAUDE_SETTINGS  # C6
    assert path.read_text(encoding="utf-8").endswith("\n")


def test_write_claude_settings_is_repeatable_and_leaves_other_files_alone(tmp_path):
    (tmp_path / ".claude.json").write_text("{}", encoding="utf-8")
    first = write_claude_settings(tmp_path).read_bytes()
    assert write_claude_settings(tmp_path).read_bytes() == first
    assert sorted(p.name for p in tmp_path.iterdir()) == [".claude.json", "settings.json"]


def test_write_claude_settings_refuses_the_users_own_directory(shell):
    personal = shell.real_home / ".claude"
    personal.mkdir()
    with pytest.raises(ValueError, match="personal"):
        write_claude_settings(personal)
    assert not any(personal.iterdir())


# --- the MCP config ----------------------------------------------------------------------------


def test_write_claude_mcp_config_has_one_server_named_mini(tmp_path):
    path = tmp_path / "mcp.json"
    write_claude_mcp_config(path, PYTHON, tmp_path / "bridge.sock", tmp_path / "tool.json")
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "mcpServers": {
            "mini": {
                "type": "stdio",
                "command": PYTHON,
                "args": ["-I", "-m", "coding_eval.mcp_bash"],
                "env": {
                    "CODING_EVAL_BRIDGE_SOCKET": str(tmp_path / "bridge.sock"),
                    "CODING_EVAL_TOOL_SPEC": str(tmp_path / "tool.json"),
                },
                "timeout": 691_200_000,
            }
        }
    }
    assert path.read_text(encoding="utf-8").endswith("\n")


def test_write_claude_mcp_config_creates_its_directory(tmp_path):
    # as write_claude_settings makes the configuration directory
    path = tmp_path / "run" / "episode-1" / "mcp.json"
    write_claude_mcp_config(path, PYTHON, tmp_path / "bridge.sock", tmp_path / "tool.json")
    config = json.loads(path.read_text(encoding="utf-8"))
    assert config["mcpServers"]["mini"]["timeout"] == 691_200_000
    assert [p.name for p in path.parent.iterdir()] == ["mcp.json"]  # no temporary file left
    write_claude_mcp_config(path, PYTHON, tmp_path / "bridge.sock", tmp_path / "tool.json")  # again


def test_write_claude_mcp_config_makes_no_directory_for_a_bad_argument(tmp_path):
    path = tmp_path / "new" / "mcp.json"
    with pytest.raises(ValueError, match="absolute"):
        write_claude_mcp_config(path, "python", tmp_path / "s", tmp_path / "t")
    assert not path.parent.exists()


def test_write_claude_mcp_config_requires_absolute_paths(tmp_path):
    with pytest.raises(ValueError, match=r"socket.*absolute"):
        write_claude_mcp_config(tmp_path / "m.json", PYTHON, Path("bridge.sock"), tmp_path / "t")
    with pytest.raises(ValueError, match=r"tool_spec.*absolute"):
        write_claude_mcp_config(tmp_path / "m.json", PYTHON, tmp_path / "s", Path("tool.json"))
    with pytest.raises(
        ValueError, match=r"python.*absolute"
    ):  # the venv's, not whatever is on PATH
        write_claude_mcp_config(tmp_path / "m.json", "python", tmp_path / "s", tmp_path / "t")
    assert not (tmp_path / "m.json").exists()


def test_claude_mcp_config_starts_the_real_server_with_one_bash_tool(tmp_path):
    spec = tmp_path / "tool.json"
    write_tool_spec(spec, PROMPTS)
    path = tmp_path / "mcp.json"
    write_claude_mcp_config(path, sys.executable, tmp_path / "bridge.sock", spec)
    server = json.loads(path.read_text(encoding="utf-8"))["mcpServers"]["mini"]

    async def scenario():
        parameters = StdioServerParameters(
            command=server["command"], args=server["args"], env=server["env"], cwd=tmp_path
        )
        async with Client(parameters, mode="legacy") as client:
            return await client.list_tools(), client.server_info

    listed, info = run(scenario())
    assert info.name == "mini"
    (tool,) = listed.tools
    assert tool.name == "bash" and tool.description == BASH_TOOL["function"]["description"]
    assert tool.input_schema == BASH_TOOL["function"]["parameters"]
    assert tool.meta == {"anthropic/maxResultSizeChars": 500_000}  # the spec file was found


# --- the quota probe ---------------------------------------------------------------------------


def test_quota_probe_argv_is_the_documented_one(world):
    # R44: the options of cc.sh, without --allowedTools, --include-partial-messages, --mcp-config
    # and --effort, and with a small model
    assert probe(world).argv == [
        "claude",
        "-p",
        "--setting-sources",
        "user",
        "--system-prompt-file",
        str(world.system_prompt_file),
        "--tools",
        "",
        "--strict-mcp-config",
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        "claude-haiku-5-5",
    ]


def test_quota_probe_asks_one_line_on_stdin_in_the_empty_directory(world):
    launch = probe(world)
    assert QUOTA_PROBE_MESSAGE == "Reply with OK." and launch.stdin_text == "Reply with OK."
    assert launch.cwd == world.workdir and not any(launch.cwd.iterdir())
    assert "Reply with" not in " ".join(launch.argv)  # the request is not in argv


def test_quota_probe_env_is_the_env_of_claude_launch(world, monkeypatch):
    assert probe(world).env == build(world).env == expected_env(world)
    polluted = {
        "ANTHROPIC_API_KEY": "dummy-anthropic-key",
        "CLAUDE_CODE_OAUTH_TOKEN": "dummy-token-from-the-shell",
        "CLAUDE_CONFIG_DIR": "/dummy/real/.claude",
        "CLAUDE_CODE_EFFORT_LEVEL": "low",
        "MCP_TOOL_TIMEOUT": "1000",
    }
    for name, value in polluted.items():
        monkeypatch.setenv(name, value)
    assert probe(world).env == build(world).env == expected_env(world)
    other = {"oauth_token": "another-dummy-token", "process_home": None}
    assert probe(world, **other).env == build(world, **other).env


def test_quota_probe_has_no_tool_effort_or_partial_messages(world):
    argv = probe(world).argv
    for flag in (
        "--mcp-config",
        "--allowedTools",
        "--effort",
        "--include-partial-messages",
        "--resume",
        "--bare",
        "--fallback-model",
        "--max-turns",
        "--settings",
        "--dangerously-skip-permissions",
    ):
        assert flag not in argv, flag
    assert not any("mcp__" in arg for arg in argv)
    assert option(argv, "--tools") == "" and "--strict-mcp-config" in argv  # nothing but the reply
    assert argv.count("--model") == 1


def test_quota_probe_model_is_a_parameter(world):
    assert QUOTA_PROBE_MODEL == "claude-haiku-5-5"
    assert option(probe(world).argv, "--model") == QUOTA_PROBE_MODEL
    assert option(probe(world, model="claude-haiku-5-6").argv, "--model") == "claude-haiku-5-6"
    for bad in ("", "--effort", "two words", "new\nline"):
        with pytest.raises(ValueError, match="model"):
            probe(world, model=bad)


def test_quota_probe_binary_and_home_are_parameters(world):
    pinned = Path("/home/someone/.local/share/claude/versions/2.1.317")
    assert probe(world, binary=pinned).argv[0] == str(pinned)
    assert probe(world).argv[0] == "claude"
    shared = probe(world, process_home=None)  # 2b's C5, as for claude_launch
    assert shared.env["HOME"] == str(world.real_home)
    assert shared.argv == probe(world).argv


def test_quota_probe_token_is_cleaned_and_required(world):
    assert probe(world, oauth_token=TOKEN + "\n").env["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN
    for bad in ("", "  \n", "two words", "line\nbreak"):
        with pytest.raises(ValueError, match="oauth_token") as raised:
            probe(world, oauth_token=bad)
        assert bad.strip() == "" or bad not in str(raised.value)  # the value is never echoed


def test_quota_probe_always_starts_a_new_session_so_the_directory_must_be_empty(world):
    (world.workdir / "left-behind").write_text("x")
    with pytest.raises(ValueError, match="not empty"):
        probe(world)
    with pytest.raises(ValueError, match="not a directory"):
        probe(world, workdir=world.workdir / "missing")


# the same tampering, the same refusal: each case changes the world (and maybe an argument) and
# says what the error must name
LAUNCHERS = {"claude_launch": build, "quota_probe": probe}


@pytest.fixture(params=sorted(LAUNCHERS))
def launcher(request):
    return LAUNCHERS[request.param]


def tamper_switch_models_on(world):  # R20
    settings = world.config_dir / "settings.json"
    settings.write_text(
        json.dumps({**CLAUDE_SETTINGS, "switchModelsOnFlag": True}), encoding="utf-8"
    )
    return {}, "switchModelsOnFlag"


def tamper_other_setting(world):
    settings = world.config_dir / "settings.json"
    settings.write_text(json.dumps({**CLAUDE_SETTINGS, "fallbackModel": "x"}), encoding="utf-8")
    return {}, r"settings\.json"


def tamper_settings_not_json(world):
    (world.config_dir / "settings.json").write_text("not json", encoding="utf-8")
    return {}, r"settings\.json"


def tamper_settings_missing(world):
    (world.config_dir / "settings.json").unlink()
    return {}, "write_claude_settings"


def tamper_system_prompt_with_newline(world):
    world.system_prompt_file.write_text(PROMPTS.system + "\n", encoding="utf-8")
    return {}, "system prompt"


def tamper_other_system_prompt(world):
    world.system_prompt_file.write_text("You are a different assistant.", encoding="utf-8")
    return {}, "system prompt"


def tamper_system_prompt_missing(world):
    world.system_prompt_file.unlink()
    return {}, "system prompt"


def tamper_personal_config_dir(world):
    personal = world.real_home / ".claude"
    personal.mkdir()
    (personal / "settings.json").write_text(json.dumps(CLAUDE_SETTINGS), encoding="utf-8")
    return {"config_dir": personal}, "personal"


def tamper_real_home_as_home(world):
    return {"process_home": world.real_home}, "real home"


def tamper_file_in_workdir(world):
    (world.workdir / "left-behind").write_text("x")
    return {}, "not empty"


def tamper_agents_md_above_workdir(world):
    (world.workdir.parent / "AGENTS.md").write_text("the workspace guide")
    return {}, r"AGENTS\.md"


def tamper_claude_local_md_above_workdir(world):
    (world.workdir.parent / "CLAUDE.local.md").write_text("the project's own notes")
    return {}, r"CLAUDE\.local\.md"


TAMPERINGS = {
    "model switching switched on": tamper_switch_models_on,
    "another setting in settings.json": tamper_other_setting,
    "settings.json that is not json": tamper_settings_not_json,
    "settings.json missing": tamper_settings_missing,
    "system prompt with a newline": tamper_system_prompt_with_newline,
    "another system prompt": tamper_other_system_prompt,
    "system prompt file missing": tamper_system_prompt_missing,
    "the user's own configuration directory": tamper_personal_config_dir,
    "the real home as HOME": tamper_real_home_as_home,
    "a file in the working directory": tamper_file_in_workdir,
    "AGENTS.md above the working directory": tamper_agents_md_above_workdir,
    "CLAUDE.local.md above the working directory": tamper_claude_local_md_above_workdir,
    "a relative working directory": lambda world: ({"workdir": Path("cwd")}, "absolute"),
    "a relative configuration directory": lambda world: (
        {"config_dir": Path("cli-home/claude")},
        "absolute",
    ),
    "a relative system prompt file": lambda world: (
        {"system_prompt_file": Path("system.txt")},
        "absolute",
    ),
    "a relative HOME": lambda world: ({"process_home": Path("home")}, "absolute"),
    "a relative binary": lambda world: ({"binary": Path("relative/claude")}, "absolute"),
    "an empty token": lambda world: ({"oauth_token": ""}, "oauth_token"),
}


def test_both_launches_build_from_the_untouched_world(world, launcher):
    launch = launcher(world)
    assert launch.argv[:2] == ["claude", "-p"] and launch.env == expected_env(world)


@pytest.mark.parametrize("name", list(TAMPERINGS))
def test_both_launches_refuse_the_same_tampering(world, launcher, name):
    overrides, pattern = TAMPERINGS[name](world)
    with pytest.raises(ValueError, match=pattern):
        launcher(world, **overrides)
