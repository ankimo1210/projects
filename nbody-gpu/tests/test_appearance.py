"""Per-star colour and luminosity."""

from __future__ import annotations

import subprocess
import sys

import numpy as np

from nbody.appearance import DUST_COLOR, SF_BLUE, SF_PINK, assign_appearance
from nbody.galaxy import KIND_BULGE, KIND_DISK, KIND_DUST, KIND_HALO, KIND_SF
from nbody.profiles import sample_exp_disk, sample_hernquist


def _toy_galaxy(seed: int = 0):
    rng = np.random.default_rng(seed)
    n = {KIND_DISK: 40_000, KIND_BULGE: 10_000, KIND_HALO: 5_000, KIND_DUST: 5_000, KIND_SF: 4_000}
    pos = np.vstack(
        [
            sample_exp_disk(n[KIND_DISK], 1.0, 0.1, 6.0, rng),
            sample_hernquist(n[KIND_BULGE], 0.2, 2.0, rng),
            sample_hernquist(n[KIND_HALO], 7.0, 70.0, rng),
            sample_exp_disk(n[KIND_DUST], 1.0, 0.03, 6.0, rng),
            sample_exp_disk(n[KIND_SF], 1.0, 0.03, 6.0, rng),
        ]
    )
    kind = np.concatenate([np.full(c, k, dtype=np.uint8) for k, c in n.items()])
    color, lum = assign_appearance(kind, pos, 1.0, np.random.default_rng(seed + 1))
    return pos, kind, color, lum


def test_appearance_shapes_and_ranges():
    pos, kind, color, lum = _toy_galaxy()
    assert color.shape == (len(kind), 3) and lum.shape == (len(kind),)
    assert color.dtype == np.float32 and lum.dtype == np.float32
    assert color.min() >= 0.0 and color.max() <= 1.0
    assert np.isfinite(lum).all() and lum.min() >= 0.0


def test_dark_components_emit_no_light():
    _, kind, color, lum = _toy_galaxy()
    assert not lum[kind == KIND_HALO].any()
    assert not lum[kind == KIND_DUST].any()
    assert np.allclose(color[kind == KIND_DUST], DUST_COLOR)
    assert (lum[kind == KIND_DISK] > 0).all() and (lum[kind == KIND_BULGE] > 0).all()


def test_bulge_warmer_than_outer_disk():
    pos, kind, color, _ = _toy_galaxy()
    R = np.hypot(pos[:, 0], pos[:, 1])
    bulge = kind == KIND_BULGE
    outer = (kind == KIND_DISK) & (R > 3.0)
    warmth = color[:, 0] - color[:, 2]
    assert warmth[bulge].mean() > warmth[outer].mean() + 0.3
    assert warmth[outer].mean() < 0.0  # the outer disk is bluish


def test_disk_gets_bluer_outwards():
    pos, kind, color, _ = _toy_galaxy()
    R = np.hypot(pos[:, 0], pos[:, 1])
    disk = kind == KIND_DISK
    warmth = color[:, 0] - color[:, 2]
    inner = warmth[disk & (R < 1.0)].mean()
    middle = warmth[disk & (R > 1.5) & (R < 2.5)].mean()
    outer = warmth[disk & (R > 3.5)].mean()
    assert inner > middle > outer


def test_luminosity_is_top_heavy():
    _, kind, _, lum = _toy_galaxy()
    disk = np.sort(lum[kind == KIND_DISK])[::-1]
    top = disk[: len(disk) // 100].sum()
    assert top / disk.sum() >= 0.30
    assert np.median(disk) < 0.2 * disk.mean() * 5  # most stars are faint next to the mean


def test_brightest_disk_stars_are_blue():
    _, kind, color, lum = _toy_galaxy()
    disk = kind == KIND_DISK
    bright = disk & (lum >= np.quantile(lum[disk], 0.99))
    faint = disk & (lum <= np.quantile(lum[disk], 0.50))
    warmth = color[:, 0] - color[:, 2]
    assert warmth[bright].mean() < warmth[faint].mean() - 0.1


def test_star_forming_tracers_are_pink_or_blue_and_bright():
    _, kind, color, lum = _toy_galaxy()
    sf = kind == KIND_SF
    is_pink = np.all(np.isclose(color[sf], SF_PINK), axis=1)
    is_blue = np.all(np.isclose(color[sf], SF_BLUE), axis=1)
    assert np.all(is_pink | is_blue)
    assert 0.4 < is_pink.mean() < 0.6
    assert np.median(lum[sf]) > np.median(lum[kind == KIND_DISK])


def test_appearance_is_deterministic():
    a = _toy_galaxy(seed=3)
    b = _toy_galaxy(seed=3)
    assert np.array_equal(a[2], b[2]) and np.array_equal(a[3], b[3])


def test_viz_package_imports_stay_headless():
    code = (
        "import sys, viz, viz.gl_env; "
        "print('vispy' in sys.modules, 'PyQt6' in sys.modules); "
        "from viz import run_simulation, NBodyCanvas; print(callable(run_simulation))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.split() == ["False", "False", "True"]
