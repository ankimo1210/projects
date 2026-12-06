"""The photographic pipeline: HDR light, dust extinction, bloom and tone mapping.

Stages (formulas in `viz.photo_math`):

1. star light is added up in a floating-point target, so a crowded core keeps
   its gradation instead of clipping to white;
2. dust sprites are added up in a second target as optical depth;
3. the light is dimmed and reddened by the dust along each line of sight;
4. the brightest parts are blurred at four scales and added back (bloom);
5. the result is compressed into displayable range (tone map and gamma).

The owner draws the sprites through callbacks; everything after that is a
full-screen pass. The finished frame is kept in an 8-bit target, so it can be
read back at any time and is then copied to the window.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import numpy as np
from vispy import gloo

from .photo_math import EXTINCTION_RGB, GAMMA, LUMA_RGB

BLOOM_LEVELS = 4
BLOOM_THRESHOLD = 1.0


@dataclass
class LookSettings:
    """What the viewer can adjust about the picture."""

    exposure: float = 1.0
    bloom: float = 0.6
    dust: float = 1.0  # 0 switches the dust off
    dust_mixing: float = 1.0  # 0 = dust in front of the stars, 1 = stars mixed through the dust
    star_formation: float = 1.0
    background: bool = True
    show_dark_matter: bool = False
    mode: Literal["photo", "speed"] = "photo"  # what the colours show
    style: Literal["photo", "crisp"] = "photo"  # crisp: every star a sharp dot, no haze, no dust


_QUAD_VERT = """
attribute vec2 a_pos;
varying vec2 v_uv;
void main(void) {
    gl_Position = vec4(a_pos, 0.0, 1.0);
    v_uv = a_pos * 0.5 + 0.5;
}
"""

_EXTINCT_FRAG = """
uniform sampler2D u_light;
uniform sampler2D u_tau;
uniform float u_strength;
uniform float u_mixing;
uniform vec3 u_k;
varying vec2 v_uv;
void main(void) {
    vec3 light = texture2D(u_light, v_uv).rgb;
    vec3 x = u_strength * texture2D(u_tau, v_uv).r * u_k;
    vec3 screen = exp(-x);
    // (1 - exp(-x)) / x, with its series near zero to stay finite
    vec3 big = (vec3(1.0) - screen) / max(x, vec3(1e-6));
    vec3 small = vec3(1.0) - 0.5 * x;
    vec3 slab = mix(small, big, step(vec3(1e-3), x));
    gl_FragColor = vec4(light * mix(screen, slab, u_mixing), 1.0);
}
"""

_THRESHOLD_FRAG = """
uniform sampler2D u_src;
uniform float u_threshold;
uniform vec3 u_luma;
varying vec2 v_uv;
void main(void) {
    vec3 c = texture2D(u_src, v_uv).rgb;
    float luma = dot(c, u_luma);
    gl_FragColor = vec4(c * max(luma - u_threshold, 0.0) / max(luma, 1e-6), 1.0);
}
"""

_COPY_FRAG = """
uniform sampler2D u_src;
varying vec2 v_uv;
void main(void) {
    gl_FragColor = vec4(texture2D(u_src, v_uv).rgb, 1.0);
}
"""

# 9-tap Gaussian done with 5 bilinear fetches.
_BLUR_FRAG = """
uniform sampler2D u_src;
uniform vec2 u_dir;
varying vec2 v_uv;
void main(void) {
    vec3 c = texture2D(u_src, v_uv).rgb * 0.2270270;
    c += (texture2D(u_src, v_uv + u_dir * 1.3846154).rgb
        + texture2D(u_src, v_uv - u_dir * 1.3846154).rgb) * 0.3162162;
    c += (texture2D(u_src, v_uv + u_dir * 3.2307692).rgb
        + texture2D(u_src, v_uv - u_dir * 3.2307692).rgb) * 0.0702703;
    gl_FragColor = vec4(c, 1.0);
}
"""

_FINAL_FRAG = """
uniform sampler2D u_lit;
uniform sampler2D u_b0;
uniform sampler2D u_b1;
uniform sampler2D u_b2;
uniform sampler2D u_b3;
uniform float u_bloom;
uniform float u_exposure;
uniform float u_inv_gamma;
varying vec2 v_uv;
void main(void) {
    vec3 bloom = texture2D(u_b0, v_uv).rgb + texture2D(u_b1, v_uv).rgb
               + texture2D(u_b2, v_uv).rgb + texture2D(u_b3, v_uv).rgb;
    vec3 c = texture2D(u_lit, v_uv).rgb + u_bloom * 0.25 * bloom;
    vec3 mapped = vec3(1.0) - exp(-u_exposure * c);
    gl_FragColor = vec4(pow(mapped, vec3(u_inv_gamma)), 1.0);
}
"""

_QUAD = np.array([[-1, -1], [1, -1], [-1, 1], [1, 1]], dtype=np.float32)


def _program(frag: str) -> gloo.Program:
    program = gloo.Program(_QUAD_VERT, frag)
    program["a_pos"] = gloo.VertexBuffer(_QUAD)
    return program


def _target(width: int, height: int, internalformat: str):
    texture = gloo.Texture2D(
        shape=(height, width, 4),
        format="rgba",
        internalformat=internalformat,
        interpolation="linear",
        wrapping="clamp_to_edge",
    )
    return gloo.FrameBuffer(color=texture), texture


class PhotoPipeline:
    """Owns the render targets and runs the full-screen passes.

    `canvas` is the SceneCanvas whose visuals are drawn; its `push_fbo` keeps
    their transforms right while they are drawn off screen.
    """

    def __init__(self, canvas, hdr: bool = True, render_scale: float = 1.0) -> None:
        self._canvas = canvas
        self._float_format = "rgba16f" if hdr else "rgba8"
        self._render_scale = render_scale
        self._size = (0, 0)
        self._wanted = (0, 0)
        self._extinct = _program(_EXTINCT_FRAG)
        self._threshold = _program(_THRESHOLD_FRAG)
        self._copy = _program(_COPY_FRAG)
        self._blur = _program(_BLUR_FRAG)
        self._final = _program(_FINAL_FRAG)
        self._extinct["u_k"] = EXTINCTION_RGB
        self._threshold["u_luma"] = LUMA_RGB
        self._threshold["u_threshold"] = BLOOM_THRESHOLD
        self._final["u_inv_gamma"] = 1.0 / GAMMA

    @property
    def size(self) -> tuple[int, int]:
        """Width and height in pixels of the targets (0 when nothing can be drawn)."""
        return self._wanted

    def resize(self, size: tuple[int, int]) -> None:
        """Set the window size in physical pixels; a zero side disables drawing."""
        width = int(size[0] * self._render_scale)
        height = int(size[1] * self._render_scale)
        self._wanted = (width, height) if width > 0 and height > 0 else (0, 0)

    def _build(self) -> None:
        width, height = self._wanted
        fmt = self._float_format
        self._fbo_light, self._tex_light = _target(width, height, fmt)
        self._fbo_tau, self._tex_tau = _target(width, height, fmt)
        self._fbo_lit, self._tex_lit = _target(width, height, fmt)
        self._fbo_out, self._tex_out = _target(width, height, "rgba8")
        self._levels = []
        for k in range(1, BLOOM_LEVELS + 1):
            w, h = max(width >> k, 1), max(height >> k, 1)
            self._levels.append((_target(w, h, fmt), _target(w, h, fmt), (w, h)))
        self._size = self._wanted

    def _scene_pass(self, fbo, draw: Callable[[], None], clear: bool = True) -> None:
        canvas = self._canvas
        canvas.push_fbo(fbo, (0, 0), canvas.size)
        try:
            if clear:
                canvas.context.clear(color=(0.0, 0.0, 0.0, 0.0))
            draw()
        finally:
            canvas.pop_fbo()

    @staticmethod
    def _quad_pass(fbo, size: tuple[int, int], program: gloo.Program) -> None:
        if fbo is not None:
            fbo.activate()
        gloo.set_viewport(0, 0, *size)
        gloo.set_state(blend=False, depth_test=False, cull_face=False)
        program.draw("triangle_strip")
        if fbo is not None:
            fbo.deactivate()

    def render(
        self,
        draw_light: Callable[[], None],
        draw_dust: Callable[[], None],
        look: LookSettings,
        draw_behind: Callable[[], None] | None = None,
    ) -> bool:
        """Run every stage into the 8-bit output target. False when the size is zero.

        `draw_behind` adds light that the dust does not dim (the far background).
        """
        if self._wanted == (0, 0):
            return False
        if self._size != self._wanted:
            self._build()
        full = self._size

        self._scene_pass(self._fbo_light, draw_light)
        self._scene_pass(self._fbo_tau, draw_dust)

        self._extinct["u_light"] = self._tex_light
        self._extinct["u_tau"] = self._tex_tau
        self._extinct["u_strength"] = float(look.dust)
        self._extinct["u_mixing"] = float(look.dust_mixing)
        self._quad_pass(self._fbo_lit, full, self._extinct)
        if draw_behind is not None:
            self._scene_pass(self._fbo_lit, draw_behind, clear=False)

        source = self._tex_lit
        for i, ((fbo_a, tex_a), (fbo_b, tex_b), size) in enumerate(self._levels):
            shrink = self._threshold if i == 0 else self._copy
            shrink["u_src"] = source
            self._quad_pass(fbo_a, size, shrink)
            self._blur["u_src"] = tex_a
            self._blur["u_dir"] = (1.0 / size[0], 0.0)
            self._quad_pass(fbo_b, size, self._blur)
            self._blur["u_src"] = tex_b
            self._blur["u_dir"] = (0.0, 1.0 / size[1])
            self._quad_pass(fbo_a, size, self._blur)
            source = tex_a

        self._final["u_lit"] = self._tex_lit
        for i, ((_, tex_a), _, _) in enumerate(self._levels):
            self._final[f"u_b{i}"] = tex_a
        self._final["u_bloom"] = float(look.bloom)
        self._final["u_exposure"] = float(look.exposure)
        self._quad_pass(self._fbo_out, full, self._final)
        return True

    def present(self, window_size: tuple[int, int]) -> None:
        """Copy the finished frame to the window (call inside a draw event)."""
        if self._size == (0, 0) or self._wanted == (0, 0):
            return
        self._copy["u_src"] = self._tex_out
        self._quad_pass(None, window_size, self._copy)

    def read_pixels(self) -> np.ndarray:
        """The finished frame as (H, W, 3) uint8, top row first; empty when the size is zero."""
        if self._wanted == (0, 0) or self._size != self._wanted:
            return np.zeros((0, 0, 3), dtype=np.uint8)
        # FrameBuffer.read() reads whatever target is bound, so bind ours first.
        self._fbo_out.activate()
        try:
            image = gloo.read_pixels((0, 0, *self._size), alpha=False)
        finally:
            self._fbo_out.deactivate()
        return np.ascontiguousarray(image)
