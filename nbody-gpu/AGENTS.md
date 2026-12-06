# nbody-gpu

GPU-accelerated N-body simulation with real-time 3D visualization.

## Stack

- Python 3.12+ / uv
- CuPy + RawKernel (custom CUDA C kernels)
- VisPy + PyQt6 (real-time 3D viz)
- WSL2 + RTX 5080 (Blackwell, sm_120) + WSLg

## Layout

```
src/nbody/
  forces.py            # CuPy RawKernel: tile-based O(N^2) (production)
  forces_bh.py         # Barnes-Hut traversal on LBVH (works, but slower than O(N^2) on this GPU)
  integrator.py        # leapfrog (kick-drift-kick)
  initial_conditions.py# Plummer sphere, two-body circular, uniform sphere
  simulation.py        # Simulation class (device state, group mass scales, damping, reverse)
  profiles.py          # Hernquist and exponential-disk formulas and samplers
  galaxy.py            # equilibrium disk + bulge + halo galaxy (after Hernquist 1993)
  appearance.py        # per-star colour and luminosity
  density.py           # local crowding on a grid (appearance only)
  presets.py           # the five starting arrangements
  octree/
    morton.py          # 30-bit Morton codes + Z-order sort
    lbvh.py            # Karras 2012 parallel radix tree
    multipole.py       # bottom-up mass / COM / BBox propagation
src/viz/
  renderer.py          # (legacy demo) VisPy SceneCanvas + Markers
  app.py               # (legacy demo) sim <-> render loop
  session.py           # play session: pause, rebuild, slider values (no window toolkit)
  params.py            # slider ranges and mappings (no window toolkit)
  galaxy_visual.py     # coloured additive point sprites
  photo_math.py        # reference formulas of the pipeline (NumPy)
  postprocess.py       # HDR, dust extinction, bloom, tone mapping
  galaxy_canvas.py     # 3D view fed with arrays
  play_canvas.py       # 3D view driven by a Session
  camera.py            # orbit / fly camera rig
  panel.py, window.py  # Qt control panel, window, keys, frame loop
  gl_env.py, paths.py  # NVIDIA-on-WSLg GL setup; output locations
scripts/
  check_env.py         # CUDA / CuPy / VisPy sanity
  play.py              # galaxy playground entry
  snapshot.py          # save fixed scenes as PNG
  measure_fps.py       # frame time breakdown (--play measures the real window)
  run_demo.py          # legacy demo entry
  bench.py             # direct vs BH benchmark
tests/                 # the original 21 tests plus galaxy, presets, session, pipeline, window
docs/STATUS.md         # progress, measurements, gate records, manual checklist
```

## Testing notes

- Tests that open a window (pipeline pixels, panel, keys) are marked `gui` and
  run only with `NBODY_GUI_TESTS=1`. Call `viz.gl_env.prefer_discrete_gpu()`
  before importing vispy, or WSLg draws with the CPU.
- In a git worktree the shared `.venv` still points at the main checkout's
  `src`; prefix commands with `PYTHONPATH=<worktree>/nbody-gpu/src`.
- Generated pictures and measurements go to `$NBODY_DATA_DIR`, by default
  `<repository root>/_data/nbody-gpu/` (outside Git).
- `vispy` gotchas met here: `FrameBuffer.read()` does not bind the buffer;
  an `app.Timer` not kept in a variable never fires; closing a canvas that is
  embedded in a Qt window as well as the window crashes; Qt consumes Tab
  before vispy sees it; a canvas already has an `fps` attribute.
- After each draw the Qt backend rewrites the window's alpha with the current
  clear colour. A draw handler that replaces the scene draw must leave the
  clear colour opaque, or the view is invisible on Wayland (WSLg). Check what
  is on screen with `canvas.native.grabFramebuffer()`, alpha included — reading
  the GL buffer inside the draw handler does not show this.

## Performance notes (RTX 5080, May 2026)

| N       | direct O(N²) | BH (θ=0.5) | winner |
|---------|--------------|------------|--------|
| 4096    | 0.08 ms      | 0.74 ms    | direct |
| 65536   | 3.4 ms       | 24 ms      | direct |
| 262144  | (slow)       | 387 ms     | BH (direct impractical) |
| 1048576 | (impractical)| 49 s       | BH (only choice) |

The naive BH (independent per-particle stack DFS) loses to the tile-based
O(N²) kernel under ~10⁵ particles on this GPU because (a) tree rebuild every
step, (b) warp divergence in traversal, (c) uncoalesced node-com loads.
Crossover only happens at very large N. Future optimisations (warp-coop
traversal, tree reuse across steps) would shift this.

## Run

This project is a member of the uv workspace at `~/projects/`. Install once
from the workspace root; the shared `.venv` covers `nbody-gpu` along with
the other members.

```bash
cd ~/projects && make install    # = uv sync --all-packages (only needed once)

# From inside nbody-gpu/ or any subdir (workspace .venv is auto-discovered):
uv run --no-sync python scripts/check_env.py
uv run --no-sync python scripts/run_demo.py
uv run --no-sync pytest
```

## Conventions

- GPU state: device arrays held in `Simulation` (positions, velocities, masses).
- Units: G=1, dimensionless. Plummer scale a=1, total mass M=1.
- Softening: ε added in r² to avoid singularity.
- Integrator: leapfrog (symplectic, energy-stable for circular orbits).
- Default production kernel: `forces.compute_acceleration` (direct). BH path
  (`forces_bh.compute_acceleration_bh`) is correct but not yet competitive.

## Algorithm Implementation Protocol

For any non-trivial algorithm (force kernels, tree builds, integrators, etc.):

1. **Reference first** — find a known-correct version (paper, OSS, textbook) and match
   its structure before introducing optimizations.
2. **Small known cases** — test against analytically solvable setups (e.g., two-body
   circular orbit, Kepler period) before scaling to large N.
3. **Property tests** — verify invariants that must hold (energy/momentum conservation,
   leapfrog time-reversibility, Morton-code ordering).
4. **Differential testing** — if multiple implementations exist (direct O(N²) vs Barnes-Hut,
   CPU vs GPU), they must agree on shared inputs. Catch divergence early; don't stack
   features on an unvalidated base.
5. **Optimization comes last** — only after correctness is proven. Premature GPU/SIMD/
   parallelization hides bugs.
