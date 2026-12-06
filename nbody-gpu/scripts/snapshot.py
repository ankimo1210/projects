"""Save a picture of a fixed scene. Opens a window and exits by itself.

Each scene builds a preset, advances it, points the camera and saves one PNG
drawn by the photographic pipeline. Default output:
$NBODY_DATA_DIR/snapshots/<scene>.png, or <repository root>/_data/nbody-gpu/snapshots/
when the variable is not set. `--load` draws a saved particle state instead.
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from viz.gl_env import prefer_discrete_gpu
from viz.paths import data_dir

FOV = 45.0
SAMPLE_STEPS = 100  # how often the separation of a pair is looked at


@dataclass(frozen=True)
class Scene:
    preset: str
    elevation: float  # camera elevation in degrees (90 = looking down the z axis)
    azimuth: float
    distance: float
    orbits: float = 0.0  # single galaxy: run length in rotation periods at the half-mass radius
    passages: int = 0  # pair of galaxies: run until this many closest approaches...
    after: float = 0.0  # ...and then this much longer (time units)
    center: tuple[float, float, float] = (0.0, 0.0, 0.0)  # what the camera looks at


SCENES = {
    "face": Scene("spiral", 90.0, 0.0, 14.0, orbits=2.5),
    "tilt": Scene("spiral", 35.0, 30.0, 14.0, orbits=2.5),
    "edge": Scene("spiral", 3.0, 30.0, 14.0, orbits=6.0),
    # from inside the disk, two scale lengths out, looking across the plane towards the core
    "inside": Scene("spiral", 5.0, 80.0, 0.8, orbits=2.5, center=(1.6, 0.0, 0.04)),
    "pericenter": Scene("collision", 90.0, 0.0, 42.0, passages=1, after=14.0),
    "merged": Scene("collision", 50.0, 20.0, 30.0, passages=2, after=60.0),
}


def _run_single(sim, state, orbits: float, eps: float) -> None:
    from nbody.galaxy import KIND_DISK, half_mass_radius, rotation_curve

    disk = state.kind == KIND_DISK
    r_half = half_mass_radius(state.pos[disk], state.mass[disk])
    v_c = rotation_curve(state.pos, state.mass, np.array([r_half]), eps=eps)[0]
    period = 2.0 * math.pi * r_half / v_c
    sim.step(int(round(orbits * period / sim.dt)))


def _run_pair(sim, state, passages: int, after: float, t_max: float = 600.0) -> None:
    """Advance until the two bulges have had `passages` closest approaches, then `after` more."""
    import cupy as cp

    bulge_a, bulge_b = cp.asarray(state.group == 1), cp.asarray(state.group == 4)

    def separation() -> float:
        delta = cp.median(sim.pos[bulge_a], axis=0) - cp.median(sim.pos[bulge_b], axis=0)
        return float(cp.linalg.norm(delta))

    seen, previous, falling, widest = 0, separation(), False, 0.0
    while seen < passages and sim.t < t_max:
        sim.step(SAMPLE_STEPS)
        d = separation()
        widest = max(widest, d)
        # a closest approach: the separation turns from falling to rising, after
        # the pair has been well apart (so jitter near the bottom is not counted)
        if falling and d > previous and widest > 3.0 * previous:
            seen += 1
            widest = 0.0
        falling = d < previous
        previous = d
    sim.step(int(round(after / sim.dt)))


def build_and_run(scene: Scene, n: int, seed: int):
    """The scene's preset advanced to the scene's moment. Returns (pos, color, lum, kind)."""
    import cupy as cp

    from nbody import PRESETS, Simulation
    from nbody.galaxy import KIND_BULGE

    preset = PRESETS[scene.preset]
    state = preset.build(n, 1.0, 1.0, seed)
    sim = Simulation.from_host(state.pos, state.vel, state.mass, dt=preset.dt, eps=preset.eps)
    if scene.passages:
        _run_pair(sim, state, scene.passages, scene.after)
    else:
        _run_single(sim, state, scene.orbits, preset.eps)
    pos = cp.asnumpy(sim.pos)
    centres = [
        np.median(pos[(state.kind == KIND_BULGE) & (state.group == g)], axis=0)
        for g in np.unique(state.group[state.kind == KIND_BULGE])
    ]
    pos -= np.mean(centres, axis=0)
    print(f"t = {sim.t:.1f}")
    return pos, state.color, state.luminosity, state.kind


def render(pos, color, lum, kind, scene: Scene, size: tuple[int, int], look: dict, tuning: dict):
    from vispy import app
    from vispy import scene as vscene

    from viz.galaxy_canvas import GalaxyCanvas

    canvas = GalaxyCanvas(size=size, show=True, title="snapshot (closes by itself)")
    canvas.view.camera = vscene.cameras.TurntableCamera(
        fov=FOV,
        distance=scene.distance,
        elevation=scene.elevation,
        azimuth=scene.azimuth,
        center=scene.center,
    )
    for name, value in look.items():
        setattr(canvas.look, name, value)
    for name, value in tuning.items():
        if not hasattr(canvas.tuning, name):
            raise SystemExit(f"unknown tuning value: {name}")
        setattr(canvas.tuning, name, value)
    canvas.set_particles(color, lum, kind)
    canvas.set_positions(pos)
    canvas.update_crowding(pos)
    app.process_events()
    image = canvas.grab()
    canvas.close()
    return image


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--scene", choices=sorted(SCENES), required=True)
    p.add_argument("-n", "--n-particles", type=int, default=65536)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--orbits", type=float, default=None, help="Override the scene's run length.")
    p.add_argument("--after", type=float, default=None, help="Override the time after a passage.")
    p.add_argument("--size", type=int, nargs=2, default=(1200, 800), metavar=("W", "H"))
    p.add_argument("--distance", type=float, default=None, help="Override the camera distance.")
    p.add_argument("--exposure", type=float, default=1.0)
    p.add_argument("--bloom", type=float, default=0.6)
    p.add_argument("--dust", type=float, default=1.0)
    p.add_argument("--style", choices=("photo", "crisp"), default="photo")
    p.add_argument("--no-background", action="store_true")
    p.add_argument("--dark-matter", action="store_true")
    p.add_argument(
        "--tune", nargs="*", default=[], metavar="NAME=VALUE", help="RenderTuning overrides."
    )
    p.add_argument("--out", type=Path, default=None)
    p.add_argument("--dump", type=Path, default=None, help="Also save the particle state (.npz).")
    p.add_argument("--load", type=Path, default=None, help="Draw this saved state (.npz).")
    args = p.parse_args()

    prefer_discrete_gpu()
    import imageio.v3 as iio

    scene = SCENES[args.scene]
    for name in ("distance", "orbits", "after"):
        if getattr(args, name) is not None:
            scene = replace(scene, **{name: getattr(args, name)})
    if args.load is not None:
        saved = np.load(args.load)
        pos, color, lum, kind = (saved[k] for k in ("pos", "color", "lum", "kind"))
    else:
        pos, color, lum, kind = build_and_run(scene, args.n_particles, args.seed)
    if args.dump is not None:
        args.dump.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(args.dump, pos=pos, color=color, lum=lum, kind=kind)
    look = {
        "exposure": args.exposure,
        "bloom": args.bloom,
        "dust": args.dust,
        "style": args.style,
        "background": not args.no_background,
        "show_dark_matter": args.dark_matter,
    }
    tuning = {name: float(value) for name, value in (item.split("=", 1) for item in args.tune)}
    image = render(pos, color, lum, kind, scene, tuple(args.size), look, tuning)
    out = args.out or data_dir() / "snapshots" / f"{args.scene}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    iio.imwrite(out, image)
    print(out)


if __name__ == "__main__":
    main()
