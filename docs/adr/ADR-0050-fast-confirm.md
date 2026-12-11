# ADR-0050 · Confirm: a steady laminar conjugate solve on Fast mode's own cells

**Status:** proposed · 2026-12-05 · (ADR-0047 Fast mode; ADR-0013 the front end calls commands; CLAUDE.md §1 rules 2 and 3)

## Context

Fast mode (ADR-0047) previews a case by lattice Boltzmann on a uniform grid of cubic cells in seconds,
but it is a preview: it is weakly compressible, its pressure drop carries the lattice's own errors, and
its steady state is only settled. The owner asked for a check that runs after the preview, on the same
cells, and converges. The owner had written exactly such a solver for another project: a steady,
laminar, conjugate finite-volume solver on a masked Cartesian grid with a sparse direct solve on the
GPU (cuDSS). The owner confirmed on 2026-12-04 that the code is theirs to use in Stokes.

Measured before the port (2026-12-05, RTX 4000 Ada, square duct 0.3 mm by 6 mm, Re 60): the pressure
gradient is second order in the cell, -5.4 % at 8 cells across, -2.5 % at 12 and -0.6 % at 24 against the
exact series, and heat in equals heat out to round-off. 132 k unknowns took 14 s on the GPU and 132 s on
the CPU (SciPy's SuperLU); 1.08 M unknowns took 88 s on the GPU.

## Decision

1. **Confirm solves the preview's own cells.** It takes the grid and the cell flags of Fast mode's last
   classification (each cell's zone, fluid or solid, and the port it touches), the case's ports,
   materials and thermal walls, and nothing else. It is not a second mesher: the staircase is the
   preview's, so a difference between the two is the methods', not the geometry's.
2. **The physics: steady, laminar, constant properties, conjugate.** Staggered finite volumes, pressure
   in the cells and normal velocity on the faces, first-order upwind convection, Picard iteration with
   one linear system for every velocity and pressure; then one linear system for every fluid and solid
   cell's temperature. A port is the lattice's faces that lean towards its outward normal (cosine 0.5 or
   more) on the cells that touch it: an inlet holds its flow (its speed times its area, spread evenly
   over those faces) and temperature, an outlet its pressure. Thermal walls and each zone's outside
   faces hold their temperature or heat flux; every other face is a no-slip adiabatic wall. A fluid
   pocket no port reaches does not flow but conducts. A 2D case's one cell of depth has no faces and no
   shear across the plane. A case set to a turbulence model is solved laminar and says so.
3. **Its figures are the Streams table's** (`flow`, `flow_out`, `mass_flow`, `dp`, `t_in`, `t_out`,
   `heat`, as `stokes.fast.zones.streams` has them), with each body's hottest and coldest cell and, for
   each figure both have, the preview's difference as a share of Confirm's.
4. **It runs in its own process** (`stokes/fast/confirm_solver.py`, NumPy and SciPy only, plus CuPy and
   nvmath-python on the GPU), started with an argv list and a minimal environment, reading and writing
   `.npz` arrays with `allow_pickle=False`, one JSON progress line per step. The server's thread waits on
   it; a cancel or a new preview kills it; an hour stops it.
5. **The GPU solve is the user's own install, never a Stokes dependency.** cuDSS comes under NVIDIA's
   own licence, which is not on the allow-list, so Stokes neither ships nor imports it: the user names a
   Python that has CuPy, nvmath-python and cuDSS in `STOKES_CONFIRM_GPU_PYTHON`, as REFPROP is the
   user's own. Without it the CPU solves with SciPy, up to 150,000 unknowns (about three minutes);
   larger lattices are refused with the reason, and the GPU takes up to 1.2 million: on a 20 GB card
   2.65 million unknowns (a 663 k-cell lattice) filled the memory with the LU's fill-in and had not
   finished after 20 minutes, while 1.08 million took 88 s.
6. **API:** `fast.confirm` (`backend`: `auto`, `gpu` or `cpu`; `cancel`) starts it on the running
   preview; `fast.confirm` events carry each step and the result; `fast.status` keeps the last result
   under `confirm` until a new preview starts. Like the preview, it changes nothing in the model and
   writes no run.
7. **In the app:** a Confirm button beside Stop while the preview runs (Stop Confirm while it solves), a
   line saying how it is going or went, and a table of the preview's and Confirm's figures with the
   difference.

## Addendum (2026-12-05): set up and chosen in the app

The GPU Python is a setting, not only an environment variable: Settings > Compute has a field that runs
`compute.set_confirm_python`, which imports CuPy and nvmath in that Python (from an empty folder, without
`-I`, as the solve runs it) and stores it in the user layer (`preferences.compute.confirm_gpu_python`) only
when that works; the refusal's last line is shown under the field. `STOKES_CONFIRM_GPU_PYTHON` still wins
when set. `fast.check` carries `confirm: {gpu, cpu_max, gpu_max}`, asked fresh, and the Fast panel has a
Confirm-on choice (Auto, GPU, CPU) beside the button, the GPU offered once it is set up.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Confirm with the case's own engine (OpenFOAM) | Minutes of meshing and solving on another discretisation: it checks the case, not the preview. That is the Run stage's job and stays. |
| Run the lattice longer or finer | The same method's errors. A different method on the same cells is what tells the method's error from the geometry's. |
| Ship cuDSS or CuPy as an extra | cuDSS is not on the allow-list (rule 2); asking the user for their own Python keeps it out of the package as REFPROP is. |
| An iterative solver (CG, AMG) instead of a direct LU | The coupled velocity-pressure system is a saddle point; the direct solve converges every Picard step without tuning, and measured fast enough on the GPU. |
| Solve in the server's process | SciPy's LU holds the GIL for minutes, and a GPU fault would take the server with it. |

## Consequences

- The preview's pressure drop can be checked in seconds on the GPU: on a 60 mm laminar duct (Re 50,
  fidelity 1, 325 k unknowns) the preview read 0.1024 Pa and Confirm 0.0960 Pa (+6.7 %), with the fully
  developed value plus a typical entrance loss at 0.098 to 0.102 Pa; Confirm took 19 s.
- On a cube with a plug inlet over its whole face, the two differ by 86 % (0.091 against 0.049 Pa): there
  the pressure drop is the size of the dynamic pressure and depends on where each method reads the
  pressure next to the ports. A difference of that kind is a reason to look closer, not a verdict.
- Not done: turbulence, temperature-dependent properties, buoyancy, a field picture of Confirm's
  solution (only its figures are shown), the solution kept for Results.
- The layering gate (`tools/check_forbidden_imports.py`) lets `stokes.fast.confirm` and
  `stokes.fast.confirm_solver`, and no other module of `stokes.fast`, import SciPy, lazily inside functions. So does
  `tests/test_explore_imports.py`; importing `stokes.api` and these modules still loads no SciPy.
- `pyproject.toml` lets mypy skip CuPy, nvmath and the nvidia wheels' missing stubs, and lets the solver
  module keep matrix notation (`A`, `L`, `R`) against the naming rules.
