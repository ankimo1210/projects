"""Coloured point-sprite visual (opens a small window; NBODY_GUI_TESTS=1)."""

from __future__ import annotations

import math

import numpy as np
import pytest

pytestmark = pytest.mark.gui

SIZE = 64
FOV = 45.0
DISTANCE = 10.0


@pytest.fixture
def stage():
    from viz.gl_env import prefer_discrete_gpu

    prefer_discrete_gpu()
    from vispy import scene

    from viz.galaxy_visual import Galaxy

    canvas = scene.SceneCanvas(size=(SIZE, SIZE), show=True, bgcolor="black", keys=None)
    view = canvas.central_widget.add_view()
    view.camera = scene.cameras.TurntableCamera(fov=FOV, distance=DISTANCE, elevation=90, azimuth=0)
    galaxy = Galaxy(parent=view.scene)
    px = canvas.physical_size[1] / (2.0 * math.tan(math.radians(FOV) / 2.0))
    galaxy.set_pixel_scale(px)
    yield canvas, galaxy
    canvas.close()


def _render(canvas) -> np.ndarray:
    return canvas.render(alpha=False).astype(np.float64)


def _one_star(galaxy, color=(1.0, 0.5, 0.25), lum=1.0, visible=True, radius=0.5):
    galaxy.set_radius(radius)
    galaxy.set_appearance(
        np.array([color], np.float32), np.array([lum], np.float32), np.array([visible])
    )
    galaxy.set_positions(np.zeros((1, 3), np.float32))


def test_single_star_is_drawn_in_its_colour(stage):
    canvas, galaxy = stage
    _one_star(galaxy)
    galaxy.set_exposure(0.6)
    img = _render(canvas)
    r, g, b = img[SIZE // 2, SIZE // 2]
    assert r > g > b > 0
    assert abs(g / r - 0.5) < 0.1 and abs(b / r - 0.25) < 0.1
    assert not img[0, 0].any()


def test_invisible_particles_are_not_drawn(stage):
    canvas, galaxy = stage
    _one_star(galaxy, visible=False)
    galaxy.set_exposure(1.0)
    assert not _render(canvas).any()


def test_brighter_star_is_brighter(stage):
    canvas, galaxy = stage
    galaxy.set_exposure(0.5)
    _one_star(galaxy, lum=0.4)
    faint = _render(canvas)[SIZE // 2, SIZE // 2, 0]
    _one_star(galaxy, lum=1.0)
    bright = _render(canvas)[SIZE // 2, SIZE // 2, 0]
    assert abs(faint / bright - 0.4) < 0.08


def test_exposure_scales_brightness(stage):
    canvas, galaxy = stage
    _one_star(galaxy)
    galaxy.set_exposure(0.2)
    low = _render(canvas)[SIZE // 2, SIZE // 2, 0]
    galaxy.set_exposure(0.6)
    high = _render(canvas)[SIZE // 2, SIZE // 2, 0]
    assert abs(high / low - 3.0) < 0.4


def test_sprite_size_follows_world_radius_and_distance(stage):
    canvas, galaxy = stage
    _one_star(galaxy, color=(1.0, 1.0, 1.0), radius=0.5)
    galaxy.set_exposure(50.0)  # saturate so the faint rim of the sprite shows
    row = _render(canvas)[SIZE // 2, :, 0]
    px = canvas.physical_size[1] / (2.0 * math.tan(math.radians(FOV) / 2.0))
    expected = 2.0 * px * 0.5 / DISTANCE
    assert abs(np.count_nonzero(row) - expected) <= 2.0


def test_total_light_is_kept_when_the_sprite_is_clamped_small(stage):
    canvas, galaxy = stage
    galaxy.set_size_clamp(2.0, 64.0)
    galaxy.set_exposure(0.2)  # low enough that the clamped sprite does not saturate
    _one_star(galaxy, color=(1.0, 1.0, 1.0), lum=1.0, radius=0.5)  # ~7.7 px wide, unclamped
    wide = _render(canvas)[:, :, 0].sum()
    galaxy.set_size_clamp(2.0, 4.0)  # forced down to 4 px
    narrow = _render(canvas)[:, :, 0]
    assert narrow.max() < 255  # not saturated, so sums are comparable
    assert abs(narrow.sum() / wide - 1.0) < 0.25


def test_size_scale_widens_one_particle_and_keeps_its_light(stage):
    canvas, galaxy = stage
    galaxy.set_size_clamp(1.0, 64.0)
    galaxy.set_exposure(0.3)
    _one_star(galaxy, color=(1.0, 1.0, 1.0), radius=0.25)  # ~3.9 px wide
    narrow = _render(canvas)[:, :, 0]
    galaxy.set_size_scale(np.array([2.0], np.float32))  # ~7.7 px wide
    wide = _render(canvas)[:, :, 0]
    assert np.count_nonzero(wide[SIZE // 2]) > np.count_nonzero(narrow[SIZE // 2])
    assert wide.max() < narrow.max()
    assert abs(wide.sum() / narrow.sum() - 1.0) < 0.25


def test_set_luminosity_updates_brightness_without_new_colours(stage):
    canvas, galaxy = stage
    galaxy.set_exposure(0.5)
    _one_star(galaxy, color=(1.0, 0.5, 0.25), lum=1.0)
    before = _render(canvas)[SIZE // 2, SIZE // 2]
    galaxy.set_luminosity(np.array([0.5], np.float32))
    after = _render(canvas)[SIZE // 2, SIZE // 2]
    assert abs(after[0] / before[0] - 0.5) < 0.08
    assert abs(after[1] / after[0] - before[1] / before[0]) < 0.05


def test_set_color_recolours_without_changing_brightness(stage):
    canvas, galaxy = stage
    galaxy.set_exposure(0.5)
    _one_star(galaxy, color=(1.0, 1.0, 1.0), lum=1.0)
    white = _render(canvas)[SIZE // 2, SIZE // 2].astype(int)
    galaxy.set_color(np.array([[1.0, 0.0, 0.0]], np.float32))
    red = _render(canvas)[SIZE // 2, SIZE // 2].astype(int)
    assert red[0] == white[0] and red[1] == 0 and red[2] == 0
