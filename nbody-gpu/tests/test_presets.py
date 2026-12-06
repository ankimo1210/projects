"""The five starting arrangements."""

from __future__ import annotations

import numpy as np
import pytest

from nbody.galaxy import KIND_BULGE, KIND_DISK, KIND_DUST, KIND_HALO, KIND_SF
from nbody.presets import DEFAULT_N, DEFAULT_PRESET, N_CHOICES, PRESETS

SMALL_N = (1024, 16384)


def _build(key, n, spread=1.0, vscale=1.0, seed=0):
    return PRESETS[key].build(n, spread, vscale, seed)


def test_preset_order():
    assert list(PRESETS) == ["collision", "spiral", "infall", "plummer", "collapse"]
    assert DEFAULT_PRESET == "collision"


def test_n_choices():
    assert N_CHOICES[0] == 1024 and N_CHOICES[-1] == 262144
    assert all(b == 2 * a for a, b in zip(N_CHOICES, N_CHOICES[1:], strict=False))
    assert DEFAULT_N == 65536 and DEFAULT_N in N_CHOICES


@pytest.mark.parametrize("key", list(PRESETS))
@pytest.mark.parametrize("n", SMALL_N)
def test_all_presets_small_n(key, n):
    preset = PRESETS[key]
    s = _build(key, n)
    assert s.pos.shape == (n, 3) and s.vel.shape == (n, 3) and s.color.shape == (n, 3)
    for name in ("mass", "group", "kind", "luminosity"):
        assert getattr(s, name).shape == (n,), name
    assert s.pos.dtype == s.vel.dtype == s.mass.dtype == np.float32
    assert s.color.dtype == s.luminosity.dtype == np.float32
    assert s.group.dtype == np.uint8 and s.kind.dtype == np.uint8
    for name in ("pos", "vel", "mass", "color", "luminosity"):
        assert np.isfinite(getattr(s, name)).all(), name
    assert (s.mass > 0).all()
    assert s.group.max() < len(preset.group_labels)
    assert set(np.unique(s.group)) == set(range(len(preset.group_labels)))
    for slider in preset.mass_sliders:
        assert slider.label and all(0 <= g < len(preset.group_labels) for g in slider.groups)
    total = s.mass.sum(dtype=np.float64)
    com = (s.mass[:, None] * s.pos).sum(axis=0, dtype=np.float64) / total
    mom = (s.mass[:, None] * s.vel).sum(axis=0, dtype=np.float64) / total
    assert np.abs(com).max() < 1e-3 and np.abs(mom).max() < 1e-3


@pytest.mark.parametrize("key", list(PRESETS))
def test_presets_deterministic(key):
    a, b, c = _build(key, 1024, seed=3), _build(key, 1024, seed=3), _build(key, 1024, seed=4)
    for name in ("pos", "vel", "mass", "group", "kind", "color", "luminosity"):
        assert np.array_equal(getattr(a, name), getattr(b, name)), name
    assert not np.array_equal(a.pos, c.pos)


@pytest.mark.parametrize("key", list(PRESETS))
def test_total_mass_independent_of_n(key):
    small, large = _build(key, 1024).mass.sum(), _build(key, 16384).mass.sum()
    assert abs(small / large - 1.0) < 0.01


@pytest.mark.parametrize("key", list(PRESETS))
def test_spread_and_vscale(key):
    base = _build(key, 1024)
    wide = _build(key, 1024, spread=2.0)
    slow = _build(key, 1024, vscale=0.5)
    assert np.allclose(wide.pos, 2.0 * base.pos, atol=1e-5)
    assert np.allclose(wide.vel, base.vel, atol=1e-6)
    assert np.allclose(slow.vel, 0.5 * base.vel, atol=1e-6)
    assert np.allclose(slow.pos, base.pos, atol=1e-6)


def test_tracers_belong_to_their_disk_group():
    s = _build("collision", 16384)
    for kind in (KIND_DISK, KIND_DUST, KIND_SF):
        assert set(np.unique(s.group[s.kind == kind])) == {0, 3}
    assert set(np.unique(s.group[s.kind == KIND_BULGE])) == {1, 4}
    assert set(np.unique(s.group[s.kind == KIND_HALO])) == {2, 5}


def test_cluster_presets_are_plain_stars():
    for key in ("plummer", "collapse"):
        s = _build(key, 1024)
        assert (s.kind == KIND_DISK).all() and (s.group == 0).all()
        assert s.luminosity.min() >= 1.0 and s.luminosity.max() > 10.0
        assert s.color.min() > 0.6  # whitish
    assert not _build("collapse", 1024).vel.any()


def _pair(s, first_groups):
    a = np.isin(s.group, first_groups)
    out = []
    for sel in (a, ~a):
        m = s.mass[sel].astype(np.float64)
        out.append(
            (
                m.sum(),
                (m[:, None] * s.pos[sel]).sum(axis=0) / m.sum(),
                (m[:, None] * s.vel[sel]).sum(axis=0) / m.sum(),
            )
        )
    return out


def test_collision_orbit_is_parabolic():
    (m1, x1, v1), (m2, x2, v2) = _pair(_build("collision", 16384), [0, 1, 2])
    assert abs(m1 / m2 - 1.0) < 0.01
    r = np.linalg.norm(x2 - x1)
    assert abs(r - 30.0) < 0.3
    mu = m1 * m2 / (m1 + m2)
    potential = m1 * m2 / r
    energy = 0.5 * mu * np.dot(v2 - v1, v2 - v1) - potential
    assert abs(energy) < 0.02 * potential
    # angular momentum of a parabola with pericentre 4: h = sqrt(2 G M r_p)
    h = np.linalg.norm(np.cross(x2 - x1, v2 - v1))
    assert abs(h / np.sqrt(2.0 * (m1 + m2) * 4.0) - 1.0) < 0.03
    assert np.dot(x2 - x1, v2 - v1) < 0  # approaching


def test_infall_orbit_is_bound_and_starts_at_apocentre():
    (m1, x1, v1), (m2, x2, v2) = _pair(_build("infall", 16384), [0, 1, 2])
    assert abs(m2 / m1 - 0.1) < 0.005
    r = np.linalg.norm(x2 - x1)
    rel_v = v2 - v1
    energy = 0.5 * np.dot(rel_v, rel_v) - (m1 + m2) / r
    assert energy < 0
    a = -(m1 + m2) / (2.0 * energy)
    h = np.linalg.norm(np.cross(x2 - x1, rel_v))
    e = np.sqrt(1.0 - h * h / ((m1 + m2) * a))
    assert abs(e - 0.7) < 0.03
    assert abs(a * (1.0 - e) - 2.0) < 0.15  # pericentre 2 Rd
    assert abs(r - a * (1.0 + e)) < 0.3  # starts at apocentre
    # the orbit is tilted 30 degrees from the large galaxy's disk (the x-y plane)
    normal = np.cross(x2 - x1, rel_v) / h
    assert abs(np.degrees(np.arccos(abs(normal[2]))) - 30.0) < 2.0


def test_infall_small_galaxy_is_smaller():
    s = _build("infall", 16384)
    big, small = np.isin(s.group, [0]), np.isin(s.group, [3])
    assert abs(small.sum() / big.sum() - 0.1) < 0.02

    def size(sel):
        centre = np.median(s.pos[sel], axis=0)
        return np.median(np.linalg.norm(s.pos[sel] - centre, axis=1))

    assert abs(size(small) / size(big) - 10.0 ** (-1.0 / 3.0)) < 0.06


@pytest.mark.slow
def test_collision_reaches_pericenter(cupy_available):
    import cupy as cp

    from nbody import Simulation

    preset = PRESETS["collision"]
    s = _build("collision", 16384)
    sim = Simulation.from_host(s.pos, s.vel, s.mass, dt=preset.dt, eps=preset.eps)
    bulge_a = cp.asarray(s.group == 1)
    bulge_b = cp.asarray(s.group == 4)
    closest = np.inf
    for _ in range(80):  # to t = 40, past the first passage
        sim.step(50)
        d = float(cp.linalg.norm(sim.pos[bulge_a].mean(axis=0) - sim.pos[bulge_b].mean(axis=0)))
        closest = min(closest, d)
    assert 2.0 < closest < 8.0
