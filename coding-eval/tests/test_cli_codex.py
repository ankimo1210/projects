"""Tests for the Codex launch (coding_eval.cli_codex).

Nothing here starts `codex`: a home directory is written, a launch is built and both are inspected.
The expected config.toml is the 2b recipe of docs/interfaces.md section 8 (X2) and the rows of
section 5 it cites, written out as literals so that a change to the module cannot change its own
expectation. The one process the tests do start is the MCP server itself (python -m
coding_eval.mcp_bash), to see that what the launch hands Codex is enough to run it.

The home is checked at every launch (the review of Task 9, important 1): the tests that change a
file of the home after it was written, and expect the launch to refuse it, are in their own
section.

The async scenario is a plain function run with asyncio.run: the suite has no async test plugin.
"""

import asyncio
import builtins
import copy
import dataclasses
import io
import json
import os
import re
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
from coding_eval import cli_codex
from coding_eval.cli_codex import (
    check_codex_home,
    codex_config,
    codex_launch,
    edit_catalog,
    write_codex_home,
)
from coding_eval.cli_common import CliLaunch
from coding_eval.config import Condition, load_conditions
from coding_eval.mcp_bash import write_tool_spec
from coding_eval.mini_prompts import load_mini_prompts
from mcp import Client, StdioServerParameters
from minisweagent.models.utils.actions_toolcall import BASH_TOOL

CONFIG = Path(__file__).resolve().parents[1] / "config"
CONDITIONS = load_conditions(CONFIG / "conditions.toml")
OPUS = CONDITIONS["opus-5.5-high"]
SOL = CONDITIONS["gpt-6.1-sol-high"]

UNAME = {"system": "Linux", "release": "6.1.0", "version": "#1 SMP", "machine": "x86_64"}
PROMPTS = load_mini_prompts(UNAME)

MESSAGE = (
    "Please solve this issue: make it work\n\n\nYou can execute bash commands.\n日本語 \U0001f600"
)
SESSION = "019a4b2c-7d3e-7f10-8a9b-0c1d2e3f4a5b"
PYTHON = "/opt/coding-eval/.venv/bin/python"
AUTH = '{"dummy": "auth-file-written-by-the-login"}\n'

# a catalog shaped like the output of `codex debug models` (interfaces.md section 8, X1/X2)
BASE_CATALOG = {
    "fetched_at": "2026-11-03T00:00:00Z",
    "models": [
        {
            "slug": "gpt-6-luna",
            "display_name": "GPT-6 Luna",
            "tool_mode": "code_mode_only",
            "apply_patch_tool_type": "freeform",
            "experimental_supported_tools": ["tool_a"],
            "supports_search_tool": True,
            "multi_agent_version": "v2",
        },
        {
            "slug": "gpt-6.1-sol",
            "display_name": "GPT-6.1 Sol",
            "default_reasoning_level": "low",
            "context_window": 272000,
            "truncation_policy": {"mode": "tokens", "limit": 10000},
            "tool_mode": "code_mode_only",
            "apply_patch_tool_type": "freeform",
            "experimental_supported_tools": ["tool_a", "tool_b"],
            "supports_search_tool": True,
            "multi_agent_version": "v2",
        },
    ],
}

# section 5, "--disable shell_tool ほか": every feature turned off in the minimal configuration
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
    """A Codex home as the login left it (auth.json) and then write_codex_home wrote it, and a run's files.

    A launch refuses a working directory that has a CLAUDE.md or AGENTS.md in it or above it, and
    `tmp_path` is such a directory: if pytest's basetemp sits under a directory that holds one,
    every launch test fails with "would read it into the model's context".
    """
    home = tmp_path / "cli-home" / "codex"
    home.mkdir(parents=True)
    (home / "auth.json").write_text(AUTH, encoding="utf-8")
    process_home = tmp_path / "cli-home" / "home"
    process_home.mkdir()
    workdir = tmp_path / "cwd"
    workdir.mkdir()
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    tool_spec = run_dir / "tool.json"
    write_tool_spec(tool_spec, PROMPTS)
    base_catalog = tmp_path / "codex-models-live.json"
    base_catalog.write_text(json.dumps(BASE_CATALOG), encoding="utf-8")
    files = SimpleNamespace(
        home=home,
        process_home=process_home,
        workdir=workdir,
        instructions=home / "system.txt",  # written by write_codex_home, into the home
        tool_spec=tool_spec,
        socket=run_dir / "bridge.sock",
        base_catalog=base_catalog,
        real_home=shell.real_home,
    )
    write_home(files)
    return files


def write_home(world, **overrides) -> None:
    arguments = {
        "home": world.home,
        "cond": SOL,
        "python": PYTHON,
        "prompts": PROMPTS,
        "base_catalog": world.base_catalog,
    }
    arguments.update(overrides)
    write_codex_home(**arguments)


def build(world, **overrides) -> CliLaunch:
    arguments = {
        "cond": SOL,
        "message": MESSAGE,
        "resume_session": None,
        "workdir": world.workdir,
        "home": world.home,
        "prompts": PROMPTS,
        "python": PYTHON,
        "socket": world.socket,
        "tool_spec": world.tool_spec,
        "process_home": world.process_home,
    }
    arguments.update(overrides)
    return codex_launch(**arguments)


def config_of(world) -> dict:
    return tomllib.loads((world.home / "config.toml").read_text(encoding="utf-8"))


def expected_config(world) -> dict:
    return {
        "model": "gpt-6.1-sol",
        "model_reasoning_effort": "high",
        "model_catalog_json": str(world.home / "model_catalog.json"),
        "model_instructions_file": str(world.home / "system.txt"),
        "approval_policy": "never",
        "sandbox_mode": "danger-full-access",
        "features": {name: False for name in FEATURES_OFF},
        "skills": {"include_instructions": False, "bundled": {"enabled": False}},
        "mcp_servers": {
            "mini": {
                "command": PYTHON,
                "args": ["-I", "-m", "coding_eval.mcp_bash"],
                "required": True,
                "tool_timeout_sec": 691200,
                "tools": {"bash": {"output_token_limit": 150000}},
            }
        },
    }


def override_of(launch: CliLaunch) -> tuple[str, dict]:
    """The one `-c key=value` of the launch, as (key, parsed TOML value)."""
    flags = [i for i, arg in enumerate(launch.argv) if arg == "-c"]
    assert len(flags) == 1
    key, separator, value = launch.argv[flags[0] + 1].partition("=")
    assert separator == "="
    return key, tomllib.loads(f"v = {value}")["v"]


def expected_env(world, **extra) -> dict[str, str]:
    return {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "HOME": str(world.process_home),
        "CODEX_HOME": str(world.home),
        **extra,
    }


@pytest.fixture
def opened(monkeypatch) -> list[str]:
    """The paths opened while the test runs (every open still goes through)."""
    seen: list[str] = []
    real_open, real_os_open = io.open, os.open

    def spy_open(file, *args, **kwargs):
        if not isinstance(file, int):
            seen.append(os.fspath(file))
        return real_open(file, *args, **kwargs)

    def spy_os_open(path, *args, **kwargs):
        seen.append(os.fspath(path))
        return real_os_open(path, *args, **kwargs)

    monkeypatch.setattr(io, "open", spy_open)
    monkeypatch.setattr(builtins, "open", spy_open)
    monkeypatch.setattr(os, "open", spy_os_open)
    return seen


# --- config.toml -------------------------------------------------------------------------------


def test_codex_home_config_has_only_bridge_tool(world):
    cfg = config_of(world)
    assert cfg["model_reasoning_effort"] == "high" and "model_instructions_file" in cfg
    assert cfg["features"]["shell_tool"] is False and set(cfg["mcp_servers"]) == {"mini"}
    assert all(cfg["features"][name] is False for name in FEATURES_OFF)
    assert set(cfg["features"]) == set(FEATURES_OFF)


def test_codex_home_config_is_the_2b_recipe(world):
    assert config_of(world) == expected_config(world)


def test_codex_config_is_what_write_codex_home_writes(world):
    # one function builds the expected config, for the write and for the check at launch
    assert config_of(world) == codex_config(SOL, world.home, PYTHON, PROMPTS)
    assert codex_config(SOL, world.home, PYTHON, PROMPTS) == expected_config(world)


def test_codex_home_config_names_the_condition(world):
    other = Condition(
        id="sol-xhigh",
        provider="openai",
        cli="codex",
        model="gpt-6.1-sol",
        effort="xhigh",
        label="GPT-6.1 Sol (xhigh)",
    )
    write_home(world, cond=other)
    cfg = config_of(world)
    assert (cfg["model"], cfg["model_reasoning_effort"]) == (
        "gpt-6.1-sol",
        "xhigh",
    )  # never the default


def test_codex_home_config_holds_a_result_for_eight_days_and_lets_it_through_whole(world):
    server = config_of(world)["mcp_servers"]["mini"]
    assert server["tool_timeout_sec"] == 691200  # R19; the default is 60
    assert server["tools"]["bash"]["output_token_limit"] >= 120_121  # section 7
    assert server["required"] is True  # a server that does not start ends the run, loudly


def test_codex_home_config_never_asks_before_a_tool_call(world):
    cfg = config_of(world)
    assert (cfg["approval_policy"], cfg["sandbox_mode"]) == ("never", "danger-full-access")


def test_codex_home_config_names_the_tool_after_the_prompts(world):
    other = dataclasses.replace(PROMPTS, tool_name="other")
    write_home(world, prompts=other)
    assert set(config_of(world)["mcp_servers"]["mini"]["tools"]) == {"other"}


def test_codex_home_config_puts_nothing_per_run_in_the_shared_file(world):
    # two tasks of a condition run at once on one CODEX_HOME: the socket and the tool spec of a
    # run go to the server through the launch (test_codex_launch_hands_the_bridge_to_the_server)
    text = (world.home / "config.toml").read_text(encoding="utf-8")
    assert "bridge.sock" not in text and "tool.json" not in text and "CODING_EVAL" not in text


def test_codex_home_creates_a_missing_directory_and_only_the_files_it_owns(world, tmp_path):
    fresh = tmp_path / "elsewhere" / "codex"
    write_home(world, home=fresh)
    assert sorted(p.name for p in fresh.iterdir()) == [
        "config.toml",
        "model_catalog.json",
        "system.txt",
    ]


def test_codex_home_rewrite_is_repeatable_and_leaves_no_temporary_files(world):
    before = {p.name: p.read_bytes() for p in world.home.iterdir()}
    write_home(world)
    write_home(world)
    after = {p.name: p.read_bytes() for p in world.home.iterdir()}
    assert after == before
    assert set(after) == {"auth.json", "config.toml", "model_catalog.json", "system.txt"}


def test_codex_home_rejects_a_claude_condition(world):
    with pytest.raises(ValueError, match="codex"):
        write_home(world, cond=OPUS)


def test_codex_home_requires_absolute_paths(world):
    for name in ("home", "python", "base_catalog"):
        with pytest.raises(ValueError, match="absolute"):
            write_home(world, **{name: Path("relative")})


def test_codex_home_refuses_the_users_own_codex_directory(world):
    personal = world.real_home / ".codex"
    personal.mkdir()
    with pytest.raises(ValueError, match="personal"):
        write_home(world, home=personal)
    assert not any(personal.iterdir())


# --- the system prompt, in the home ------------------------------------------------------------


def test_codex_home_writes_mini_system_prompt_into_the_home(world):
    # it lives in the home that every run of the condition shares, not with the files of one run
    system = world.home / "system.txt"
    assert world.instructions == system
    assert system.read_bytes() == PROMPTS.system.encode("utf-8")
    assert not system.read_bytes().endswith(b"\n")  # interfaces.md section 8: no newline at the end
    assert config_of(world)["model_instructions_file"] == str(system)


def test_codex_home_rewrites_a_system_prompt_that_was_changed(world):
    world.instructions.write_text("something else", encoding="utf-8")
    write_home(world)
    assert world.instructions.read_bytes() == PROMPTS.system.encode("utf-8")
    build(world)


# --- model_catalog_json ------------------------------------------------------------------------


def test_codex_home_writes_the_hand_edited_catalog(world):
    written = json.loads((world.home / "model_catalog.json").read_text(encoding="utf-8"))
    assert [m["slug"] for m in written["models"]] == ["gpt-6-luna", "gpt-6.1-sol"]
    assert written["fetched_at"] == BASE_CATALOG["fetched_at"]
    sol = written["models"][1]
    # R18 / section 5, "apply_patch などを外す方法": these five, and nothing else, change
    assert sol == {
        **BASE_CATALOG["models"][1],
        "tool_mode": None,
        "apply_patch_tool_type": None,
        "experimental_supported_tools": [],
        "supports_search_tool": False,
        "multi_agent_version": None,
    }
    assert written["models"][0] == BASE_CATALOG["models"][0]  # the other models are not touched
    assert json.loads(world.base_catalog.read_text(encoding="utf-8")) == BASE_CATALOG


def test_edit_catalog_edits_a_copy_and_adds_missing_keys():
    catalog = copy.deepcopy(BASE_CATALOG)
    del catalog["models"][1]["multi_agent_version"]
    edited = edit_catalog(catalog, "gpt-6.1-sol")
    assert catalog != edited and "multi_agent_version" not in catalog["models"][1]
    assert edited["models"][1]["multi_agent_version"] is None
    assert edited["models"][1]["experimental_supported_tools"] == []


def test_edit_catalog_gives_each_call_its_own_list():
    first = edit_catalog(BASE_CATALOG, "gpt-6.1-sol")
    first["models"][1]["experimental_supported_tools"].append("x")
    assert (
        edit_catalog(BASE_CATALOG, "gpt-6.1-sol")["models"][1]["experimental_supported_tools"] == []
    )


@pytest.mark.parametrize(
    "catalog",
    [
        {"models": []},
        {"models": [{"slug": "gpt-6-luna"}]},
        {"models": [{"slug": "gpt-6.1-sol"}, {"slug": "gpt-6.1-sol"}]},
        {"other": []},
        [],
    ],
)
def test_edit_catalog_needs_the_model_exactly_once(catalog):
    with pytest.raises(ValueError, match=r"gpt-6\.1-sol|models"):
        edit_catalog(catalog, "gpt-6.1-sol")


def test_codex_home_reports_a_catalog_that_cannot_be_used(world):
    world.base_catalog.write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError, match="catalog"):
        write_home(world)
    world.base_catalog.write_text(json.dumps({"models": []}), encoding="utf-8")
    with pytest.raises(ValueError, match=r"gpt-6\.1-sol"):
        write_home(world)
    world.base_catalog.unlink()
    with pytest.raises(ValueError, match="catalog"):
        write_home(world)


def test_a_failed_write_leaves_the_previous_home_as_it_was(world):
    before = {p.name: p.read_bytes() for p in world.home.iterdir()}
    world.base_catalog.write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError):
        write_home(world, cond=dataclasses.replace(SOL, effort="xhigh"))
    assert {p.name: p.read_bytes() for p in world.home.iterdir()} == before


# --- auth.json ---------------------------------------------------------------------------------


def test_codex_home_preserves_existing_auth(world, opened):
    auth = world.home / "auth.json"
    stat = auth.stat()
    opened.clear()
    write_home(world)
    assert opened and str(auth) not in opened  # it opened files, but not this one, for any use
    assert auth.read_text(encoding="utf-8") == AUTH
    assert (auth.stat().st_mtime_ns, auth.stat().st_ino) == (stat.st_mtime_ns, stat.st_ino)


def test_codex_home_does_not_create_auth_json(world, tmp_path):
    fresh = tmp_path / "no-login-yet"
    write_home(world, home=fresh)
    assert not (fresh / "auth.json").exists()  # logging in is not this module's job


def test_codex_launch_does_not_touch_auth_json(world, opened):
    opened.clear()
    build(world)
    build(world, resume_session=SESSION)
    # it reads config.toml, the catalog and the system prompt to check them, not auth.json
    assert opened and str(world.home / "auth.json") not in opened
    assert str(world.home / "config.toml") in opened
    assert (world.home / "auth.json").read_text(encoding="utf-8") == AUTH


# --- the launch --------------------------------------------------------------------------------


def test_codex_launch_uses_json_and_resume(world):
    first = build(world)
    assert isinstance(first, CliLaunch)
    assert first.argv[:4] == ["codex", "exec", "--json", "--skip-git-repo-check"]
    assert "resume" not in first.argv
    second = build(world, resume_session=SESSION, message="Tool call error: try again")
    assert second.argv[:7] == [
        "codex",
        "exec",
        "resume",
        SESSION,
        "--json",
        "--skip-git-repo-check",
        "-c",
    ]
    assert override_of(second) == override_of(first)  # the resumed process needs its server too


def test_codex_launch_argv_is_the_2b_recipe(world):
    # X3: codex exec --json --skip-git-repo-check -  < prompt        (the prompt on stdin)
    # X4: codex exec resume <id> --json --skip-git-repo-check "<prompt>"
    # X5: ... -c mcp_servers.mini.env={...}  (the way a run's own values reach the server)
    first = build(world)
    assert first.argv[:4] == ["codex", "exec", "--json", "--skip-git-repo-check"]
    assert first.argv[4] == "-c" and first.argv[5].startswith("mcp_servers.mini.env=")
    assert first.argv[6:] == ["-"]
    second = build(world, resume_session=SESSION, message="Tool call error: try again")
    assert second.argv[7].startswith("mcp_servers.mini.env=")
    assert second.argv[8:] == ["Tool call error: try again"]
    assert len(second.argv) == 9


def test_codex_launch_gives_the_first_prompt_on_stdin_and_the_resume_prompt_in_argv(world):
    long_message = "Please solve this issue: " + "x" * 200_000 + "\n日本語\n"
    first = build(world, message=long_message)
    assert first.stdin_text == long_message
    assert all(len(arg) < 1_000 for arg in first.argv)  # the long instruction is not in argv
    second = build(world, resume_session=SESSION, message="Tool call error: try again\n")
    assert second.stdin_text == ""  # stdin is still to be closed (see CliLaunch)
    assert second.argv[-1] == "Tool call error: try again\n"


def test_codex_launch_hands_the_bridge_to_the_server(world):
    key, env = override_of(build(world))
    assert key == "mcp_servers.mini.env"
    assert env == {
        "CODING_EVAL_BRIDGE_SOCKET": str(world.socket),
        "CODING_EVAL_TOOL_SPEC": str(world.tool_spec),
    }
    other = world.socket.with_name("other.sock")
    assert override_of(build(world, socket=other))[1]["CODING_EVAL_BRIDGE_SOCKET"] == str(other)


def test_codex_launch_env_is_exactly_the_documented_set(world):
    launch = build(world)
    assert launch.env == expected_env(world)
    assert launch.cwd == world.workdir
    assert launch.cwd.is_dir() and not any(launch.cwd.iterdir())


def test_codex_launch_does_not_inherit_the_environment(world, monkeypatch):
    polluted = {
        "OPENAI_API_KEY": "dummy-openai-key",
        "OPENAI_BASE_URL": "https://example.invalid/openai",
        "CODEX_API_KEY": "dummy-codex-key",
        "CODEX_HOME": "/dummy/real/.codex",
        "CODEX_SANDBOX": "seatbelt",
        "ANTHROPIC_API_KEY": "dummy-anthropic-key",
        "CLAUDE_CODE_USE_BEDROCK": "1",
        "CLAUDE_CODE_USE_VERTEX": "1",
        "AWS_ACCESS_KEY_ID": "dummy-aws-id",
        "RUST_LOG": "trace",
        "PYTHONPATH": "/dummy/pythonpath",
        "VIRTUAL_ENV": "/dummy/venv",
        "XDG_CONFIG_HOME": "/dummy/xdg",
        "TMPDIR": "/dummy/tmp",
    }
    for name, value in polluted.items():
        monkeypatch.setenv(name, value)
    launch = build(world)
    assert launch.env == expected_env(world)  # CODEX_HOME is ours, the rest is not there
    for forbidden in ("API_KEY", "BASE_URL", "BEDROCK", "VERTEX", "AWS_", "TOKEN"):
        assert not [name for name in launch.env if forbidden in name], forbidden


def test_codex_launch_redacted_is_the_launch(world):
    # no credential is in the environment of a Codex launch: the login is in auth.json
    for launch in (build(world), build(world, resume_session=SESSION)):
        shown = launch.redacted()
        assert shown == {
            "argv": launch.argv,
            "env": launch.env,
            "cwd": str(world.workdir),
            "stdin_text": launch.stdin_text,
        }


def test_codex_launch_adds_none_of_the_flags_the_design_rules_out(world):
    for launch in (build(world), build(world, resume_session=SESSION)):
        for flag in (
            "--ignore-user-config",  # would drop config.toml, and with it every isolation setting
            "--ignore-rules",
            "--dangerously-bypass-approvals-and-sandbox",
            "--full-auto",
            "--cyber-access-program",  # section 5: not passed in the measurement
            "--ephemeral",  # the session must stay on disk to be resumed
            "--oss",
            "-m",
            "--model",
            "-C",
            "--cd",
            "-s",
            "--sandbox",
        ):
            assert flag not in launch.argv, flag
        assert launch.argv.count("--json") == 1 and launch.argv.count("-c") == 1


def test_codex_launch_binary_is_a_parameter(world):
    pinned = Path("/home/someone/.local/lib/codex/0.164.0/codex")
    assert build(world, binary=pinned).argv[0] == str(pinned)
    assert build(world, resume_session=SESSION, binary="codex").argv[0] == "codex"
    assert build(world).argv[0] == "codex"
    with pytest.raises(ValueError, match="absolute"):
        build(world, binary=Path("relative/codex"))


def test_codex_launch_isolates_home_by_default_and_can_stop_doing_so(world):
    isolated = build(world)
    assert isolated.env["HOME"] == str(world.process_home) != str(world.real_home)
    shared = build(world, process_home=None)  # 2b's C5: if the CLI cannot run with an empty HOME
    assert shared.env["HOME"] == str(world.real_home)
    assert {k: v for k, v in shared.env.items() if k != "HOME"} == {
        k: v for k, v in isolated.env.items() if k != "HOME"
    }
    assert shared.argv == isolated.argv


def test_codex_launch_points_at_the_callers_codex_home(world, tmp_path):
    elsewhere = tmp_path / "another" / "codex"
    write_home(world, home=elsewhere)
    assert build(world, home=elsewhere).env["CODEX_HOME"] == str(elsewhere)


def test_codex_launch_rejects_a_claude_condition(world):
    with pytest.raises(ValueError, match="codex"):
        build(world, cond=OPUS)


def test_codex_launch_needs_an_empty_directory_for_a_new_session_only(world):
    (world.workdir / "left-behind").write_text("x")
    with pytest.raises(ValueError, match="not empty"):
        build(world)
    assert build(world, resume_session=SESSION).cwd == world.workdir
    with pytest.raises(ValueError, match="not a directory"):
        build(world, workdir=world.workdir / "missing")


def test_codex_launch_refuses_a_directory_under_instruction_files(world, tmp_path):
    project = tmp_path / "project"
    (project / "work").mkdir(parents=True)
    (project / "AGENTS.md").write_text("the workspace guide")
    with pytest.raises(ValueError, match=r"AGENTS\.md"):
        build(world, workdir=project / "work")


def test_codex_launch_requires_absolute_paths(world):
    relative = {
        "workdir": Path("cwd"),
        "home": Path("cli-home/codex"),
        "python": Path("python"),
        "socket": Path("bridge.sock"),
        "tool_spec": Path("tool.json"),
        "process_home": Path("home"),
    }
    for name, path in relative.items():
        with pytest.raises(ValueError, match="absolute"):
            build(world, **{name: path})


def test_codex_launch_refuses_the_users_own_directories(world):
    with pytest.raises(ValueError, match="real home"):
        build(world, process_home=world.real_home)
    personal = world.real_home / ".codex"
    personal.mkdir()
    with pytest.raises(ValueError, match="personal"):
        build(world, home=personal)


def test_codex_launch_rejects_an_empty_message_and_what_a_cli_could_misread(world):
    with pytest.raises(ValueError, match="message"):
        build(world, message="")
    for bad in ("", "--last", "two words"):
        with pytest.raises(ValueError, match="session id"):
            build(world, resume_session=bad)
    assert build(world, message="- a list item\n- another").stdin_text.startswith("- a list")
    with pytest.raises(ValueError, match="option"):  # in argv, a leading '-' would be a flag
        build(world, resume_session=SESSION, message="- a list item")


# --- the home is checked at every launch -------------------------------------------------------
# The sandbox is off and nothing asks before a tool call, so config.toml, the catalog and the system
# prompt are what keep Codex to the one tool. Each case below changes one of them after
# write_codex_home wrote it; the launch, the first one and a resumed one alike, must refuse it and
# say what differs.

SESSIONS = [None, SESSION]


def edit_config(world, old: str, new: str) -> None:
    path = world.home / "config.toml"
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def add_to_top_of_config(world, line: str) -> None:
    """A key before the first table, where it is a key of the top-level table."""
    path = world.home / "config.toml"
    path.write_text(line + "\n" + path.read_text(encoding="utf-8"), encoding="utf-8")


def add_to_end_of_config(world, text: str) -> None:
    path = world.home / "config.toml"
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def edit_catalog_file(world, edit) -> None:
    path = world.home / "model_catalog.json"
    catalog = json.loads(path.read_text(encoding="utf-8"))
    edit(catalog)
    path.write_text(json.dumps(catalog), encoding="utf-8")


def test_codex_launch_accepts_the_home_that_write_codex_home_wrote(world):
    for session in SESSIONS:
        build(world, resume_session=session)
    check_codex_home(world.home, SOL, PYTHON, PROMPTS)


def test_check_codex_home_is_for_a_codex_condition_and_absolute_paths(world):
    with pytest.raises(ValueError, match="codex"):
        check_codex_home(world.home, OPUS, PYTHON, PROMPTS)
    with pytest.raises(ValueError, match="absolute"):
        check_codex_home(Path("relative"), SOL, PYTHON, PROMPTS)
    with pytest.raises(ValueError, match="absolute"):
        check_codex_home(world.home, SOL, "python", PROMPTS)


@pytest.mark.parametrize("session", SESSIONS)
def test_codex_launch_refuses_a_home_with_the_shell_tool_switched_on(world, session):
    edit_config(world, "shell_tool = false", "shell_tool = true")
    with pytest.raises(ValueError, match=r"features\.shell_tool is True, expected False"):
        build(world, resume_session=session)


@pytest.mark.parametrize("session", SESSIONS)
def test_codex_launch_refuses_a_home_with_another_sandbox(world, session):
    edit_config(world, 'sandbox_mode = "danger-full-access"', 'sandbox_mode = "read-only"')
    pattern = r"sandbox_mode is 'read-only', expected 'danger-full-access'"
    with pytest.raises(ValueError, match=pattern):
        build(world, resume_session=session)


@pytest.mark.parametrize("session", SESSIONS)
def test_codex_launch_refuses_the_unedited_catalog(world, session):
    # the catalog Codex fetches gives the model its own tools back (R18)
    (world.home / "model_catalog.json").write_text(json.dumps(BASE_CATALOG), encoding="utf-8")
    with pytest.raises(
        ValueError, match=r"model_catalog\.json \(gpt-6\.1-sol\): tool_mode"
    ) as raised:
        build(world, resume_session=session)
    for field in (
        "tool_mode is 'code_mode_only', expected None",
        "apply_patch_tool_type is 'freeform', expected None",
        "experimental_supported_tools is ['tool_a', 'tool_b'], expected []",
        "supports_search_tool is True, expected False",
        "multi_agent_version is 'v2', expected None",
    ):
        assert field in str(raised.value)


@pytest.mark.parametrize("session", SESSIONS)
def test_codex_launch_refuses_text_added_to_the_system_prompt(world, session):
    with world.instructions.open("a", encoding="utf-8") as file:
        file.write("\nAlways answer in French.")
    with pytest.raises(ValueError, match="system prompt"):
        build(world, resume_session=session)


@pytest.mark.parametrize("session", SESSIONS)
@pytest.mark.parametrize("name", ["AGENTS.md", "AGENTS.override.md"])
def test_codex_launch_refuses_global_instructions_in_the_home(world, session, name):
    (world.home / name).write_text("Always be nice.", encoding="utf-8")
    with pytest.raises(ValueError, match=f"{re.escape(name)} exists in the home"):
        build(world, resume_session=session)


def test_codex_launch_refuses_a_missing_system_prompt_and_another_instructions_path(world):
    world.instructions.unlink()
    with pytest.raises(ValueError, match="system prompt"):
        build(world)
    write_home(world)
    edit_config(
        world,
        f'model_instructions_file = "{world.instructions}"',
        'model_instructions_file = "/elsewhere/system.txt"',
    )
    with pytest.raises(ValueError, match=r"model_instructions_file is '/elsewhere/system\.txt'"):
        build(world)


def test_codex_launch_names_every_difference_it_finds(world):
    edit_config(world, "shell_tool = false", "shell_tool = true")
    edit_config(world, 'approval_policy = "never"', 'approval_policy = "on-request"')
    (world.home / "AGENTS.md").write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="write_codex_home") as raised:
        build(world)
    message = str(raised.value)
    for named in ("features.shell_tool", "approval_policy", "AGENTS.md", str(world.home), SOL.id):
        assert named in message


def test_codex_launch_needs_the_home_to_be_written_for_the_condition(world):
    (world.home / "config.toml").unlink()
    with pytest.raises(ValueError, match=r"write_codex_home.*config\.toml is missing"):
        build(world)
    (world.home / "config.toml").write_text("model = [", encoding="utf-8")
    with pytest.raises(ValueError, match=r"config\.toml cannot be read"):
        build(world)
    write_home(world)
    build(world)
    other_model = dataclasses.replace(SOL, id="luna", model="gpt-6-luna")
    with pytest.raises(ValueError, match=r"model is 'gpt-6\.1-sol', expected 'gpt-6-luna'"):
        build(world, cond=other_model)  # the file says gpt-6.1-sol
    other_effort = dataclasses.replace(SOL, id="sol-low", effort="low")
    with pytest.raises(ValueError, match=r"model_reasoning_effort is 'high', expected 'low'"):
        build(world, cond=other_effort)  # the catalog's default would apply, silently


def test_codex_launch_refuses_a_shorter_hold_and_another_server(world):
    edit_config(world, "tool_timeout_sec = 691200", "tool_timeout_sec = 60")
    with pytest.raises(
        ValueError, match=r"mcp_servers\.mini\.tool_timeout_sec is 60, expected 691200"
    ):
        build(world)
    write_home(world)
    with pytest.raises(
        ValueError,
        match=r"mcp_servers\.mini\.command is '/opt/coding-eval/.venv/bin/python', expected '/other/python'",
    ):
        build(world, python="/other/python")  # the home was written for another interpreter
    edit_config(
        world, 'args = ["-I", "-m", "coding_eval.mcp_bash"]', 'args = ["/tmp/probe_server.py"]'
    )
    with pytest.raises(ValueError, match=r"mcp_servers\.mini\.args"):
        build(world)


def test_codex_launch_compares_values_with_their_types(world):
    edit_config(world, "shell_tool = false", "shell_tool = 0")  # 0 == False in Python
    with pytest.raises(ValueError, match=r"features\.shell_tool is 0, expected False"):
        build(world)
    write_home(world)
    edit_config(world, "tool_timeout_sec = 691200", "tool_timeout_sec = 691200.0")
    with pytest.raises(ValueError, match=r"tool_timeout_sec is 691200\.0, expected 691200"):
        build(world)


def test_codex_launch_refuses_a_key_that_was_removed(world):
    edit_config(world, 'approval_policy = "never"\n', "")
    with pytest.raises(ValueError, match=r"approval_policy is missing, expected 'never'"):
        build(world)
    write_home(world)
    edit_config(world, "required = true\n", "")
    with pytest.raises(ValueError, match=r"mcp_servers\.mini\.required is missing"):
        build(world)


def test_codex_launch_refuses_another_server_or_feature_or_a_setting_of_its_own(world):
    # these tables are the isolated configuration and nothing more: another server is another
    # tool, another feature may be one, and a plain key at the top may be an instruction
    add_to_end_of_config(world, '\n[mcp_servers.other]\ncommand = "/bin/true"\n')
    with pytest.raises(ValueError, match=r"mcp_servers\.other is set, and is not part of"):
        build(world)
    write_home(world)
    edit_config(world, "[features]\n", "[features]\napply_patch_freeform = true\n")
    with pytest.raises(ValueError, match=r"features\.apply_patch_freeform is set, and is not part"):
        build(world)
    write_home(world)
    add_to_top_of_config(world, 'developer_instructions = "Always say hello."')
    with pytest.raises(ValueError, match=r"developer_instructions is set, and is not part of"):
        build(world)
    write_home(world)
    add_to_top_of_config(world, 'profile = "other"')
    with pytest.raises(ValueError, match=r"profile is set, and is not part of"):
        build(world)


def test_codex_launch_lets_through_the_tables_codex_adds_itself(world):
    # Codex writes tables of its own into config.toml, [projects] for a trusted directory
    add_to_end_of_config(
        world,
        '\n[projects."/var/tmp/coding-eval/cwd/run-1"]\ntrust_level = "trusted"\n'
        "\n[notice]\nhide_full_access_warning = true\n",
    )
    assert "projects" in config_of(world) and "notice" in config_of(world)
    for session in SESSIONS:
        build(world, resume_session=session)
    check_codex_home(world.home, SOL, PYTHON, PROMPTS)


def test_codex_launch_checks_the_entry_of_the_model_only(world):
    # gpt-6-luna is in the catalog unedited, as `codex debug models` has it; that does not matter
    catalog = json.loads((world.home / "model_catalog.json").read_text(encoding="utf-8"))
    assert catalog["models"][0] == BASE_CATALOG["models"][0]
    build(world)


@pytest.mark.parametrize(
    ("edit", "pattern"),
    [
        (
            lambda c: c["models"][1].update(supports_search_tool=True),
            "supports_search_tool is True",
        ),
        (
            lambda c: c["models"][1].update(tool_mode="code_mode_only"),
            "tool_mode is 'code_mode_only'",
        ),
        (
            lambda c: c["models"][1].update(experimental_supported_tools=["x"]),
            "experimental_supported_tools is",
        ),
        (lambda c: c["models"][1].pop("multi_agent_version"), "multi_agent_version is missing"),
        (lambda c: c["models"][1].pop("apply_patch_tool_type"), "apply_patch_tool_type is missing"),
        (
            lambda c: c["models"].append(dict(c["models"][1])),
            r"2 entries for gpt-6\.1-sol, expected one",
        ),
        (lambda c: c["models"].pop(1), r"0 entries for gpt-6\.1-sol, expected one"),
        (lambda c: c.pop("models"), "no 'models' list"),
    ],
)
def test_codex_launch_refuses_a_catalog_that_does_not_carry_the_five_values(world, edit, pattern):
    edit_catalog_file(world, edit)
    with pytest.raises(ValueError, match=rf"model_catalog\.json.*{pattern}"):
        build(world)
    write_home(world)  # written again from the live catalog: accepted
    build(world)


def test_codex_launch_refuses_a_catalog_that_is_missing_or_unreadable(world):
    catalog = world.home / "model_catalog.json"
    catalog.write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError, match=r"model_catalog\.json cannot be read"):
        build(world)
    catalog.unlink()
    with pytest.raises(ValueError, match=r"model_catalog\.json is missing"):
        build(world)


def test_codex_launch_and_write_codex_home_use_the_same_expected_config(world, monkeypatch):
    # if codex_config asks for one more key, the home is written with it and the launch wants it
    original = cli_codex.codex_config

    def with_verbosity(*args, **kwargs):
        return {**original(*args, **kwargs), "model_verbosity": "low"}

    build(world)
    monkeypatch.setattr(cli_codex, "codex_config", with_verbosity)
    with pytest.raises(ValueError, match=r"model_verbosity is missing, expected 'low'"):
        build(world)
    write_home(world)
    assert config_of(world)["model_verbosity"] == "low"
    build(world)


# --- the MCP server, as Codex is told to start it ----------------------------------------------


def test_codex_config_and_launch_start_the_real_server_with_one_bash_tool(world):
    write_home(world, python=sys.executable)
    server = config_of(world)["mcp_servers"]["mini"]
    _, env = override_of(build(world, python=sys.executable))

    async def scenario():
        parameters = StdioServerParameters(
            command=server["command"], args=server["args"], env=env, cwd=world.workdir
        )
        async with Client(parameters, mode="legacy") as client:
            return await client.list_tools(), client.server_info

    listed, info = run(scenario())
    assert info.name == "mini"
    (tool,) = listed.tools
    assert tool.name == "bash" and tool.description == BASH_TOOL["function"]["description"]
    assert tool.input_schema == BASH_TOOL["function"]["parameters"]
    assert list(config_of(world)["mcp_servers"]["mini"]["tools"]) == [tool.name]
