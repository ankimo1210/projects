"""Reference formulas of the photographic pipeline, in NumPy.

The shaders in `viz.postprocess` implement the same formulas; the pixel tests
compare what the GPU draws against these functions.
"""

from __future__ import annotations

import numpy as np

# Dust dims blue light more than red. Extinction relative to the red channel,
# roughly the interstellar law at the R, V and B bands.
EXTINCTION_RGB = (1.0, 1.33, 1.76)

LUMA_RGB = (0.2126, 0.7152, 0.0722)
GAMMA = 2.2


def extinction(emission: np.ndarray, tau: np.ndarray, strength: float) -> np.ndarray:
    """Dim `emission` (..., 3) behind dust of optical depth `tau` (...)."""
    tau = np.asarray(tau, dtype=np.float64)[..., None]
    return np.asarray(emission) * np.exp(-strength * tau * np.asarray(EXTINCTION_RGB))


def slab_extinction(emission: np.ndarray, tau: np.ndarray, strength: float) -> np.ndarray:
    """Dim `emission` whose sources are mixed evenly through the dust.

    A slab of optical depth x with stars spread through it lets through
    (1 - exp(-x)) / x of their light: about half the stars sit in front of
    most of the dust, so a dusty region turns dim and red but never black.
    """
    tau = np.asarray(tau, dtype=np.float64)[..., None]
    x = strength * tau * np.asarray(EXTINCTION_RGB)
    safe = np.where(x > 1e-6, x, 1.0)
    return np.asarray(emission) * np.where(x > 1e-6, -np.expm1(-safe) / safe, 1.0 - 0.5 * x)


def tonemap(hdr: np.ndarray, exposure: float) -> np.ndarray:
    """Compress unbounded light into [0, 1]: (1 - exp(-exposure * hdr)) ** (1 / gamma)."""
    return (1.0 - np.exp(-exposure * np.asarray(hdr, dtype=np.float64))) ** (1.0 / GAMMA)


# Colours for the "speed" view, slowest to fastest.
SPEED_STOPS = (
    (0.10, 0.25, 1.00),
    (0.20, 0.85, 0.95),
    (1.00, 0.90, 0.35),
    (1.00, 0.25, 0.10),
)


def speed_colors(speed: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Colour (N, 3) float32 for each speed: blue at `lo` through to red at `hi`."""
    stops = np.asarray(SPEED_STOPS, dtype=np.float64)
    frac = np.clip((np.asarray(speed, dtype=np.float64) - lo) / max(hi - lo, 1e-12), 0.0, 1.0)
    knots = np.linspace(0.0, 1.0, len(stops))
    return np.stack([np.interp(frac, knots, stops[:, c]) for c in range(3)], axis=1).astype(
        np.float32
    )


def bloom_weight(hdr: np.ndarray, threshold: float) -> np.ndarray:
    """The part of `hdr` (..., 3) brighter than `threshold`, with its colour kept."""
    hdr = np.asarray(hdr, dtype=np.float64)
    luma = hdr @ np.asarray(LUMA_RGB)
    keep = np.maximum(luma - threshold, 0.0) / np.maximum(luma, 1e-6)
    return hdr * keep[..., None]
