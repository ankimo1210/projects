"""Pick the GPU that draws the window.

Under WSL2, Mesa falls back to llvmpipe (software rendering on the CPU) unless
it is told to use the D3D12 driver, and the D3D12 driver picks the integrated
adapter unless one is named. Call `prefer_discrete_gpu()` before anything
creates an OpenGL context (in practice: before importing vispy).
"""

from __future__ import annotations

import os
from collections.abc import MutableMapping
from pathlib import Path

WSL_GPU_DEVICE = Path("/dev/dxg")


def prefer_discrete_gpu(
    env: MutableMapping[str, str] | None = None, dxg_path: Path = WSL_GPU_DEVICE
) -> bool:
    """Default the window's rendering to the NVIDIA adapter under WSL2.

    Values the user already set are kept. Returns True when the driver choice
    was changed.
    """
    env = os.environ if env is None else env
    if not Path(dxg_path).exists() or "GALLIUM_DRIVER" in env:
        return False
    env["GALLIUM_DRIVER"] = "d3d12"
    env.setdefault("MESA_D3D12_DEFAULT_ADAPTER_NAME", "NVIDIA")
    return True
