"""Ranges of the adjustable parameters and their mapping to slider positions.

No window toolkit is imported here, so the ranges can be tested headless.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from nbody.presets import Preset

SLIDER_STEPS = 1000
MASS_SCALE_RANGE = (0.0, 10.0)


@dataclass(frozen=True)
class ParamSpec:
    name: str
    label: str
    lo: float
    hi: float
    scale: Literal["log", "linear", "int"]
    live: bool  # False: takes effect at the next reset
    help: str = ""  # shown when the pointer rests on the control


_PICTURE_ONLY = "絵だけの調整で、星の動きには影響しません。"
_AT_RESET = "動かしただけでは変わらず、リセットしたときに反映されます。"


def param_specs(preset: Preset) -> list[ParamSpec]:
    """The sliders of the physics panel, in display order, for this preset."""
    return [
        ParamSpec(
            "dt",
            "時間刻み dt",
            preset.dt / 10.0,
            preset.dt * 10.0,
            "log",
            True,
            "計算 1 歩で進める時間です。大きくすると速く進みますが、動きが粗くなり、"
            "大きすぎると計算が壊れて（発散して）止まります。",
        ),
        ParamSpec(
            "steps_per_frame",
            "速さ（歩/フレーム）",
            1,
            32,
            "int",
            True,
            "画面を 1 回描く間に進める歩数です。増やすと時間が速く流れます。"
            "計算が 50 ms を超えた回は、途中で打ち切ります。",
        ),
        ParamSpec(
            "G",
            "重力の強さ G",
            0.0,
            4.0,
            "linear",
            True,
            "引き合う力の強さです。1 が標準で、0 にすると重力が消えて星はまっすぐ飛びます。"
            "上げると強く引き合って縮みます。",
        ),
        ParamSpec(
            "eps",
            "ソフトニング ε",
            preset.eps / 10.0,
            preset.eps * 10.0,
            "log",
            True,
            "この距離より近づいた粒子同士の引力を弱める長さです。小さいと近くですれ違った粒子が"
            "激しく弾かれ、大きいと細かい構造がぼやけます。",
        ),
        ParamSpec(
            "damping",
            "減衰",
            0.9,
            1.0,
            "linear",
            True,
            "毎歩、全粒子の速度に掛ける倍率です。1 で減衰なし。下げると勢いが抜けて、"
            "全体が中心へ縮んでいきます。",
        ),
        ParamSpec(
            "spread",
            "広がり",
            0.25,
            4.0,
            "log",
            False,
            "最初の配置の大きさに掛ける倍率です。" + _AT_RESET,
        ),
        ParamSpec(
            "vscale",
            "初速",
            0.25,
            4.0,
            "log",
            False,
            "最初の速度に掛ける倍率です。1 で釣り合い、下げると潰れ、上げると飛び散ります。"
            + _AT_RESET,
        ),
    ]


def look_specs() -> list[ParamSpec]:
    """The sliders of the picture section (fields of `LookSettings`)."""
    return [
        ParamSpec(
            "exposure",
            "露出",
            0.1,
            10.0,
            "log",
            True,
            "絵全体の明るさです（カメラの露出）。上げると暗い星や淡い尾が見えてきます。"
            + _PICTURE_ONLY,
        ),
        ParamSpec(
            "bloom",
            "にじみ",
            0.0,
            2.0,
            "linear",
            True,
            "明るい部分のまわりに広がる光の強さです。0 でなし。" + _PICTURE_ONLY,
        ),
        ParamSpec(
            "dust",
            "塵の濃さ",
            0.0,
            4.0,
            "linear",
            True,
            "塵が星の光を弱めて赤くする強さです。0 で塵なし。見た目「くっきり」と色「速さ」では"
            "効きません。" + _PICTURE_ONLY,
        ),
        ParamSpec(
            "star_formation",
            "星形成域の明るさ",
            0.0,
            4.0,
            "linear",
            True,
            "星が生まれている場所（桃色の光）の明るさです。0 で消えます。" + _PICTURE_ONLY,
        ),
    ]


def mass_spec(index: int, label: str) -> ParamSpec:
    """The slider that multiplies the mass of one preset-defined set of groups."""
    return ParamSpec(
        f"mass{index}",
        f"質量 {label} ×",
        *MASS_SCALE_RANGE,
        "linear",
        True,
        f"「{label}」の質量に掛ける倍率です。1 が元の重さ、0 で重さなし。次のフレームから効きます。"
        "ほかの質量の項目にも入っている成分は、倍率の掛け算になります。",
    )


def format_value(value: float, spec: ParamSpec) -> str:
    """The number shown beside a slider."""
    if spec.scale == "int":
        return str(int(round(value)))
    if spec.scale == "log":
        return f"{value:.1e}"
    return f"{value:.3f}" if spec.hi - spec.lo < 1.0 else f"{value:.2f}"


def clamp(value: float, spec: ParamSpec) -> float:
    """`value` limited to the spec's range (and rounded for an integer parameter)."""
    value = min(max(float(value), spec.lo), spec.hi)
    return float(round(value)) if spec.scale == "int" else value


def to_slider(value: float, spec: ParamSpec) -> int:
    """Slider position 0..SLIDER_STEPS for `value` (values outside the range clamp)."""
    value = min(max(float(value), spec.lo), spec.hi)
    if spec.scale == "log":
        frac = math.log(value / spec.lo) / math.log(spec.hi / spec.lo)
    else:
        frac = (value - spec.lo) / (spec.hi - spec.lo)
    return int(round(frac * SLIDER_STEPS))


def from_slider(position: int, spec: ParamSpec) -> float:
    """Value at a slider position; the ends give exactly `lo` and `hi`."""
    position = min(max(int(position), 0), SLIDER_STEPS)
    if position == 0:
        return spec.lo
    if position == SLIDER_STEPS:
        return spec.hi
    frac = position / SLIDER_STEPS
    if spec.scale == "log":
        return spec.lo * (spec.hi / spec.lo) ** frac
    value = spec.lo + frac * (spec.hi - spec.lo)
    return round(value) if spec.scale == "int" else value
