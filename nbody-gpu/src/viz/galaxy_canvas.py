"""The 3D view: particles drawn through the photographic pipeline.

Three layers of sprites share the particle positions:

* stars  — a sharp core per luminous particle, as bright as its luminosity;
* glow   — a wide, dim disc per star, the same for every star, which adds up
           to the smooth light of the stars too faint to see one by one;
* dust   — soft discs that add optical depth instead of light.

Two more are optional: the dark-matter particles, and a fixed sphere of
far background stars that the dust does not dim.
"""

from __future__ import annotations

import gc
import math
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from vispy import scene
from vispy.visuals.transforms import STTransform

from nbody.galaxy import KIND_BULGE, KIND_DISK, KIND_DUST, KIND_HALO, KIND_SF

from .galaxy_visual import Galaxy
from .paths import snapshot_path
from .postprocess import LookSettings, PhotoPipeline

FOV = 45.0
HALO_COLOR = (0.35, 0.45, 1.0)
BACKGROUND_COUNT = 4000
BACKGROUND_SEED = 20261126
BACKGROUND_DISTANCE = 400.0  # radius of the stored sphere; rescaled every frame


@dataclass
class RenderTuning:
    """Sizes (world units) and strengths of the three sprite layers."""

    star_radius: float = 0.035
    star_gain: float = 0.006
    star_size_min: float = 1.6
    star_size_max: float = 48.0
    glow_radius: float = 0.22  # before the first `update_crowding`
    glow_radius_min: float = 0.1
    glow_radius_max: float = 1.8
    glow_spread: float = 7.0  # glow radius in units of the local spacing between stars
    glow_gain: float = 0.012
    glow_size_max: float = 512.0
    halo_radius: float = 0.05
    halo_gain: float = 0.02
    background_gain: float = 0.25
    dust_radius: float = 0.16
    dust_tau: float = 0.1  # optical depth at the centre of one dust sprite
    dust_size_max: float = 256.0
    # the "crisp" style: every star a small dot, as bright far away as near
    crisp_radius: float = 0.03
    crisp_size_min: float = 4.0  # below this a dot flickers as it crosses pixels
    crisp_size_max: float = 9.0
    crisp_gain: float = 0.45
    crisp_lum_power: float = 0.25  # the brightest star is ~5x the faintest, not 600x
    crisp_bloom: float = 0.25  # share of the bloom slider that still applies


class GalaxyCanvas(scene.SceneCanvas):
    """Window (or widget) that shows the particles. Feed it arrays; it draws."""

    def __init__(
        self,
        size: tuple[int, int] = (1200, 800),
        show: bool = True,
        hdr: bool = True,
        render_scale: float = 1.0,
        title: str = "nbody-gpu",
    ) -> None:
        super().__init__(keys=None, bgcolor="black", show=show, size=size, title=title)
        self.unfreeze()
        self.view = self.central_widget.add_view()
        self.view.camera = scene.cameras.ArcballCamera(fov=FOV, distance=14.0)
        self.glow = Galaxy(parent=self.view.scene)
        self.stars = Galaxy(parent=self.view.scene)
        self.dust = Galaxy(parent=self.view.scene)
        self.halo = Galaxy(parent=self.view.scene)
        self.background = Galaxy(parent=self.view.scene)
        self.background.transform = STTransform()
        self.look = LookSettings()
        self.tuning = RenderTuning()
        self.pipeline = PhotoPipeline(self, hdr=hdr, render_scale=render_scale)
        self.message = ""
        self._kind = np.zeros(0, dtype=np.uint8)
        self._luminosity = np.zeros(0, dtype=np.float32)
        self._sf_reference: float | None = None
        self.freeze()
        self._fill_background()
        self.pipeline.resize(self.physical_size)
        self.events.resize.connect(self._on_resize)

    def _fill_background(self) -> None:
        """Far stars on a sphere: the same sky whatever is being simulated."""
        rng = np.random.default_rng(BACKGROUND_SEED)
        direction = rng.normal(size=(BACKGROUND_COUNT, 3))
        direction /= np.linalg.norm(direction, axis=1, keepdims=True)
        lum = np.minimum(rng.pareto(1.6, BACKGROUND_COUNT) + 0.05, 40.0)
        tint = rng.uniform(0.0, 1.0, (BACKGROUND_COUNT, 1))
        color = (1.0 - tint) * np.array([1.0, 0.82, 0.62]) + tint * np.array([0.7, 0.82, 1.0])
        self.background.set_appearance(color, lum, np.ones(BACKGROUND_COUNT, dtype=bool))
        self.background.set_positions(direction * BACKGROUND_DISTANCE)

    # ------------------------------------------------------------------ data
    def set_particles(self, color: np.ndarray, luminosity: np.ndarray, kind: np.ndarray) -> None:
        """Describe the particle set: colour (N, 3), luminosity (N,), kind (N,)."""
        kind = np.asarray(kind)
        self._kind = kind
        self._luminosity = np.asarray(luminosity, dtype=np.float32)
        ones = np.ones(len(kind), dtype=np.float32)
        self.stars.set_appearance(
            color, self._luminosity, np.isin(kind, [KIND_DISK, KIND_BULGE, KIND_SF])
        )
        self.glow.set_appearance(color, ones, np.isin(kind, [KIND_DISK, KIND_BULGE]))
        self.dust.set_appearance(np.ones((len(kind), 3), np.float32), ones, kind == KIND_DUST)
        halo_color = np.tile(np.array(HALO_COLOR, np.float32), (len(kind), 1))
        self.halo.set_appearance(halo_color, ones, kind == KIND_HALO)
        self._sf_reference = None

    def set_colors(self, color: np.ndarray) -> None:
        """Recolour the stars (N, 3), e.g. by speed; luminosities stay as they are."""
        self.stars.set_color(color)
        self.glow.set_color(color)

    def set_positions(self, pos: np.ndarray) -> None:
        """Positions (N, 3) in the order given to `set_particles`."""
        for layer in (self.stars, self.glow, self.dust, self.halo):
            layer.set_positions(pos)

    def update_crowding(self, pos, cell: float = 0.25) -> None:
        """Refresh what depends on how crowded the particles are (call every few frames).

        `pos` is (N, 3), NumPy or CuPy. Stars spread their diffuse light over
        the local spacing between stars, and star-forming tracers shine by how
        many gas tracers (dust and star-forming) share their grid cell,
        relative to the first call after `set_particles`.
        """
        import cupy as cp

        from nbody.density import local_count, sf_brightness, smoothing_radius

        kind = self._kind
        n = len(kind)
        pos = cp.asarray(pos, dtype=cp.float32)
        t = self.tuning

        starlike = np.isin(kind, [KIND_DISK, KIND_BULGE])
        if starlike.any():
            count = local_count(pos, cp.asarray(starlike), cell)
            radius = smoothing_radius(
                count, cell, t.glow_spread, t.glow_radius_min, t.glow_radius_max
            )
            scale = np.ones(n, dtype=np.float32)
            scale[starlike] = cp.asnumpy(radius) / t.glow_radius
            self.glow.set_size_scale(scale)

        tracer = np.isin(kind, [KIND_DUST, KIND_SF])
        if (kind == KIND_SF).any():
            count = local_count(pos, cp.asarray(tracer), cell)
            if self._sf_reference is None:
                self._sf_reference = max(float(cp.median(count)), 1.0)
            factor = np.ones(n, dtype=np.float32)
            factor[tracer] = cp.asnumpy(sf_brightness(count, self._sf_reference))
            factor[kind != KIND_SF] = 1.0
            factor[kind == KIND_SF] *= self.look.star_formation
            self.stars.set_luminosity(self._luminosity * factor)

    # --------------------------------------------------------------- drawing
    def _on_resize(self, event) -> None:
        self.pipeline.resize(self.physical_size)

    def _draw_frame(self) -> bool:
        height = self.pipeline.size[1]
        if height == 0:
            return False
        t = self.tuning
        px = height / (2.0 * math.tan(math.radians(self.view.camera.fov) / 2.0))
        crisp = self.look.style == "crisp"
        if crisp:
            self.stars.configure(
                px,
                t.crisp_radius,
                t.crisp_size_min,
                t.crisp_size_max,
                t.crisp_gain,
                lum_power=t.crisp_lum_power,
                flat=True,
            )
        else:
            self.stars.configure(px, t.star_radius, t.star_size_min, t.star_size_max, t.star_gain)
        self.glow.configure(px, t.glow_radius, t.star_size_min, t.glow_size_max, t.glow_gain)
        self.dust.configure(px, t.dust_radius, t.star_size_min, t.dust_size_max, t.dust_tau)
        self.halo.configure(px, t.halo_radius, t.star_size_min, t.star_size_max, t.halo_gain)
        # Far stars: a sphere around the camera itself, sized to stay between the
        # camera's near and far planes, so no zoom or flight ever reaches or clips it.
        camera = self.view.camera
        eye = camera.transform.map([0.0, 0.0, 0.0, 1.0])
        reach = getattr(camera, "distance", None) or camera.scale_factor
        scale = 10.0 * reach / BACKGROUND_DISTANCE
        self.background.transform.scale = (scale, scale, scale)
        self.background.transform.translate = tuple(eye[:3] / eye[3])
        self.background.configure(px, scale, 1.6, 2.6, t.background_gain)

        def draw_light() -> None:
            if t.glow_gain > 0.0 and not crisp:
                self.glow.draw()
            self.stars.draw()
            if self.look.show_dark_matter:
                self.halo.draw()

        def no_dust() -> None:
            pass

        # the speed view shows motion and the crisp style shows every star,
        # so the dust does not hide anything in either
        look = self.look
        draw_dust = self.dust.draw if look.mode == "photo" and not crisp else no_dust
        if crisp:
            look = replace(look, bloom=look.bloom * t.crisp_bloom)
        behind = self.background.draw if self.look.background else None
        return self.pipeline.render(draw_light, draw_dust, look, behind)

    def on_draw(self, event) -> None:
        if self._scene is None:
            return
        self._update_pending = False
        if self._draw_frame():
            self.pipeline.present(self.physical_size)
        # After a draw the Qt backend rewrites the window's alpha with the current
        # clear colour. The pipeline leaves that at alpha 0, and a Wayland desktop
        # blends the window by its alpha, so the whole picture would be invisible.
        self.context.set_clear_color((0.0, 0.0, 0.0, 1.0))

    def grab(self) -> np.ndarray:
        """Draw the current state and return it as (H, W, 3) uint8 (empty if the size is zero)."""
        # Destroying an earlier canvas makes Qt drop the current GL context. If the
        # garbage collector did that between here and the draw, the draw would run
        # with no context ("Target not equal to GL_FRAMEBUFFER"), so collect first.
        gc.collect()
        self.set_current()
        self._draw_frame()
        return self.pipeline.read_pixels()

    def save_image(self, path: Path | None = None) -> Path | None:
        """Save the current picture as PNG. Returns the path, or None with `message` set."""
        import imageio.v3 as iio

        target = Path(path) if path is not None else snapshot_path("play")
        try:
            image = self.grab()
            if image.size == 0:
                raise OSError("画面の大きさがゼロです")
            target.parent.mkdir(parents=True, exist_ok=True)
            iio.imwrite(target, image)
        except OSError as exc:
            self.message = f"画像を保存できません: {exc}"
            return None
        self.message = f"保存しました: {target}"
        return target
