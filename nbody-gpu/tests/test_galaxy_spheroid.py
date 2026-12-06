"""Velocities of spheroidal components from the isotropic Jeans equation."""

from __future__ import annotations

from functools import partial

import cupy as cp
import numpy as np
import pytest
from scipy.integrate import quad

from nbody import Simulation
from nbody.galaxy import (
    KIND_BULGE,
    KIND_DISK,
    KIND_DUST,
    KIND_HALO,
    KIND_SF,
    jeans_sigma_r,
    sample_isotropic_velocities,
)
from nbody.profiles import hernquist_density, hernquist_enclosed_mass, sample_hernquist


def test_kind_constants():
    assert (KIND_DISK, KIND_BULGE, KIND_HALO, KIND_DUST, KIND_SF) == (0, 1, 2, 3, 4)


def test_jeans_matches_quadrature_for_hernquist():
    rho = partial(hernquist_density, mass=1.0, scale=1.0)
    menc = partial(hernquist_enclosed_mass, mass=1.0, scale=1.0)
    r = np.array([0.1, 0.5, 1.0, 3.0])
    sigma = jeans_sigma_r(r, rho, menc, r_max=1e4)
    for ri, si in zip(r, sigma, strict=True):
        integral, _ = quad(lambda s: rho(s) * menc(s) / s**2, ri, np.inf)
        expected = integral / rho(ri)
        assert abs(si**2 / expected - 1) < 0.02


def test_jeans_sigma_vanishes_at_truncation():
    rho = partial(hernquist_density, mass=1.0, scale=1.0)
    menc = partial(hernquist_enclosed_mass, mass=1.0, scale=1.0)
    sigma = jeans_sigma_r(np.array([1.0, 19.999]), rho, menc, r_max=20.0)
    assert sigma[1] < 0.05 * sigma[0]


def test_isotropic_velocities_respect_escape_speed():
    rng = np.random.default_rng(0)
    n = 50_000
    r = np.full(n, 1.0)
    sigma = np.full(n, 1.0)
    v_esc = np.full(n, 1.5)
    vel = sample_isotropic_velocities(r, sigma, v_esc, rng)
    speed = np.linalg.norm(vel, axis=1)
    assert vel.shape == (n, 3)
    assert speed.max() <= 0.95 * 1.5
    assert np.all(np.abs(vel.mean(axis=0)) < 0.02)


def test_isotropic_velocities_have_requested_dispersion():
    rng = np.random.default_rng(1)
    n = 100_000
    vel = sample_isotropic_velocities(np.ones(n), np.full(n, 0.3), np.full(n, 100.0), rng)
    assert np.allclose(vel.std(axis=0), 0.3, rtol=0.02)


@pytest.mark.parametrize("limit_in_sigma", [2.5, 3.0, 4.0])
def test_truncation_does_not_cool_the_sample(limit_in_sigma):
    # Dropping the fast tail removes kinetic energy unless the Gaussian is
    # widened to compensate; the sample must keep the requested dispersion.
    rng = np.random.default_rng(2)
    n = 200_000
    v_esc = np.full(n, limit_in_sigma / 0.95)
    vel = sample_isotropic_velocities(np.ones(n), np.ones(n), v_esc, rng)
    assert np.linalg.norm(vel, axis=1).max() <= limit_in_sigma + 1e-9
    assert np.allclose(vel.std(axis=0), 1.0, rtol=0.01)


def test_dispersion_above_the_reachable_maximum_is_capped():
    # A sphere of radius L filled uniformly has variance L^2/5 per axis; no
    # distribution confined to it can have more.
    rng = np.random.default_rng(3)
    n = 100_000
    vel = sample_isotropic_velocities(np.ones(n), np.full(n, 5.0), np.full(n, 1.0), rng)
    assert np.linalg.norm(vel, axis=1).max() <= 0.95
    assert np.all(vel.std(axis=0) < 0.95 / np.sqrt(5) * 1.02)
    assert np.all(vel.std(axis=0) > 0.95 / np.sqrt(5) * 0.90)


def _half_mass_radius(pos: np.ndarray) -> float:
    return float(np.median(np.linalg.norm(pos - pos.mean(axis=0), axis=1)))


@pytest.mark.slow
def test_isolated_hernquist_sphere_is_stable(cupy_available):
    n, a, r_max = 4096, 1.0, 20.0
    rng = np.random.default_rng(5)
    pos = sample_hernquist(n, scale=a, r_max=r_max, rng=rng)
    r = np.linalg.norm(pos, axis=1)
    rho = partial(hernquist_density, mass=1.0, scale=a)
    menc = partial(hernquist_enclosed_mass, mass=1.0, scale=a)
    sigma = jeans_sigma_r(r, rho, menc, r_max=r_max)
    v_esc = np.sqrt(2.0 / (r + a))
    vel = sample_isotropic_velocities(r, sigma, v_esc, rng)
    # The sample is truncated at r_max, so it carries M(<r_max) of the profile.
    total = float(menc(np.array([r_max]))[0])
    mass = np.full(n, total / n, dtype=np.float32)

    sim = Simulation.from_host(pos, vel, mass, dt=0.01, eps=0.05)
    r_half_0 = _half_mass_radius(cp.asnumpy(sim.pos))
    virial_0 = 2.0 * sim.kinetic_energy() / abs(sim.potential_energy())
    sim.step(2000)
    r_half_1 = _half_mass_radius(cp.asnumpy(sim.pos))
    virial_1 = 2.0 * sim.kinetic_energy() / abs(sim.potential_energy())

    assert 0.9 < virial_0 < 1.1
    assert 0.9 < virial_1 < 1.1
    assert abs(r_half_1 / r_half_0 - 1) < 0.10
