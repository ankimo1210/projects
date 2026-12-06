"""High-level Simulation wrapper holding device state."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import cupy as cp
import numpy as np

from .forces import compute_acceleration
from .integrator import leapfrog_step


@dataclass
class Simulation:
    pos: cp.ndarray  # (N, 3) float32 on device
    vel: cp.ndarray  # (N, 3) float32 on device
    mass: cp.ndarray  # (N,)   float32 on device
    acc: cp.ndarray  # (N, 3) float32 on device
    dt: float
    eps: float = 1e-2
    G: float = 1.0
    t: float = 0.0
    group: cp.ndarray | None = None  # (N,) uint8 group id per particle
    base_mass: cp.ndarray | None = None  # (N,) float32 mass before group scaling
    damping: float = 1.0  # velocity multiplier applied after every step
    _acc_dirty: bool = field(default=False, repr=False)

    def __post_init__(self) -> None:
        if self.group is None:
            self.group = cp.zeros(self.pos.shape[0], dtype=cp.uint8)
        if self.base_mass is None:
            self.base_mass = self.mass.copy()
        self._n_groups = int(self.group.max()) + 1 if self.group.size else 1

    @classmethod
    def from_host(
        cls,
        pos: np.ndarray,
        vel: np.ndarray,
        mass: np.ndarray,
        dt: float,
        eps: float = 1e-2,
        G: float = 1.0,
        group: np.ndarray | None = None,
        damping: float = 1.0,
    ) -> "Simulation":
        pos_d = cp.asarray(pos, dtype=cp.float32)
        vel_d = cp.asarray(vel, dtype=cp.float32)
        mass_d = cp.asarray(mass, dtype=cp.float32)
        group_d = None if group is None else cp.asarray(group, dtype=cp.uint8)
        acc_d = compute_acceleration(pos_d, mass_d, eps=eps, G=G)
        return cls(
            pos=pos_d,
            vel=vel_d,
            mass=mass_d,
            acc=acc_d,
            dt=dt,
            eps=eps,
            G=G,
            group=group_d,
            damping=damping,
        )

    @property
    def n(self) -> int:
        return int(self.pos.shape[0])

    # --- live controls ---

    def set_params(
        self,
        *,
        dt: float | None = None,
        eps: float | None = None,
        G: float | None = None,
        damping: float | None = None,
    ) -> None:
        """Change parameters between steps. A negative dt runs time backwards.

        Changing eps or G makes the stored acceleration stale; it is recomputed
        once, at the start of the next `step`, however many changes were made.
        """
        if dt is not None:
            self.dt = float(dt)
        if damping is not None:
            self.damping = float(damping)
        if eps is not None and float(eps) != self.eps:
            self.eps = float(eps)
            self._acc_dirty = True
        if G is not None and float(G) != self.G:
            self.G = float(G)
            self._acc_dirty = True

    def set_group_scale(self, scales: Sequence[float]) -> None:
        """Set mass = base_mass * scales[group]. Velocities are left alone."""
        if len(scales) < self._n_groups:
            raise ValueError(f"need {self._n_groups} group scales, got {len(scales)}")
        self.mass = self.base_mass * cp.asarray(scales, dtype=cp.float32)[self.group]
        self._acc_dirty = True

    def is_finite(self) -> bool:
        return bool(cp.isfinite(self.pos).all())

    def step(self, n_steps: int = 1) -> None:
        if self._acc_dirty:
            # leapfrog reuses the acceleration from the previous step, so a
            # change of mass, G or eps must refresh it before the next kick.
            compute_acceleration(self.pos, self.mass, eps=self.eps, G=self.G, out=self.acc)
            self._acc_dirty = False
        for _ in range(n_steps):
            leapfrog_step(
                self.pos, self.vel, self.mass, self.acc, dt=self.dt, eps=self.eps, G=self.G
            )
            if self.damping != 1.0:
                self.vel *= cp.float32(self.damping)
            self.t += self.dt

    # --- diagnostics ---

    def kinetic_energy(self) -> float:
        v2 = (self.vel * self.vel).sum(axis=1)
        return float(0.5 * (self.mass * v2).sum())

    def potential_energy(self) -> float:
        """U = -G Σ_{i<j} m_i m_j / sqrt(r_ij^2 + eps^2). O(N^2) — debugging only."""
        p = self.pos
        m = self.mass
        # broadcast diff
        diff = p[:, None, :] - p[None, :, :]
        r2 = (diff * diff).sum(axis=-1) + self.eps * self.eps
        inv_r = 1.0 / cp.sqrt(r2)
        # zero out the diagonal contribution (self-interaction)
        n = p.shape[0]
        idx = cp.arange(n)
        inv_r[idx, idx] = 0.0
        mm = m[:, None] * m[None, :]
        U = -0.5 * self.G * (mm * inv_r).sum()  # 0.5 because we double-count i,j and j,i
        return float(U)

    def total_energy(self) -> float:
        return self.kinetic_energy() + self.potential_energy()

    def momentum(self) -> np.ndarray:
        p = (self.mass[:, None] * self.vel).sum(axis=0)
        return cp.asnumpy(p)

    def positions_host(self) -> np.ndarray:
        return cp.asnumpy(self.pos)
