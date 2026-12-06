"""Reference formulas of the photographic pipeline (the shaders must match these)."""

from __future__ import annotations

import numpy as np

from viz.photo_math import EXTINCTION_RGB, bloom_weight, extinction, tonemap

WHITE = np.array([[1.0, 1.0, 1.0]])


def test_extinction_coefficients():
    assert EXTINCTION_RGB == (1.0, 1.33, 1.76)


def test_no_dust_no_extinction():
    emission = np.array([[0.2, 0.5, 3.0], [7.0, 0.0, 1.0]])
    assert np.array_equal(extinction(emission, np.zeros(2), strength=1.0), emission)
    assert np.array_equal(extinction(emission, np.ones(2), strength=0.0), emission)


def test_extinction_reddens():
    out = extinction(WHITE, np.array([1.0]), strength=1.0)[0]
    assert np.allclose(out, np.exp(-np.array(EXTINCTION_RGB)))
    assert out[0] > out[1] > out[2]


def test_extinction_monotone_in_strength():
    weak = extinction(WHITE, np.array([0.5]), strength=0.5)
    strong = extinction(WHITE, np.array([0.5]), strength=2.0)
    assert np.all(strong < weak)


def test_extinction_works_on_images():
    emission = np.ones((4, 5, 3))
    tau = np.linspace(0, 1, 20).reshape(4, 5)
    out = extinction(emission, tau, strength=1.0)
    assert out.shape == (4, 5, 3)
    assert np.allclose(out[0, 0], 1.0) and np.all(out[3, 4] < out[0, 1])


def test_tonemap_range_and_monotone():
    hdr = np.array([0.0, 0.1, 1.0, 10.0, 1e6])
    out = tonemap(hdr, exposure=1.0)
    assert out[0] == 0.0
    assert np.all(np.diff(out) >= 0)
    assert out[-1] <= 1.0 and out[-1] > 0.999


def test_tonemap_formula():
    assert np.isclose(tonemap(np.array([2.0]), exposure=0.5)[0], (1 - np.exp(-1.0)) ** (1 / 2.2))


def test_exposure_brightens():
    hdr = np.array([0.3])
    assert tonemap(hdr, 2.0)[0] > tonemap(hdr, 0.5)[0]


def test_tonemap_preserves_gradient_in_core():
    # A bright core must keep visible gradation instead of clipping to a white disc.
    out = tonemap(np.array([5.0, 50.0]), exposure=0.2)
    assert out[1] - out[0] > 0.02


def test_bloom_weight_zero_below_threshold():
    hdr = np.array([[0.2, 0.2, 0.2], [0.9, 0.9, 0.9]])
    assert not bloom_weight(hdr, threshold=1.0).any()


def test_bloom_weight_keeps_excess_and_hue():
    hdr = np.array([[4.0, 2.0, 1.0]])
    lum = 0.2126 * 4.0 + 0.7152 * 2.0 + 0.0722 * 1.0
    out = bloom_weight(hdr, threshold=1.0)[0]
    assert np.allclose(out, hdr[0] * (lum - 1.0) / lum)
    assert np.allclose(out / out[0], hdr[0] / hdr[0, 0])  # same colour, less of it


def test_slab_extinction_limits_and_formula():
    from viz.photo_math import slab_extinction

    emission = np.array([[2.0, 2.0, 2.0]])
    assert np.allclose(slab_extinction(emission, np.array([0.0]), strength=1.0), emission)
    x = np.array(EXTINCTION_RGB) * 1.5
    assert np.allclose(
        slab_extinction(emission, np.array([1.5]), strength=1.0)[0], 2.0 * (1 - np.exp(-x)) / x
    )


def test_slab_dims_less_than_a_foreground_screen_and_still_reddens():
    from viz.photo_math import slab_extinction

    tau = np.array([3.0])
    slab = slab_extinction(WHITE, tau, strength=1.0)[0]
    screen = extinction(WHITE, tau, strength=1.0)[0]
    assert np.all(slab > screen)  # stars mixed with the dust are never fully hidden
    assert slab[0] > slab[1] > slab[2]


def test_speed_colors_shape_range_and_ends():
    from viz.photo_math import SPEED_STOPS, speed_colors

    speed = np.array([-1.0, 0.0, 1.0, 2.0, 3.0, 99.0])
    out = speed_colors(speed, lo=1.0, hi=3.0)
    assert out.shape == (6, 3) and out.dtype == np.float32
    assert out.min() >= 0.0 and out.max() <= 1.0
    assert np.allclose(out[0], SPEED_STOPS[0]) and np.allclose(out[2], SPEED_STOPS[0])
    assert np.allclose(out[4], SPEED_STOPS[-1]) and np.allclose(out[5], SPEED_STOPS[-1])
    # slow is blue, fast is red
    assert out[2, 2] > out[2, 0] and out[4, 0] > out[4, 2]


def test_speed_colors_flat_range_does_not_divide_by_zero():
    from viz.photo_math import speed_colors

    out = speed_colors(np.array([0.0, 5.0]), lo=5.0, hi=5.0)
    assert np.isfinite(out).all()
