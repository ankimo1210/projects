"""Point sprites with a colour and a luminosity per particle.

Every particle is a soft Gaussian disc of a fixed radius in world units, so it
grows as the camera approaches. Light is added (additive blending). When the
disc would be smaller or larger than the allowed pixel range its size is
clamped and its brightness rescaled, so the total light of a particle does not
change with distance.
"""

from __future__ import annotations

import numpy as np
from vispy import gloo
from vispy.scene.visuals import create_visual_node
from vispy.visuals import Visual

_VERT = """
attribute vec3 a_position;
attribute vec3 a_color;
attribute float a_lum;
attribute float a_size;    // per-particle multiplier of the sprite radius

uniform float u_px;        // pixels per world unit at unit depth
uniform float u_radius;    // sprite radius in world units
uniform float u_size_min;  // pixel-diameter clamp
uniform float u_size_max;
uniform float u_lum_power; // 1: brightness as given; below 1: faint and bright stars closer
uniform float u_flat;      // 1: same brightness at any distance (a dot); 0: same total light

varying vec3 v_color;
varying float v_gain;

void main(void) {
    gl_Position = $transform(vec4(a_position, 1.0));
    float depth = max(abs(gl_Position.w), 1e-3);
    float base = 2.0 * u_px * u_radius / depth;   // footprint of an unscaled sprite
    float size = clamp(base * a_size, u_size_min, u_size_max);
    gl_PointSize = size;
    // same total light whatever the scale and the clamp did to the footprint
    float flux = (base * base) / (size * size);
    v_gain = pow(a_lum, u_lum_power) * mix(flux, 1.0, u_flat);
    v_color = a_color;
}
"""

_FRAG = """
varying vec3 v_color;
varying float v_gain;
uniform float u_exposure;

void main(void) {
    vec2 d = 2.0 * gl_PointCoord - 1.0;
    float r2 = dot(d, d);
    if (r2 > 1.0) discard;
    float g = exp(-4.5 * r2) * v_gain * u_exposure;
    gl_FragColor = vec4(v_color * g, 1.0);
}
"""


class GalaxyVisual(Visual):
    """Additive Gaussian sprites coloured per particle.

    Call `set_appearance` when the particle set changes and `set_positions`
    every frame. The owner must keep `set_pixel_scale` in step with the canvas
    height and the camera's field of view.
    """

    def __init__(self) -> None:
        Visual.__init__(self, vcode=_VERT, fcode=_FRAG)
        self._draw_mode = "points"
        self.set_gl_state(
            preset=None, blend=True, blend_func=("one", "one"), depth_test=False, cull_face=False
        )
        self.shared_program["u_px"] = np.float32(1000.0)
        self.shared_program["u_radius"] = np.float32(0.03)
        self.shared_program["u_size_min"] = np.float32(1.6)
        self.shared_program["u_size_max"] = np.float32(64.0)
        self.shared_program["u_exposure"] = np.float32(1.0)
        self.shared_program["u_lum_power"] = np.float32(1.0)
        self.shared_program["u_flat"] = np.float32(0.0)
        self._index = np.zeros(0, dtype=np.intp)
        self._has_positions = False

    def set_appearance(
        self, color: np.ndarray, luminosity: np.ndarray, visible: np.ndarray
    ) -> None:
        """Colour (N, 3), luminosity (N,) and a boolean mask of the particles to draw."""
        self._index = np.flatnonzero(np.asarray(visible, dtype=bool))
        color = np.ascontiguousarray(np.asarray(color, dtype=np.float32)[self._index])
        lum = np.ascontiguousarray(np.asarray(luminosity, dtype=np.float32)[self._index])
        self.shared_program["a_color"] = gloo.VertexBuffer(color)
        self.shared_program["a_lum"] = gloo.VertexBuffer(lum)
        self.shared_program["a_size"] = gloo.VertexBuffer(np.ones(self._index.size, np.float32))
        self._has_positions = False
        self.update()

    def set_color(self, color: np.ndarray) -> None:
        """Replace the colours (N, 3) without touching luminosity or the visible set."""
        drawn = np.ascontiguousarray(np.asarray(color, dtype=np.float32)[self._index])
        self.shared_program["a_color"] = gloo.VertexBuffer(drawn)
        self.update()

    def set_luminosity(self, luminosity: np.ndarray) -> None:
        """Replace the luminosities (N,) without touching colours or the visible set."""
        lum = np.ascontiguousarray(np.asarray(luminosity, dtype=np.float32)[self._index])
        self.shared_program["a_lum"] = gloo.VertexBuffer(lum)
        self.update()

    def set_size_scale(self, scale: np.ndarray) -> None:
        """Per-particle multiplier (N,) of the sprite radius; total light is unchanged."""
        size = np.ascontiguousarray(np.asarray(scale, dtype=np.float32)[self._index])
        self.shared_program["a_size"] = gloo.VertexBuffer(size)
        self.update()

    def set_positions(self, pos: np.ndarray) -> None:
        """Positions (N, 3) of all particles, in the order given to `set_appearance`."""
        drawn = np.ascontiguousarray(np.asarray(pos, dtype=np.float32)[self._index])
        self.shared_program["a_position"] = gloo.VertexBuffer(drawn)
        self._has_positions = True
        self.update()

    def set_pixel_scale(self, px: float) -> None:
        """Pixels per world unit at unit depth: height_px / (2 tan(fov / 2))."""
        self.shared_program["u_px"] = np.float32(px)

    def set_radius(self, radius: float) -> None:
        self.shared_program["u_radius"] = np.float32(radius)
        self.update()

    def set_size_clamp(self, lo: float, hi: float) -> None:
        self.shared_program["u_size_min"] = np.float32(lo)
        self.shared_program["u_size_max"] = np.float32(hi)
        self.update()

    def set_exposure(self, exposure: float) -> None:
        self.shared_program["u_exposure"] = np.float32(exposure)
        self.update()

    def configure(
        self,
        px: float,
        radius: float,
        lo: float,
        hi: float,
        gain: float,
        lum_power: float = 1.0,
        flat: bool = False,
    ) -> None:
        """Set pixel scale, world radius, size clamp and brightness in one call (per frame).

        `flat` draws every particle as a dot whose brightness does not depend on
        distance, and `lum_power` below 1 brings faint and bright ones closer.
        """
        program = self.shared_program
        program["u_px"] = np.float32(px)
        program["u_radius"] = np.float32(radius)
        program["u_size_min"] = np.float32(lo)
        program["u_size_max"] = np.float32(hi)
        program["u_exposure"] = np.float32(gain)
        program["u_lum_power"] = np.float32(lum_power)
        program["u_flat"] = np.float32(1.0 if flat else 0.0)

    def _prepare_transforms(self, view) -> None:
        view.view_program.vert["transform"] = view.get_transform()

    def _prepare_draw(self, view) -> bool:
        return self._has_positions and self._index.size > 0


Galaxy = create_visual_node(GalaxyVisual)
