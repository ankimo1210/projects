"""The 3D view driven by a play session: one `frame()` per displayed frame."""

from __future__ import annotations

import time

import cupy as cp
import numpy as np
from nbody.galaxy import KIND_BULGE, KIND_DISK, KIND_SF

from .camera import CameraRig
from .galaxy_canvas import GalaxyCanvas
from .photo_math import speed_colors
from .session import Session

ENERGY_EVERY = 60  # frames between energy readings
# The potential energy is O(N^2) in time and memory. At 8,192 one reading takes
# about 0.2 s (a visible hitch every second), so it is shown only up to 4,096.
ENERGY_MAX_N = 4096
CROWDING_EVERY = 10  # frames between crowding updates
CROWDING_CELL = 0.25  # in disk scale lengths
MESSAGE_FRAMES = 240  # how long a message stays in the HUD

DIVERGED_TEXT = "計算が発散しました。リセットしてください"
CAMERA_LABELS = {"orbit": "周回", "fly": "飛行"}


class PlayCanvas(GalaxyCanvas):
    """Shows `session` and advances it. The owner calls `frame()` once per frame."""

    def __init__(
        self,
        session: Session,
        size: tuple[int, int] = (1200, 800),
        show: bool = False,
        hdr: bool = True,
        render_scale: float = 1.0,
    ) -> None:
        super().__init__(size=size, show=show, hdr=hdr, render_scale=render_scale)
        self.unfreeze()
        self.session = session
        self.rig = CameraRig(self.view, session.preset.camera_distance * session.spread)
        self._frame_dt = 0.0
        self.energy_drift: float | None = None
        self.speed_range = (0.0, 1.0)
        self.frame_rate = 0.0
        self._frame = 0
        self._generation = -1
        self._preset_key: str | None = None
        self._shown_t: float | None = None
        self._shown_mode = "photo"
        self._energy0: float | None = None
        self._energy_key: tuple[int, int] | None = None
        self._last_time: float | None = None
        self._message_seen = ""
        self._message_frame = 0
        self.freeze()

    # ------------------------------------------------------------------ view
    def reset_view(self) -> None:
        """The preset's default viewpoint: an orbit view tilted over the x-y plane."""
        self.rig.reset_view(self.session.preset.camera_distance * self.session.spread)

    # ----------------------------------------------------------------- frame
    def frame(self) -> None:
        """Advance the session and bring everything that is drawn up to date."""
        s = self.session
        s.tick()
        rebuilt = s.generation != self._generation
        if rebuilt:
            self.set_particles(s.state.color, s.state.luminosity, s.state.kind)
            if s.preset.key != self._preset_key:
                self.reset_view()
            self._generation, self._preset_key = s.generation, s.preset.key
            self._shown_mode = "photo"
        moved = rebuilt or s.sim.t != self._shown_t
        if moved and not s.diverged:
            self.set_positions(cp.asnumpy(s.sim.pos))
            self._shown_t = s.sim.t
        if not s.diverged and (rebuilt or self._frame % CROWDING_EVERY == 0):
            self.update_crowding(s.sim.pos, CROWDING_CELL * s.spread)
        self._update_colors(rebuilt, moved)
        self._update_energy()
        self._update_fps()
        self.rig.update(self._frame_dt)
        if self.message != self._message_seen:
            self._message_seen, self._message_frame = self.message, self._frame
        self._frame += 1
        self.update()

    def _update_colors(self, rebuilt: bool, moved: bool) -> None:
        s, mode = self.session, self.look.mode
        if mode == "speed" and not s.diverged:
            entering = self._shown_mode != "speed"
            if rebuilt or entering or moved:
                speed = cp.asnumpy(cp.linalg.norm(s.sim.vel, axis=1))
                if rebuilt or entering:
                    luminous = np.isin(s.state.kind, [KIND_DISK, KIND_BULGE, KIND_SF])
                    lo, hi = np.percentile(speed[luminous], [5.0, 99.0])
                    self.speed_range = (float(lo), float(hi))
                self.set_colors(speed_colors(speed, *self.speed_range))
        elif mode == "photo" and self._shown_mode == "speed":
            self.set_colors(s.state.color)
        self._shown_mode = mode

    def _update_energy(self) -> None:
        """Relative energy drift since the particles or the parameters last changed."""
        s = self.session
        if s.n > ENERGY_MAX_N or s.diverged:
            self.energy_drift = None
            return
        key = (s.generation, s.param_epoch)
        if key != self._energy_key:
            self._energy_key, self._energy0, self.energy_drift = key, None, None
        if self._frame % ENERGY_EVERY:
            return
        if s.paused and self._energy0 is not None:
            return  # nothing moves while paused
        energy = s.sim.total_energy()
        if self._energy0 is None:
            self._energy0, self.energy_drift = energy, 0.0
        else:
            self.energy_drift = (energy - self._energy0) / max(abs(self._energy0), 1e-30)

    def _update_fps(self) -> None:
        now = time.perf_counter()
        self._frame_dt = 0.0 if self._last_time is None else max(now - self._last_time, 0.0)
        if self._frame_dt > 0.0:
            instant = 1.0 / self._frame_dt
            self.frame_rate = (
                instant if self.frame_rate == 0.0 else 0.9 * self.frame_rate + 0.1 * instant
            )
        self._last_time = now

    # ------------------------------------------------------------------- HUD
    def hud_text(self) -> str:
        s = self.session
        parts = [
            f"N={s.n}",
            f"t={s.sim.t:.2f}",
            f"FPS={self.frame_rate:.0f}",
            f"dt={s.dt:.1e}",
            f"歩/フレーム={s.last_steps}/{s.steps_per_frame}",
            f"[{CAMERA_LABELS[self.rig.mode]}]",
        ]
        if self.energy_drift is not None:
            parts.append(f"ΔE/E={self.energy_drift:+.1e}")
        if s.direction < 0:
            parts.append("逆再生")
        if s.paused and not s.diverged:
            parts.append("停止中")
        lines = ["  ".join(parts)]
        if s.diverged:
            lines.append(DIVERGED_TEXT)
        elif self.message and self._frame - self._message_frame < MESSAGE_FRAMES:
            lines.append(self.message)
        return "\n".join(lines)
