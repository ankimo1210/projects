"""Local crowding of selected particles, counted on a grid on the GPU."""

from __future__ import annotations

import cupy as cp
import numpy as np

from nbody.density import local_count, sf_brightness


def test_local_count_known_grid(cupy_available):
    cell = 1.0
    pos = np.array(
        [
            [0.5, 0.5, 0.5],
            [0.6, 0.4, 0.5],
            [0.4, 0.6, 0.5],  # three selected in one cell
            [5.5, 0.5, 0.5],  # one selected alone
            [0.5, 0.5, 0.6],
            [0.5, 0.4, 0.5],
            [0.4, 0.5, 0.5],
            [0.6, 0.6, 0.5],
            [0.5, 0.6, 0.4],  # five unselected in the first cell
        ],
        dtype=np.float32,
    )
    sel = np.array([True, True, True, True, False, False, False, False, False])
    out = local_count(cp.asarray(pos), cp.asarray(sel), cell)
    assert out.dtype == cp.float32
    assert cp.asnumpy(out).tolist() == [3.0, 3.0, 3.0, 1.0]


def test_local_count_negative_coordinates(cupy_available):
    # cells are floor(x / cell): -0.5 and +0.5 are in different cells
    pos = np.array([[-0.5, -0.5, -0.5], [-0.4, -0.6, -0.5], [0.5, 0.5, 0.5]], dtype=np.float32)
    sel = np.ones(3, dtype=bool)
    out = local_count(cp.asarray(pos), cp.asarray(sel), 1.0)
    assert cp.asnumpy(out).tolist() == [2.0, 2.0, 1.0]


def test_local_count_far_apart_cells_do_not_collide(cupy_available):
    rng = np.random.default_rng(0)
    centres = rng.integers(-500, 500, size=(2000, 3)).astype(np.float32) + 0.5
    centres = np.unique(centres, axis=0)
    out = local_count(cp.asarray(centres), cp.ones(len(centres), dtype=bool), 1.0)
    assert float(out.max()) == 1.0


def test_local_count_empty_selection(cupy_available):
    pos = cp.zeros((4, 3), dtype=cp.float32)
    out = local_count(pos, cp.zeros(4, dtype=bool), 1.0)
    assert out.shape == (0,)


def test_sf_brightness_reference_is_one(cupy_available):
    out = sf_brightness(cp.asarray([4.0], dtype=cp.float32), reference=4.0)
    assert np.isclose(float(out[0]), 1.0)


def test_sf_brightness_power_law_and_clip(cupy_available):
    count = cp.asarray([1.0, 16.0, 1000.0], dtype=cp.float32)
    out = cp.asnumpy(sf_brightness(count, reference=4.0, exponent=1.5, max_boost=8.0))
    assert np.allclose(out, [0.125, 8.0, 8.0])


def test_smoothing_radius_follows_mean_separation(cupy_available):
    from nbody.density import smoothing_radius

    count = cp.asarray([1.0, 4.0, 100.0], dtype=cp.float32)
    out = cp.asnumpy(smoothing_radius(count, cell=0.25, k=4.0, r_min=0.0, r_max=10.0))
    # k * cell / sqrt(count): the mean spacing of `count` points spread over one cell face
    assert np.allclose(out, [1.0, 0.5, 0.1])


def test_smoothing_radius_is_clipped(cupy_available):
    from nbody.density import smoothing_radius

    count = cp.asarray([1.0, 1e6], dtype=cp.float32)
    out = cp.asnumpy(smoothing_radius(count, cell=0.25, k=4.0, r_min=0.2, r_max=0.6))
    assert np.allclose(out, [0.6, 0.2])
