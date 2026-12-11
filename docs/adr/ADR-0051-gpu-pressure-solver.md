# ADR-0051 · The pressure on the GPU for foamRun runs, and AmgX's relTolReduction for coupled.gpu

**Status:** proposed · 2026-12-05 · (ADR-0049 coupled.gpu; ADR-0025 native Windows; ADR-0024 §1.8 the dictionary lint; ADR-0045 relaxation)

## Context

Stokes ran OpenFOAM on the GPU only through `coupled.gpu` (ADR-0049): coupledSimpleFoam's AmgX build,
steady. FoamWin v14.0.0-win.9 added `bin/amgx/libamgxSolvers.dll`, which makes `solver AmgX;`
available to any OpenFOAM solver, so `foamRun` (steady or transient, incompressible or with energy)
can solve its pressure on the GPU. FoamWin v14.0.0-win.12 added `relTolReduction` to the AmgX
solves of coupledSimpleFoam.

Measured on this host (2026-12-05, RTX 4000 Ada, FoamWin win.12, a 60 x 10 x 10 mm laminar duct of
144 x 24 x 24 cells, Re 58), each converged and every OpenFOAM answer the same to six digits:

| Run | Time |
|---|---|
| foamRun SIMPLE, GAMG pressure, 6 ranks | 7.8 s |
| foamRun SIMPLE, AmgX pressure, 1 process | 78.0 s |
| coupled.gpu as Stokes writes it | 19.9 s |
| the same with `relTolReduction 0.1` | 17.0 s (the same 20 outer iterations) |

Through Stokes end to end (`tools/e2e_support.duct_project`, one core): GAMG 6.2 s, AmgX 12.6 s, the
pressure drop 0.0442786 and 0.0442785 Pa. On meshes of tens of thousands of cells the CPU is faster:
every AmgX solve has a fixed latency (profiled on the cylinder: about 0.06 s a call and 0.02 s an
iteration at 95 k cells). The GPU pressure pays only on meshes of several hundred thousand cells and up.

## Decision

1. **A `pressure_solver` setting** on the solver settings (`cpu`, the default, or `gpu`), read by the
   foamRun writers (`of14.incompressibleFluid` and `of14.fluid`): `gpu` writes `solver AmgX;` with the
   same tolerance and relTol for `p`, `pFinal`, `p_rgh` and `ph_rgh` as GAMG had. A CPU case is written
   byte for byte as before, and the setting is out of the run basis while it is `cpu`. The coupled
   engines ignore it and the Run card hides it for them.
2. **One process, no coupled patches.** AmgX's serial solve reads neither processor nor cyclic
   interfaces: the writer refuses `cores` above 1 and cyclic patches with the reason, and the agent
   refuses a parallel step whose case names AmgX.
3. **The agent loads the library; the case never does.** A `libs` entry in a case file stays refused by
   the dictionary lint (it loads arbitrary code). When a serial `foamRun` step's `system/fvSolution`
   names `solver AmgX;`, the agent adds `-libs ("libamgxSolvers.dll")` itself, a fixed name, as it adds
   the generic patch fields for decomposePar. The library is a tool of the captured FoamWin install
   only when `bin/amgx/libamgxSolvers.dll` is there and the CUDA 12 runtime is found (`cuda_folders`);
   otherwise the step is refused with what to install. Other hosts refuse it: FoamWin is the only
   OpenFOAM with this library.
4. **coupled.gpu writes `relTolReduction 0.1;`** in `COUPLED` (and so in a conjugate case's). Builds
   before win.12 ignore the key: win.10 ran the same case unchanged.

## Addendum (2026-12-05): in the Guided Run card

The engine and the pressure solver are Basic solver settings and on the Guided Run card (Solver, and
Pressure solver for the foamRun engines), with a note on where the GPU pays; choosing the GPU pressure
solver sets Cores to 1. The Full layout labels its options (CPU (GAMG), GPU (AmgX, 1 core)).

## Alternatives considered

| Alternative | Why not |
|---|---|
| Allow `libs ("libamgxSolvers.so")` in the lint | A name in a file the desktop writes would decide what code loads into the solver; the agent's own fixed name keeps that decision on the agent's side. |
| A separate engine (`of14.gpu`) | The physics, the schemes and every other setting are the foamRun engine's; only the pressure's linear solver changes. A setting says that; an engine would duplicate two writers. |
| Velocity and turbulence on AmgX too | Each extra equation adds its own per-call latency; measured, the pressure alone was already slower than the CPU on a small mesh. |
| Turn the GPU on automatically above a cell count | Not measured where it crosses over, and it depends on the card and the CPU: the user chooses. |

## Measured crossover (2026-12-05)

The same duct at three sizes, every run converged to U 1e-8 and p 1e-6, every OpenFOAM answer at a size
the same to seven digits (FoamWin win.12, RTX 4000 Ada 20 GB, 6 cores of the host; seconds of solve):

| Cells | foamRun SIMPLE, GAMG, 6 cores | coupled.simple, PETSc, 6 cores | coupled.gpu (AmgX) | foamRun SIMPLE, AmgX pressure |
|---|---|---|---|---|
| 83 k | 7.8 | 8.4 | 17.0 | 78 |
| 663 k | 111 | 78.9 | 82.5 | about 2,350 (stopped at 123 of 287 iterations, 8.2 s each) |
| 1.57 M | 356 | 413 | **227** | not run |

`coupled.gpu` overtakes both CPU paths between 663 k and 1.57 M cells and is 1.6x the fastest CPU run at
1.57 M. The AmgX pressure for foamRun did not pay at any size measured on this card: its per-iteration
cost was 20x GAMG's on 6 cores. Its use is a transient case on a larger mesh or a stronger GPU, which is
not measured; the setting's help says so.

## Consequences

- A transient foamRun case can solve its pressure on the GPU through Stokes, which `coupled.gpu`
  (steady only) could not.
- The setting's help says the GPU is for large meshes; nothing stops a user choosing it on a small one,
  where it is slower.
- Not done: AmgX in parallel (FoamWin's library is serial), a size where the AmgX pressure pays,
  AmgX for the velocity or the turbulence.

## Addendum (2026-12-11): parallel, cyclic and gpuAMG (FoamWin win.16, win.17)

FoamWin win.16's `libamgxSolvers.dll` runs under `-parallel` (the ranks gather to one GPU) and reads cyclic patches;
win.17 adds `libgpuAMGSolvers.dll`, FoamWin's own aggregation-AMG CG (`solver gpuAMG;`, symmetric equations only).

1. `pressure_solver` takes `gpu_amg` beside `cpu` and `gpu`; the writer names `solver gpuAMG;` for the pressure, steady
   and transient, in both foamRun engines (`stokes/compile/of14/pressure.py`).
2. The writer no longer refuses more than one core or a cyclic patch; it refuses only `cyclicAMI`, `cyclicACMI` and
   `nonConformalCyclic`, which neither library reads.
3. The agent loads `libgpuAMGSolvers.dll` as it loads AmgX's (`_launch_libs`), and refuses a parallel GPU pressure on an
   install without it ("install FoamWin v14.0.0-win.17"): an install has no version to read, and the newer library
   marks one whose AmgX library is parallel too.
4. Over MPI the library list goes unquoted, `-libs (libgpuAMGSolvers.dll)` (`_mpi_libs`). Measured natively on win.17,
   2026-12-11: mpiexec strips the quotes, and the bare word loads; gpuAMG on 2 ranks solved p with 30-32 iterations.

Measured (FoamWin's `check-gpu.ps1` natively from the win.17 ZIP): `solver gpuAMG` matches GAMG to 2.7e-12 serial and
2.0e-12 on 2 ranks; `solver AmgX` the same on 2 ranks. `foamRun` seconds per step, RTX 4000 Ada (the CPU shared with
another job, so GAMG reads slow):

| Case | GAMG 1 rank | GAMG 10 ranks | AmgX 1 rank | gpuAMG 1 rank | AmgX 4 ranks | gpuAMG 4 ranks |
|---|---:|---:|---:|---:|---:|---:|
| Transient cavity, 1M cells | 14.7 | 6.6 | 7.9 | 7.3 | 3.8 | 3.1 |
| Steady duct, 1.7M cells | 16.5 | 13.8 | 14.0 | 9.2 | 3.3 | 2.9 |

So the GPU pressure now pays from about a million cells, most of all with a few ranks feeding it; below that the CPU
is still the better choice.
