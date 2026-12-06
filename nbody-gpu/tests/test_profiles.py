"""Position samplers for galaxy components, checked against analytic profiles."""

from __future__ import annotations

import math

import numpy as np

from nbody.initial_conditions import uniform_sphere
from nbody.profiles import (
    exp_disk_enclosed_mass,
    hernquist_enclosed_mass,
    sample_exp_disk,
    sample_hernquist,
)

N = 200_000


def test_hernquist_enclosed_mass_formula():
    r = np.array([0.0, 1.0, 3.0])
    assert np.allclose(hernquist_enclosed_mass(r, mass=2.0, scale=1.0), [0.0, 0.5, 2.0 * 9 / 16])


def test_exp_disk_enclosed_mass_formula():
    R = np.array([0.0, 1.0])
    expected = [0.0, 3.0 * (1 - 2 * math.exp(-1))]
    assert np.allclose(exp_disk_enclosed_mass(R, mass=3.0, scale_length=1.0), expected)


def test_hernquist_cumulative_mass():
    a, r_max = 0.7, 20 * 0.7
    pos = sample_hernquist(N, scale=a, r_max=r_max, rng=np.random.default_rng(1))
    r = np.linalg.norm(pos, axis=1)
    total = hernquist_enclosed_mass(np.array([r_max]), 1.0, a)[0]
    for x in (0.5, 1.0, 2.0, 5.0):
        expected = hernquist_enclosed_mass(np.array([x * a]), 1.0, a)[0] / total
        assert abs(np.mean(r < x * a) - expected) < 0.01


def test_hernquist_is_isotropic():
    pos = sample_hernquist(N, scale=1.0, r_max=20.0, rng=np.random.default_rng(2))
    unit = pos / np.linalg.norm(pos, axis=1)[:, None]
    assert np.all(np.abs(unit.mean(axis=0)) < 0.01)
    assert np.allclose((unit**2).mean(axis=0), 1 / 3, atol=0.01)


def test_exp_disk_cumulative_mass():
    Rd, r_max = 1.3, 8 * 1.3
    pos = sample_exp_disk(
        N, scale_length=Rd, scale_height=0.1, r_max=r_max, rng=np.random.default_rng(3)
    )
    R = np.hypot(pos[:, 0], pos[:, 1])
    total = exp_disk_enclosed_mass(np.array([r_max]), 1.0, Rd)[0]
    for x in (0.5, 1.0, 2.0, 4.0):
        expected = exp_disk_enclosed_mass(np.array([x * Rd]), 1.0, Rd)[0] / total
        assert abs(np.mean(R < x * Rd) - expected) < 0.01


def test_exp_disk_vertical_rms():
    z0 = 0.15
    pos = sample_exp_disk(
        N, scale_length=1.0, scale_height=z0, r_max=8.0, rng=np.random.default_rng(4)
    )
    rms = float(np.sqrt(np.mean(pos[:, 2] ** 2)))
    assert abs(rms / (z0 * math.pi / math.sqrt(12)) - 1) < 0.02


def test_exp_disk_is_axisymmetric():
    pos = sample_exp_disk(
        N, scale_length=1.0, scale_height=0.1, r_max=8.0, rng=np.random.default_rng(5)
    )
    assert abs(pos[:, 0].mean()) < 0.02 and abs(pos[:, 1].mean()) < 0.02
    assert abs(np.mean(pos[:, 0] ** 2) / np.mean(pos[:, 1] ** 2) - 1) < 0.03


def test_truncation_respected():
    rng = np.random.default_rng(6)
    h = sample_hernquist(10_000, scale=1.0, r_max=5.0, rng=rng)
    d = sample_exp_disk(10_000, scale_length=1.0, scale_height=0.1, r_max=3.0, rng=rng)
    assert np.linalg.norm(h, axis=1).max() <= 5.0
    assert np.hypot(d[:, 0], d[:, 1]).max() <= 3.0
    assert h.shape == (10_000, 3) and d.shape == (10_000, 3)


def test_uniform_sphere():
    pos, vel, mass = uniform_sphere(N, total_mass=2.0, radius=3.0, seed=7)
    r = np.linalg.norm(pos, axis=1)
    assert r.max() <= 3.0
    assert abs(np.mean(r < 1.5) - 0.125) < 0.01
    assert not vel.any()
    assert abs(float(mass.sum(dtype=np.float64)) - 2.0) < 1e-3
    assert pos.dtype == vel.dtype == mass.dtype == np.float32
    assert pos.shape == (N, 3) and mass.shape == (N,)
