"""Orbit and fly cameras that hand the view over to each other without a jump.

A view is described by where the camera looks (`forward`) and which way is up
(`up`), both unit vectors in scene coordinates, plus a position. VisPy's two
cameras store the same thing as quaternions with different conventions; the
`*_frame` and `*_quaternion` functions translate, following how each camera
builds its transform (`ArcballCamera._update_camera_pos`,
`FlyCamera._update_projection_transform`).
"""

from __future__ import annotations

import math
from typing import Literal

import numpy as np
from vispy.scene.cameras import ArcballCamera, BaseCamera, FlyCamera
from vispy.util import transforms
from vispy.util.quaternion import Quaternion

FOV = 45.0
DEFAULT_ELEVATION_DEG = 55.0  # the default view looks down on the x-y plane from this angle
CINEMATIC_PERIOD_S = 90.0  # one automatic turn
FLY_SPEED_DIVISOR = 8.0  # fly speed setting = camera distance / this (about distance/4 per second)
SETTLE_HALF_LIFE_S = 0.15

Frame = tuple[np.ndarray, np.ndarray, np.ndarray]  # right, forward, up


def ease(current: float, target: float, dt_s: float, half_life_s: float = 0.15) -> float:
    """Move `current` towards `target`, halving the gap every `half_life_s`."""
    return target + (current - target) * 0.5 ** (dt_s / half_life_s)


def _rows(q: Quaternion, swap_yz: bool, sign: float) -> np.ndarray:
    """3x3 block of `transforms.rotate` for the quaternion's axis and angle."""
    angle, x, y, z = q.normalize().get_axis_angle()
    axis = (x, z, y) if swap_yz else (x, y, z)
    return transforms.rotate(sign * math.degrees(angle), axis)[:3, :3].astype(np.float64)


def _axis_angle_quaternion(rows: np.ndarray) -> tuple[float, np.ndarray]:
    """(w, axis * sin(angle/2)) such that transforms.rotate(angle, axis)[:3, :3] == rows."""
    m = np.asarray(rows, dtype=np.float64).T  # column-vector rotation matrix
    trace = m[0, 0] + m[1, 1] + m[2, 2]
    if trace > 0.0:
        s = 2.0 * math.sqrt(trace + 1.0)
        w = 0.25 * s
        v = np.array([m[2, 1] - m[1, 2], m[0, 2] - m[2, 0], m[1, 0] - m[0, 1]]) / s
    else:
        i = int(np.argmax(np.diag(m)))
        j, k = (i + 1) % 3, (i + 2) % 3
        s = 2.0 * math.sqrt(max(1.0 + m[i, i] - m[j, j] - m[k, k], 1e-30))
        v = np.zeros(3)
        v[i] = 0.25 * s
        v[j] = (m[j, i] + m[i, j]) / s
        v[k] = (m[k, i] + m[i, k]) / s
        w = (m[k, j] - m[j, k]) / s
    return w, v


def _basis(forward, up) -> Frame:
    forward = np.asarray(forward, dtype=np.float64)
    forward = forward / np.linalg.norm(forward)
    up = np.asarray(up, dtype=np.float64)
    up = up - np.dot(up, forward) * forward
    up = up / np.linalg.norm(up)
    return np.cross(forward, up), forward, up


def orbit_frame(q: Quaternion) -> Frame:
    """Right, forward and up of an ArcballCamera whose `_quaternion` is `q`."""
    rows = _rows(q, swap_yz=True, sign=1.0)
    return rows[0], rows[1], rows[2]


def arcball_quaternion(forward, up) -> Quaternion:
    """The ArcballCamera `_quaternion` that looks along `forward` with `up` upwards."""
    right, forward, up = _basis(forward, up)
    w, v = _axis_angle_quaternion(np.array([right, forward, up]))
    return Quaternion(w, v[0], v[2], v[1])


def fly_frame(q: Quaternion) -> Frame:
    """Right, forward and up of a FlyCamera whose full rotation is `q`."""
    rows = _rows(q, swap_yz=False, sign=-1.0)
    return rows[0], -rows[2], rows[1]


def fly_quaternion(forward, up) -> Quaternion:
    """The FlyCamera rotation that looks along `forward` with `up` upwards."""
    right, forward, up = _basis(forward, up)
    w, v = _axis_angle_quaternion(np.array([right, up, -forward]))
    return Quaternion(w, -v[0], -v[1], -v[2])


def fly_pose_from_orbit(center, distance: float, rotation: Quaternion):
    """Position and FlyCamera rotation showing what an orbit camera shows."""
    _, forward, up = orbit_frame(rotation)
    position = np.asarray(center, dtype=np.float64) - distance * forward
    return position, fly_quaternion(forward, up)


def orbit_pose_from_fly(position, rotation: Quaternion, distance: float):
    """Centre and ArcballCamera quaternion showing what a fly camera shows."""
    _, forward, up = fly_frame(rotation)
    center = np.asarray(position, dtype=np.float64) + distance * forward
    return center, arcball_quaternion(forward, up)


def default_view_frame() -> tuple[np.ndarray, np.ndarray]:
    """Forward and up of the default view: tilted, looking down on the x-y plane."""
    el = math.radians(DEFAULT_ELEVATION_DEG)
    forward = np.array([0.0, math.cos(el), -math.sin(el)])
    up = np.array([0.0, math.sin(el), math.cos(el)])
    return forward, up


class CameraRig:
    """An orbit camera and a fly camera for one view; one of them is active."""

    def __init__(self, view, distance: float) -> None:
        self.view = view
        self.orbit = ArcballCamera(fov=FOV, distance=distance)
        self.fly = FlyCamera(fov=FOV)
        self.fly.auto_roll = False
        self.fly.interactive = False  # it listens to the keyboard only while flying
        # Attach each once so its automatic "frame everything" pass is over
        # before any pose is set (it would overwrite the pose otherwise).
        view.camera = self.fly
        self.fly.set_range()
        view.camera = self.orbit
        self.orbit.set_range()
        # A camera left in the scene keeps answering keys (Backspace resets it).
        for node in list(view.scene.children):
            if isinstance(node, BaseCamera) and node is not self.orbit and node is not self.fly:
                node.parent = None
        self.mode: Literal["orbit", "fly"] = "orbit"
        self.cinematic = False
        self.goal_distance = float(distance)
        self._settling = False
        self.reset_view(distance)

    def reset_view(self, distance: float) -> None:
        """Back to the orbit camera at the default viewpoint, `distance` away."""
        self.goal_distance = float(distance)
        if self.mode == "fly":
            self.mode = "orbit"
            self.fly.interactive = False
            self.view.camera = self.orbit
        forward, up = default_view_frame()
        self.orbit.center = (0.0, 0.0, 0.0)
        self.orbit._quaternion = arcball_quaternion(forward, up)
        self._settling = self.orbit.distance is not None and self.orbit.distance != distance
        if not self._settling:
            self.orbit.distance = float(distance)
        self.fly.scale_factor = distance / FLY_SPEED_DIVISOR
        self.orbit.view_changed()

    def toggle_mode(self) -> None:
        """Switch between orbiting and flying, keeping what is on screen."""
        if self.mode == "orbit":
            position, rotation = fly_pose_from_orbit(
                self.orbit.center, self.orbit.distance, self.orbit._quaternion
            )
            self.view.camera = self.fly
            self.fly.interactive = True
            self.fly._speed[:] = 0.0
            self.fly._acc[:] = 0.0
            self.fly._brake[:] = 0
            self.fly.center = tuple(position)
            self.fly.rotation1 = rotation
            self.fly.rotation2 = Quaternion()
            self.fly.scale_factor = self.goal_distance / FLY_SPEED_DIVISOR
            self.fly.view_changed()
            self.mode = "fly"
        else:
            distance = self.orbit.distance
            center, rotation = orbit_pose_from_fly(self.fly.center, self.fly.rotation, distance)
            self.fly.interactive = False
            self.view.camera = self.orbit
            self.orbit.center = tuple(center)
            self.orbit._quaternion = rotation
            self.orbit.view_changed()
            self.mode = "orbit"
        self._settling = False

    def update(self, dt_s: float) -> None:
        """Advance the smooth zoom after a reset and the automatic turn. Call every frame."""
        if self.mode != "orbit":
            return
        if self._settling:
            distance = ease(self.orbit.distance, self.goal_distance, dt_s, SETTLE_HALF_LIFE_S)
            if abs(distance - self.goal_distance) < 1e-3 * self.goal_distance:
                distance, self._settling = self.goal_distance, False
            self.orbit.distance = distance
        if self.cinematic:
            angle = 2.0 * math.pi * dt_s / CINEMATIC_PERIOD_S
            c, s = math.cos(angle), math.sin(angle)
            turn = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
            _, forward, up = orbit_frame(self.orbit._quaternion)
            self.orbit._quaternion = arcball_quaternion(turn @ forward, turn @ up)
            self.orbit.view_changed()
