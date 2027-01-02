# ADR-0054 · gpuSimpleFoam as the `gpu.simple` engine

**Status:** proposed · 2026-12-11 · (ADR-0025, ADR-0044, ADR-0049, ADR-0051)

## Context

FoamWin v14.0.0-win.13 and later ship gpuSimpleFoam (`bin/amgx/gpuSimpleFoam.exe` beside `gpuSimple.dll`;
github.com/dhanninacs/gpuSimpleFoam): OpenFOAM's steady incompressible SIMPLE iteration with momentum, pressure,
turbulence and the corrections all on one NVIDIA GPU. It reads an ordinary `incompressibleFluid` case, refuses what
it cannot do (its README's support matrix), and FoamWin's `scripts/check-gpu.ps1` holds it to `foamRun`'s answer
(1.5e-12 laminar, 2.6e-10 kEpsilon, each with a control that must fail). FoamWin measured it at 12-23x `foamRun`
on 10 cores at 0.6-1M cells (`docs/benchmarks/win16-rtx4000ada.md` in foamWin). Win.17 adds gpuAMG, its own
pressure solver (`gpuAMG yes;` in the `p` dictionary), 1.5-4x faster than AmgX's.

## Decision

1. A new engine `gpu.simple`, labelled "gpuSimpleFoam · Incompressible on the GPU (NVIDIA)", built from the
   incompressible writer (`stokes/compile/of14/__init__.py`); only `stokes/compile/of14/gpu_simple.py` knows its
   differences.
2. It writes what gpuSimpleFoam reads and nothing it would refuse: `consistent no` (it refuses SIMPLEC); explicit
   relaxation, pressure 0.3 and equations 0.7 unless the user's `relax_*` set them (ADR-0045); a pressure outlet's
   velocity is `inletOutlet` (it has no `pressureInletOutletVelocity`).
3. It is refused at compile time, with "choose the OpenFOAM 14 incompressible engine", for: transient runs, more
   than one core, energy, turbulence other than laminar, kEpsilon or realizableKE, patch kinds other than velocity
   inlet, pressure outlet, wall, slip wall and symmetry, normal-speed inlets and profile boundary conditions.
4. `pressure_solver` chooses its pressure solver: `gpu_amg` writes `gpuAMG yes;`, anything else `gpuAMG no;`, AmgX
   (it has no CPU pressure). The `no` is written since 2026-12-23: the program's own default is AmgX in FoamWin up
   to win.21 and may be gpuAMG in later builds. The Run card offers only the two GPU choices for it, and choosing the engine sets one core.
5. The agent finds it as the tool `gpuSimpleFoam`: FoamWin's `bin/amgx/gpuSimpleFoam.exe` when `gpuSimple.dll` is
   beside it and the CUDA 12 runtime is found (as for `coupled.gpu`), or `gpuSimpleFoam` on the Linux PATH. It takes
   no argument (`flags.py`) and runs the `controlDict` functions itself, so it is parsed as `foamRun` and executed by
   `FoamRunExecutor`. It is steady only (`STEADY_ONLY_ENGINES`).

## Alternatives considered

| Alternative | Why not |
|---|---|
| A `pressure_solver`-style switch on the incompressible engine | gpuSimpleFoam is a different program with a smaller support set; the engine list is where Stokes says which program runs and what it cannot do. |
| Write `consistent yes` and let it refuse | The user would see a solver error for a setting they never chose. |
| Allow several cores | gpuSimpleFoam is one process on one GPU; refusing at compile time is clearer than a launch failure. |

## Consequences

- An incompressible steady case runs entirely on the GPU through Stokes. Measured on Stokes' own written 40k-cell
  duct (WSL, RTX 4000 Ada): kEpsilon 2.4 s against `foamRun`'s 14.7 s serial, fields within 6e-4 in U, 4e-3 in p
  (the relaxation differs, so the iteration paths differ; both converged); realizableKE 2.6 s against 41 s.
- Checked through Stokes on native FoamWin win.17 (`tests/engine/test_gpu_solvers_engine.py`, a laminar 10,000-cell
  duct): gpuSimpleFoam's AmgX and gpuAMG runs agree with each other; against foamRun's default (SIMPLEC, 0.9) they
  sit 6e-3 apart, and foamRun run with gpuSimpleFoam's own settings sits 6.0e-3 from its default and 2.8e-5 from
  gpuSimpleFoam. The difference is OpenFOAM's own dependence of the converged answer on the relaxation on a coarse
  mesh, not the GPU's; it shrinks as the mesh is refined (6e-4 on the 40k-cell duct).
- Not supported: transient, energy, k-omega SST, other inlets. Those remain the incompressible and coupled engines'.

## Addendum 2027-01-01: SIMPLEC and gpuAMG

Decisions 2 and 4 change (issue #80).

- **The case is the CPU engine's**: `consistent yes`, equations 0.9, pressure not relaxed. gpuSimpleFoam reads
  SIMPLEC since 2026-12-20 (FoamWin win.22). Its README has pitzDailySteady converge in 329 iterations instead of 867.
- **gpuAMG unless AmgX is asked for**, for `gpu.simple` and `gpu.pimple`, as the other GPU engines have it. The same
  README: 34 s instead of 61 s for 3,000 iterations of `windAroundBuildingsPorous`, 185k cells.
- **An older gpuSimpleFoam is refused before the run**, with the release that has it (`agent.engine_too_old`). It is
  told apart by the line the new one prints for SIMPLEC. The agent does not rewrite the case to plain SIMPLE: the
  case that runs would then not be the one compiled and hashed.
- Runs made the old way are shown as out of date (`GPU_WRITER_VERSION`). A project that stored AmgX keeps it.
- Both speeds are gpuSimpleFoam's own measurements on an RTX 4000 Ada. **Stokes' cases have not been timed yet**: that
  needs a computer with an NVIDIA card.
