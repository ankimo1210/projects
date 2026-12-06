"""The play session: the simulation plus everything the controls can change.

No window toolkit is imported here; the window drives a `Session` and draws
what it holds. Three kinds of "start over" differ on purpose:

* `reset` / `set_n` / `set_seed` rebuild the particles and keep the sliders;
* `set_preset` rebuilds and puts every slider at the new preset's defaults;
* `restore_defaults` puts the sliders back without touching the particles.
"""

from __future__ import annotations

import math
import time

import cupy as cp

from nbody import Simulation
from nbody.presets import DEFAULT_N, DEFAULT_PRESET, MAX_N, N_CHOICES, PRESETS, InitialState, Preset

from .params import MASS_SCALE_RANGE, clamp, param_specs

_SIM_PARAMS = ("dt", "eps", "G", "damping")


class Session:
    def __init__(self, preset_key: str = DEFAULT_PRESET, n: int = DEFAULT_N, seed: int = 0) -> None:
        self.preset: Preset = PRESETS[preset_key]
        self.n = self._checked_n(n)
        self.seed = int(seed)
        self.paused = False
        self.direction = 1
        self.diverged = False
        self.last_steps = 0
        self.generation = 0
        self.param_epoch = 0
        self._paused_before_divergence = False
        self.state: InitialState
        self.sim: Simulation
        self._load_slider_defaults()
        self._rebuild()

    # ------------------------------------------------------------- internals
    @staticmethod
    def _checked_n(n: int) -> int:
        n = int(n)
        if not N_CHOICES[0] <= n <= MAX_N:
            raise ValueError(f"particle count must be {N_CHOICES[0]}..{MAX_N}, got {n}")
        return n

    def _load_slider_defaults(self) -> None:
        self.dt = self.preset.dt
        self.eps = self.preset.eps
        self.steps_per_frame = self.preset.steps_per_frame
        self.G = 1.0
        self.damping = 1.0
        self.spread = 1.0
        self.vscale = 1.0
        self.mass_scales = [1.0] * len(self.preset.mass_sliders)

    def _group_scales(self) -> list[float]:
        """Mass multiplier of each group: the product of the sliders that cover it."""
        scales = [1.0] * len(self.preset.group_labels)
        for slider, value in zip(self.preset.mass_sliders, self.mass_scales, strict=True):
            for group in slider.groups:
                scales[group] *= value
        return scales

    def _push_params(self) -> None:
        self.sim.set_params(
            dt=self.direction * self.dt, eps=self.eps, G=self.G, damping=self.damping
        )

    def _rebuild(self) -> None:
        """Build the particles again from (preset, n, seed, spread, vscale)."""
        state = self.preset.build(self.n, self.spread, self.vscale, self.seed)
        self.direction = 1
        sim = Simulation.from_host(
            state.pos,
            state.vel,
            state.mass,
            dt=self.dt,
            eps=self.eps,
            G=self.G,
            group=state.group,
            damping=self.damping,
        )
        self.state, self.sim = state, sim  # the old arrays are released here...
        cp.get_default_memory_pool().free_all_blocks()  # ...and their memory returned
        self.sim.set_group_scale(self._group_scales())
        if self.diverged:
            self.diverged = False
            self.paused = self._paused_before_divergence
        self.last_steps = 0
        self.generation += 1

    # -------------------------------------------------------------- stepping
    def tick(self, budget_s: float = 0.05) -> int:
        """Advance up to `steps_per_frame` steps, stopping early past the time budget.

        At least one step is taken. Returns the number of steps (0 while
        paused or diverged). A non-finite position pauses the session.
        """
        if self.paused or self.diverged:
            self.last_steps = 0
            return 0
        start = time.perf_counter()
        done = 0
        while done < self.steps_per_frame:
            self.sim.step(1)
            cp.cuda.Stream.null.synchronize()
            done += 1
            if time.perf_counter() - start > budget_s:
                break
        self._check_finite()
        self.last_steps = done
        return done

    def step_once(self) -> None:
        """One step, whether paused or not (not while diverged)."""
        if self.diverged:
            return
        self.sim.step(1)
        self._check_finite()

    def _check_finite(self) -> None:
        if not self.sim.is_finite():
            self._paused_before_divergence = self.paused
            self.diverged = True
            self.paused = True

    def toggle_pause(self) -> None:
        if self.diverged:
            return  # only a rebuild gets out of a diverged state
        self.paused = not self.paused

    def reverse(self) -> None:
        self.direction = -self.direction
        self._push_params()
        self.param_epoch += 1

    # ------------------------------------------------------------ rebuilding
    def reset(self) -> None:
        self._rebuild()

    def set_n(self, n: int) -> None:
        self.n = self._checked_n(n)
        self._rebuild()

    def set_seed(self, seed: int) -> None:
        self.seed = int(seed)
        self._rebuild()

    def set_preset(self, key: str) -> None:
        self.preset = PRESETS[key]
        self._load_slider_defaults()
        self._rebuild()
        self.param_epoch += 1

    def restore_defaults(self) -> None:
        self._load_slider_defaults()
        self._push_params()
        self.sim.set_group_scale(self._group_scales())
        self.param_epoch += 1

    # ---------------------------------------------------------------- values
    def set_param(self, name: str, value: float) -> None:
        """Set dt, eps, G, damping, steps_per_frame, spread or vscale (clamped to its range).

        spread and vscale take effect at the next rebuild.
        """
        specs = {spec.name: spec for spec in param_specs(self.preset)}
        if name not in specs:
            raise ValueError(f"unknown parameter: {name}")
        if not math.isfinite(value):
            raise ValueError(f"{name} must be finite, got {value}")
        value = clamp(value, specs[name])
        if name == "steps_per_frame":
            self.steps_per_frame = int(value)
            return
        setattr(self, name, value)
        if name in _SIM_PARAMS:
            self._push_params()
            self.param_epoch += 1

    def set_mass_scale(self, index: int, value: float) -> None:
        if not math.isfinite(value):
            raise ValueError(f"mass scale must be finite, got {value}")
        self.mass_scales[index] = min(max(float(value), MASS_SCALE_RANGE[0]), MASS_SCALE_RANGE[1])
        self.sim.set_group_scale(self._group_scales())
        self.param_epoch += 1
