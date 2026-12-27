# ADR-0061 · gpuPimpleFoam as the `gpu.pimple` engine

**Status:** proposed · 2026-12-19 · (ADR-0054)

## Context

gpuSimpleFoam's repository now builds a second program, gpuPimpleFoam (`src/gpuPimpleFoam`,
github.com/dhanninacs/gpuSimpleFoam#22 to #25): the same front end and `gpuSimple.dll` running
OpenFOAM 14's `incompressibleFluid` with one outer corrector (PISO). It takes `Euler` or `backward`,
fixed steps or foamRun's `adjustTimeStep`, laminar, kEpsilon, realizableKE and kOmegaSST, fixed
values that vary in time, and restarts. Its README records it against `foamRun`: OpenFOAM's
cavity, pitzDaily and pitzDailyPulse within 1e-10 of each field's range at tight tolerances, the
same steps one for one, and a Windows build whose fields equal the Linux build's to 15 digits. A
2.1M-cell transient cavity took 0.26 s a step on this workstation's RTX 4000 Ada against about
2.5 s for `foamRun` on 10 ranks (with other work on the CPU). Until now a transient incompressible
run had no whole-GPU engine.

## Decision

1. A new engine `gpu.pimple`, labelled "gpuPimpleFoam · Transient incompressible on the GPU
   (NVIDIA)", is the incompressible writer's transient case; only `stokes/compile/of14/gpu_pimple.py`
   knows its differences. The writer's transient case is already what gpuPimpleFoam reads (`Euler`,
   `PIMPLE` with `nCorrectors 2`, `pFinal`/`UFinal`, `(k|epsilon)Final`, plain `Gauss` transport,
   no relaxation, `adjustTimeStep` with `maxCo` when the step adapts).
2. As for `gpu.simple`: a pressure outlet's U is `inletOutlet`; `pressure_solver: gpu_amg` writes
   `gpuAMG yes;` in `p` and `pFinal`, anything else `gpuAMG no;` (written since 2026-12-23: the
   program's default became gpuAMG after win.21), and the solver name stays GAMG so the agent loads no pressure
   library for it.
3. It is refused at compile time, by name, for: a steady run ("choose the gpuSimpleFoam engine"),
   more than one core, energy, models other than laminar, kEpsilon, realizableKE and kOmegaSST, and
   the boundary kinds and patch types gpuSimpleFoam does not read (the shared
   `gpu_simple.validate_patches`, which now names the program). Unlike `gpu.simple` it takes an
   inlet velocity and an outlet pressure that vary in time (`uniformFixedValue`).
4. Monitors run during the run, as `foamRun`'s do (not after it, as the steady GPU engines'):
   gpuPimpleFoam copies the fields back on the steps a function object reads them, so a transient
   monitor keeps its history at that cost.
5. The agent finds it as the tool `gpuPimpleFoam`: FoamWin's `bin/amgx/gpuPimpleFoam.exe` beside
   `gpuSimple.dll` with the CUDA 12 runtime found, or `gpuPimpleFoam` on the Linux PATH. It takes no
   argument and is parsed as `foamRun`.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Make `gpu.simple` take transient runs | Different program and support set; the engine list is where Stokes says which program runs. |
| Monitors after the run, as for `gpu.simple` | A transient monitor's point is its history; one evaluation at the end loses it. |
| Write `solver AmgX;` for `p` | The agent would load `libamgxSolvers` into a program that never calls it. |

## Consequences

- A transient incompressible case runs entirely on the GPU through Stokes.
- It needs a gpuPimpleFoam install: FoamWin ships it from v14.0.0-win.21; on a host without it the
  agent says it is not installed, and the engine stays unusable there.
- Not checked: a Stokes-written transient case run end to end through the agent on gpuPimpleFoam
  (the program was checked on OpenFOAM's tutorials, the writer by its tests).
