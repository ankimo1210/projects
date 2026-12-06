"""Slider ranges and the mapping between slider positions and values."""

from __future__ import annotations

import numpy as np
import pytest

from nbody.presets import PRESETS
from viz.params import SLIDER_STEPS, from_slider, param_specs, to_slider


def _specs(key="collision"):
    return {s.name: s for s in param_specs(PRESETS[key])}


def test_spec_names_and_order():
    names = [s.name for s in param_specs(PRESETS["collision"])]
    assert names == ["dt", "steps_per_frame", "G", "eps", "damping", "spread", "vscale"]
    assert all(s.label for s in param_specs(PRESETS["collision"]))


@pytest.mark.parametrize("key", list(PRESETS))
def test_ranges_follow_the_preset(key):
    preset, specs = PRESETS[key], _specs(key)
    for name in ("dt", "eps"):
        default = getattr(preset, name)
        assert specs[name].scale == "log" and specs[name].live
        assert np.isclose(specs[name].lo, default / 10) and np.isclose(specs[name].hi, default * 10)
    s = specs["steps_per_frame"]
    assert (s.lo, s.hi, s.scale, s.live) == (1, 32, "int", True)
    assert (specs["G"].lo, specs["G"].hi, specs["G"].scale) == (0.0, 4.0, "linear")
    assert (specs["damping"].lo, specs["damping"].hi, specs["damping"].scale) == (
        0.9,
        1.0,
        "linear",
    )
    for name in ("spread", "vscale"):
        assert (specs[name].lo, specs[name].hi, specs[name].scale) == (0.25, 4.0, "log")
        assert not specs[name].live


@pytest.mark.parametrize("key", list(PRESETS))
def test_slider_roundtrip(key):
    for spec in param_specs(PRESETS[key]):
        assert from_slider(0, spec) == spec.lo and from_slider(SLIDER_STEPS, spec) == spec.hi
        assert to_slider(spec.lo, spec) == 0 and to_slider(spec.hi, spec) == SLIDER_STEPS
        for frac in (0.03, 0.2, 0.5, 0.77, 0.99):
            if spec.scale == "log":
                v = spec.lo * (spec.hi / spec.lo) ** frac
            else:
                v = spec.lo + frac * (spec.hi - spec.lo)
            if spec.scale == "int":
                v = round(v)
                assert from_slider(to_slider(v, spec), spec) == v
            else:
                back = from_slider(to_slider(v, spec), spec)
                assert abs(back - v) <= 0.01 * max(abs(v), 1e-12) + 1e-9


def test_g_zero_is_exact():
    assert from_slider(0, _specs()["G"]) == 0.0


def test_preset_defaults_survive_the_slider():
    preset, specs = PRESETS["plummer"], _specs("plummer")
    assert np.isclose(from_slider(to_slider(preset.dt, specs["dt"]), specs["dt"]), preset.dt)
    assert from_slider(to_slider(1.0, specs["G"]), specs["G"]) == 1.0
    assert from_slider(to_slider(1.0, specs["damping"]), specs["damping"]) == 1.0
    assert from_slider(to_slider(4, specs["steps_per_frame"]), specs["steps_per_frame"]) == 4


def test_out_of_range_values_clamp():
    spec = _specs()["G"]
    assert to_slider(-1.0, spec) == 0 and to_slider(99.0, spec) == SLIDER_STEPS
    assert from_slider(-5, spec) == spec.lo and from_slider(SLIDER_STEPS + 5, spec) == spec.hi
    assert to_slider(0.0, _specs()["dt"]) == 0  # log of zero must not raise


def test_look_specs():
    from viz.params import look_specs

    specs = {s.name: s for s in look_specs()}
    assert list(specs) == ["exposure", "bloom", "dust", "star_formation"]
    assert (specs["exposure"].lo, specs["exposure"].hi, specs["exposure"].scale) == (
        0.1,
        10.0,
        "log",
    )
    assert (specs["bloom"].lo, specs["bloom"].hi) == (0.0, 2.0)
    assert (specs["dust"].lo, specs["dust"].hi) == (0.0, 4.0)
    assert (specs["star_formation"].lo, specs["star_formation"].hi) == (0.0, 4.0)
    assert all(s.live and s.label for s in specs.values())


def test_format_value():
    from viz.params import format_value

    specs = _specs()
    assert format_value(0.001, specs["dt"]) == "1.0e-03"
    assert format_value(4, specs["steps_per_frame"]) == "4"
    assert format_value(0.995, specs["damping"]) == "0.995"
    assert format_value(1.5, specs["G"]) == "1.50"


def test_every_parameter_explains_itself():
    from nbody.presets import PRESETS
    from viz.params import look_specs, mass_spec, param_specs

    for preset in PRESETS.values():
        specs = param_specs(preset) + look_specs()
        specs += [mass_spec(i, m.label) for i, m in enumerate(preset.mass_sliders)]
        texts = [spec.help for spec in specs]
        assert all(len(text) >= 10 for text in texts)
        assert len(set(texts)) == len(texts)  # no two parameters share an explanation
        for spec in specs:
            if not spec.live:
                assert "リセット" in spec.help
        for i, m in enumerate(preset.mass_sliders):
            assert m.label in mass_spec(i, m.label).help
