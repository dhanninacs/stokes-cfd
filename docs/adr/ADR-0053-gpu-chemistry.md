# ADR-0053 · The species engine's chemistry on the GPU

**Status:** proposed, experimental: the flame it reaches differs from `seulex`'s, cause open (below) · 2026-12-06 · (ADR-0052 species and combustion; ADR-0051 the GPU pressure; ADR-0049
coupled.gpu; ADR-0025 native Windows; ADR-0024 §1.8 the dictionary lint)

## Context

The species engine (ADR-0052) runs OpenFOAM's `multicomponentFluid` with the `standard` chemistry
model: every cell's reactions are integrated by `seulex`, one cell after another, every time step.
On the hydrogen counter-flow benchmark (10,000 cells, h2o2: 10 species, 29 reactions) that loop is
the larger part of a step on one core, and the AmgX pressure (ADR-0051) cannot help it: on a mesh
this small the GPU pressure was slower than GAMG.

Each cell's chemistry is independent of every other cell's in a step, which is what a GPU is for.
OpenFOAM's chemistry models are selected at run time (`chemistryProperties`' `type`) and may come from
a library, so a GPU model needs no change to OpenFOAM.

## Decision

1. **A GPU chemistry model in coupledSimpleFoam** (`src/gpuChemistry`, branch `feat/gpu-chemistry`), in
   two parts, built as FoamWin builds AmgX:
   - `gpuchem.dll` (CUDA, nvcc and MSVC, a plain C interface): every cell is an adiabatic
     constant-pressure reactor in (Y, T), integrated over its own step in double precision, one cell
     per GPU thread, by OpenFOAM's Rodas34 (the default since the same night; the L-stable pair of
     Shampine and Reichelt, ode23s, stays behind a flag) with error control and an analytic Jacobian (species columns exact, temperature by one difference). The
     rates follow OpenFOAM's rules (concentrations floored at zero, reverse rates by Kc at pStd).
     It links the C and CUDA runtimes statically: it needs the NVIDIA driver, not CUDA_PATH. A launch
     advances each cell at most a bounded number of steps and is repeated, so no launch nears the
     two-second display-driver timeout of Windows.
   - `libgpuChemistry.dll` (MinGW, `wmake libso` against FoamWin): `chemistryModels::gpu<Thermo>`,
     the standard model with its cell loop replaced by one call. **It reads the mechanism from the
     model's own reactions and species thermo**, so the GPU integrates exactly what `seulex` would
     (Arrhenius, third-body, Lindemann and Troe fall-off, reversible, irreversible or with an explicit
     reverse rate; JANAF thermo; up to 63 species; anything else stops the run at start naming the
     reaction). It takes the `ode` dictionary's `absTol` and `relTol`. Reduction and tabulation are not
     applied.
   Both install into FoamWin's `bin/amgx`.
2. **A `chemistry_solver` setting** on the species engine (`cpu`, the default, or `gpu`). `gpu` writes
   `type gpu;` in `constant/chemistryProperties` and nothing else changes. Unset or with reactions off,
   the case is written byte for byte as before and the setting is out of the run basis.
3. **The agent loads the library; the case never does.** As for AmgX (ADR-0051 decision 3): when a
   serial `foamRun` step's `constant/chemistryProperties` names `type gpu;`, the agent adds
   `libgpuChemistry.dll` to the `-libs` it adds itself (with `libamgxSolvers.dll` when the pressure is
   on AmgX too). The tool is offered when `bin/amgx` holds both DLLs.
4. **One process.** `-libs` does not survive mpiexec's command line on Windows (ADR-0051), so the writer
   refuses `cores` above 1 with `gpu` and the agent refuses a parallel step that asks for it. Several
   ranks could share one GPU; loading the library for them is the open part.

## Measured (2026-12-06, RTX 4000 Ada, FoamWin win.12, h2o2)

Against Cantera (`src/gpuChemistry/gpuchem/check.py`): the rates of change agree to 1.2e-9 relative;
4,096 random reactors (950-2400 K, equivalence ratio 0.3-3) over 1e-4 s at relTol 1e-6 end within
0.09 K and 1.6e-5 in mass fraction of Cantera's; the analytic Jacobian matches central differences
to 4e-7 of each row's scale.

The counter-flow flame's first 2 ms (ignition, 123 steps, one process):

| Run | Wall | Chemistry |
|---|---|---|
| seulex, GAMG pressure | 85.7 s | about 81 s |
| **GPU chemistry, GAMG pressure** | **13.7 s** | 4.4 s |
| seulex, AmgX pressure | 132 s | |
| GPU chemistry, AmgX pressure | 63.7 s | 4.4 s |

Against `seulex` at relTol 1e-5 as the reference, the GPU chemistry at relTol 1e-4 ends within 3.9 K
everywhere (0.16 % of the range) and every species within 0.03 % of its range. At the engine's
relTol 0.1 both `seulex` and the GPU miss the reference by the same amount (about 600 K where the
ignition front is, which is the front's position): the tolerance, not the integrator.

The AmgX rows also show what the mesh check fix below found: each step ran eight AmgX solves on a
mesh that needed four.

## Measured to 0.5 s: the flame is wrong (2026-12-06, the same evening)

Run to 0.5 s (fully developed), the GPU chemistry ends with a different flame from `seulex`'s: about
7 mm nearer the fuel inlet, with 27 % less hydrogen in the domain. `seulex` at relTol 0.1 (one and eight
processes) and at relTol 1e-4 all agree (the flame within 291 K, the hydrogen within 0.3 %), so theirs
is the flame. The GPU at relTol 1e-4 is further off than at 0.1.

What was ruled out, each against Cantera or OpenFOAM itself: the integrator on 10,000 flame states
(hydrogen conserved to 1e-14), the mechanism the library reads (OpenFOAM's converted h2o2 equals
Cantera's), the rate handed back (`rho0 (Y - Y0)/dt`, the standard model's own formula), and
`chemFoam` single reactors on the cells concerned (standard, gpu and Cantera within 0.002 K).

What it was thought to be, and is not: the flame is anchored by a small edge flame where air flows back
through the outlet beside the fuel inlet; `gpuCompare` (the model's switch that runs the standard model
beside it each step) showed the GPU's O2 rate there 100-220 % off `seulex`'s at relTol 0.1, so ode23s's
error control was blamed. Disproved the next night (below).

## Rodas34 on the GPU, and the cause is not the integrator (2026-12-07)

`gpuchem.dll` now integrates with OpenFOAM's Rodas34 (its coefficients and its step control; ode23s
behind bit 2 of the call's flags). On every cell of the 0.3 s flame over one flow step, against the same
cells integrated at relTol 1e-10:

| Integrator, relTol | Worst rate error (of the cell's largest) | Median |
|---|---|---|
| ode23s, 0.1 | 2.8e-2 | 4.6e-5 |
| **Rodas34, 0.1** | **1.9e-3** | **2.0e-6** |
| Rodas34, 1e-4 | 3.6e-4 | 1.6e-6 |

At the same cost, and Cantera's 4,096 reactors at relTol 1e-6 now end within 8e-4 K (ode23s 0.09 K) at
273 us a cell. Started from `seulex`'s steady flame at 0.3 s, Rodas34 at relTol 0.1 holds it: hydrogen
222.4 to 220.4 by 0.35 s, levelling off (ode23s at 0.1: 178.8), at 235 s per 0.05 s of flow on one
process (`seulex` on eight cores: about 370 s).

**From a cold start it still reaches the wrong flame** (hydrogen 145.6 at 0.5 s against 222.5; 1,556 s
to 0.5 s against `seulex`'s 3,662 s on eight cores). The runs that settle it, 0 to 0.03 s:

| Run | Hydrogen at 5 ms | at 10 ms | at 30 ms |
|---|---|---|---|
| `seulex` relTol 0.1, eight processes | 69.56 | 103.84 | 177.0 |
| `seulex` relTol 1e-6, eight processes | 69.56 | 103.83 | 177.1 |
| Rodas34 relTol 0.1 | 69.06 | 100.44 | 169.1 |
| Rodas34 relTol 1e-6 | 69.10 | 100.48 | 180.8 |
| ode23s relTol 0.1 | | 100.3 | 166.7 |

Each model's runs agree with each other whatever the tolerance, and the two models part within the
first 5 ms (mean 24 K apart then, 70 K at 10 ms). Yet with `gpuCompare` at relTol 1e-9, the two give the
same rates to 1e-6 per step over the first 0.1 ms and to 5e-3 at 5 ms, the summed heat release to 1e-6;
the flow time steps of the runs are the same; no cell hits maxSteps; and a run that calls the standard
model first each step and keeps the GPU's rates follows the GPU's path exactly. The 100-220 % in-flow
differences at relTol 0.1 are `seulex`'s own error there: Rodas34 at 0.1 is within 2e-3 of the tight
solution on those very states.

**So the cause is open, and it is not integration accuracy.** Something differs systematically between
the two models' runs in the ignition's first milliseconds that a per-step comparison of rates on the same
state does not show. Next: write both tight runs every 0.1 ms over the first 5 ms to find the first
step and the cells where they part, then compare everything the solver reads from the chemistry model
there, not only the rates.

**So the setting stays experimental and is not the default.**

## Also decided: no non-orthogonal corrector on an orthogonal mesh

The fluid writer wrote `nNonOrthogonalCorrectors 1` on every mesh not flagged non-orthogonal, including
a 0-degree blockMesh, where it only repeats every pressure solve. `SolveSnapshot.orthogonal` is true
when checkMesh measured the max non-orthogonality below 5 degrees (unknown is not orthogonal); the
writer then writes 0. Off, the case and its basis are unchanged.

## Consequences

- A species run with reactions can integrate its chemistry on an NVIDIA GPU, from one setting, about
  six times faster end to end on the ignition, with the same mechanism. **Its flame is not yet
  `seulex`'s**: from a cold start the counter-flow flame settles elsewhere, for a cause still open
  (above).
- FoamWin's `bin/amgx` grows two files built from coupledSimpleFoam; FoamWin's build script does not
  build them yet (`build-coupled.sh` builds AmgX's; the GPU chemistry is built by hand as its README
  says).
- Linux has no build yet: the agent says the setting is for native Windows with FoamWin.

## Not done

- The cause of the different flame from a cold start (above); until it is found the setting is
  experimental.
- Several ranks on one GPU (the library's loading through MPI).
- A Linux build (`libgpuChemistry.so` and `libgpuchem.so`).
- Faster kernels: one cell per thread is limited by double-precision throughput on a workstation
  card (FP64 at 1/64 of FP32); a warp per cell for large mechanisms (GRI-Mech) is the next measure.
