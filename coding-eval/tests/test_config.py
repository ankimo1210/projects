"""Tests for config loading: conditions, run settings and the task set."""

import math
from datetime import time
from pathlib import Path

import pytest
from coding_eval.config import (
    Condition,
    RunSettings,
    TaskSet,
    load_conditions,
    load_run_settings,
    load_task_set,
)

CONFIG = Path(__file__).resolve().parents[1] / "config"

TB4_SOFTWARE_TASKS = (
    "bun-sourcemap-leak",
    "cumulative-layout-shift",
    "data-anonymization",
    "distributed-dedup",
    "kv-live-surgery",
    "live-database-cutover",
    "mvcc-lsm-compaction",
    "nextjs-performance",
    "ontology-kg-querying",
    "payments-pipeline-fix",
    "photonic-waveguide-routing",
    "react-lead-form",
    "rs-archive-clone",
    "session-window-debug",
    "telecom-entity-resolution",
    "vba-userform-port",
    "vf2-speedup-networkx",
    "wal-recovery-ordering",
)

CONDITION_TOML = """
[[condition]]
id = "{id}"
provider = "{provider}"
cli = "{cli}"
model = "some-model"
effort = "high"
label = "Some Model (high)"
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "settings.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_task_set_has_18_software_tasks():
    ts = load_task_set(CONFIG / "tasks.toml")
    assert ts.version == "4.0.0" and ts.commit.startswith("452bf305")
    assert len(ts.tasks) == 18 and "wal-recovery-ordering" in ts.tasks


def test_task_set_pins_dataset_commit_and_run_order():
    assert load_task_set(CONFIG / "tasks.toml") == TaskSet(
        dataset="terminal-bench/terminal-bench",
        version="4.0.0",
        commit="452bf305c6daa62fc59061d22133a7cbc7c1572e",
        tasks=TB4_SOFTWARE_TASKS,
    )


def test_run_settings_defaults_match_spec():
    s = load_run_settings(CONFIG / "run.toml")
    assert (s.step_limit, s.active_time_limit_sec, s.weekly_cap_points) == (500, 28800, 25.0)
    assert (s.night_start, s.night_end, s.tz) == (time(0), time(8), "Asia/Tokyo")


def test_run_settings_dataclass_defaults():
    assert RunSettings() == RunSettings(
        step_limit=500,
        active_time_limit_sec=28800,
        night_start=time(0),
        night_end=time(8),
        tz="Asia/Tokyo",
        weekly_cap_points=25.0,
        concurrency=2,
        hollow_missing_usage_frac=0.05,
        bootstrap_resamples=10000,
        seed=20261103,
        invalid_retry_limit=2,
        data_root=(Path.home() / "projects/_data/coding-eval"),
        codex_weekly_run_cap=None,
        claude_binary=(Path.home() / "projects/_data/coding-eval/bin/claude-2.1.317"),
        codex_binary=(Path.home() / "projects/_data/coding-eval/bin/codex-0.164.0"),
        max_step_floor_pct=1.0,
    )


def test_run_toml_names_the_pinned_cli_binaries_and_the_step_floor():
    # R40/R21: only the pinned copies are launched; R49: readings come in whole points
    s = load_run_settings(CONFIG / "run.toml")
    assert s.claude_binary == (Path.home() / "projects/_data/coding-eval/bin/claude-2.1.317")
    assert s.codex_binary == (Path.home() / "projects/_data/coding-eval/bin/codex-0.164.0")
    assert s.max_step_floor_pct == 1.0
    text = (CONFIG / "run.toml").read_text(encoding="utf-8")
    for key in ("claude_binary", "codex_binary", "max_step_floor_pct"):
        assert f"\n{key} = " in text  # spelled out, not left to the default


def test_load_run_settings_reads_the_binaries_as_paths(tmp_path):
    text = 'claude_binary = "/opt/claude-9"\ncodex_binary = "/opt/codex-9"\n'
    text += "max_step_floor_pct = 2.5\n"
    s = load_run_settings(write(tmp_path, text))
    assert (s.claude_binary, s.codex_binary) == (Path("/opt/claude-9"), Path("/opt/codex-9"))
    assert isinstance(s.claude_binary, Path) and isinstance(s.codex_binary, Path)
    assert s.max_step_floor_pct == 2.5


@pytest.mark.parametrize("floor", [-0.5, math.nan, math.inf])
def test_run_settings_refuse_a_step_floor_that_is_no_number_of_points(floor):
    with pytest.raises(ValueError, match="max_step_floor_pct"):
        RunSettings(max_step_floor_pct=floor)


@pytest.mark.parametrize("value", ["-1.0", "nan", "inf"])
def test_load_run_settings_refuses_a_step_floor_that_is_no_number_of_points(tmp_path, value):
    with pytest.raises(ValueError, match="max_step_floor_pct"):
        load_run_settings(write(tmp_path, f"max_step_floor_pct = {value}\n"))


def test_a_step_floor_of_zero_is_allowed():
    assert RunSettings(max_step_floor_pct=0.0).max_step_floor_pct == 0.0


def test_run_toml_spells_out_the_spec_values():
    # run.toml lists every setting explicitly; none may drift from the spec'd defaults.
    # A deliberate change (e.g. setting codex_weekly_run_cap once the pilot shows that Codex
    # reports no quota) updates this test too.
    assert load_run_settings(CONFIG / "run.toml") == RunSettings()


def test_load_run_settings_overrides_only_the_given_keys(tmp_path):
    text = """
step_limit = 3
night_end = 06:30:00
data_root = "/tmp/elsewhere"
codex_weekly_run_cap = 4
"""
    path = write(tmp_path, text)
    assert load_run_settings(path) == RunSettings(
        step_limit=3,
        night_end=time(6, 30),
        data_root=Path("/tmp/elsewhere"),
        codex_weekly_run_cap=4,
    )


def test_load_run_settings_rejects_unknown_key(tmp_path):
    with pytest.raises(TypeError, match="step_limt"):
        load_run_settings(write(tmp_path, "step_limt = 3\n"))


def test_conditions_file_defines_the_first_run_conditions():
    conditions = load_conditions(CONFIG / "conditions.toml")
    assert list(conditions) == ["opus-5.5-high", "gpt-6.1-sol-high"]
    assert conditions["opus-5.5-high"] == Condition(
        id="opus-5.5-high",
        provider="anthropic",
        cli="claude",
        model="claude-opus-5-5",
        effort="high",
        label="Claude Opus 5.5 (high)",
    )
    assert conditions["gpt-6.1-sol-high"] == Condition(
        id="gpt-6.1-sol-high",
        provider="openai",
        cli="codex",
        model="gpt-6.1-sol",
        effort="high",
        label="GPT-6.1 Sol (high)",
    )


def test_adding_a_condition_block_adds_a_condition(tmp_path):
    text = CONDITION_TOML.format(id="a", provider="anthropic", cli="claude")
    text += CONDITION_TOML.format(id="b", provider="openai", cli="codex")
    conditions = load_conditions(write(tmp_path, text))
    assert list(conditions) == ["a", "b"]
    assert conditions["b"].id == "b" and conditions["b"].provider == "openai"


@pytest.mark.parametrize(
    ("provider", "cli", "field"),
    [("openia", "codex", "provider"), ("openai", "codex-cli", "cli")],
)
def test_load_conditions_rejects_unknown_provider_or_cli(tmp_path, provider, cli, field):
    text = CONDITION_TOML.format(id="a", provider=provider, cli=cli)
    with pytest.raises(ValueError, match=f"{field} must be one of"):
        load_conditions(write(tmp_path, text))


def test_load_conditions_rejects_duplicate_ids(tmp_path):
    text = CONDITION_TOML.format(id="a", provider="anthropic", cli="claude") * 2
    with pytest.raises(ValueError, match="duplicate condition id 'a'"):
        load_conditions(write(tmp_path, text))
