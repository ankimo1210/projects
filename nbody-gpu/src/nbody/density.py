"""Local crowding of particles, counted on a grid on the GPU.

Used for appearance only: how brightly star-forming tracers shine, and how
widely a star's diffuse light is spread.
"""

from __future__ import annotations

import cupy as cp

_OFFSET = 1 << 20  # cell indices are shifted to be non-negative before packing
_BITS = 21


def local_count(pos: cp.ndarray, sel: cp.ndarray, cell: float) -> cp.ndarray:
    """For each selected particle, how many selected particles share its grid cell.

    `pos` is (N, 3) float32, `sel` an (N,) boolean mask, `cell` the edge of the
    cubic cells. Returns (n_selected,) float32 in the order of the selection.
    The grid is unbounded: cells are identified by packing their integer
    coordinates into one 64-bit key (valid up to about a million cells per axis).
    """
    chosen = pos[sel]
    if chosen.shape[0] == 0:
        return cp.zeros(0, dtype=cp.float32)
    idx = cp.floor(chosen / cp.float32(cell)).astype(cp.int64) + _OFFSET
    idx = cp.clip(idx, 0, (1 << _BITS) - 1)
    key = (idx[:, 0] << (2 * _BITS)) | (idx[:, 1] << _BITS) | idx[:, 2]
    _, inverse, counts = cp.unique(key, return_inverse=True, return_counts=True)
    return counts[inverse].astype(cp.float32)


def sf_brightness(
    count: cp.ndarray, reference: float, exponent: float = 1.5, max_boost: float = 8.0
) -> cp.ndarray:
    """Brightness factor of star-forming tracers from their local crowding.

    (count / reference) ** exponent, capped at `max_boost`: tracers shine
    where they pile up (spiral arms, collision fronts) and fade where sparse.
    """
    return cp.clip((count / cp.float32(reference)) ** cp.float32(exponent), 0.0, max_boost)


def smoothing_radius(
    count: cp.ndarray, cell: float, k: float = 7.0, r_min: float = 0.1, r_max: float = 1.2
) -> cp.ndarray:
    """Radius over which to spread a particle's light, from its local crowding.

    `count` points in a cell of edge `cell` sit about cell / sqrt(count) apart
    (taking the cell as a thin sheet, as in a disk). Spreading each one over
    `k` times that makes neighbours overlap into smooth light: wide where
    particles are sparse, narrow where they are dense.
    """
    radius = cp.float32(k * cell) / cp.sqrt(cp.maximum(count, 1.0))
    return cp.clip(radius, r_min, r_max).astype(cp.float32)
