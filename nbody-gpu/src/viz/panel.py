"""The control panel beside the 3D view.

Every control only writes a value into the session (or the picture settings);
the work that follows from it happens once, in the next frame. No widget here
takes keyboard focus, so keys always reach the 3D view.
"""

from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractSlider,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from nbody.presets import N_CHOICES, PRESETS

from .params import (
    SLIDER_STEPS,
    ParamSpec,
    format_value,
    from_slider,
    look_specs,
    mass_spec,
    param_specs,
    to_slider,
)
from .session import Session

MODES = (("photo", "写真"), ("speed", "速さ"))
STYLES = (("photo", "写真"), ("crisp", "くっきり（星の粒）"))

# shown when the pointer rests on a control
TIPS = {
    "preset": "最初の並べ方を選びます。選ぶと粒子を作り直し、スライダーはその配置の既定値に"
    "戻ります（キー 1〜5）。",
    "n": "粒子の数です。多いほどなめらかですが遅くなります（計算量は N の 2 乗）。"
    "選ぶと粒子を作り直します。",
    "pause": "時間を止めます / 動かします（P）。",
    "step": "1 歩だけ進めます（N）。",
    "reverse": "時間の向きを逆にします（B）。もう一度押すと元の向きに戻ります。",
    "reset": "同じ配置と同じ乱数で最初から作り直します。スライダーの値は保ちます（Backspace）。",
    "defaults": "スライダーをこの配置の既定値に戻します。粒子は作り直しません。",
    "reseed": "別の乱数で粒子を作り直します。同じ配置のまま、星の並びだけ変わります。",
    "style": "描き方です（G）。写真：淡い光・にじみ・塵で写真のように描きます。"
    "くっきり：星を 1 粒ずつ小さな点で描きます（淡い光と塵なし、遠くても同じ明るさ）。",
    "mode": "星の色です。写真：星ごとの色。速さ：遅い星を青、速い星を赤で塗ります。",
    "background": "遠くの背景の星を描きます。",
    "dark_matter": "暗黒物質の粒子を青く描きます（普段は見えません）。",
    "save": "今の絵を PNG で保存します（F12）。",
    "cinema": "パネルと文字を隠し、ゆっくり自動で回ります（V）。キーかクリックで戻ります。",
}
NAME_WIDTH = 124  # pixels: fits the longest slider name
VALUE_WIDTH = 60


class ParamSlider(QWidget):
    """A name, a slider and the current value as a number."""

    changed = pyqtSignal(float)

    def __init__(self, spec: ParamSpec, value: float, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.spec = spec
        self.name_label = QLabel(spec.label)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, SLIDER_STEPS)
        self.slider.setMinimumWidth(120)
        self.name_label.setFixedWidth(NAME_WIDTH)
        self.value_label = QLabel()
        self.value_label.setFixedWidth(VALUE_WIDTH)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.name_label)
        layout.addWidget(self.slider, 1)
        layout.addWidget(self.value_label)
        self.set_value(value)
        self.slider.valueChanged.connect(self._moved)

    def set_value(self, value: float, spec: ParamSpec | None = None) -> None:
        """Show `value` without reporting a change."""
        if spec is not None:
            self.spec = spec
            self.name_label.setText(spec.label)
        for part in (self.name_label, self.slider, self.value_label):
            part.setToolTip(self.spec.help)
        self.slider.blockSignals(True)
        self.slider.setValue(to_slider(value, self.spec))
        self.slider.blockSignals(False)
        self.value_label.setText(format_value(value, self.spec))

    def _moved(self, position: int) -> None:
        value = from_slider(position, self.spec)
        self.value_label.setText(format_value(value, self.spec))
        self.changed.emit(float(value))


def _line() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFrameShadow(QFrame.Shadow.Sunken)
    return line


class ControlPanel(QWidget):
    """Controls for `session`, and for `canvas.look` when a canvas is given."""

    rebuilt = pyqtSignal()  # after the particles were built again
    cinema_requested = pyqtSignal()

    def __init__(self, session: Session, canvas=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self.canvas = canvas
        self.sliders: dict[str, ParamSlider] = {}
        self.mass_sliders: list[ParamSlider] = []
        self.buttons: dict[str, QPushButton] = {}
        layout = QVBoxLayout(self)

        self.preset_combo = QComboBox()
        for number, preset in enumerate(PRESETS.values(), start=1):
            self.preset_combo.addItem(f"{number}  {preset.label}", preset.key)
        self.n_combo = QComboBox()
        for n in N_CHOICES:
            self.n_combo.addItem(f"{n:,}", n)
        top = QGridLayout()
        top.addWidget(self._tipped(QLabel("配置"), "preset"), 0, 0)
        top.addWidget(self._tipped(self.preset_combo, "preset"), 0, 1)
        top.addWidget(self._tipped(QLabel("粒子数 N"), "n"), 1, 0)
        top.addWidget(self._tipped(self.n_combo, "n"), 1, 1)
        layout.addLayout(top)

        layout.addLayout(
            self._button_row(("pause", "停止"), ("step", "1歩"), ("reverse", "逆再生"))
        )
        layout.addLayout(self._button_row(("reset", "リセット"), ("defaults", "既定値に戻す")))
        layout.addLayout(self._button_row(("reseed", "別の乱数で作り直す")))
        layout.addWidget(_line())

        specs = param_specs(session.preset)
        for spec in (s for s in specs if s.live):
            layout.addWidget(self._session_slider(spec))
        layout.addWidget(_line())

        self._mass_box = QVBoxLayout()
        layout.addLayout(self._mass_box)
        layout.addWidget(_line())

        layout.addWidget(QLabel("（リセットで反映）"))
        for spec in (s for s in specs if not s.live):
            layout.addWidget(self._session_slider(spec))

        if canvas is not None:
            layout.addWidget(_line())
            self._build_look(layout)
        layout.addStretch(1)

        self.preset_combo.currentIndexChanged.connect(self._preset_chosen)
        self.n_combo.currentIndexChanged.connect(self._n_chosen)
        self.buttons["pause"].clicked.connect(self.toggle_pause)
        self.buttons["step"].clicked.connect(session.step_once)
        self.buttons["reverse"].clicked.connect(session.reverse)
        self.buttons["reset"].clicked.connect(self.reset)
        self.buttons["defaults"].clicked.connect(self._defaults_clicked)
        self.buttons["reseed"].clicked.connect(self._reseed_clicked)
        self.refresh()

    # ----------------------------------------------------------------- build
    @staticmethod
    def _tipped(widget, key: str):
        widget.setToolTip(TIPS[key])
        return widget

    def _button_row(self, *items: tuple[str, str]) -> QHBoxLayout:
        row = QHBoxLayout()
        for key, text in items:
            self.buttons[key] = QPushButton(text)
            row.addWidget(self._tipped(self.buttons[key], key))
        return row

    def _session_slider(self, spec: ParamSpec) -> ParamSlider:
        slider = ParamSlider(spec, getattr(self.session, spec.name))
        slider.changed.connect(lambda value, name=spec.name: self.session.set_param(name, value))
        self.sliders[spec.name] = slider
        return slider

    def _build_look(self, layout: QVBoxLayout) -> None:
        look = self.canvas.look
        for spec in look_specs():
            slider = ParamSlider(spec, getattr(look, spec.name))
            slider.changed.connect(lambda value, name=spec.name: setattr(look, name, value))
            self.sliders[spec.name] = slider
            layout.addWidget(slider)
        self.style_combo = QComboBox()
        for key, text in STYLES:
            self.style_combo.addItem(text, key)
        self.style_combo.setCurrentIndex(self.style_combo.findData(look.style))
        self.style_combo.currentIndexChanged.connect(
            lambda index: setattr(look, "style", STYLES[index][0])
        )
        self.mode_combo = QComboBox()
        for key, text in MODES:
            self.mode_combo.addItem(text, key)
        self.mode_combo.currentIndexChanged.connect(
            lambda index: setattr(look, "mode", MODES[index][0])
        )
        choices = QGridLayout()
        choices.addWidget(self._tipped(QLabel("見た目"), "style"), 0, 0)
        choices.addWidget(self._tipped(self.style_combo, "style"), 0, 1)
        choices.addWidget(self._tipped(QLabel("色"), "mode"), 1, 0)
        choices.addWidget(self._tipped(self.mode_combo, "mode"), 1, 1)
        choices.setColumnStretch(1, 1)
        layout.addLayout(choices)
        self.background_check = self._tipped(QCheckBox("背景の星"), "background")
        self.background_check.setChecked(look.background)
        self.background_check.toggled.connect(lambda on: setattr(look, "background", bool(on)))
        self.dark_matter_check = self._tipped(QCheckBox("暗黒物質"), "dark_matter")
        self.dark_matter_check.setChecked(look.show_dark_matter)
        self.dark_matter_check.toggled.connect(
            lambda on: setattr(look, "show_dark_matter", bool(on))
        )
        row = QHBoxLayout()
        row.addWidget(self.background_check)
        row.addWidget(self.dark_matter_check)
        layout.addLayout(row)
        layout.addLayout(self._button_row(("save", "画像を保存"), ("cinema", "鑑賞モード")))
        self.buttons["save"].clicked.connect(lambda: self.canvas.save_image())
        self.buttons["cinema"].clicked.connect(self.cinema_requested.emit)

    def _no_focus(self) -> None:
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for widget in self.findChildren(QWidget):
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            if isinstance(widget, (QAbstractSlider, QComboBox)):
                widget.installEventFilter(self)  # installing twice is harmless

    def eventFilter(self, watched, event) -> bool:
        # The wheel scrolls the panel. Left to the controls it would change a
        # slider, the particle count or the preset under the pointer.
        if event.type() == QEvent.Type.Wheel and isinstance(watched, (QAbstractSlider, QComboBox)):
            event.ignore()  # not accepted: Qt offers it to the scroll area instead
            return True
        return super().eventFilter(watched, event)

    # --------------------------------------------------------------- refresh
    def refresh(self) -> None:
        """Show the session's current values; rebuild the preset's mass sliders."""
        s = self.session
        for combo, value in ((self.preset_combo, s.preset.key), (self.n_combo, s.n)):
            combo.blockSignals(True)
            combo.setCurrentIndex(combo.findData(value))
            combo.blockSignals(False)
        for spec in param_specs(s.preset):
            self.sliders[spec.name].set_value(getattr(s, spec.name), spec)
        for slider in self.mass_sliders:
            self._mass_box.removeWidget(slider)
            slider.setParent(None)
            slider.deleteLater()
        self.mass_sliders = []
        for index, item in enumerate(s.preset.mass_sliders):
            slider = ParamSlider(mass_spec(index, item.label), s.mass_scales[index])
            slider.changed.connect(lambda value, i=index: self.session.set_mass_scale(i, value))
            self._mass_box.addWidget(slider)
            self.mass_sliders.append(slider)
        self.sync()
        self._no_focus()

    def sync(self) -> None:
        """Bring the play/stop button in line with the session."""
        self.buttons["pause"].setText("再生" if self.session.paused else "停止")

    # -------------------------------------------------------------- handlers
    def _preset_chosen(self, index: int) -> None:
        self.session.set_preset(self.preset_combo.itemData(index))
        self.refresh()
        self.rebuilt.emit()

    def _n_chosen(self, index: int) -> None:
        self.session.set_n(self.n_combo.itemData(index))
        self.rebuilt.emit()

    def toggle_pause(self) -> None:
        self.session.toggle_pause()
        self.sync()

    def reset(self) -> None:
        self.session.reset()
        self.sync()
        self.rebuilt.emit()

    def _defaults_clicked(self) -> None:
        self.session.restore_defaults()
        self.refresh()

    def _reseed_clicked(self) -> None:
        self.session.set_seed(self.session.seed + 1)
        self.sync()
        self.rebuilt.emit()
