"""The starting arrangements the playground offers.

Lengths are in units of the default disk scale length (Rd = 1), G = 1.
Every builder returns particles whose centre of mass is at rest at the
origin; `spread` then multiplies positions and `vscale` velocities.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np

from .appearance import assign_appearance
from .galaxy import KIND_BULGE, KIND_DISK, KIND_HALO, GalaxyParams, build_galaxy
from .initial_conditions import plummer_sphere, uniform_sphere

DEFAULT_N = 65536  # largest count whose 4 steps per frame fit in 16 ms (docs/STATUS.md)
MAX_N = 262144  # largest count that still draws at 10 frames per second
N_CHOICES = tuple(2**k for k in range(10, 19))
DEFAULT_PRESET = "collision"

CLUSTER_COLOR = np.array([1.0, 0.94, 0.86], dtype=np.float32)


@dataclass(frozen=True)
class MassSlider:
    label: str  # shown on screen
    groups: tuple[int, ...]


@dataclass
class InitialState:
    pos: np.ndarray  # (N, 3) float32
    vel: np.ndarray  # (N, 3) float32
    mass: np.ndarray  # (N,) float32
    group: np.ndarray  # (N,) uint8: index into Preset.group_labels
    kind: np.ndarray  # (N,) uint8: KIND_*
    color: np.ndarray  # (N, 3) float32
    luminosity: np.ndarray  # (N,) float32


@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    group_labels: tuple[str, ...]
    mass_sliders: tuple[MassSlider, ...]
    dt: float
    eps: float
    steps_per_frame: int
    camera_distance: float
    build: Callable[[int, float, float, int], InitialState]  # (n, spread, vscale, seed)


def _rot_x(deg: float) -> np.ndarray:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])


def _galaxy_part(n: int, params: GalaxyParams, seed: int, first_group: int, tilt_deg: float):
    """One galaxy as (pos, vel, mass, group, kind, color, luminosity), tilted about the x axis.

    Groups are first_group + 0 (disk and its dust and star-forming tracers),
    + 1 (bulge) and + 2 (halo).
    """
    g = build_galaxy(n, params, seed=seed)
    color, lum = assign_appearance(
        g.kind, g.pos, params.disk_scale_length, np.random.default_rng(seed + 7919)
    )
    offset = np.zeros(len(g.kind), dtype=np.uint8)
    offset[g.kind == KIND_BULGE] = 1
    offset[g.kind == KIND_HALO] = 2
    R = _rot_x(tilt_deg)
    return [g.pos @ R.T, g.vel @ R.T, g.mass, first_group + offset, g.kind, color, lum]


def _two_body_orbit(m1: float, m2: float, separation: float, pericenter: float, e: float):
    """Offsets and velocities of two point masses on a Kepler orbit in the x-y plane.

    They start `separation` apart along x, approaching (or at apocentre), and
    turn counter-clockwise seen from +z. `e = 1` is a parabola. Returned in
    the centre-of-mass frame: (x1, x2, v1, v2).
    """
    M = m1 + m2
    h = math.sqrt(M * pericenter * (1.0 + e))
    inv_a = (1.0 - e) / pericenter  # 0 for a parabola
    v_t = h / separation
    v_r = -math.sqrt(max(M * (2.0 / separation - inv_a) - v_t * v_t, 0.0))
    rel_x = np.array([separation, 0.0, 0.0])
    rel_v = np.array([v_r, v_t, 0.0])
    return -m2 / M * rel_x, m1 / M * rel_x, -m2 / M * rel_v, m1 / M * rel_v


def _finish(parts: list[list[np.ndarray]], spread: float, vscale: float) -> InitialState:
    pos, vel, mass, group, kind, color, lum = (
        np.concatenate([p[i] for p in parts]) for i in range(7)
    )
    weights = mass.astype(np.float64)
    pos = pos - (weights[:, None] * pos).sum(axis=0) / weights.sum()
    vel = vel - (weights[:, None] * vel).sum(axis=0) / weights.sum()
    return InitialState(
        pos=(pos * spread).astype(np.float32),
        vel=(vel * vscale).astype(np.float32),
        mass=mass.astype(np.float32),
        group=group.astype(np.uint8),
        kind=kind.astype(np.uint8),
        color=color.astype(np.float32),
        luminosity=lum.astype(np.float32),
    )


def _collision(n: int, spread: float, vscale: float, seed: int) -> InitialState:
    """Two equal galaxies on a parabola: pericentre 4 Rd, starting 30 Rd apart.

    Galaxy A spins the way the orbit turns (which draws out the longest
    tails); galaxy B is tilted by 60 degrees.
    """
    params = GalaxyParams()
    n_a = n // 2
    a = _galaxy_part(n_a, params, seed, 0, 0.0)
    b = _galaxy_part(n - n_a, params, seed + 1, 3, 60.0)
    x1, x2, v1, v2 = _two_body_orbit(float(a[2].sum()), float(b[2].sum()), 30.0, 4.0, 1.0)
    a[0], a[1] = a[0] + x1, a[1] + v1
    b[0], b[1] = b[0] + x2, b[1] + v2
    return _finish([a, b], spread, vscale)


def _spiral(n: int, spread: float, vscale: float, seed: int) -> InitialState:
    return _finish([_galaxy_part(n, GalaxyParams(), seed, 0, 0.0)], spread, vscale)


INFALL_MASS_RATIO = 0.1
INFALL_ECCENTRICITY = 0.7
INFALL_PERICENTER = 2.0
INFALL_TILT_DEG = 30.0


def _infall(n: int, spread: float, vscale: float, seed: int) -> InitialState:
    """A galaxy of one tenth the mass falling into a large one on a bound orbit.

    The small galaxy has 1/10 of the particles and lengths scaled by
    10^(-1/3) (same mean density). It starts at the apocentre of an orbit of
    eccentricity 0.7 and pericentre 2 Rd, tilted 30 degrees from the large disk.
    """
    big_params = GalaxyParams()
    k = INFALL_MASS_RATIO ** (1.0 / 3.0)
    small_params = replace(
        big_params,
        disk_mass=big_params.disk_mass * INFALL_MASS_RATIO,
        bulge_mass=big_params.bulge_mass * INFALL_MASS_RATIO,
        halo_mass=big_params.halo_mass * INFALL_MASS_RATIO,
        disk_scale_length=big_params.disk_scale_length * k,
        disk_scale_height=big_params.disk_scale_height * k,
        bulge_scale=big_params.bulge_scale * k,
        halo_scale=big_params.halo_scale * k,
    )
    n_small = round(n * INFALL_MASS_RATIO / (1.0 + INFALL_MASS_RATIO))
    big = _galaxy_part(n - n_small, big_params, seed, 0, 0.0)
    small = _galaxy_part(n_small, small_params, seed + 1, 3, INFALL_TILT_DEG)
    apocentre = INFALL_PERICENTER * (1.0 + INFALL_ECCENTRICITY) / (1.0 - INFALL_ECCENTRICITY)
    x1, x2, v1, v2 = _two_body_orbit(
        float(big[2].sum()),
        float(small[2].sum()),
        apocentre,
        INFALL_PERICENTER,
        INFALL_ECCENTRICITY,
    )
    R = _rot_x(INFALL_TILT_DEG)
    big[0], big[1] = big[0] + R @ x1, big[1] + R @ v1
    small[0], small[1] = small[0] + R @ x2, small[1] + R @ v2
    return _finish([big, small], spread, vscale)


def _cluster_part(pos, vel, mass, seed: int) -> list[np.ndarray]:
    n = len(mass)
    kind = np.full(n, KIND_DISK, dtype=np.uint8)
    rng = np.random.default_rng(seed + 7919)
    _, lum = assign_appearance(kind, pos, 1.0, rng)
    color = np.clip(CLUSTER_COLOR + rng.normal(0.0, 0.04, (n, 3)), 0.0, 1.0)
    return [pos, vel, mass, np.zeros(n, dtype=np.uint8), kind, color, lum]


def _plummer(n: int, spread: float, vscale: float, seed: int) -> InitialState:
    return _finish([_cluster_part(*plummer_sphere(n, seed=seed), seed)], spread, vscale)


def _collapse(n: int, spread: float, vscale: float, seed: int) -> InitialState:
    return _finish([_cluster_part(*uniform_sphere(n, seed=seed), seed)], spread, vscale)


_GALAXY_DEFAULTS = {"dt": 0.01, "eps": 0.05, "steps_per_frame": 4}

PRESETS: dict[str, Preset] = {
    "collision": Preset(
        key="collision",
        label="銀河の衝突",
        group_labels=("A円盤", "Aバルジ", "Aハロー", "B円盤", "Bバルジ", "Bハロー"),
        mass_sliders=(
            MassSlider("銀河A", (0, 1, 2)),
            MassSlider("銀河B", (3, 4, 5)),
            MassSlider("暗黒物質", (2, 5)),
            MassSlider("バルジ", (1, 4)),
        ),
        camera_distance=45.0,  # both galaxies, 30 Rd apart, fit in the opening view
        build=_collision,
        **_GALAXY_DEFAULTS,
    ),
    "spiral": Preset(
        key="spiral",
        label="渦巻銀河",
        group_labels=("円盤", "バルジ", "ハロー"),
        mass_sliders=(
            MassSlider("円盤", (0,)),
            MassSlider("バルジ", (1,)),
            MassSlider("暗黒物質", (2,)),
        ),
        camera_distance=12.0,
        build=_spiral,
        **_GALAXY_DEFAULTS,
    ),
    "infall": Preset(
        key="infall",
        label="小さな銀河の落下",
        group_labels=("大円盤", "大バルジ", "大ハロー", "小円盤", "小バルジ", "小ハロー"),
        mass_sliders=(
            MassSlider("大きい銀河", (0, 1, 2)),
            MassSlider("小さい銀河", (3, 4, 5)),
            MassSlider("暗黒物質", (2, 5)),
        ),
        camera_distance=30.0,  # the small galaxy starts 11 Rd out
        build=_infall,
        **_GALAXY_DEFAULTS,
    ),
    "plummer": Preset(
        key="plummer",
        label="球状の星団",
        group_labels=("星",),
        mass_sliders=(MassSlider("星", (0,)),),
        dt=1e-3,
        eps=2e-2,
        steps_per_frame=4,
        camera_distance=6.0,
        build=_plummer,
    ),
    "collapse": Preset(
        key="collapse",
        label="冷たい崩壊",
        group_labels=("星",),
        mass_sliders=(MassSlider("星", (0,)),),
        dt=2e-3,
        eps=5e-2,
        steps_per_frame=4,
        camera_distance=6.0,
        build=_collapse,
    ),
}
