"""Tests for what both CLI launches share (coding_eval.cli_common).

The shared parts are the launch record (and how it prints), the environment a CLI process gets,
the TOML text written for Codex, the checks on the directories a CLI is pointed at, and the
atomic writer of the config files. The expected values come from docs/interfaces.md (section 4,
section 5, section 7 and the 2b recipes in section 8), written out here as literals.
"""

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from coding_eval.cli_common import (
    INHERITED_ENV,
    INSTRUCTION_FILES,
    MASK,
    MAX_HOLD_MS,
    MAX_HOLD_SEC,
    MCP_SERVER_ARGS,
    OBSERVATION_TOKEN_LIMIT,
    SECRET_ENV_NAMES,
    CliLaunch,
    build_env,
    check_process_home,
    check_session_id,
    check_system_prompt_file,
    check_workdir,
    dump_toml,
    mcp_server_env,
    reject_personal_dir,
    require_absolute,
    toml_string,
    toml_value,
    write_system_prompt,
    write_text_atomic,
)
from coding_eval.mini_prompts import load_mini_prompts, render_observation

UNAME = {"system": "Linux", "release": "6.1.0", "version": "#1 SMP", "machine": "x86_64"}
PROMPTS = load_mini_prompts(UNAME)

# values that must never reach a CLI process: API keys and billing switches (subscription only),
# and settings of the shell this test runs in that would override the launch's own
POLLUTION = {
    "ANTHROPIC_API_KEY": "dummy-anthropic-key",
    "ANTHROPIC_AUTH_TOKEN": "dummy-anthropic-auth",
    "ANTHROPIC_BASE_URL": "https://example.invalid/anthropic",
    "OPENAI_API_KEY": "dummy-openai-key",
    "OPENAI_BASE_URL": "https://example.invalid/openai",
    "CODEX_API_KEY": "dummy-codex-key",
    "CLAUDE_CODE_USE_BEDROCK": "1",
    "CLAUDE_CODE_USE_VERTEX": "1",
    "CLAUDE_CODE_USE_FOUNDRY": "1",
    "AWS_ACCESS_KEY_ID": "dummy-aws-id",
    "GOOGLE_APPLICATION_CREDENTIALS": "/dummy/credentials.json",
    "CLAUDE_CODE_OAUTH_TOKEN": "dummy-token-from-the-shell",
    "CLAUDE_CONFIG_DIR": "/dummy/real/.claude",
    "CLAUDE_CODE_EFFORT_LEVEL": "low",
    "CLAUDE_EFFORT": "low",
    "MAX_THINKING_TOKENS": "1",
    "CLAUDECODE": "1",
    "CLAUDE_CODE_ENTRYPOINT": "cli",
    "CODEX_HOME": "/dummy/real/.codex",
    "PYTHONPATH": "/dummy/pythonpath",
    "VIRTUAL_ENV": "/dummy/venv",
    "TMPDIR": "/dummy/tmp",
    "XDG_CONFIG_HOME": "/dummy/xdg",
}


def make_launch(env: dict[str, str]) -> CliLaunch:
    return CliLaunch(argv=["claude", "-p"], env=env, cwd=Path("/work/cwd"), stdin_text="hello")


# --- limits ------------------------------------------------------------------------------------


def test_hold_limits_are_eight_days():
    # R19: a hold lasts until the weekly quota returns, at most 8 days
    assert MAX_HOLD_SEC == 691_200 == 8 * 24 * 3600
    assert MAX_HOLD_MS == 691_200_000


def test_observation_limit_covers_the_largest_mini_observation():
    # interfaces.md section 1.3: 100,000 characters outside the BMP give the 120,121-character
    # maximum; section 7 asks both CLIs to let it through whole
    largest = render_observation(0, "\U0001f600" * 100_000)
    assert len(largest) == 120_121
    assert OBSERVATION_TOKEN_LIMIT >= len(largest)


def test_mcp_server_command_runs_the_bash_server_module_in_isolated_mode():
    assert MCP_SERVER_ARGS == ("-I", "-m", "coding_eval.mcp_bash")


def test_instruction_files_are_the_ones_the_clis_read_from_the_working_directory():
    # docs/interfaces.md section 4 (CLAUDE.md and CLAUDE.local.md, or AGENTS.md instead) and Codex
    assert INSTRUCTION_FILES == ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENTS.override.md")


def test_mcp_server_env_names_the_bridge_socket_and_the_tool_spec():
    env = mcp_server_env(Path("/run/bridge.sock"), Path("/run/tool.json"))
    assert env == {
        "CODING_EVAL_BRIDGE_SOCKET": "/run/bridge.sock",
        "CODING_EVAL_TOOL_SPEC": "/run/tool.json",
    }


def test_the_launch_modules_import_neither_mini_nor_harbor():
    # importing minisweagent creates its config directory and reads a .env (see mini_prompts); a
    # launch is built without any of that
    code = (
        "import sys, coding_eval.cli_claude, coding_eval.cli_codex, coding_eval.cli_common;"
        "print([m for m in ('minisweagent', 'harbor', 'coding_eval.mini_prompts') if m in sys.modules])"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True, timeout=60
    )
    assert result.stdout.strip() == "[]"


# --- the launch record -------------------------------------------------------------------------


SECRET_TOKEN = "dummy-oauth-token-for-redaction"


def test_secret_env_names_are_an_explicit_list():
    assert SECRET_ENV_NAMES == {
        "CLAUDE_CODE_OAUTH_TOKEN",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
    }
    assert MASK == "***"
    assert "MAX_MCP_OUTPUT_TOKENS" not in SECRET_ENV_NAMES  # a size, not a secret


def test_launch_repr_and_str_hide_secret_env_values():
    secrets = {
        "CLAUDE_CODE_OAUTH_TOKEN": "dummy-oauth-token-1",
        "ANTHROPIC_API_KEY": "dummy-api-key-2",
        "OPENAI_API_KEY": "dummy-api-key-3",
        "codex_api_key": "dummy-api-key-4",  # names are compared without regard to case
    }
    plain = {"PATH": "/usr/bin", "HOME": "/work/home", "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1"}
    launch = make_launch({**plain, **secrets})
    for text in (repr(launch), str(launch), f"{launch}", f"{launch!r}"):
        for value in secrets.values():
            assert value not in text
        for name in secrets:  # the names stay, so a log says which variable was set
            assert name in text
        for value in plain.values():
            assert value in text
        assert "claude" in text and "/work/cwd" in text and "hello" in text
    # only the printed form is masked
    assert launch.env["CLAUDE_CODE_OAUTH_TOKEN"] == "dummy-oauth-token-1"
    assert launch.env["ANTHROPIC_API_KEY"] == "dummy-api-key-2"


def test_launch_repr_prints_the_value_of_a_variable_that_only_has_token_or_key_in_its_name():
    # the mask goes by an explicit list of names, not by a substring: a log has to show the size
    env = {
        "MAX_MCP_OUTPUT_TOKENS": "150000",
        "CACHE_KEY_VERSION": "7",
        "CLAUDE_CODE_OAUTH_TOKEN": SECRET_TOKEN,
    }
    launch = make_launch(env)
    for text in (repr(launch), str(launch)):
        assert "'MAX_MCP_OUTPUT_TOKENS': '150000'" in text
        assert "'CACHE_KEY_VERSION': '7'" in text
        assert SECRET_TOKEN not in text
    assert launch.redacted()["env"] == {
        "MAX_MCP_OUTPUT_TOKENS": "150000",
        "CACHE_KEY_VERSION": "7",
        "CLAUDE_CODE_OAUTH_TOKEN": "***",
    }


def test_redacted_never_contains_the_token():
    launch = CliLaunch(
        argv=["claude", "-p", f"--passed-by-mistake={SECRET_TOKEN}"],
        env={
            "PATH": "/usr/bin",
            "CLAUDE_CODE_OAUTH_TOKEN": SECRET_TOKEN,
            "COPIED": f"prefix-{SECRET_TOKEN}-suffix",
        },
        cwd=Path(f"/work/{SECRET_TOKEN}"),
        stdin_text=f"the token is {SECRET_TOKEN}, twice: {SECRET_TOKEN}",
    )
    shown = launch.redacted()
    for text in (json.dumps(shown), repr(shown), repr(launch), str(launch)):
        assert SECRET_TOKEN not in text
    assert shown["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "***"
    assert shown["env"]["COPIED"] == "prefix-***-suffix"  # every copy of the value goes
    assert shown["argv"][2] == "--passed-by-mistake=***"
    assert shown["stdin_text"] == "the token is ***, twice: ***"
    # the launch itself is not changed: the process has to get the token
    assert launch.env["CLAUDE_CODE_OAUTH_TOKEN"] == SECRET_TOKEN
    assert launch.argv[2] == f"--passed-by-mistake={SECRET_TOKEN}"


def test_redacted_changes_nothing_but_the_secrets():
    launch = make_launch(
        {
            "PATH": "/usr/bin",
            "CLAUDE_CODE_OAUTH_TOKEN": SECRET_TOKEN,
            "MAX_MCP_OUTPUT_TOKENS": "150000",
        }
    )
    assert launch.redacted() == {
        "argv": ["claude", "-p"],
        "env": {
            "PATH": "/usr/bin",
            "CLAUDE_CODE_OAUTH_TOKEN": "***",
            "MAX_MCP_OUTPUT_TOKENS": "150000",
        },
        "cwd": "/work/cwd",
        "stdin_text": "hello",
    }
    assert make_launch({"A": "1"}).redacted()["env"] == {"A": "1"}  # nothing to hide


def test_redacted_is_plain_data_that_is_a_copy():
    launch = make_launch({"PATH": "/usr/bin", "CLAUDE_CODE_OAUTH_TOKEN": SECRET_TOKEN})
    shown = launch.redacted()
    assert json.loads(json.dumps(shown)) == shown  # it can be logged as JSON
    shown["env"]["PATH"] = "changed"
    shown["argv"].append("changed")
    assert launch.env["PATH"] == "/usr/bin" and launch.argv == ["claude", "-p"]


def test_redacted_hides_a_secret_that_another_secret_contains():
    launch = CliLaunch(
        argv=["claude"],
        env={"ANTHROPIC_API_KEY": "dummy-key", "OPENAI_API_KEY": "dummy-key-with-more"},
        cwd=Path("/work/cwd"),
        stdin_text="seen: dummy-key-with-more and dummy-key",
    )
    assert launch.redacted()["stdin_text"] == "seen: *** and ***"  # the longer one goes first


def test_redacted_does_not_blank_text_when_a_secret_is_empty():
    launch = make_launch({"CLAUDE_CODE_OAUTH_TOKEN": ""})
    shown = launch.redacted()
    assert shown["stdin_text"] == "hello" and shown["argv"] == ["claude", "-p"]
    assert shown["env"] == {"CLAUDE_CODE_OAUTH_TOKEN": "***"}


def test_launch_is_a_value_object():
    a, b = make_launch({"A": "1"}), make_launch({"A": "1"})
    assert a == b and a != make_launch({"A": "2"})
    with pytest.raises(AttributeError):
        a.cwd = Path("/elsewhere")  # type: ignore[misc]


# --- the environment of a CLI process ----------------------------------------------------------


def test_environment_allowlist_is_small_and_names_no_credentials():
    assert set(INHERITED_ENV) == {"PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ"}


def test_build_env_copies_only_the_allowlist(monkeypatch, tmp_path):
    for name, value in POLLUTION.items():
        monkeypatch.setenv(name, value)
    for name in INHERITED_ENV:
        monkeypatch.setenv(name, f"inherited-{name}")
    monkeypatch.setenv("HOME", "/real/home")
    env = build_env({}, process_home=tmp_path)
    assert env == {**{name: f"inherited-{name}" for name in INHERITED_ENV}, "HOME": str(tmp_path)}


def test_build_env_skips_allowlisted_names_that_are_not_set(monkeypatch, tmp_path):
    for name in INHERITED_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PATH", "/usr/bin")
    assert build_env({}, process_home=tmp_path) == {"PATH": "/usr/bin", "HOME": str(tmp_path)}


def test_build_env_isolated_home_replaces_the_real_one(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", "/real/home")
    assert build_env({}, process_home=tmp_path)["HOME"] == str(tmp_path)


def test_build_env_without_isolation_passes_the_real_home(monkeypatch):
    monkeypatch.setenv("HOME", "/real/home")
    assert build_env({}, process_home=None)["HOME"] == "/real/home"
    monkeypatch.delenv("HOME")
    assert "HOME" not in build_env({}, process_home=None)


def test_build_env_explicit_values_win_over_inherited_ones(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", "/usr/bin")
    env = build_env({"PATH": "/pinned/bin", "CLAUDE_CONFIG_DIR": "/cfg"}, process_home=tmp_path)
    assert env["PATH"] == "/pinned/bin" and env["CLAUDE_CONFIG_DIR"] == "/cfg"


def test_build_env_returns_a_new_dict_and_leaves_os_environ_alone(monkeypatch, tmp_path):
    before = dict(os.environ)
    env = build_env({"NEW_VARIABLE": "1"}, process_home=tmp_path)
    env["ANOTHER"] = "2"
    assert dict(os.environ) == before and env is not os.environ


def test_build_env_rejects_non_string_values(tmp_path):
    with pytest.raises(TypeError):
        build_env({"N": 1}, process_home=tmp_path)  # type: ignore[dict-item]


# --- TOML text ---------------------------------------------------------------------------------

TRICKY_STRINGS = [
    "plain",
    "",
    'with "quotes"',
    "single 'quotes'",
    "back\\slash",
    "ends with a backslash\\",
    "line\nbreak",
    "tab\there",
    "carriage\rreturn",
    "bell\x07",
    "del\x7f",
    "nul\x00inside",
    "日本語 and ｆｕｌｌｗｉｄｔｈ",
    "emoji \U0001f600 outside the BMP",
    "   line separators",
    'a = "b"',
    "[table]",
    "# not a comment",
    "/home/example/projects/_data/coding-eval/cli-home/codex",
]


@pytest.mark.parametrize("text", TRICKY_STRINGS)
def test_toml_string_round_trips_through_tomllib(text):
    assert tomllib.loads(f"v = {toml_string(text)}") == {"v": text}


def test_dump_toml_round_trips_nested_tables_arrays_and_scalars():
    data = {
        "model": "gpt-6.1-sol",
        "enabled": False,
        "count": 3,
        "ratio": 0.5,
        "huge": 691200,
        "args": ["-I", "-m", "with space"],
        "matrix": [[1, 2], [3]],
        "features": {"a": False, "b": True},
        "mcp_servers": {
            "mini": {
                "command": "/usr/bin/python",
                "env_vars": ["A", "B"],
                "tools": {"bash": {"output_token_limit": 5}},
            }
        },
        "needs quoting": {"dotted.key": 1, "ünï": 2, "": 3},
        "empty": {},
    }
    assert tomllib.loads(dump_toml(data)) == data


def test_dump_toml_writes_top_level_keys_before_tables_whatever_the_order():
    data = {"table": {"x": 1}, "top": 2, "later": {"y": {"z": 3}}, "last": "done"}
    parsed = tomllib.loads(dump_toml(data))
    assert parsed == data
    text = dump_toml(data)
    assert text.index("top = ") < text.index("[table]") and text.index("last = ") < text.index("[")


def test_dump_toml_is_deterministic_and_ends_with_one_newline():
    data = {"b": 1, "a": {"y": 2, "x": 1}}
    assert dump_toml(data) == dump_toml(dict(data))
    assert dump_toml(data).endswith("\n") and not dump_toml(data).endswith("\n\n")
    assert dump_toml({}) == ""


def test_toml_value_inline_table_round_trips():
    value = {"CODING_EVAL_BRIDGE_SOCKET": "/tmp/ce-x/bridge.sock", "odd key": 'q"uo\\te', "n": 1}
    assert tomllib.loads(f"v = {toml_value(value)}") == {"v": value}


@pytest.mark.parametrize("bad", [None, {1, 2}, b"bytes", float("nan"), float("inf"), object()])
def test_toml_value_rejects_what_toml_cannot_hold(bad):
    with pytest.raises((TypeError, ValueError)):
        toml_value(bad)


def test_toml_rejects_non_string_keys():
    with pytest.raises(TypeError):
        dump_toml({1: "a"})  # type: ignore[dict-item]


def test_toml_value_keeps_bool_apart_from_int():
    assert toml_value(True) == "true" and toml_value(False) == "false" and toml_value(1) == "1"


# --- directories -------------------------------------------------------------------------------


def test_require_absolute_returns_the_path_and_rejects_relative_ones(tmp_path):
    assert require_absolute(tmp_path, "config_dir") == tmp_path
    assert require_absolute(str(tmp_path), "config_dir") == tmp_path
    with pytest.raises(ValueError, match=r"config_dir.*absolute"):
        require_absolute(Path("relative/dir"), "config_dir")


def test_check_workdir_accepts_an_empty_directory(tmp_path):
    work = tmp_path / "cwd"
    work.mkdir()
    check_workdir(work, fresh=True)
    check_workdir(work, fresh=False)


def test_check_workdir_rejects_a_missing_path_and_a_file(tmp_path):
    with pytest.raises(ValueError, match="not a directory"):
        check_workdir(tmp_path / "missing", fresh=True)
    (tmp_path / "file").write_text("x")
    with pytest.raises(ValueError, match="not a directory"):
        check_workdir(tmp_path / "file", fresh=False)


def test_check_workdir_rejects_a_relative_path():
    with pytest.raises(ValueError, match="absolute"):
        check_workdir(Path("."), fresh=True)


def test_check_workdir_fresh_session_needs_an_empty_directory(tmp_path):
    work = tmp_path / "cwd"
    work.mkdir()
    (work / "leftover.txt").write_text("x")
    with pytest.raises(ValueError, match="not empty"):
        check_workdir(work, fresh=True)


def test_check_workdir_resume_allows_what_the_cli_left_behind(tmp_path):
    work = tmp_path / "cwd"
    work.mkdir()
    (work / "left-by-the-cli").write_text("x")
    check_workdir(work, fresh=False)


@pytest.mark.parametrize("name", INSTRUCTION_FILES)
def test_check_workdir_rejects_instruction_files_in_an_ancestor(tmp_path, name):
    (tmp_path / name).write_text("instructions that would reach the model")
    work = tmp_path / "a" / "b"
    work.mkdir(parents=True)
    for fresh in (True, False):
        with pytest.raises(ValueError, match=name):
            check_workdir(work, fresh=fresh)


@pytest.mark.parametrize("name", INSTRUCTION_FILES)
def test_check_workdir_rejects_instruction_files_in_the_directory_itself(tmp_path, name):
    work = tmp_path / "cwd"
    work.mkdir()
    (work / name).write_text("instructions that would reach the model")
    with pytest.raises(ValueError, match=name):
        check_workdir(work, fresh=False)


def test_check_workdir_follows_symlinks_to_the_real_location(tmp_path):
    project = tmp_path / "project"
    (project / "empty").mkdir(parents=True)
    (project / "CLAUDE.md").write_text("project instructions")
    link = tmp_path / "link"
    link.symlink_to(project / "empty")
    with pytest.raises(ValueError, match=r"CLAUDE\.md"):
        check_workdir(link, fresh=True)


def test_check_process_home_needs_an_existing_directory_that_is_not_the_real_home(
    monkeypatch, tmp_path
):
    real = tmp_path / "real-home"
    real.mkdir()
    monkeypatch.setenv("HOME", str(real))
    isolated = tmp_path / "isolated"
    isolated.mkdir()
    check_process_home(isolated)
    with pytest.raises(ValueError, match="not a directory"):
        check_process_home(tmp_path / "missing")
    with pytest.raises(ValueError, match="real home"):
        check_process_home(real)
    link = tmp_path / "link-to-home"
    link.symlink_to(real)
    with pytest.raises(ValueError, match="real home"):
        check_process_home(link)
    with pytest.raises(ValueError, match="absolute"):
        check_process_home(Path("relative"))


def test_reject_personal_dir_refuses_the_users_claude_and_codex_directories(monkeypatch, tmp_path):
    home = tmp_path / "real-home"
    for name in (".claude", ".codex"):
        (home / name / "deeper").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    for personal in (home / ".claude", home / ".claude" / "deeper", home / ".codex"):
        with pytest.raises(ValueError, match="personal"):
            reject_personal_dir(personal, "config_dir")
    link = tmp_path / "innocent-name"
    link.symlink_to(home / ".claude")
    with pytest.raises(ValueError, match="personal"):
        reject_personal_dir(link, "config_dir")
    reject_personal_dir(home / "projects" / "cli-home" / "claude", "config_dir")
    reject_personal_dir(tmp_path / "cli-home" / "codex", "home")


# --- the system prompt file --------------------------------------------------------------------


def test_write_system_prompt_writes_mini_system_exactly(tmp_path):
    path = tmp_path / "system.txt"
    write_system_prompt(path, PROMPTS)
    assert path.read_bytes() == PROMPTS.system.encode("utf-8")
    assert not path.read_bytes().endswith(b"\n")  # interfaces.md section 8: no newline at the end


def test_check_system_prompt_file_requires_the_exact_text(tmp_path):
    path = tmp_path / "system.txt"
    write_system_prompt(path, PROMPTS)
    check_system_prompt_file(path, PROMPTS)
    path.write_text(PROMPTS.system + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="system prompt"):
        check_system_prompt_file(path, PROMPTS)
    path.write_text("You are a different assistant.", encoding="utf-8")
    with pytest.raises(ValueError, match="system prompt"):
        check_system_prompt_file(path, PROMPTS)
    with pytest.raises(ValueError, match="system prompt"):
        check_system_prompt_file(tmp_path / "missing.txt", PROMPTS)
    with pytest.raises(ValueError, match="absolute"):
        check_system_prompt_file(Path("system.txt"), PROMPTS)


# --- files -------------------------------------------------------------------------------------


def test_write_text_atomic_replaces_the_file_and_leaves_nothing_else(tmp_path):
    path = tmp_path / "config.toml"
    write_text_atomic(path, "first\n")
    write_text_atomic(path, "second\n")
    assert path.read_text(encoding="utf-8") == "second\n"
    assert [p.name for p in tmp_path.iterdir()] == ["config.toml"]


def test_write_text_atomic_writes_utf8_without_newline_translation(tmp_path):
    path = tmp_path / "x.json"
    write_text_atomic(path, "日本語\r\nline\n")
    assert path.read_bytes() == "日本語\r\nline\n".encode()


def test_write_text_atomic_failure_keeps_the_old_file_and_cleans_up(tmp_path):
    path = tmp_path / "config.toml"
    write_text_atomic(path, "old\n")
    with pytest.raises(UnicodeEncodeError):
        write_text_atomic(path, "lone surrogate \ud800")
    assert path.read_text(encoding="utf-8") == "old\n"
    assert [p.name for p in tmp_path.iterdir()] == ["config.toml"]


def test_write_text_atomic_is_json_friendly(tmp_path):
    path = tmp_path / "x.json"
    write_text_atomic(path, json.dumps({"a": 1}) + "\n")
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 1}


# --- session ids -------------------------------------------------------------------------------


def test_check_session_id_accepts_a_uuid_and_returns_it():
    uuid = "7f9f9a2e-1b3c-4c5d-8e9f-0a1b2c3d4e5f"
    assert check_session_id(uuid) == uuid


@pytest.mark.parametrize(
    "bad", ["", " ", "has space", "new\nline", "-looks-like-an-option", "--last"]
)
def test_check_session_id_rejects_what_a_cli_could_misread(bad):
    with pytest.raises(ValueError, match="session id"):
        check_session_id(bad)
