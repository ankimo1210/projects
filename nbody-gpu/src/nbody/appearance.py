"""Per-star colour and luminosity, decided once when a galaxy is generated.

Colours are linear RGB in [0, 1]. Luminosities are relative: most stars are
faint and a few are very bright, as in a real stellar population, so that a
handful of bright blue stars give the spiral arms their sparkle.
"""

from __future__ import annotations

import numpy as np

from .galaxy import KIND_BULGE, KIND_DISK, KIND_DUST, KIND_HALO, KIND_SF

DISK_INNER = np.array([1.0, 0.80, 0.55], dtype=np.float32)  # older, yellower stars
DISK_OUTER = np.array([0.50, 0.66, 1.0], dtype=np.float32)  # younger, bluer stars
YOUNG_BLUE = np.array([0.55, 0.70, 1.0], dtype=np.float32)
BULGE_COLOR = np.array([1.0, 0.70, 0.38], dtype=np.float32)
HALO_COLOR = np.array([0.3, 0.35, 0.6], dtype=np.float32)  # only seen when dark matter is shown
DUST_COLOR = np.array([0.35, 0.22, 0.12], dtype=np.float32)
SF_PINK = np.array([1.0, 0.35, 0.55], dtype=np.float32)  # ionised hydrogen
SF_BLUE = np.array([0.7, 0.8, 1.0], dtype=np.float32)  # young clusters

DISK_COLOR_RADIUS = 4.0  # in disk scale lengths: where the disk colour reaches DISK_OUTER


def _power_law(n: int, alpha: float, cap: float, rng: np.random.Generator) -> np.ndarray:
    """Luminosities >= 1 with P(L > x) = x^-alpha, capped at `cap`."""
    return np.minimum((1.0 - rng.uniform(0.0, 1.0, n)) ** (-1.0 / alpha), cap)


def assign_appearance(
    kind: np.ndarray, pos: np.ndarray, disk_scale_length: float, rng: np.random.Generator
) -> tuple[np.ndarray, np.ndarray]:
    """Colour (N, 3) float32 and luminosity (N,) float32 for every particle.

    `pos` is in the galaxy's own frame (disk in the x-y plane, centre at the
    origin). Halo and dust particles emit no light.
    """
    n = len(kind)
    color = np.zeros((n, 3), dtype=np.float32)
    lum = np.zeros(n, dtype=np.float32)

    disk = kind == KIND_DISK
    if disk.any():
        R = np.hypot(pos[disk, 0], pos[disk, 1])
        t = np.clip(R / (DISK_COLOR_RADIUS * disk_scale_length), 0.0, 1.0)[:, None]
        base = (1.0 - t) * DISK_INNER + t * DISK_OUTER
        base = base + rng.normal(0.0, 0.06, base.shape)
        disk_lum = _power_law(int(disk.sum()), 1.15, 600.0, rng)
        # the brightest stars are young and blue wherever they are
        young = np.clip(np.log(disk_lum / 10.0) / np.log(10.0), 0.0, 1.0)[:, None]
        color[disk] = np.clip((1.0 - young) * base + young * YOUNG_BLUE, 0.0, 1.0)
        lum[disk] = disk_lum

    bulge = kind == KIND_BULGE
    if bulge.any():
        m = int(bulge.sum())
        color[bulge] = np.clip(BULGE_COLOR + rng.normal(0.0, 0.05, (m, 3)), 0.0, 1.0)
        lum[bulge] = 0.8 * _power_law(m, 2.0, 30.0, rng)

    sf = kind == KIND_SF
    if sf.any():
        m = int(sf.sum())
        color[sf] = np.where(rng.uniform(size=(m, 1)) < 0.5, SF_PINK, SF_BLUE)
        lum[sf] = 6.0 * _power_law(m, 1.3, 50.0, rng)

    color[kind == KIND_HALO] = HALO_COLOR
    color[kind == KIND_DUST] = DUST_COLOR
    return color, lum
