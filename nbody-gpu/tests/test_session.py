"""The play session: what the window's controls do, without any window."""

from __future__ import annotations

import subprocess
import sys

import cupy as cp
import numpy as np
import pytest

from nbody.presets import PRESETS
from viz.session import Session

pytestmark = pytest.mark.usefixtures("cupy_available")

N = 1024


@pytest.fixture
def session():
    return Session("plummer", N, seed=0)


def test_starts_with_preset_defaults(session):
    preset = PRESETS["plummer"]
    assert session.preset is preset and session.n == N and session.seed == 0
    assert (session.dt, session.eps, session.steps_per_frame) == (preset.dt, preset.eps, 4)
    assert (session.G, session.damping, session.spread, session.vscale) == (1.0, 1.0, 1.0, 1.0)
    assert session.mass_scales == [1.0] and session.direction == 1
    assert not session.paused and not session.diverged
    assert session.sim.n == N and session.sim.t == 0.0 and session.generation == 1


def test_tick_advances_steps_per_frame(session):
    assert session.tick(budget_s=10.0) == 4
    assert session.last_steps == 4
    assert np.isclose(session.sim.t, 4 * session.dt)


def test_pause_stops_time(session):
    session.toggle_pause()
    assert session.paused and session.tick() == 0 and session.sim.t == 0.0
    assert session.last_steps == 0
    session.toggle_pause()
    assert session.tick() > 0


def test_step_once_advances_exactly_one(session):
    session.toggle_pause()
    session.step_once()
    assert np.isclose(session.sim.t, session.dt) and session.paused


def test_reverse_flips_sign(session):
    session.tick(budget_s=10.0)
    start = cp.asnumpy(session.state.pos)
    session.reverse()
    assert session.direction == -1 and session.sim.dt == -session.dt
    session.tick(budget_s=10.0)
    assert abs(session.sim.t) < 1e-9
    assert np.allclose(cp.asnumpy(session.sim.pos), start, atol=1e-4)  # leapfrog runs back


def test_reset_keeps_sliders_and_restores_state(session):
    session.set_param("dt", 2e-3)
    session.set_mass_scale(0, 3.0)
    session.reverse()
    session.tick(budget_s=10.0)
    generation = session.generation
    session.reset()
    assert np.array_equal(cp.asnumpy(session.sim.pos), session.state.pos)
    assert np.array_equal(session.state.pos, PRESETS["plummer"].build(N, 1.0, 1.0, 0).pos)
    assert session.dt == 2e-3 and session.mass_scales == [3.0]
    assert session.sim.t == 0.0 and session.direction == 1 and session.sim.dt == 2e-3
    assert np.allclose(cp.asnumpy(session.sim.mass), 3.0 * session.state.mass)
    assert session.generation == generation + 1


def test_reset_keeps_pause(session):
    session.toggle_pause()
    session.reset()
    assert session.paused


def test_spread_and_vscale_apply_on_reset(session):
    before = session.state.pos.copy()
    epoch = session.param_epoch
    session.set_param("spread", 2.0)
    session.set_param("vscale", 0.5)
    assert np.array_equal(session.state.pos, before)  # not live
    assert session.param_epoch == epoch
    session.reset()
    assert np.allclose(session.state.pos, 2.0 * before, atol=1e-5)
    assert np.allclose(session.state.vel, 0.5 * PRESETS["plummer"].build(N, 1.0, 1.0, 0).vel)


def test_set_preset_resets_sliders(session):
    session.set_param("G", 2.0)
    session.set_param("spread", 2.0)
    session.set_seed(5)
    session.set_preset("collision")
    preset = PRESETS["collision"]
    assert session.preset is preset and session.n == N and session.seed == 5
    assert (session.dt, session.eps, session.steps_per_frame) == (preset.dt, preset.eps, 4)
    assert (session.G, session.damping, session.spread, session.vscale) == (1.0, 1.0, 1.0, 1.0)
    assert session.mass_scales == [1.0] * len(preset.mass_sliders)
    assert session.sim.eps == preset.eps and session.sim.G == 1.0


def test_restore_defaults_does_not_rebuild(session):
    session.tick(budget_s=10.0)
    t = session.sim.t
    session.set_param("dt", 3e-3)
    session.set_param("G", 2.0)
    session.set_mass_scale(0, 4.0)
    generation = session.generation
    session.restore_defaults()
    assert session.generation == generation and session.sim.t == t
    assert session.dt == PRESETS["plummer"].dt and session.G == 1.0
    assert session.mass_scales == [1.0] and session.sim.G == 1.0
    assert np.allclose(cp.asnumpy(session.sim.mass), session.state.mass)


def test_set_n_changes_length_and_generation(session):
    session.set_param("dt", 2e-3)
    generation = session.generation
    session.set_n(4096)
    assert session.n == 4096 and session.sim.n == 4096 and len(session.state.mass) == 4096
    assert session.generation == generation + 1 and session.dt == 2e-3


def test_set_n_rejects_out_of_range(session):
    with pytest.raises(ValueError):
        session.set_n(10)
    with pytest.raises(ValueError):
        session.set_n(1 << 20)
    assert session.n == N and session.sim.n == N


def test_set_seed_changes_state_keeps_sliders(session):
    before = session.state.pos.copy()
    session.set_param("eps", 0.05)
    session.set_seed(9)
    assert session.seed == 9 and not np.array_equal(session.state.pos, before)
    assert session.eps == 0.05 and session.sim.eps == 0.05


def test_param_epoch_increments(session):
    epoch = session.param_epoch
    session.toggle_pause()
    session.toggle_pause()
    session.tick()
    assert session.param_epoch == epoch
    for change in (
        lambda: session.set_param("dt", 2e-3),
        lambda: session.set_param("eps", 0.03),
        lambda: session.set_param("G", 1.5),
        lambda: session.set_param("damping", 0.99),
        lambda: session.set_mass_scale(0, 2.0),
        session.reverse,
    ):
        change()
        assert session.param_epoch == epoch + 1
        epoch += 1


def test_set_param_reaches_the_simulation(session):
    session.set_param("dt", 2e-3)
    session.set_param("eps", 0.04)
    session.set_param("G", 3.0)
    session.set_param("damping", 0.95)
    session.set_param("steps_per_frame", 7.6)
    sim = session.sim
    assert (sim.dt, sim.eps, sim.G, sim.damping) == (2e-3, 0.04, 3.0, 0.95)
    assert session.steps_per_frame == 8


def test_set_param_clamps_to_range_and_rejects_unknown(session):
    session.set_param("dt", 1e9)
    assert session.dt == pytest.approx(10.0 * PRESETS["plummer"].dt)
    session.set_param("dt", -1.0)
    assert session.dt == pytest.approx(0.1 * PRESETS["plummer"].dt)
    session.set_param("steps_per_frame", 0)
    assert session.steps_per_frame == 1
    session.set_mass_scale(0, -3.0)
    assert session.mass_scales == [0.0]
    with pytest.raises(ValueError):
        session.set_param("colour", 1.0)
    with pytest.raises(ValueError):
        session.set_param("dt", float("nan"))


def test_overlapping_sliders_multiply():
    s = Session("collision", N, seed=0)
    labels = [m.label for m in s.preset.mass_sliders]
    s.set_mass_scale(labels.index("暗黒物質"), 2.0)
    s.set_mass_scale(labels.index("銀河A"), 3.0)
    ratio = cp.asnumpy(s.sim.mass) / s.state.mass
    for group, expected in ((2, 6.0), (5, 2.0), (0, 3.0), (3, 1.0)):
        assert np.allclose(ratio[s.state.group == group], expected)


def test_tick_respects_budget(session):
    session.set_param("steps_per_frame", 32)
    assert session.tick(budget_s=0.0) == 1
    assert session.tick(budget_s=10.0) == 32


def test_nan_auto_pauses_and_reset_recovers(session):
    session.sim.pos[0, 0] = cp.nan
    session.tick()
    assert session.diverged and session.paused
    assert session.tick() == 0
    session.toggle_pause()  # cannot resume a diverged run
    assert session.paused
    session.reset()
    assert not session.diverged and not session.paused
    assert session.tick() > 0


def test_repeated_rebuild_memory_bounded(session):
    pool = cp.get_default_memory_pool()
    session.set_n(16384)
    session.set_n(1024)
    baseline = pool.used_bytes()
    for _ in range(20):
        session.set_n(16384)
        session.set_n(1024)
    assert pool.used_bytes() <= 1.5 * baseline


def test_session_and_params_import_without_a_window_toolkit():
    code = (
        "import sys, viz.session, viz.params; print('vispy' in sys.modules, 'PyQt6' in sys.modules)"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.split() == ["False", "False"]
