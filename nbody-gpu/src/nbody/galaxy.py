"""Compound galaxies (disk + bulge + halo) in approximate equilibrium.

Follows the moment-based construction of Hernquist (1993), "N-body
realizations of compound galaxies", ApJS 86, 389: positions are sampled from
each component's density profile, and velocities are drawn from Gaussians whose
dispersions come from the Jeans equations in the combined potential.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from scipy.special import gammainc, gammaincinv

from .profiles import (
    exp_disk_enclosed_mass,
    exp_disk_surface_density,
    hernquist_density,
    hernquist_enclosed_mass,
    sample_exp_disk,
    sample_hernquist,
)

KIND_DISK, KIND_BULGE, KIND_HALO, KIND_DUST, KIND_SF = 0, 1, 2, 3, 4

_GRID_POINTS = 512
_ESCAPE_FRACTION = 0.95


def jeans_sigma_r(
    r: np.ndarray,
    rho: Callable[[np.ndarray], np.ndarray],
    enclosed_mass: Callable[[np.ndarray], np.ndarray],
    r_max: float,
    G: float = 1.0,
) -> np.ndarray:
    """Radial velocity dispersion of an isotropic, spherical component.

    sigma_r^2(r) = (1 / rho(r)) * integral_r^{r_max} rho(s) G M(<s) / s^2 ds

    `rho` is the density of the component being sampled; `enclosed_mass` is the
    spherically averaged mass of *all* components, which sets the potential.
    The component is truncated at `r_max`, where the dispersion falls to zero.
    """
    r = np.asarray(r, dtype=np.float64)
    r_lo = max(min(float(r.min()), r_max) * 0.5, 1e-8 * r_max)
    grid = np.geomspace(r_lo, r_max, _GRID_POINTS)
    integrand = rho(grid) * G * enclosed_mass(grid) / grid**2
    # cumulative trapezoid from the outside in, in ln(s) where the grid is uniform
    f = integrand * grid
    dlog = np.log(grid[1] / grid[0])
    outer = np.concatenate([[0.0], np.cumsum(0.5 * (f[::-1][1:] + f[::-1][:-1]) * dlog)])[::-1]
    sigma2 = outer / rho(grid)
    return np.sqrt(np.interp(np.log(r), np.log(grid), sigma2, right=0.0))


# Truncating a Maxwellian at speed L removes its fast tail and with it kinetic
# energy. To keep the second moment the Jeans equation asks for, the Gaussian
# is widened to sigma' such that the *truncated* distribution has per-axis
# variance sigma^2. With t = L^2 / (2 sigma'^2):
#     sigma^2 / L^2 = P(5/2, t) / P(3/2, t) / (2 t)
# where P is the regularised lower incomplete gamma function. The right-hand
# side falls monotonically from 1/5 (uniform ball, t -> 0) to 0.
_T_TABLE = np.geomspace(1e-4, 200.0, 4000)
_Q_TABLE = gammainc(2.5, _T_TABLE) / gammainc(1.5, _T_TABLE) / (2.0 * _T_TABLE)


def sample_isotropic_velocities(
    r: np.ndarray, sigma_r: np.ndarray, v_esc: np.ndarray, rng: np.random.Generator
) -> np.ndarray:
    """Isotropic velocities with per-axis dispersion sigma_r, below escape speed.

    Speeds follow a Maxwellian truncated at 0.95 v_esc (Hernquist 1993, section
    2.2.3 truncates the same way). Unlike plain rejection, the Gaussian is
    widened so that the truncated sample still has dispersion sigma_r; a
    dispersion above the reachable maximum (0.95 v_esc / sqrt(5)) is capped.
    """
    n = np.asarray(r).shape[0]
    sigma = np.asarray(sigma_r, dtype=np.float64)
    limit = _ESCAPE_FRACTION * np.asarray(v_esc, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        q = (sigma / limit) ** 2
        # Below the table the truncation is beyond 20 sigma and changes nothing.
        t = np.where(q < _Q_TABLE[-1], 0.5 / q, np.interp(q, _Q_TABLE[::-1], _T_TABLE[::-1]))
        u = rng.uniform(0.0, 1.0, n)
        speed = limit * np.sqrt(gammaincinv(1.5, u * gammainc(1.5, t)) / t)
    capped = q >= _Q_TABLE[0]
    speed[capped] = limit[capped] * u[capped] ** (1.0 / 3.0)
    speed = np.nan_to_num(speed, nan=0.0, posinf=0.0)
    direction = rng.normal(size=(n, 3))
    direction /= np.linalg.norm(direction, axis=1)[:, None]
    return direction * speed[:, None]


@dataclass(frozen=True)
class GalaxyParams:
    """Shape of one galaxy. Lengths are in units where disk_scale_length = 1.

    The masses are what the particles of each component carry in total (the
    mass inside the component's truncation radius).
    """

    disk_mass: float = 1.0
    disk_scale_length: float = 1.0  # Rd
    disk_scale_height: float = 0.1  # z0 of the sech^2 vertical profile
    bulge_mass: float = 0.3
    bulge_scale: float = 0.2  # Hernquist a
    halo_mass: float = 6.0
    halo_scale: float = 7.0  # Hernquist a; 7 Rd lets the disk supply about half of v_c^2 at 2.2 Rd
    tracer_mass_fraction: float = 0.1  # share of disk_mass carried by dust + star-forming tracers
    tracer_coldness: float = 0.3  # tracer thickness and in-plane dispersion relative to disk stars
    toomre_q: float = 1.2  # low enough for a bar and two-armed spirals to grow within a few orbits
    q_reference_radius: float = 2.5  # in units of Rd: where Q equals toomre_q
    disk_r_max: float = 6.0  # in units of Rd
    bulge_r_max: float = 10.0  # in units of bulge_scale
    halo_r_max: float = 10.0  # in units of halo_scale
    frac_disk: float = 0.40
    frac_bulge: float = 0.10
    frac_halo: float = 0.35
    frac_dust: float = 0.10  # star-forming tracers take the remainder (0.05)
    eps: float = 0.05  # softening used when measuring the rotation curve


@dataclass
class GalaxyModel:
    pos: np.ndarray  # (N, 3) float32
    vel: np.ndarray  # (N, 3) float32
    mass: np.ndarray  # (N,) float32
    kind: np.ndarray  # (N,) uint8, one of KIND_*


def component_counts(n: int, params: GalaxyParams) -> dict[int, int]:
    """Split n particles among the components; exact total, at least one each."""
    fractions = {
        KIND_DISK: params.frac_disk,
        KIND_BULGE: params.frac_bulge,
        KIND_HALO: params.frac_halo,
        KIND_DUST: params.frac_dust,
    }
    fractions[KIND_SF] = 1.0 - sum(fractions.values())
    if n < len(fractions):
        raise ValueError(f"a galaxy needs at least {len(fractions)} particles, got {n}")
    raw = {k: f * n for k, f in fractions.items()}
    counts = {k: max(1, int(np.floor(v))) for k, v in raw.items()}
    by_remainder = sorted(raw, key=lambda k: raw[k] - np.floor(raw[k]), reverse=True)
    i = 0
    while sum(counts.values()) < n:
        counts[by_remainder[i % len(by_remainder)]] += 1
        i += 1
    while sum(counts.values()) > n:  # the "at least one" floor overshot a tiny n
        counts[max(counts, key=counts.get)] -= 1
    return counts


def rotation_curve(
    pos: np.ndarray,
    mass: np.ndarray,
    radii: np.ndarray,
    eps: float,
    G: float = 1.0,
    n_azimuth: int = 16,
) -> np.ndarray:
    """Circular speed in the z = 0 plane, measured from the particles.

    Massless probes are placed on rings of the given radii and the mean inward
    acceleration they feel is evaluated with the production force kernel, so
    the curve includes the softening the simulation will use.
    """
    import cupy as cp

    from .forces import compute_acceleration

    radii = np.asarray(radii, dtype=np.float64)
    phi = 2.0 * np.pi * (np.arange(n_azimuth) + 0.5) / n_azimuth
    ring = np.column_stack([np.cos(phi), np.sin(phi), np.zeros(n_azimuth)])
    probes = (radii[:, None, None] * ring[None, :, :]).reshape(-1, 3)
    all_pos = cp.asarray(np.vstack([pos, probes]), dtype=cp.float32)
    all_mass = cp.asarray(np.concatenate([mass, np.zeros(len(probes))]), dtype=cp.float32)
    acc = cp.asnumpy(compute_acceleration(all_pos, all_mass, eps=eps, G=G))[len(pos) :]
    inward = -(acc.astype(np.float64).reshape(len(radii), n_azimuth, 3) * ring[None]).sum(axis=2)
    return np.sqrt(np.clip(radii * inward.mean(axis=1), 0.0, None))


def half_mass_radius(pos: np.ndarray, mass: np.ndarray) -> float:
    """Cylindrical radius (about the z axis through the centre of mass) holding half the mass."""
    m = np.asarray(mass, dtype=np.float64)
    p = np.asarray(pos, dtype=np.float64)
    centre = (m[:, None] * p).sum(axis=0) / m.sum()
    R = np.hypot(p[:, 0] - centre[0], p[:, 1] - centre[1])
    order = np.argsort(R)
    cumulative = np.cumsum(m[order])
    return float(R[order][np.searchsorted(cumulative, 0.5 * cumulative[-1])])


def _escape_speed(enclosed_mass: Callable[[np.ndarray], np.ndarray], r_max: float, G: float):
    """v_esc(r) of a spherical mass distribution that ends at r_max."""
    grid = np.geomspace(1e-5 * r_max, r_max, 4096)
    m = enclosed_mass(grid)
    # Phi(r) = -G [ M(<r)/r + integral_r^{r_max} dM/s ]
    shell = np.diff(m) / (0.5 * (grid[1:] + grid[:-1]))
    outer = np.concatenate([np.cumsum(shell[::-1])[::-1], [0.0]])
    v_esc = np.sqrt(2.0 * G * (m / grid + outer))
    return lambda r: np.interp(r, grid, v_esc)


def build_galaxy(n: int, params: GalaxyParams | None = None, seed: int = 0) -> GalaxyModel:
    """A disk + bulge + halo galaxy with dust and star-forming tracers.

    The disk lies in the x-y plane and rotates counter-clockwise seen from +z.
    Particle order is disk, bulge, halo, dust, star-forming.
    """
    p = params or GalaxyParams()
    G = 1.0
    rng = np.random.default_rng(seed)
    counts = component_counts(n, p)
    Rd, z0 = p.disk_scale_length, p.disk_scale_height
    disk_r_max = p.disk_r_max * Rd
    bulge_r_max = p.bulge_r_max * p.bulge_scale
    halo_r_max = p.halo_r_max * p.halo_scale

    # Profile masses, chosen so that the mass inside each truncation radius is
    # the mass the particles carry.
    disk_profile = p.disk_mass / float(exp_disk_enclosed_mass(disk_r_max, 1.0, Rd))
    bulge_profile = p.bulge_mass / float(hernquist_enclosed_mass(bulge_r_max, 1.0, p.bulge_scale))
    halo_profile = p.halo_mass / float(hernquist_enclosed_mass(halo_r_max, 1.0, p.halo_scale))

    def enclosed_mass(r: np.ndarray) -> np.ndarray:
        """Spherically averaged mass of all components (thin disk: R ~ r)."""
        r = np.asarray(r, dtype=np.float64)
        return (
            exp_disk_enclosed_mass(np.minimum(r, disk_r_max), disk_profile, Rd)
            + hernquist_enclosed_mass(np.minimum(r, bulge_r_max), bulge_profile, p.bulge_scale)
            + hernquist_enclosed_mass(np.minimum(r, halo_r_max), halo_profile, p.halo_scale)
        )

    v_esc = _escape_speed(enclosed_mass, max(disk_r_max, bulge_r_max, halo_r_max), G)

    # --- positions -----------------------------------------------------------
    cold = p.tracer_coldness
    pos = {
        KIND_DISK: sample_exp_disk(counts[KIND_DISK], Rd, z0, disk_r_max, rng),
        KIND_BULGE: sample_hernquist(counts[KIND_BULGE], p.bulge_scale, bulge_r_max, rng),
        KIND_HALO: sample_hernquist(counts[KIND_HALO], p.halo_scale, halo_r_max, rng),
        KIND_DUST: sample_exp_disk(counts[KIND_DUST], Rd, z0 * cold, disk_r_max, rng),
        KIND_SF: sample_exp_disk(counts[KIND_SF], Rd, z0 * cold, disk_r_max, rng),
    }
    tracer_mass = p.disk_mass * p.tracer_mass_fraction
    per_tracer = tracer_mass / (counts[KIND_DUST] + counts[KIND_SF])
    per_particle = {
        KIND_DISK: (p.disk_mass - tracer_mass) / counts[KIND_DISK],
        KIND_BULGE: p.bulge_mass / counts[KIND_BULGE],
        KIND_HALO: p.halo_mass / counts[KIND_HALO],
        KIND_DUST: per_tracer,
        KIND_SF: per_tracer,
    }
    order = (KIND_DISK, KIND_BULGE, KIND_HALO, KIND_DUST, KIND_SF)
    all_pos = np.vstack([pos[k] for k in order])
    all_mass = np.concatenate([np.full(counts[k], per_particle[k]) for k in order])
    all_kind = np.concatenate([np.full(counts[k], k, dtype=np.uint8) for k in order])

    # --- spheroids: isotropic Jeans equation in the combined potential ---------
    vel: dict[int, np.ndarray] = {}
    for k, profile_mass, scale, r_max in (
        (KIND_BULGE, bulge_profile, p.bulge_scale, bulge_r_max),
        (KIND_HALO, halo_profile, p.halo_scale, halo_r_max),
    ):
        r = np.linalg.norm(pos[k], axis=1)

        def rho(x, m=profile_mass, a=scale):
            return hernquist_density(x, m, a)

        sigma = jeans_sigma_r(r, rho, enclosed_mass, r_max=r_max, G=G)
        vel[k] = sample_isotropic_velocities(r, sigma, v_esc(r), rng)

    # --- disk: epicyclic approximation ---------------------------------------
    radii = np.linspace(0.05 * Rd, 1.05 * disk_r_max, 96)
    v_c = rotation_curve(all_pos, all_mass, radii, eps=p.eps, G=G)
    v_c = np.maximum(np.convolve(np.pad(v_c, 1, mode="edge"), np.ones(3) / 3, mode="valid"), 1e-6)
    omega2 = (v_c / radii) ** 2
    # kappa^2 = 2 Omega^2 (1 + dln v_c / dln R); the slope lies between a
    # Keplerian fall (-1/2) and solid-body rotation (+1).
    slope = np.clip(np.gradient(np.log(v_c), np.log(radii)), -0.5, 1.0)
    kappa2 = 2.0 * omega2 * (1.0 + slope)

    def surface_density(R):
        return exp_disk_surface_density(R, disk_profile, Rd)

    core = Rd / 4.0  # keeps the dispersion finite at the centre
    R_ref = p.q_reference_radius * Rd
    kappa_ref = float(np.sqrt(np.interp(R_ref, radii, kappa2)))
    sigma_ref = p.toomre_q * 3.36 * G * float(surface_density(R_ref)) / kappa_ref

    def sigma_R(R):
        soft = np.sqrt(R**2 + core**2) - np.sqrt(R_ref**2 + core**2)
        return sigma_ref * np.exp(-soft / (2.0 * Rd))

    def disk_velocities(xyz: np.ndarray, coldness: float) -> np.ndarray:
        x, y = xyz[:, 0], xyz[:, 1]
        R = np.maximum(np.hypot(x, y), 1e-9)
        vc2 = np.interp(R, radii, v_c) ** 2
        om2 = np.interp(R, radii, omega2)
        k2 = np.interp(R, radii, kappa2)
        s_R = sigma_R(R) * coldness
        s_phi = s_R * np.sqrt(k2 / (4.0 * om2))
        s_z = np.sqrt(np.pi * G * surface_density(R) * z0)
        if coldness != 1.0:
            # A thin layer inside the disk feels a harmonic vertical force with
            # nu^2 = 2 pi G Sigma / z0; a sech^2 layer of scale c*z0 (rms 0.907 c z0)
            # needs sigma_z = nu * rms = 1.28 c * sigma_z(disk).
            s_z = 1.28 * coldness * s_z
        # asymmetric drift for sigma_R^2 Sigma ~ exp(-2R/Rd)
        mean_phi2 = vc2 + s_R**2 * (1.0 - k2 / (4.0 * om2) - 2.0 * R / Rd)
        v_R = rng.normal(size=R.size) * s_R
        v_phi = np.sqrt(np.clip(mean_phi2, 0.0, None)) + rng.normal(size=R.size) * s_phi
        v_z = rng.normal(size=R.size) * s_z
        cos, sin = x / R, y / R
        return np.column_stack([v_R * cos - v_phi * sin, v_R * sin + v_phi * cos, v_z])

    vel[KIND_DISK] = disk_velocities(pos[KIND_DISK], 1.0)
    vel[KIND_DUST] = disk_velocities(pos[KIND_DUST], cold)
    vel[KIND_SF] = disk_velocities(pos[KIND_SF], cold)
    all_vel = np.vstack([vel[k] for k in order])

    total = all_mass.sum()
    all_pos -= (all_mass[:, None] * all_pos).sum(axis=0) / total
    all_vel -= (all_mass[:, None] * all_vel).sum(axis=0) / total
    return GalaxyModel(
        pos=all_pos.astype(np.float32),
        vel=all_vel.astype(np.float32),
        mass=all_mass.astype(np.float32),
        kind=all_kind,
    )
