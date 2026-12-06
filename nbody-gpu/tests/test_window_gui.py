"""The play window: panel, view and frame loop (opens a window; NBODY_GUI_TESTS=1)."""

from __future__ import annotations

import gc

import cupy as cp
import numpy as np
import pytest

from nbody.presets import N_CHOICES, PRESETS
from viz.params import SLIDER_STEPS, param_specs
from viz.session import Session

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("cupy_available")]

N = 1024


def _make(session, **kwargs):
    from viz.gl_env import prefer_discrete_gpu

    prefer_discrete_gpu()
    from vispy import app

    app.use_app("pyqt6")
    app.create()
    from viz.window import PlayWindow

    window = PlayWindow(session, size=(640, 400), **kwargs)
    window.show()
    return window


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setenv("NBODY_DATA_DIR", str(tmp_path))
    w = _make(Session("plummer", N))
    w.step_frames(1)
    yield w
    w.close()
    del w
    gc.collect()  # destroy the window now, not in the middle of the next test's drawing


def test_window_runs_frames(window):
    window.step_frames(30)
    assert window.session.sim.t > 0
    hud = window.canvas.hud_text()
    assert f"N={N}" in hud and "FPS=" in hud and "歩/フレーム=4/4" in hud and "[周回]" in hud
    assert window.hud_label.text().startswith(hud.splitlines()[0])
    assert window.canvas.grab().any()


def test_max_frames_closes_the_window():
    w = _make(Session("plummer", N), max_frames=3)
    w.step_frames(6)
    assert w.frames_done == 3 and w.finished and not w.isVisible()


def test_slider_changes_session(window):
    spec = {s.name: s for s in param_specs(window.session.preset)}["dt"]
    window.panel.sliders["dt"].slider.setValue(SLIDER_STEPS)
    assert abs(window.session.dt / spec.hi - 1.0) < 0.01
    assert window.panel.sliders["dt"].value_label.text() == f"{spec.hi:.1e}"
    window.step_frames(1)
    assert window.session.sim.dt == window.session.dt


def test_preset_switch_rebuilds_mass_sliders(window):
    keys = list(PRESETS)
    window.panel.preset_combo.setCurrentIndex(keys.index("collision"))
    assert window.session.preset.key == "collision" and window.session.n == N
    assert len(window.panel.mass_sliders) == 4
    window.step_frames(2)  # the view follows in the next frame, zooming smoothly
    wanted = PRESETS["collision"].camera_distance
    assert window.canvas.rig.goal_distance == pytest.approx(wanted)
    window.canvas.rig.update(5.0)
    assert window.canvas.view.camera.distance == pytest.approx(wanted)
    window.panel.mass_sliders[0].slider.setValue(SLIDER_STEPS)
    assert window.session.mass_scales[0] == pytest.approx(10.0)
    window.panel.preset_combo.setCurrentIndex(keys.index("plummer"))
    assert len(window.panel.mass_sliders) == 1
    window.step_frames(2)


def test_n_combo_rebuilds(window):
    seen = []
    window.panel.rebuilt.connect(lambda: seen.append(1))
    window.panel.n_combo.setCurrentIndex(N_CHOICES.index(4096))
    window.step_frames(5)
    assert window.session.n == 4096 and seen == [1]
    assert "N=4096" in window.canvas.hud_text()


def test_pause_button_and_step_button(window):
    buttons = window.panel.buttons
    buttons["pause"].click()
    assert window.session.paused and buttons["pause"].text() == "再生"
    t = window.session.sim.t
    window.step_frames(3)
    assert window.session.sim.t == t
    buttons["step"].click()
    assert np.isclose(window.session.sim.t, t + window.session.dt)
    buttons["pause"].click()
    assert not window.session.paused and buttons["pause"].text() == "停止"


def test_reverse_reset_and_reseed_buttons(window):
    buttons = window.panel.buttons
    window.step_frames(3)
    buttons["reverse"].click()
    assert window.session.direction == -1
    generation = window.session.generation
    buttons["reset"].click()
    assert window.session.generation == generation + 1 and window.session.sim.t == 0.0
    buttons["reseed"].click()
    assert window.session.seed == 1 and window.session.generation == generation + 2
    window.step_frames(2)


def test_restore_defaults_button_refreshes_sliders(window):
    panel = window.panel
    default_position = panel.sliders["dt"].slider.value()
    panel.sliders["dt"].slider.setValue(SLIDER_STEPS)
    panel.sliders["G"].slider.setValue(0)
    panel.mass_sliders[0].slider.setValue(SLIDER_STEPS)
    panel.buttons["defaults"].click()
    assert window.session.dt == PRESETS["plummer"].dt and window.session.G == 1.0
    assert panel.sliders["dt"].slider.value() == default_position
    assert panel.mass_sliders[0].slider.value() == SLIDER_STEPS // 10
    assert panel.sliders["G"].value_label.text() == "1.00"


def test_energy_baseline_resets_on_param_change(window):
    from viz.play_canvas import ENERGY_EVERY

    window.step_frames(ENERGY_EVERY + 1)
    assert window.canvas.energy_drift is not None
    assert "ΔE/E" in window.canvas.hud_text()
    window.step_frames(ENERGY_EVERY)
    window.panel.sliders["G"].slider.setValue(SLIDER_STEPS)  # changes the energy itself
    window.step_frames(ENERGY_EVERY)
    assert window.canvas.energy_drift == 0.0


def test_no_energy_readout_for_large_n():
    w = _make(Session("plummer", 16384))
    try:
        w.step_frames(3)
        assert w.canvas.energy_drift is None and "ΔE/E" not in w.canvas.hud_text()
    finally:
        w.close()


def test_panel_widgets_do_not_take_focus(window):
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QAbstractButton, QAbstractSlider, QComboBox

    widgets = window.panel.findChildren((QAbstractButton, QAbstractSlider, QComboBox))
    assert len(widgets) > 15
    assert all(w.focusPolicy() == Qt.FocusPolicy.NoFocus for w in widgets)


def test_look_controls_change_the_picture_settings(window):
    panel, look = window.panel, window.canvas.look
    panel.sliders["exposure"].slider.setValue(SLIDER_STEPS)
    panel.sliders["bloom"].slider.setValue(0)
    panel.sliders["dust"].slider.setValue(SLIDER_STEPS)
    panel.sliders["star_formation"].slider.setValue(SLIDER_STEPS // 2)
    assert look.exposure == pytest.approx(10.0) and look.bloom == 0.0
    assert look.dust == pytest.approx(4.0) and look.star_formation == pytest.approx(2.0)
    panel.background_check.setChecked(False)
    panel.dark_matter_check.setChecked(True)
    assert look.background is False and look.show_dark_matter is True
    panel.mode_combo.setCurrentIndex(1)
    assert look.mode == "speed"
    window.step_frames(2)
    panel.mode_combo.setCurrentIndex(0)
    assert look.mode == "photo"
    window.step_frames(2)


def test_speed_mode_range_refreshes_on_rebuild(window):
    window.panel.mode_combo.setCurrentIndex(1)
    window.step_frames(2)
    lo1, hi1 = window.canvas.speed_range
    assert 0 <= lo1 < hi1
    window.session.set_param("vscale", 2.0)
    window.session.reset()
    window.step_frames(1)
    lo2, hi2 = window.canvas.speed_range
    assert abs(hi2 / hi1 - 2.0) < 0.2


def test_speed_mode_recolours_and_photo_mode_restores(window):
    window.step_frames(1)
    photo = window.canvas.grab().astype(int)
    window.panel.mode_combo.setCurrentIndex(1)
    window.session.toggle_pause()
    window.step_frames(1)
    speed = window.canvas.grab().astype(int)
    assert np.abs(speed - photo).max() > 30
    window.panel.mode_combo.setCurrentIndex(0)
    window.step_frames(1)
    assert np.array_equal(window.canvas.grab().astype(int), photo)


def test_divergence_is_reported_and_pauses(window):
    window.session.sim.pos[0, 0] = cp.nan
    window.step_frames(2)
    assert window.session.diverged
    assert "計算が発散しました。リセットしてください" in window.canvas.hud_text()
    assert window.panel.buttons["pause"].text() == "再生"
    window.panel.buttons["reset"].click()
    window.step_frames(2)
    assert not window.session.diverged and "発散" not in window.canvas.hud_text()


def test_save_button_writes_a_picture(window, tmp_path):
    window.panel.buttons["save"].click()
    saved = list((tmp_path / "snapshots").glob("play_*.png"))
    assert len(saved) == 1
    assert "保存しました" in window.canvas.hud_text()


def test_cinema_button_hides_panel_and_hud(window):
    window.panel.buttons["cinema"].click()
    assert window.cinema and not window.dock.isVisible() and not window.hud_label.isVisible()
    window.set_cinema(False)
    assert window.dock.isVisible() and window.hud_label.isVisible()


# ---------------------------------------------------------------- camera and keys
def _key(window, key, target=None):
    from PyQt6.QtTest import QTest

    QTest.keyClick(target or window.canvas.native, key)


def _projected(window, points):
    transform = window.canvas.stars.get_transform("visual", "canvas")
    out = []
    for p in points:
        m = transform.map(p)
        out.append(m[:2] / m[3])
    return np.array(out)


POINTS = np.array([[0.0, 0.0, 0.0], [2.0, 0.5, -1.0], [-1.5, 3.0, 0.8], [0.3, -2.0, 2.0]])


def test_default_view_is_a_tilted_orbit(window):
    from vispy.scene.cameras import ArcballCamera

    from viz.camera import default_view_frame, orbit_frame

    camera = window.canvas.view.camera
    assert isinstance(camera, ArcballCamera) and window.canvas.rig.mode == "orbit"
    assert camera.distance == pytest.approx(PRESETS["plummer"].camera_distance)
    forward, up = default_view_frame()
    assert np.allclose(orbit_frame(camera._quaternion)[1], forward, atol=1e-5)
    centre = _projected(window, POINTS[:1])[0]
    w, h = window.canvas.size
    assert abs(centre[0] - w / 2) < 1.0 and abs(centre[1] - h / 2) < 1.0


def test_tab_toggles_camera_class(window):
    from PyQt6.QtCore import Qt
    from vispy.scene.cameras import ArcballCamera, FlyCamera

    _key(window, Qt.Key.Key_Tab)
    assert isinstance(window.canvas.view.camera, FlyCamera) and window.canvas.rig.mode == "fly"
    window.step_frames(1)
    assert "[飛行]" in window.canvas.hud_text()
    assert window.canvas.view.camera.scale_factor == pytest.approx(
        PRESETS["plummer"].camera_distance / 8.0
    )
    _key(window, Qt.Key.Key_Tab)
    assert isinstance(window.canvas.view.camera, ArcballCamera)
    window.step_frames(1)
    assert "[周回]" in window.canvas.hud_text()


def test_tab_keeps_the_view(window):
    from PyQt6.QtCore import Qt
    from vispy.util.quaternion import Quaternion

    rig = window.canvas.rig
    rig.orbit.center = (0.4, -0.3, 0.2)
    rig.orbit._quaternion = Quaternion(0.8, 0.3, -0.4, 0.2)
    rig.orbit.view_changed()
    before = _projected(window, POINTS)
    _key(window, Qt.Key.Key_Tab)
    assert rig.mode == "fly"
    in_flight = _projected(window, POINTS)
    assert np.abs(in_flight - before).max() < 1.0
    _key(window, Qt.Key.Key_Tab)
    assert rig.mode == "orbit"
    assert np.abs(_projected(window, POINTS) - before).max() < 1.0


def test_keys_drive_the_session(window):
    from PyQt6.QtCore import Qt

    s = window.session
    _key(window, Qt.Key.Key_P)
    assert s.paused and window.panel.buttons["pause"].text() == "再生"
    t = s.sim.t
    _key(window, Qt.Key.Key_N)
    assert np.isclose(s.sim.t, t + s.dt)
    _key(window, Qt.Key.Key_B)
    assert s.direction == -1
    generation = s.generation
    _key(window, Qt.Key.Key_Backspace)
    assert s.generation == generation + 1 and s.sim.t == 0.0
    _key(window, Qt.Key.Key_P)
    assert not s.paused


def test_number_key_selects_preset(window):
    from PyQt6.QtCore import Qt

    _key(window, Qt.Key.Key_2)
    assert window.session.preset.key == "spiral"
    assert window.panel.preset_combo.currentData() == "spiral"
    assert len(window.panel.mass_sliders) == 3
    window.step_frames(2)
    assert window.canvas.rig.goal_distance == pytest.approx(PRESETS["spiral"].camera_distance)
    _key(window, Qt.Key.Key_9)  # not a preset: nothing happens
    assert window.session.preset.key == "spiral"


def test_r_restores_the_default_view(window):
    from PyQt6.QtCore import Qt

    from viz.camera import default_view_frame, orbit_frame

    _key(window, Qt.Key.Key_Tab)
    assert window.canvas.rig.mode == "fly"
    window.canvas.view.camera.center = (5.0, 5.0, 5.0)
    _key(window, Qt.Key.Key_R)
    rig = window.canvas.rig
    assert rig.mode == "orbit" and np.allclose(rig.orbit.center, 0.0)
    assert np.allclose(orbit_frame(rig.orbit._quaternion)[1], default_view_frame()[0], atol=1e-5)


def test_keys_reach_view_after_slider_click(window):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    window.canvas.native.setFocus()
    QTest.mouseClick(window.panel.sliders["dt"].slider, Qt.MouseButton.LeftButton)
    QTest.mouseClick(window.panel.buttons["step"], Qt.MouseButton.LeftButton)
    assert window.focusWidget() is window.canvas.native
    _key(window, Qt.Key.Key_P, target=window.focusWidget())
    assert window.session.paused


def test_h_hides_and_shows_panel_and_hud(window):
    from PyQt6.QtCore import Qt

    _key(window, Qt.Key.Key_H)
    assert not window.dock.isVisible() and not window.hud_label.isVisible()
    assert not window.canvas.rig.cinematic
    _key(window, Qt.Key.Key_H)
    assert window.dock.isVisible() and window.hud_label.isVisible()


def test_cinematic_hides_panel_and_any_key_exits(window):
    from PyQt6.QtCore import Qt

    from viz.camera import orbit_frame

    _key(window, Qt.Key.Key_V)
    rig = window.canvas.rig
    assert window.cinema and rig.cinematic and not window.dock.isVisible()
    before = orbit_frame(rig.orbit._quaternion)[1].copy()
    rig.update(1.0)
    after = orbit_frame(rig.orbit._quaternion)[1]
    turned = np.degrees(np.arctan2(after[1], after[0]) - np.arctan2(before[1], before[0]))
    assert abs(abs(turned) - 360.0 / 90.0) < 0.05  # one turn in 90 seconds
    assert np.isclose(after[2], before[2], atol=1e-6)  # about the vertical axis
    _key(window, Qt.Key.Key_P)  # any key leaves the mode and does nothing else
    assert not window.cinema and not rig.cinematic and window.dock.isVisible()
    assert not window.session.paused


def test_mouse_press_leaves_cinematic_mode(window):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    window.set_cinema(True)
    QTest.mousePress(window.canvas.native, Qt.MouseButton.LeftButton)
    QTest.mouseRelease(window.canvas.native, Qt.MouseButton.LeftButton)
    assert not window.cinema and window.dock.isVisible()


def test_escape_leaves_cinematic_mode_and_never_closes(window):
    from PyQt6.QtCore import Qt

    _key(window, Qt.Key.Key_Escape)
    assert window.isVisible() and not window.finished
    window.set_cinema(True)
    _key(window, Qt.Key.Key_Escape)
    assert not window.cinema and window.isVisible()


def test_f12_saves_a_picture(window, tmp_path):
    from PyQt6.QtCore import Qt

    _key(window, Qt.Key.Key_F12)
    assert len(list((tmp_path / "snapshots").glob("play_*.png"))) == 1


def test_fly_keys_do_not_trigger_window_actions(window):
    from PyQt6.QtCore import Qt

    _key(window, Qt.Key.Key_Tab)
    generation = window.session.generation
    for key in (
        Qt.Key.Key_W,
        Qt.Key.Key_A,
        Qt.Key.Key_S,
        Qt.Key.Key_D,
        Qt.Key.Key_F,
        Qt.Key.Key_C,
        Qt.Key.Key_I,
        Qt.Key.Key_J,
        Qt.Key.Key_K,
        Qt.Key.Key_L,
        Qt.Key.Key_Q,
        Qt.Key.Key_E,
        Qt.Key.Key_Space,
        Qt.Key.Key_Up,
    ):
        _key(window, key)
    s = window.session
    assert not s.paused and s.direction == 1 and s.generation == generation
    assert window.dock.isVisible() and window.canvas.rig.mode == "fly"


# ------------------------------------------------------- final review: fix pass
def test_unpainted_window_stops_feeding_the_view(monkeypatch, tmp_path):
    # A minimised window gets no paints; frames must not pile up uploads behind it.
    from vispy import app

    from viz.gl_env import prefer_discrete_gpu

    prefer_discrete_gpu()
    app.use_app("pyqt6")
    app.create()
    from viz.window import PAINT_WAIT_S, PlayWindow

    w = PlayWindow(Session("plummer", N), size=(640, 400))  # never shown: never painted
    try:
        w._on_timer()
        assert w.frames_done == 1
        for _ in range(5):
            w._frame_started -= 2.0 * PAINT_WAIT_S  # long past the wait, still no paint
            w._on_timer()
        assert w.frames_done == 1 and w.timer.interval() > 0
        w._painted(None)  # the window is visible again
        assert w.timer.interval() == 0
        w._on_timer()
        assert w.frames_done == 2
    finally:
        w.close()


def test_backspace_resets_without_moving_the_camera(window):
    from PyQt6.QtCore import Qt
    from vispy.util.quaternion import Quaternion

    from viz.camera import fly_frame, orbit_frame

    rig = window.canvas.rig
    rig.orbit.center = (1.0, -2.0, 0.5)
    rig.orbit._quaternion = Quaternion(0.8, 0.3, -0.4, 0.2)
    rig.orbit.view_changed()
    before = orbit_frame(rig.orbit._quaternion)
    generation = window.session.generation
    _key(window, Qt.Key.Key_Backspace)
    assert window.session.generation == generation + 1
    assert np.allclose(rig.orbit.center, (1.0, -2.0, 0.5))
    assert np.allclose(orbit_frame(rig.orbit._quaternion), before, atol=1e-6)
    _key(window, Qt.Key.Key_Tab)
    position, speed = np.array(rig.fly.center), rig.fly.scale_factor
    facing = fly_frame(rig.fly.rotation)
    _key(window, Qt.Key.Key_Backspace)
    assert np.allclose(rig.fly.center, position) and rig.fly.scale_factor == speed
    assert np.allclose(fly_frame(rig.fly.rotation), facing, atol=1e-6)


def test_only_the_rig_cameras_listen_to_the_view(window):
    from vispy.scene.cameras import BaseCamera

    rig = window.canvas.rig
    cameras = [c for c in window.canvas.view.scene.children if isinstance(c, BaseCamera)]
    assert set(map(id, cameras)) == {id(rig.orbit), id(rig.fly)}


@pytest.mark.parametrize("key", ["collision", "infall"])
def test_both_galaxies_start_inside_the_view(key):
    w = _make(Session(key, 4096))
    try:
        w.resize(1500, 900)
        w.step_frames(2)
        w.canvas.rig.update(10.0)  # let the opening zoom settle
        s = w.session.state
        centres = [s.pos[s.group == g].mean(axis=0) for g in (1, 4)]
        width, height = w.canvas.size
        for x, y in _projected(w, centres):
            assert 0.08 * width < x < 0.92 * width and 0.08 * height < y < 0.92 * height
    finally:
        w.close()


def test_mouse_wheel_over_the_panel_changes_nothing(window):
    from PyQt6.QtCore import QPoint, QPointF, Qt
    from PyQt6.QtGui import QWheelEvent
    from PyQt6.QtWidgets import QApplication

    def wheel(widget):
        centre = QPointF(widget.rect().center())
        event = QWheelEvent(
            centre,
            widget.mapToGlobal(centre),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(widget, event)

    panel, s = window.panel, window.session
    generation, dt = s.generation, s.dt
    for widget in (panel.preset_combo, panel.n_combo, panel.mode_combo):
        wheel(widget)
    wheel(panel.sliders["dt"].slider)
    wheel(panel.mass_sliders[0].slider)
    assert s.generation == generation and s.preset.key == "plummer" and s.n == N
    assert s.dt == dt and s.mass_scales == [1.0] and window.canvas.look.mode == "photo"


def test_energy_is_not_measured_while_paused_or_above_the_cap():
    from viz.play_canvas import ENERGY_EVERY, ENERGY_MAX_N

    assert ENERGY_MAX_N == 4096  # the O(N^2) reading takes a visible pause above this
    w = _make(Session("plummer", ENERGY_MAX_N))
    try:
        calls = []
        plain = w.session.sim.total_energy
        w.session.sim.total_energy = lambda: calls.append(1) or plain()
        w.step_frames(1)
        assert len(calls) == 1
        w.session.toggle_pause()
        w.step_frames(2 * ENERGY_EVERY)
        assert len(calls) == 1
    finally:
        w.close()


def _qt_view_capture(w) -> np.ndarray:
    """What Qt hands to the desktop for the 3D view: (H, W, 4) RGBA, straight alpha."""
    from PyQt6.QtGui import QImage

    shot = w.canvas.native.grabFramebuffer().convertToFormat(QImage.Format.Format_RGBA8888)
    raw = np.frombuffer(shot.constBits().asstring(shot.sizeInBytes()), np.uint8)
    return raw.reshape(shot.height(), shot.bytesPerLine() // 4, 4)[:, : shot.width()].copy()


def test_the_view_on_screen_is_opaque_and_shows_the_picture(window):
    # On Wayland the desktop blends the view by its alpha: alpha 0 is an invisible picture.
    window.canvas.look.exposure = 3.0
    window.step_frames(2)
    shown = _qt_view_capture(window)
    assert shown[..., 3].min() == 255
    picture = window.canvas.pipeline.read_pixels()
    assert picture.max() > 100
    assert shown.shape[:2] == picture.shape[:2]
    assert np.abs(shown[..., :3].astype(int) - picture.astype(int)).max() <= 1


def test_style_combo_switches_to_crisp_stars_and_back(window):
    panel, look = window.panel, window.canvas.look
    assert look.style == "photo" and panel.style_combo.currentData() == "photo"
    panel.style_combo.setCurrentIndex(panel.style_combo.findData("crisp"))
    window.step_frames(2)
    assert look.style == "crisp"
    crisp = window.canvas.grab()
    panel.style_combo.setCurrentIndex(panel.style_combo.findData("photo"))
    window.step_frames(1)
    assert look.style == "photo"
    assert not np.array_equal(window.canvas.grab(), crisp)


def test_g_key_toggles_the_crisp_style(window):
    from PyQt6.QtCore import Qt

    _key(window, Qt.Key.Key_G)
    assert window.canvas.look.style == "crisp"
    assert window.panel.style_combo.currentData() == "crisp"
    _key(window, Qt.Key.Key_G)
    assert window.canvas.look.style == "photo"
    assert window.panel.style_combo.currentData() == "photo"


def test_hovering_any_control_explains_it(window):
    from PyQt6.QtWidgets import QAbstractButton, QComboBox

    panel = window.panel

    def check_sliders():
        for slider in [*panel.sliders.values(), *panel.mass_sliders]:
            assert slider.spec.help
            for part in (slider.name_label, slider.slider, slider.value_label):
                assert part.toolTip() == slider.spec.help

    check_sliders()
    for widget in panel.findChildren(QComboBox) + panel.findChildren(QAbstractButton):
        assert len(widget.toolTip()) >= 5, widget
    panel.preset_combo.setCurrentIndex(panel.preset_combo.findData("collision"))
    assert len(panel.mass_sliders) == 4
    check_sliders()
    assert "銀河A" in panel.mass_sliders[0].slider.toolTip()
