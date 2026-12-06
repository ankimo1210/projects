"""Live controls on Simulation: groups, mass scales, damping, time reversal."""

from __future__ import annotations

import cupy as cp
import numpy as np
import pytest

from nbody import Simulation, plummer_sphere, two_body_circular
from nbody import integrator as integrator_module
from nbody import simulation as simulation_module


def test_existing_call_unchanged(cupy_available):
    pos, vel, mass = plummer_sphere(n=512, seed=1)
    a = Simulation.from_host(pos, vel, mass, dt=1e-3, eps=2e-2)
    a.step(50)
    b = Simulation.from_host(
        pos, vel, mass, dt=1e-3, eps=2e-2, group=np.zeros(512, np.uint8), damping=1.0
    )
    b.step(50)
    assert np.array_equal(a.positions_host(), b.positions_host())


def test_time_reversal_two_body(cupy_available):
    pos, vel, mass = two_body_circular()
    sim = Simulation.from_host(pos, vel, mass, dt=1e-3, eps=1e-3)
    sim.step(1000)
    sim.set_params(dt=-1e-3)
    sim.step(1000)
    assert np.linalg.norm(sim.positions_host() - pos) < 1e-2
    assert abs(sim.t) < 1e-9


def _two_group_setup():
    pos, vel, mass = plummer_sphere(n=256, seed=2)
    group = (np.arange(256) % 2).astype(np.uint8)
    return pos, vel, mass, group


def _count_force_evaluations(monkeypatch) -> dict[str, int]:
    calls = {"n": 0}
    real = simulation_module.compute_acceleration

    def counting(*args, **kwargs):
        calls["n"] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(simulation_module, "compute_acceleration", counting)
    monkeypatch.setattr(integrator_module, "compute_acceleration", counting)
    return calls


@pytest.mark.parametrize("change", ["mass", "G", "eps"])
def test_param_change_matches_fresh_sim(cupy_available, change):
    pos, vel, mass, group = _two_group_setup()
    sim = Simulation.from_host(pos, vel, mass, dt=1e-3, eps=2e-2, group=group)
    sim.step(10)
    pos_mid = cp.asnumpy(sim.pos)
    vel_mid = cp.asnumpy(sim.vel)

    new_mass, new_G, new_eps = mass.copy(), 1.0, 2e-2
    if change == "mass":
        sim.set_group_scale([1.0, 3.0])
        new_mass = mass * np.where(group == 1, 3.0, 1.0).astype(np.float32)
    elif change == "G":
        sim.set_params(G=2.0)
        new_G = 2.0
    else:
        sim.set_params(eps=0.1)
        new_eps = 0.1
    sim.step(1)

    fresh = Simulation.from_host(pos_mid, vel_mid, new_mass, dt=1e-3, eps=new_eps, G=new_G)
    fresh.step(1)
    assert np.allclose(sim.positions_host(), fresh.positions_host(), rtol=0, atol=1e-6)
    assert np.allclose(cp.asnumpy(sim.vel), cp.asnumpy(fresh.vel), rtol=0, atol=1e-6)


def test_recompute_coalesced(cupy_available, monkeypatch):
    pos, vel, mass, group = _two_group_setup()
    sim = Simulation.from_host(pos, vel, mass, dt=1e-3, eps=2e-2, group=group)
    calls = _count_force_evaluations(monkeypatch)
    for i in range(100):
        sim.set_group_scale([1.0, 1.0 + 0.01 * i])
    assert calls["n"] == 0  # changing sliders does no GPU work by itself
    sim.step(1)
    assert calls["n"] == 2  # one recompute for the stale force, one inside the step


def test_no_recompute_without_change(cupy_available, monkeypatch):
    pos, vel, mass, group = _two_group_setup()
    sim = Simulation.from_host(pos, vel, mass, dt=1e-3, eps=2e-2, group=group)
    calls = _count_force_evaluations(monkeypatch)
    sim.set_params(dt=2e-3, damping=0.999)  # neither changes the force
    sim.step(3)
    assert calls["n"] == 3


def test_damping_reduces_kinetic_energy(cupy_available):
    pos, vel, mass = two_body_circular()
    sim = Simulation.from_host(pos, vel, mass, dt=1e-3, eps=1e-3, damping=0.99)
    ke0 = sim.kinetic_energy()
    sim.step(100)
    assert sim.kinetic_energy() < 0.5 * ke0


def test_is_finite_detects_nan(cupy_available):
    pos, vel, mass = plummer_sphere(n=64, seed=3)
    sim = Simulation.from_host(pos, vel, mass, dt=1e-3)
    assert sim.is_finite() is True
    sim.pos[0, 0] = cp.nan
    assert sim.is_finite() is False


def test_group_scale_zero_gives_zero_mass(cupy_available):
    pos, vel, mass = plummer_sphere(n=64, seed=3)
    sim = Simulation.from_host(pos, vel, mass, dt=1e-3)
    sim.set_group_scale([0.0])
    sim.step(5)
    assert float(sim.mass.sum()) == 0.0
    assert sim.is_finite()


def test_group_scale_too_short_is_rejected(cupy_available):
    pos, vel, mass, group = _two_group_setup()
    sim = Simulation.from_host(pos, vel, mass, dt=1e-3, group=group)
    with pytest.raises(ValueError):
        sim.set_group_scale([1.0])
