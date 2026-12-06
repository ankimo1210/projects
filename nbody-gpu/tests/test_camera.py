"""Camera pose arithmetic (no window)."""

from __future__ import annotations

import numpy as np
import pytest
from vispy.util.quaternion import Quaternion

from viz.camera import (
    arcball_quaternion,
    default_view_frame,
    ease,
    fly_frame,
    fly_pose_from_orbit,
    fly_quaternion,
    orbit_frame,
    orbit_pose_from_fly,
)


def _random_quaternions(count=20, seed=0):
    rng = np.random.default_rng(seed)
    out = [Quaternion(), Quaternion(0.0, 1.0, 0.0, 0.0), Quaternion(0.0, 0.0, 0.0, 1.0)]
    out += [Quaternion(*rng.normal(size=4)) for _ in range(count)]
    return out


def _frame_ok(right, forward, up):
    return (
        np.allclose([np.linalg.norm(v) for v in (right, forward, up)], 1.0, atol=1e-6)
        and np.allclose(np.cross(forward, up), right, atol=1e-6)
        and abs(np.dot(forward, up)) < 1e-6
    )


@pytest.mark.parametrize(
    "frame, make", [(orbit_frame, arcball_quaternion), (fly_frame, fly_quaternion)]
)
def test_frame_and_quaternion_are_inverse(frame, make):
    for q in _random_quaternions():
        right, forward, up = frame(q)
        assert _frame_ok(right, forward, up)
        again = frame(make(forward, up))
        assert np.allclose(again, (right, forward, up), atol=1e-5)


def test_identity_orbit_looks_along_y_with_z_up():
    right, forward, up = orbit_frame(Quaternion())
    assert np.allclose(right, (1, 0, 0)) and np.allclose(forward, (0, 1, 0))
    assert np.allclose(up, (0, 0, 1))


def test_identity_fly_looks_down_minus_z_with_y_up():
    right, forward, up = fly_frame(Quaternion())
    assert np.allclose(right, (1, 0, 0)) and np.allclose(forward, (0, 0, -1))
    assert np.allclose(up, (0, 1, 0))


def test_orbit_fly_roundtrip():
    centre, distance = np.array([1.5, -2.0, 0.7]), 9.0
    for q in _random_quaternions():
        position, fly_q = fly_pose_from_orbit(centre, distance, q)
        centre_back, orbit_q = orbit_pose_from_fly(position, fly_q, distance)
        assert np.allclose(centre_back, centre, atol=1e-5)
        assert np.allclose(orbit_frame(orbit_q), orbit_frame(q), atol=1e-5)


def test_fly_pose_looks_at_center():
    centre, distance = np.array([0.5, 1.0, -3.0]), 4.0
    for q in _random_quaternions():
        position, fly_q = fly_pose_from_orbit(centre, distance, q)
        _, forward, up = fly_frame(fly_q)
        assert np.allclose(position + distance * forward, centre, atol=1e-5)
        assert np.allclose(forward, orbit_frame(q)[1], atol=1e-5)  # same view direction
        assert np.allclose(up, orbit_frame(q)[2], atol=1e-5)  # same way up


def test_default_view_looks_down_at_the_plane_from_a_tilt():
    forward, up = default_view_frame()
    assert np.isclose(np.linalg.norm(forward), 1.0) and abs(np.dot(forward, up)) < 1e-9
    assert forward[2] < -0.5  # looking down on the x-y plane...
    assert forward[1] > 0.2  # ...but not straight down
    assert up[2] > 0


def test_ease_converges():
    assert np.isclose(ease(0.0, 10.0, 0.15, half_life_s=0.15), 5.0, rtol=0.01)
    one = ease(2.0, 10.0, 0.1)
    two = ease(ease(2.0, 10.0, 0.05), 10.0, 0.05)
    assert np.isclose(one, two)  # independent of the frame rate
    assert ease(3.0, 3.0, 0.5) == 3.0
    assert ease(0.0, 10.0, 0.0) == 0.0
    assert abs(ease(0.0, 10.0, 100.0) - 10.0) < 1e-9
