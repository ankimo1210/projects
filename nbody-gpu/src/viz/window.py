"""The play window: the 3D view on the left, the control panel docked on the right."""

from __future__ import annotations

import time

from PyQt6.QtCore import QEvent, Qt, QTimer
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication, QDockWidget, QLabel, QMainWindow, QScrollArea

from .panel import ControlPanel
from .play_canvas import PlayCanvas
from .session import Session

KEY_HINTS = "Tab:周回/飛行  P:停止  R:視点を戻す  G:くっきり  H:パネルを隠す  V:鑑賞  F12:保存"
PAINT_WAIT_S = 0.25  # a frame not painted for this long means the window is not being shown
IDLE_INTERVAL_MS = 100  # how often to look again while the window is not being shown
HUD_STYLE = (
    "color: #d5dde8; background: rgba(0, 0, 0, 120); padding: 4px 8px;"
    " font-size: 12px; border-radius: 4px;"
)


def dark_palette() -> QPalette:
    """Dark controls, so the panel does not outshine the sky beside it."""
    palette = QPalette()
    roles = QPalette.ColorRole
    for role, colour in (
        (roles.Window, "#1b1e24"),
        (roles.WindowText, "#d5dde8"),
        (roles.Base, "#12151a"),
        (roles.AlternateBase, "#1b1e24"),
        (roles.Text, "#d5dde8"),
        (roles.Button, "#2a2f38"),
        (roles.ButtonText, "#d5dde8"),
        (roles.Highlight, "#4a90d9"),
        (roles.HighlightedText, "#ffffff"),
        (roles.ToolTipBase, "#2a2f38"),
        (roles.ToolTipText, "#d5dde8"),
        (roles.PlaceholderText, "#7d8794"),
    ):
        palette.setColor(role, QColor(colour))
    return palette


class PlayWindow(QMainWindow):
    """Owns the frame loop. `start()` runs it; `step_frames()` runs it by hand."""

    def __init__(
        self,
        session: Session,
        max_frames: int | None = None,
        size: tuple[int, int] = (1500, 900),
    ) -> None:
        super().__init__()
        self.session = session
        self.max_frames = max_frames
        self.frames_done = 0
        self.finished = False
        self.cinema = False
        self.setWindowTitle("nbody-gpu — 銀河の遊び場")
        self.setPalette(dark_palette())
        self.resize(*size)

        self.canvas = PlayCanvas(session, show=False)
        self.setCentralWidget(self.canvas.native)
        self.canvas.native.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.panel = ControlPanel(session, self.canvas)
        scroll = QScrollArea()
        scroll.setWidget(self.panel)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.verticalScrollBar().setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # wide enough that the vertical scroll bar never covers the values
        scroll.setMinimumWidth(
            self.panel.minimumSizeHint().width() + scroll.verticalScrollBar().sizeHint().width() + 6
        )
        self.dock = QDockWidget("操作", self)
        self.dock.setWidget(scroll)
        self.dock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        self.dock.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
        self.panel.cinema_requested.connect(lambda: self.set_cinema(True))

        self.hud_label = QLabel(self.canvas.native)
        self.hud_label.setStyleSheet(HUD_STYLE)
        self.hud_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        self._awaiting_paint = False
        self._frame_started = 0.0
        self.canvas.events.draw.connect(self._painted)
        self.canvas.events.key_press.connect(self._on_key)
        self.canvas.events.mouse_press.connect(self._on_mouse_press)
        self.canvas.native.installEventFilter(self)  # Tab never arrives as a key press
        self.timer = QTimer(self)
        self.timer.setInterval(0)
        self.timer.timeout.connect(self._on_timer)

    # ------------------------------------------------------------ frame loop
    def start(self) -> None:
        """Run frames from the event loop, one per painted frame."""
        self.canvas.native.setFocus()
        self.timer.start()

    def _painted(self, event) -> None:
        self._awaiting_paint = False
        if self.timer.interval() != 0:
            self.timer.setInterval(0)

    def _on_timer(self) -> None:
        # One simulation frame per painted frame: wait for the previous paint.
        if self._awaiting_paint:
            if time.perf_counter() - self._frame_started < PAINT_WAIT_S:
                return
            # Minimised or covered: nothing is painted, so every further frame
            # would only queue uploads that are never flushed. Hold the
            # simulation and ask for a paint now and then until one arrives.
            if self.timer.interval() == 0:
                self.timer.setInterval(IDLE_INTERVAL_MS)
            self.canvas.update()
            return
        self.frame_once()

    def frame_once(self) -> None:
        if self.finished:
            return
        self._frame_started = time.perf_counter()
        self._awaiting_paint = True
        self.canvas.frame()
        self._show_hud()
        if self.panel.buttons["pause"].text() != ("再生" if self.session.paused else "停止"):
            self.panel.sync()
        self.frames_done += 1
        if self.max_frames is not None and self.frames_done >= self.max_frames:
            self.finish()

    def step_frames(self, count: int) -> None:
        """Run `count` frames now, handling window events between them."""
        for _ in range(count):
            if self.finished:
                break
            self.frame_once()
            QApplication.processEvents()

    def finish(self) -> None:
        self.finished = True
        self.timer.stop()
        self.close()

    # ------------------------------------------------------------------- HUD
    def _show_hud(self) -> None:
        text = self.canvas.hud_text() + "\n" + KEY_HINTS
        if text != self.hud_label.text():
            self.hud_label.setText(text)
            self.hud_label.adjustSize()
        x, y = 12, self.canvas.native.height() - self.hud_label.height() - 12
        if (self.hud_label.x(), self.hud_label.y()) != (x, y):
            self.hud_label.move(x, y)

    def set_chrome_visible(self, visible: bool) -> None:
        """Show or hide everything that is not the picture (panel and HUD)."""
        self.dock.setVisible(visible)
        self.hud_label.setVisible(visible)

    def set_cinema(self, on: bool) -> None:
        """Viewing mode: nothing but the picture, slowly turning."""
        self.cinema = on
        self.canvas.rig.cinematic = on
        self.set_chrome_visible(not on)

    # ------------------------------------------------------------------ keys
    def _on_mouse_press(self, event) -> None:
        if self.cinema:
            self.set_cinema(False)

    def eventFilter(self, watched, event) -> bool:
        # Tab: Qt spends it on moving the keyboard focus before the view sees it.
        # Backspace: every vispy camera answers it by jumping to its default pose.
        # (They answer the release as well as the press, so both are kept from them.)
        if watched is self.canvas.native and event.type() in (
            QEvent.Type.KeyPress,
            QEvent.Type.KeyRelease,
        ):
            name = {Qt.Key.Key_Tab: "Tab", Qt.Key.Key_Backspace: "Backspace"}.get(event.key())
            if name is not None:
                if event.type() == QEvent.Type.KeyPress:
                    self.handle_key(name)
                return True
        return super().eventFilter(watched, event)

    def _on_key(self, event) -> None:
        self.handle_key(event.key.name if event.key is not None else "")

    def handle_key(self, name: str) -> None:
        """Keys of the window. The fly camera's own keys are left to it."""
        if self.cinema:
            self.set_cinema(False)  # any key only leaves the viewing mode
            return
        panel = self.panel
        if name == "Tab":
            self.canvas.rig.toggle_mode()
        elif name == "P":
            panel.toggle_pause()
        elif name == "N":
            self.session.step_once()
        elif name == "B":
            self.session.reverse()
        elif name == "R":
            self.canvas.reset_view()
        elif name == "Backspace":
            panel.reset()
        elif name in ("1", "2", "3", "4", "5") and int(name) <= panel.preset_combo.count():
            panel.preset_combo.setCurrentIndex(int(name) - 1)
        elif name == "G":
            combo = panel.style_combo
            combo.setCurrentIndex((combo.currentIndex() + 1) % combo.count())
        elif name == "H":
            self.set_chrome_visible(not self.dock.isVisible())
        elif name == "V":
            self.set_cinema(True)
        elif name == "F12":
            self.canvas.save_image()

    def closeEvent(self, event) -> None:
        # The view is a child widget and goes away with the window; closing the
        # canvas here as well destroys it twice (a crash at the next window).
        self.finished = True
        self.timer.stop()
        super().closeEvent(event)
