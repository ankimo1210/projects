"""Compound galaxy construction: counts, masses, kinematics and stability."""

from __future__ import annotations

import cupy as cp
import numpy as np
import pytest

from nbody import Simulation
from nbody.galaxy import (
    KIND_BULGE,
    KIND_DISK,
    KIND_DUST,
    KIND_HALO,
    KIND_SF,
    GalaxyParams,
    build_galaxy,
    component_counts,
    half_mass_radius,
    rotation_curve,
)


@pytest.mark.parametrize("n", [64, 1000, 1024, 16384, 65536])
def test_component_counts_sum_exact(n):
    counts = component_counts(n, GalaxyParams())
    assert set(counts) == {KIND_DISK, KIND_BULGE, KIND_HALO, KIND_DUST, KIND_SF}
    assert sum(counts.values()) == n
    assert min(counts.values()) >= 1


def test_component_counts_follow_fractions():
    counts = component_counts(100_000, GalaxyParams())
    assert counts == {
        KIND_DISK: 40_000,
        KIND_BULGE: 10_000,
        KIND_HALO: 35_000,
        KIND_DUST: 10_000,
        KIND_SF: 5_000,
    }


def test_rotation_curve_point_mass(cupy_available):
    pos = np.zeros((1, 3), dtype=np.float32)
    mass = np.array([4.0], dtype=np.float32)
    radii = np.array([0.5, 1.0, 4.0])
    v_c = rotation_curve(pos, mass, radii, eps=1e-4)
    assert np.allclose(v_c, np.sqrt(4.0 / radii), rtol=1e-3)


def test_build_galaxy_shapes_and_finite(cupy_available):
    g = build_galaxy(4096, seed=1)
    assert g.pos.shape == (4096, 3) and g.vel.shape == (4096, 3)
    assert g.mass.shape == (4096,) and g.kind.shape == (4096,)
    assert g.pos.dtype == g.vel.dtype == g.mass.dtype == np.float32
    assert g.kind.dtype == np.uint8
    assert np.isfinite(g.pos).all() and np.isfinite(g.vel).all()
    assert (g.mass > 0).all()
    assert set(np.unique(g.kind)) == {0, 1, 2, 3, 4}
    m = g.mass.astype(np.float64)
    assert np.linalg.norm((m[:, None] * g.pos).sum(0) / m.sum()) < 1e-4
    assert np.linalg.norm((m[:, None] * g.vel).sum(0) / m.sum()) < 1e-4


def test_build_galaxy_is_deterministic(cupy_available):
    a = build_galaxy(2048, seed=7)
    b = build_galaxy(2048, seed=7)
    c = build_galaxy(2048, seed=8)
    assert np.array_equal(a.pos, b.pos) and np.array_equal(a.vel, b.vel)
    assert not np.array_equal(a.pos, c.pos)


def test_component_masses(cupy_available):
    p = GalaxyParams()
    g = build_galaxy(16384, p, seed=2)
    m = g.mass.astype(np.float64)
    disk_like = np.isin(g.kind, [KIND_DISK, KIND_DUST, KIND_SF])
    assert abs(m[disk_like].sum() - p.disk_mass) < 1e-3
    assert abs(m[g.kind == KIND_BULGE].sum() - p.bulge_mass) < 1e-3
    assert abs(m[g.kind == KIND_HALO].sum() - p.halo_mass) < 1e-3
    tracers = np.isin(g.kind, [KIND_DUST, KIND_SF])
    assert abs(m[tracers].sum() - p.disk_mass * p.tracer_mass_fraction) < 1e-3


def test_total_mass_independent_of_n(cupy_available):
    a = build_galaxy(4096, seed=3).mass.sum(dtype=np.float64)
    b = build_galaxy(16384, seed=3).mass.sum(dtype=np.float64)
    assert abs(a / b - 1) < 1e-3


def _cyl(g, kind):
    sel = g.kind == kind
    x, y, z = g.pos[sel].T.astype(np.float64)
    vx, vy, vz = g.vel[sel].T.astype(np.float64)
    R = np.hypot(x, y)
    v_R = (x * vx + y * vy) / R
    v_phi = (x * vy - y * vx) / R
    return R, z, v_R, v_phi, vz


def test_tracers_are_thinner_and_colder(cupy_available):
    g = build_galaxy(32768, seed=4)
    R_d, z_d, vR_d, _, _ = _cyl(g, KIND_DISK)
    R_t, z_t, vR_t, _, _ = _cyl(g, KIND_DUST)
    assert z_t.std() < 0.5 * z_d.std()
    ring_d = (R_d > 1.5) & (R_d < 3.5)
    ring_t = (R_t > 1.5) & (R_t < 3.5)
    assert vR_t[ring_t].std() < 0.5 * vR_d[ring_d].std()


def test_disk_rotates_near_circular_speed(cupy_available):
    p = GalaxyParams()
    g = build_galaxy(32768, p, seed=5)
    R, _, v_R, v_phi, _ = _cyl(g, KIND_DISK)
    ring = (R > 2.0) & (R < 3.0)
    v_c = rotation_curve(g.pos, g.mass, np.array([2.5]), eps=p.eps)[0]
    assert v_phi[ring].mean() > 0  # one sense of rotation
    assert 0.8 * v_c < v_phi[ring].mean() <= v_c  # lags by the asymmetric drift
    assert abs(v_R[ring].mean()) < 0.05 * v_c  # no net radial flow


def test_toomre_q_at_reference_radius(cupy_available):
    p = GalaxyParams()
    g = build_galaxy(65536, p, seed=6)
    R, _, v_R, _, _ = _cyl(g, KIND_DISK)
    ref = p.q_reference_radius * p.disk_scale_length
    ring = (R > ref - 0.25) & (R < ref + 0.25)
    radii = np.array([ref * 0.9, ref, ref * 1.1])
    v_c = rotation_curve(g.pos, g.mass, radii, eps=p.eps)
    omega2 = (v_c / radii) ** 2
    kappa2 = ref * (omega2[2] - omega2[0]) / (radii[2] - radii[0]) + 4 * omega2[1]
    m = g.mass.astype(np.float64)
    disk_like = np.isin(g.kind, [KIND_DISK, KIND_DUST, KIND_SF])
    R_all = np.hypot(g.pos[disk_like, 0], g.pos[disk_like, 1])
    annulus = (R_all > ref - 0.25) & (R_all < ref + 0.25)
    sigma_surface = m[disk_like][annulus].sum() / (np.pi * ((ref + 0.25) ** 2 - (ref - 0.25) ** 2))
    q = v_R[ring].std() * np.sqrt(kappa2) / (3.36 * sigma_surface)
    assert abs(q / p.toomre_q - 1) < 0.15


def test_half_mass_radius_of_ring():
    theta = np.linspace(0, 2 * np.pi, 100, endpoint=False)
    pos = np.column_stack([2.0 * np.cos(theta), 2.0 * np.sin(theta), np.linspace(-9, 9, 100)])
    pos = np.vstack([pos, 5.0 * pos * [1, 1, 0]])  # second ring at R=10
    mass = np.concatenate([np.full(100, 3.0), np.full(100, 1.0)])
    assert abs(half_mass_radius(pos, mass) - 2.0) < 1e-6


@pytest.mark.slow
def test_isolated_disk_stays_a_disk(cupy_available):
    p = GalaxyParams()
    g = build_galaxy(16384, p, seed=11)
    disk = g.kind == KIND_DISK
    r_half_0 = half_mass_radius(g.pos[disk], g.mass[disk])
    v_c = rotation_curve(g.pos, g.mass, np.array([r_half_0]), eps=p.eps)[0]
    period = 2 * np.pi * r_half_0 / v_c
    dt = 0.01
    sim = Simulation.from_host(g.pos, g.vel, g.mass, dt=dt, eps=p.eps)
    steps_per_orbit = int(round(period / dt))
    for orbit in range(1, 6):
        sim.step(steps_per_orbit)
        pos = cp.asnumpy(sim.pos)[disk]
        pos = pos - np.median(pos, axis=0)
        r_half = half_mass_radius(pos, g.mass[disk])
        z_rms = float(np.sqrt(np.mean(pos[:, 2] ** 2)))
        assert abs(r_half / r_half_0 - 1) < 0.20, f"orbit {orbit}: r_half {r_half_0} -> {r_half}"
        assert z_rms < 0.2 * r_half, f"orbit {orbit}: z_rms {z_rms} vs r_half {r_half}"
