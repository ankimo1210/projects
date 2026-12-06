"""Photographic pipeline on the GPU (opens a small window; NBODY_GUI_TESTS=1)."""

from __future__ import annotations

import gc

import numpy as np
import pytest
from scipy.optimize import brentq

from nbody.galaxy import KIND_DISK, KIND_DUST
from viz.photo_math import EXTINCTION_RGB, extinction, slab_extinction, tonemap

pytestmark = pytest.mark.gui

SIZE = 64
MID = SIZE // 2


@pytest.fixture
def canvas():
    from viz.gl_env import prefer_discrete_gpu

    prefer_discrete_gpu()
    from viz.galaxy_canvas import GalaxyCanvas

    c = GalaxyCanvas(size=(SIZE, SIZE), show=True)
    c.view.camera.distance = 10.0
    c.tuning.star_radius = 0.5  # ~7.7 px wide at this distance
    c.tuning.star_gain = 1.0
    c.tuning.glow_gain = 0.0
    c.tuning.dust_radius = 1.5
    c.tuning.dust_tau = 1.0
    c.look.bloom = 0.0
    c.look.background = False
    yield c
    c.close()
    del c
    gc.collect()  # destroy the window now, not in the middle of the next test's drawing


def _scene(c, n_stars=1, n_dust=0, color=(1.0, 1.0, 1.0), lum=1.0):
    n = n_stars + n_dust
    kind = np.array([KIND_DISK] * n_stars + [KIND_DUST] * n_dust, dtype=np.uint8)
    col = np.tile(np.array(color, np.float32), (n, 1))
    c.set_particles(col, np.full(n, lum, np.float32), kind)
    c.set_positions(np.zeros((n, 3), np.float32))


def _hdr(pixel, exposure):
    """Invert the tone map: the light that produced an 8-bit pixel."""
    return -np.log(1.0 - (np.asarray(pixel, np.float64) / 255.0) ** 2.2) / exposure


def test_colour_survives_and_tonemap_matches_reference(canvas):
    _scene(canvas, color=(1.0, 0.5, 0.25))
    canvas.look.exposure = 0.5
    p1 = canvas.grab()[MID, MID]
    hdr = _hdr(p1, 0.5)
    assert abs(hdr[1] / hdr[0] - 0.5) < 0.05 and abs(hdr[2] / hdr[0] - 0.25) < 0.05
    canvas.look.exposure = 2.0
    p2 = canvas.grab()[MID, MID]
    assert np.all(np.abs(p2 - 255.0 * tonemap(hdr, 2.0)) <= 4.0)
    assert np.all(p2 > p1)


def test_image_shape_and_dark_corner(canvas):
    _scene(canvas)
    img = canvas.grab()
    assert img.shape == (SIZE, SIZE, 3) and img.dtype == np.uint8
    assert not img[0, 0].any() and img[MID, MID].min() > 0


def test_dust_strength_zero_equals_no_dust(canvas):
    canvas.look.exposure = 0.5
    _scene(canvas, n_dust=0)
    clean = canvas.grab()
    _scene(canvas, n_dust=1)
    canvas.look.dust = 0.0
    assert np.array_equal(canvas.grab(), clean)


def test_dust_alone_emits_no_light(canvas):
    _scene(canvas, n_stars=0, n_dust=3)
    assert not canvas.grab().any()


def test_foreground_dust_matches_reference(canvas):
    canvas.look.exposure = 0.5
    canvas.look.dust_mixing = 0.0
    _scene(canvas, n_dust=1)
    canvas.look.dust = 0.0
    hdr0 = _hdr(canvas.grab()[MID, MID], 0.5)
    canvas.look.dust = 1.0
    seen = canvas.grab()[MID, MID].astype(np.float64)
    tau = -np.log(_hdr(seen, 0.5)[0] / hdr0[0])  # from the red channel
    assert tau > 0.3
    expected = 255.0 * tonemap(extinction(hdr0[None], np.array([tau]), 1.0)[0], 0.5)
    assert np.all(np.abs(seen - expected) <= 4.0)
    assert seen[0] / seen[2] > 1.1  # reddened


def test_mixed_dust_matches_reference(canvas):
    canvas.look.exposure = 0.5
    canvas.look.dust_mixing = 1.0
    _scene(canvas, n_dust=1)
    canvas.look.dust = 0.0
    hdr0 = _hdr(canvas.grab()[MID, MID], 0.5)
    canvas.look.dust = 1.0
    seen = canvas.grab()[MID, MID].astype(np.float64)
    ratio = _hdr(seen, 0.5)[0] / hdr0[0]
    tau = brentq(lambda x: (1 - np.exp(-x)) / x - ratio, 1e-6, 50.0) / EXTINCTION_RGB[0]
    expected = 255.0 * tonemap(slab_extinction(hdr0[None], np.array([tau]), 1.0)[0], 0.5)
    assert np.all(np.abs(seen - expected) <= 4.0)


def test_mixed_dust_dims_less_than_foreground_dust(canvas):
    canvas.look.exposure = 0.5
    _scene(canvas, n_dust=2)
    canvas.look.dust_mixing = 0.0
    screen = canvas.grab()[MID, MID, 2]
    canvas.look.dust_mixing = 1.0
    slab = canvas.grab()[MID, MID, 2]
    assert slab > screen


def test_light_accumulates_beyond_one(canvas):
    # 200 stars on one spot: an 8-bit target would clamp the sum at 1.
    _scene(canvas, n_stars=200)
    canvas.look.exposure = 0.01
    centre = canvas.grab()[MID, MID, 0]
    assert _hdr(centre, 0.01) > 100.0


def test_bright_core_keeps_gradation(canvas):
    _scene(canvas, n_stars=200)
    canvas.look.exposure = 0.05
    img = canvas.grab()[:, :, 0].astype(int)
    assert img[MID, MID] > img[MID, MID + 2] > img[MID, MID + 3] > 0


def test_bloom_spreads_light(canvas):
    _scene(canvas, lum=200.0)
    canvas.look.exposure = 0.2
    canvas.look.bloom = 0.0
    without = canvas.grab()[MID, MID + 12, 0]
    canvas.look.bloom = 2.0
    with_bloom = canvas.grab()[MID, MID + 12, 0]
    assert without == 0 and with_bloom > 5


def test_glow_adds_wide_dim_light(canvas):
    _scene(canvas)
    canvas.look.exposure = 1.0
    canvas.tuning.glow_radius = 2.0
    before = canvas.grab()[MID, MID + 10, 0]
    canvas.tuning.glow_gain = 0.2
    after = canvas.grab()[MID, MID + 10, 0]
    assert before == 0 and after > 0


def test_resize_to_zero(canvas):
    _scene(canvas)
    canvas.pipeline.resize((0, 0))
    assert canvas.grab().size == 0
    canvas.pipeline.resize((SIZE, 0))
    assert canvas.grab().size == 0
    canvas.pipeline.resize((SIZE, SIZE))
    assert canvas.grab()[MID, MID].min() > 0


def test_save_image_creates_file_and_dir(canvas, tmp_path):
    import imageio.v3 as iio

    _scene(canvas)
    target = tmp_path / "a" / "b" / "shot.png"
    assert canvas.save_image(target) == target
    assert iio.imread(target).shape == (SIZE, SIZE, 3)


def test_save_image_unwritable_reports(canvas, tmp_path):
    _scene(canvas)
    blocker = tmp_path / "file.txt"
    blocker.write_text("not a directory")
    assert canvas.save_image(blocker / "shot.png") is None
    assert "保存できません" in canvas.message


def test_background_stars_show_and_ignore_dust(canvas):
    _scene(canvas, n_stars=0, n_dust=6)
    canvas.look.exposure = 1.0
    assert not canvas.grab().any()
    canvas.look.background = True
    canvas.look.dust = 0.0
    clean = canvas.grab()
    assert np.count_nonzero(clean.max(axis=2)) >= 5
    canvas.look.dust = 4.0
    assert np.array_equal(canvas.grab(), clean)


def test_dark_matter_only_when_asked(canvas):
    from nbody.galaxy import KIND_HALO

    canvas.set_particles(
        np.ones((1, 3), np.float32), np.zeros(1, np.float32), np.array([KIND_HALO], np.uint8)
    )
    canvas.set_positions(np.zeros((1, 3), np.float32))
    canvas.tuning.halo_radius = 0.5
    canvas.tuning.halo_gain = 1.0
    assert not canvas.grab().any()
    canvas.look.show_dark_matter = True
    assert canvas.grab()[MID, MID].min() > 0


def _sf_scene(c, dust_pos):
    from nbody.galaxy import KIND_SF

    n = 1 + len(dust_pos)
    kind = np.array([KIND_SF] + [KIND_DUST] * len(dust_pos), dtype=np.uint8)
    c.set_particles(np.ones((n, 3), np.float32), np.ones(n, np.float32), kind)
    pos = np.vstack([[[0.1, 0.1, 0.1]], dust_pos]).astype(np.float32)
    c.set_positions(pos)
    return pos


def test_star_forming_tracers_brighten_where_they_pile_up(canvas, cupy_available):
    canvas.look.exposure = 0.05
    canvas.look.dust = 0.0
    canvas.view.camera.center = (0.1, 0.1, 0.1)
    spread = np.array([[3.1 + 2 * i, 5.1, 5.1] for i in range(8)])
    pos = _sf_scene(canvas, spread)
    canvas.update_crowding(pos, cell=0.25)  # first call sets the reference: boost 1
    lone = _hdr(canvas.grab()[MID, MID], 0.05)[0]
    pos[1:] = [0.12, 0.12, 0.12]  # all the dust now shares the tracer's cell
    canvas.set_positions(pos)
    canvas.update_crowding(pos, cell=0.25)
    crowded = _hdr(canvas.grab()[MID, MID], 0.05)[0]
    assert abs(crowded / lone - 8.0) < 0.8  # 9 ** 1.5 capped at 8
    canvas.look.star_formation = 0.5
    canvas.update_crowding(pos, cell=0.25)
    assert abs(_hdr(canvas.grab()[MID, MID], 0.05)[0] / lone - 4.0) < 0.4


def test_glow_of_a_lone_star_spreads_out(canvas, cupy_available):
    _scene(canvas)
    canvas.look.exposure = 5.0
    canvas.tuning.glow_gain = 1.0
    canvas.tuning.glow_radius = 0.3
    canvas.tuning.glow_radius_max = 3.0
    before = canvas.grab()[MID, MID + 12, 0]
    canvas.update_crowding(np.zeros((1, 3), np.float32), cell=0.25)
    after = canvas.grab()[MID, MID + 12, 0]
    assert before == 0 and after > 0


def test_picture_is_upright_and_stars_land_where_the_camera_puts_them(canvas):
    # An off-centre star must appear at the canvas pixel the scene transform gives it
    # (row 0 = top of the window), so a saved picture matches what is on screen.
    n = 1
    canvas.set_particles(
        np.ones((n, 3), np.float32), np.ones(n, np.float32), np.array([KIND_DISK], np.uint8)
    )
    world = np.array([[1.0, 0.6, 1.5]], np.float32)
    canvas.set_positions(world)
    canvas.tuning.star_radius = 0.2
    canvas.look.exposure = 1.0
    img = canvas.grab()[:, :, 0]
    row, col = np.unravel_index(np.argmax(img), img.shape)
    mapped = canvas.stars.get_transform("visual", "canvas").map(world[0])
    x, y = mapped[:2] / mapped[3]
    assert abs(col - x) <= 1.5 and abs(row - y) <= 1.5
    assert abs(y - MID) > 4  # the star really is off-centre vertically


def test_background_sky_is_the_same_at_any_zoom(canvas):
    # The far stars sit around the camera, so moving it must not change them.
    _scene(canvas, n_stars=0, n_dust=1)
    canvas.look.background = True
    canvas.look.exposure = 2.0
    canvas.view.camera.distance = 10.0
    near = canvas.grab()
    assert np.count_nonzero(near.max(axis=2)) >= 5
    for distance in (0.05, 300.0, 3000.0):
        canvas.view.camera.distance = distance
        far = canvas.grab()
        assert np.abs(far.astype(int) - near.astype(int)).max() <= 2, distance
    canvas.view.camera.center = (40.0, -25.0, 10.0)
    moved = canvas.grab()
    assert np.abs(moved.astype(int) - near.astype(int)).max() <= 2


# ------------------------------------------------------------ crisp star style
def test_crisp_style_shows_a_faint_star_as_a_small_bright_dot(canvas):
    _scene(canvas, lum=1.0)  # the faintest stars of a galaxy are about this bright
    canvas.tuning.star_gain = 0.02
    canvas.tuning.glow_gain = 0.02  # the photo look has the wide dim light on
    canvas.tuning.glow_radius = 2.0
    photo = canvas.grab()
    assert photo[MID, MID + 10].max() > 0
    canvas.look.style = "crisp"
    crisp = canvas.grab()
    assert crisp.max() > 90 and int(crisp.max()) > int(photo.max()) + 30  # plainly visible
    assert np.count_nonzero(crisp.max(axis=2) > 20) <= 30  # a dot, not a disc
    assert crisp[MID, MID + 10].max() == 0  # and no haze around it


def test_crisp_star_is_as_bright_far_away_as_near(canvas):
    _scene(canvas, lum=2.0)
    canvas.look.style = "crisp"
    canvas.view.camera.distance = 5.0
    near = canvas.grab().max()
    canvas.view.camera.distance = 200.0
    far = canvas.grab().max()
    assert near > 90 and abs(int(near) - int(far)) <= 6


def test_crisp_keeps_brighter_stars_brighter(canvas):
    canvas.look.style = "crisp"
    _scene(canvas, lum=1.0)
    faint = int(canvas.grab().max())
    _scene(canvas, lum=50.0)
    bright = int(canvas.grab().max())
    assert bright > faint + 20


def test_crisp_style_is_not_dimmed_by_dust(canvas):
    _scene(canvas, n_stars=1, n_dust=4)
    canvas.look.style = "crisp"
    canvas.look.dust = 3.0
    dusty = canvas.grab()
    canvas.look.dust = 0.0
    clear = canvas.grab()
    assert np.array_equal(dusty, clear) and clear.max() > 90
