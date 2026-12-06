"""Density profiles of galaxy components: analytic enclosed mass and samplers.

All samplers draw positions by inverting the enclosed-mass profile, so a sample
matches its profile exactly up to shot noise. Host-side (NumPy), float64.
"""

from __future__ import annotations

import numpy as np
from scipy.special import gammainc, gammaincinv


def hernquist_enclosed_mass(r: np.ndarray, mass: float, scale: float) -> np.ndarray:
    """M(<r) = M r^2 / (r + a)^2 for the Hernquist (1990) sphere."""
    r = np.asarray(r, dtype=np.float64)
    return mass * r**2 / (r + scale) ** 2


def hernquist_density(r: np.ndarray, mass: float, scale: float) -> np.ndarray:
    """rho(r) = M a / (2 pi r (r + a)^3)."""
    r = np.asarray(r, dtype=np.float64)
    return mass * scale / (2.0 * np.pi * r * (r + scale) ** 3)


def exp_disk_enclosed_mass(R: np.ndarray, mass: float, scale_length: float) -> np.ndarray:
    """M(<R) = M [1 - (1 + R/Rd) exp(-R/Rd)] for surface density ~ exp(-R/Rd)."""
    x = np.asarray(R, dtype=np.float64) / scale_length
    return mass * (1.0 - (1.0 + x) * np.exp(-x))


def exp_disk_surface_density(R: np.ndarray, mass: float, scale_length: float) -> np.ndarray:
    """Sigma(R) = M / (2 pi Rd^2) exp(-R/Rd)."""
    R = np.asarray(R, dtype=np.float64)
    return mass / (2.0 * np.pi * scale_length**2) * np.exp(-R / scale_length)


def _isotropic_directions(n: int, rng: np.random.Generator) -> np.ndarray:
    v = rng.normal(size=(n, 3))
    return v / np.linalg.norm(v, axis=1)[:, None]


def sample_hernquist(n: int, scale: float, r_max: float, rng: np.random.Generator) -> np.ndarray:
    """(n, 3) positions of a Hernquist sphere truncated at r_max."""
    u_max = (r_max / (r_max + scale)) ** 2
    s = np.sqrt(rng.uniform(0.0, u_max, n))
    r = scale * s / (1.0 - s)
    return _isotropic_directions(n, rng) * r[:, None]


def sample_exp_disk(
    n: int, scale_length: float, scale_height: float, r_max: float, rng: np.random.Generator
) -> np.ndarray:
    """(n, 3) positions of an exponential disk with a sech^2 vertical profile.

    The disk lies in the x-y plane and is truncated at cylindrical radius r_max.
    """
    # Enclosed mass fraction in x = R/Rd is the regularised incomplete gamma P(2, x).
    u = rng.uniform(0.0, gammainc(2.0, r_max / scale_length), n)
    R = scale_length * gammaincinv(2.0, u)
    theta = rng.uniform(0.0, 2.0 * np.pi, n)
    # CDF of sech^2(z/z0) is (1 + tanh(z/z0)) / 2.
    z = scale_height * np.arctanh(rng.uniform(-1.0, 1.0, n) * (1.0 - 1e-12))
    return np.column_stack([R * np.cos(theta), R * np.sin(theta), z])
