"""Choosing the GPU that draws the window (WSL2 defaults to software rendering)."""

from __future__ import annotations

from viz.gl_env import prefer_discrete_gpu


def test_sets_d3d12_nvidia_on_wsl_when_unset(tmp_path):
    dxg = tmp_path / "dxg"
    dxg.touch()
    env: dict[str, str] = {}
    changed = prefer_discrete_gpu(env=env, dxg_path=dxg)
    assert changed is True
    assert env == {"GALLIUM_DRIVER": "d3d12", "MESA_D3D12_DEFAULT_ADAPTER_NAME": "NVIDIA"}


def test_keeps_values_the_user_already_set(tmp_path):
    dxg = tmp_path / "dxg"
    dxg.touch()
    env = {"GALLIUM_DRIVER": "llvmpipe"}
    changed = prefer_discrete_gpu(env=env, dxg_path=dxg)
    assert changed is False
    assert env == {"GALLIUM_DRIVER": "llvmpipe"}


def test_keeps_adapter_choice_the_user_already_set(tmp_path):
    dxg = tmp_path / "dxg"
    dxg.touch()
    env = {"MESA_D3D12_DEFAULT_ADAPTER_NAME": "Intel"}
    prefer_discrete_gpu(env=env, dxg_path=dxg)
    assert env == {"GALLIUM_DRIVER": "d3d12", "MESA_D3D12_DEFAULT_ADAPTER_NAME": "Intel"}


def test_does_nothing_outside_wsl(tmp_path):
    env: dict[str, str] = {}
    changed = prefer_discrete_gpu(env=env, dxg_path=tmp_path / "missing")
    assert changed is False
    assert env == {}


def test_import_does_not_load_vispy():
    import subprocess
    import sys

    code = "import viz.gl_env, sys; print('vispy' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"
