"""Measure where a frame's time goes. Opens a window and exits by itself.

Prints one JSON line with the mean milliseconds per frame spent in each stage:

    step_ms    advancing the simulation (GPU work, synchronised before timing)
    copy_ms    copying positions and speeds from the GPU to host memory
    upload_ms  handing the host arrays to the renderer
    frame_ms   interval between consecutive timer ticks
    draw_ms    time inside one paint of the window, with the GL queue flushed
    draw_interval_ms  interval between consecutive paints (the rate the eye sees)
    draws_per_tick    paints divided by timer ticks (below 1 means ticks outrun paints)

With --play the real play window is measured instead (one JSON line):

    work_ms    time inside one frame of the play loop (simulation, uploads, crowding)
    draw_ms    time inside one paint through the photographic pipeline
    fps        paints per second as the eye sees them
    steps      mean steps actually taken per frame (below the setting = budget cut in)
"""

from __future__ import annotations

import argparse
import json
import time

import cupy as cp
import numpy as np

from nbody import Simulation, plummer_sphere

WARMUP_FRAMES = 20


def _sync() -> None:
    cp.cuda.Stream.null.synchronize()


def _report(
    n: int, steps_per_frame: int, samples: dict[str, list[float]], ticks: int | None = None
) -> None:
    out: dict[str, float | int] = {"n": n, "steps_per_frame": steps_per_frame}
    for key, values in samples.items():
        out[key] = round(1e3 * float(np.mean(values)), 3) if values else 0.0
    # The rate the eye sees is the paint rate; without a window it is the loop rate.
    interval = out.get("draw_interval_ms") or out.get("frame_ms", 0.0)
    out["fps"] = round(1e3 / interval, 1) if interval else 0.0
    if ticks is not None:
        out["draws_per_tick"] = round(len(samples["draw_ms"]) / ticks, 3)
    print(json.dumps(out))


def measure_without_window(sim: Simulation, steps_per_frame: int, frames: int) -> None:
    samples: dict[str, list[float]] = {
        "step_ms": [],
        "copy_ms": [],
        "upload_ms": [],
        "frame_ms": [],
    }
    last = None
    for i in range(frames + WARMUP_FRAMES):
        t0 = time.perf_counter()
        sim.step(steps_per_frame)
        _sync()
        t1 = time.perf_counter()
        cp.asnumpy(sim.pos)
        cp.asnumpy(cp.linalg.norm(sim.vel, axis=1))
        t2 = time.perf_counter()
        if i >= WARMUP_FRAMES:
            samples["step_ms"].append(t1 - t0)
            samples["copy_ms"].append(t2 - t1)
            if last is not None:
                samples["frame_ms"].append(t2 - last)
        last = t2
    _report(sim.n, steps_per_frame, samples)


def measure_with_window(sim: Simulation, steps_per_frame: int, frames: int) -> None:
    from vispy import app

    from viz.renderer import NBodyCanvas

    samples: dict[str, list[float]] = {
        "step_ms": [],
        "copy_ms": [],
        "upload_ms": [],
        "frame_ms": [],
        "draw_ms": [],
        "draw_interval_ms": [],
    }
    draw_state: dict[str, float | None] = {"start": None, "last": None}

    def before_draw(event) -> None:
        draw_state["start"] = time.perf_counter()

    def after_draw(event) -> None:
        canvas.canvas.context.finish()
        now = time.perf_counter()
        if canvas._count >= WARMUP_FRAMES:
            samples["draw_ms"].append(now - draw_state["start"])
            if draw_state["last"] is not None:
                samples["draw_interval_ms"].append(now - draw_state["last"])
        draw_state["last"] = now

    class TimedCanvas(NBodyCanvas):
        _count = 0
        _last_tick: float | None = None

        def _update_particles(self) -> None:
            t0 = time.perf_counter()
            pos_h = cp.asnumpy(self.pos_view())
            speed = cp.asnumpy(cp.linalg.norm(self.vel_view(), axis=1))
            t1 = time.perf_counter()
            if not self._speed_range_locked:
                self.stars.set_speed_range(
                    float(np.percentile(speed, 5)), float(np.percentile(speed, 99)) + 1e-6
                )
                self._speed_range_locked = True
            self.stars.set_data(pos_h, speed)
            t2 = time.perf_counter()
            if self._count >= WARMUP_FRAMES:
                samples["copy_ms"].append(t1 - t0)
                samples["upload_ms"].append(t2 - t1)

        def _on_timer(self, event) -> None:
            now = time.perf_counter()
            if self._count >= WARMUP_FRAMES and self._last_tick is not None:
                samples["frame_ms"].append(now - self._last_tick)
            self._last_tick = now
            t0 = time.perf_counter()
            self.step_fn(self.steps_per_frame)
            _sync()
            if self._count >= WARMUP_FRAMES:
                samples["step_ms"].append(time.perf_counter() - t0)
            self._update_particles()
            self.canvas.update()  # request a paint every tick
            self._count += 1
            if self._count >= frames + WARMUP_FRAMES:
                self._timer.stop()
                self.canvas.close()
                app.quit()

    canvas = TimedCanvas(
        step_fn=sim.step,
        pos_view=lambda: sim.pos,
        vel_view=lambda: sim.vel,
        energy_fn=None,
        n_particles=sim.n,
        steps_per_frame=steps_per_frame,
        point_size=3.0,
        title=f"measure_fps N={sim.n} (closes by itself)",
    )
    canvas.canvas.events.draw.connect(before_draw, position="first")
    canvas.canvas.events.draw.connect(after_draw, position="last")
    canvas.run()
    _report(sim.n, steps_per_frame, samples, ticks=frames)


def measure_play(
    preset: str, n: int, steps_per_frame: int | None, frames: int, inside: bool
) -> None:
    """Run the play window from the real event loop and time its frames and paints."""
    from vispy import app

    app.use_app("pyqt6")
    app.create()
    from PyQt6.QtWidgets import QApplication

    from viz.camera import arcball_quaternion
    from viz.session import Session
    from viz.window import PlayWindow

    session = Session(preset, n)
    if steps_per_frame is not None:
        session.set_param("steps_per_frame", steps_per_frame)
    window = PlayWindow(session, max_frames=frames + WARMUP_FRAMES)
    canvas = window.canvas
    if inside:  # in the disk, looking across the plane towards the core: the most overdraw
        canvas.rig.orbit.center = (1.6, 0.0, 0.04)
        canvas.rig.orbit.distance = 0.8
        canvas.rig.orbit._quaternion = arcball_quaternion((-1.0, 0.15, -0.08), (0.0, 0.0, 1.0))
        canvas.rig.orbit.view_changed()
    samples: dict[str, list[float]] = {"work_ms": [], "draw_ms": [], "draw_interval_ms": []}
    steps: list[int] = []
    state: dict[str, float | None] = {"start": None, "last": None}

    def before_draw(event) -> None:
        state["start"] = time.perf_counter()

    def after_draw(event) -> None:
        canvas.context.finish()
        now = time.perf_counter()
        if window.frames_done > WARMUP_FRAMES:
            samples["draw_ms"].append(now - state["start"])
            if state["last"] is not None:
                samples["draw_interval_ms"].append(now - state["last"])
        state["last"] = now

    plain_frame = canvas.frame

    def timed_frame() -> None:
        t0 = time.perf_counter()
        plain_frame()
        _sync()
        if window.frames_done >= WARMUP_FRAMES:
            samples["work_ms"].append(time.perf_counter() - t0)
            steps.append(session.last_steps)

    canvas.unfreeze()
    canvas.frame = timed_frame
    canvas.freeze()
    canvas.events.draw.connect(before_draw, position="first")
    canvas.events.draw.connect(after_draw, position="last")
    window.show()
    window.start()
    QApplication.instance().exec()
    out: dict[str, float | int | str] = {
        "preset": preset,
        "n": n,
        "steps_per_frame": session.steps_per_frame,
        "view": "inside" if inside else "default",
        "size": list(canvas.physical_size),
    }
    for key, values in samples.items():
        out[key] = round(1e3 * float(np.mean(values)), 2) if values else 0.0
    out["fps"] = round(1e3 / out["draw_interval_ms"], 1) if out["draw_interval_ms"] else 0.0
    out["steps"] = round(float(np.mean(steps)), 2) if steps else 0.0
    print(json.dumps(out, ensure_ascii=False))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("-n", "--n-particles", type=int, default=16384)
    p.add_argument("--steps-per-frame", type=int, default=None)
    p.add_argument("--frames", type=int, default=300)
    p.add_argument("--no-draw", action="store_true", help="Do not open a window.")
    p.add_argument(
        "--software",
        action="store_true",
        help="Leave the OpenGL driver alone (software rendering under WSL2).",
    )
    p.add_argument("--play", action="store_true", help="Measure the real play window.")
    p.add_argument("--preset", default="collision", help="With --play: which preset.")
    p.add_argument(
        "--scene", choices=["default", "inside"], default="default", help="With --play: the view."
    )
    args = p.parse_args()

    if args.play:
        from viz.gl_env import prefer_discrete_gpu

        prefer_discrete_gpu()
        steps = args.steps_per_frame  # None keeps the preset's own setting
        measure_play(args.preset, args.n_particles, steps, args.frames, args.scene == "inside")
        return

    if args.steps_per_frame is None:
        args.steps_per_frame = 1
    pos, vel, mass = plummer_sphere(n=args.n_particles, seed=0)
    sim = Simulation.from_host(pos, vel, mass, dt=1e-3, eps=2e-2)
    if not args.no_draw and not args.software:
        from viz.gl_env import prefer_discrete_gpu

        prefer_discrete_gpu()
    if args.no_draw:
        measure_without_window(sim, args.steps_per_frame, args.frames)
    else:
        measure_with_window(sim, args.steps_per_frame, args.frames)


if __name__ == "__main__":
    main()
