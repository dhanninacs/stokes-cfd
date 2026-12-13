# ADR-0055 · Multi-region conjugate cases on the coupled engines; `coupled.gpu` is gpuSimpleFoam

**Status:** proposed · 2026-12-13 · (ADR-0042, ADR-0044, ADR-0049, ADR-0054, ADR-0025)

## Context

FoamWin v14.0.0-win.18 changed both coupled solvers. coupledSimpleFoam reads a `foamMultiRun` case unchanged: any
number of fluid and solid regions, their properties and `coupledTemperature` interfaces, serially or under
`-parallel` with each region decomposed on its own (`decomposePar -allRegions`). It solves each fluid's flow in turn,
then the temperature of every region as one system. gpuSimpleFoam gained a coupled mode, switched on by a `COUPLED`
dictionary in `fvSolution`, which runs coupledSimpleFoam's cases (one region or a `foamMultiRun` case) with the whole
outer iteration on one GPU. It replaces coupledSimpleFoamAmgX as the GPU build of the coupled method: 2-4x faster end
to end, and the same answers. kOmegaSST joined both of gpuSimpleFoam's modes.

Until now Stokes wrote a multi-region case only for `foamMultiRun` (ADR-0042) and, on `coupled.gpu`, a one-fluid
conjugate case for coupledSimpleFoamAmgX (`stokes/compile/coupled/conjugate.py`, ADR-0049).

Measured through Stokes' agent on native win.18 (OpenFOAM's shell-and-tube exchanger coarsened to 124k cells: two
laminar water streams and a solid):

- gpuSimpleFoam's coupled mode converged in 14 s; coupledSimpleFoam on 4 MS-MPI ranks in 22 s; the two agree to
  1e-7 and balance 1159.6 W through each interface against each stream's own mass flow and temperature rise.
  `foamMultiRun` on 6 ranks reads the same pressure drops to 0.3 % and a duty of 1164.5 W (0.4 %).
- coupledSimpleFoam on one rank stopped in the second fluid ("Attempting to use an MPI routine after finalizing
  MPI"): its PETSc build, which FoamWin runs whenever MS-MPI is installed, finalised PETSc with the first fluid's
  solver. Fixed in coupledSimpleFoam `aa7aa44` (coupledSimpleFoam#27), shipped as FoamWin v14.0.0-win.19.
- Neither solver builds OpenFOAM's thermo, so the energy writer's `limitTemperature` constraint, its compressible
  `alphat` wall functions and its `e` schemes stopped them; and both solve one stream's flow to the end before the
  next, so a monitor of the second stream run during the solve found no flux.

## Decision

1. **A multi-region solve on `coupled.simple` or `coupled.gpu` is written by `stokes/compile/coupled/regions.py`**:
   the multi-region writer's `foamMultiRun` case, with each fluid's `fvSolution` gaining a `COUPLED` dictionary
   (`nOuterIterations` from the run's iterations, `residualControl` from its target; the solver chooses the backend
   and damping from the case). Each fluid's `fvConstraints` and `0/alphat` are left out (the solvers write `alphat`
   themselves) and its `fvSchemes` gains `div(phi,T)`. `stokes/compile/coupled/conjugate.py` is removed.
2. `coupled.simple` runs on the run's cores (`decomposePar -allRegions`, `coupledSimpleFoam` over MPI,
   `reconstructPar -allRegions`); `coupled.gpu` runs gpuSimpleFoam in one process whatever the cores. Then the
   regions merge onto the whole mesh as for `foamMultiRun`.
3. **The monitors run after the solve**, one fluid region at a time: `controlDict` keeps only the stop function, and
   `foamPostProcess -latestTime -region <fluid> -dict system/<fluid>/monitors` evaluates the fluid's flow rates,
   averages and bulk temperatures. The agent allows `-dict` only as `system/<region>/monitors`, and on native Windows
   adds the generic patch fields (`-libs`) to a multi-region case's `foamPostProcess`, which otherwise stopped at
   `coupledTemperature`.
4. Refused: a transient run, an ideal-gas fluid, a turbulence model other than laminar, kEpsilon or kOmegaSST, and on
   `coupled.gpu` the boundaries gpuSimpleFoam's coupled mode cannot read (`gpu_simple.validate_patches` with its
   coupled kinds and patch types: `empty` and `mappedWall` added to SIMPLE mode's).
5. **`coupled.gpu` is gpuSimpleFoam's coupled mode**, one region or several (`GPU_APPLICATION = "gpuSimpleFoam"`); its
   `COUPLED` dictionary names no AmgX settings, since gpuAMG is the solver's default with AmgX as its fallback.
6. `gpu.simple` takes kOmegaSST.
7. **The agent holds each case to the release that runs it**, read from the program's own text, since an install has
   no version to ask (as ADR-0051 does for its library): a multi-region case on coupledSimpleFoam needs win.19's
   line "held for every fluid region"; on gpuSimpleFoam, and gpuSimpleFoam's coupled mode or kOmegaSST on one
   region, win.18's "fluid region(s)". An older install is refused with `agent.engine_too_old` and what to install.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Keep `conjugate.py` and coupledSimpleFoamAmgX | One fluid only, 2-4x slower than gpuSimpleFoam's coupled mode, and a second case layout to keep. |
| Run the monitors in the solve with `executeAtStart no` | The second stream's flux still does not exist until its own solve; measured, both solvers stopped. |
| Decompose one rank to dodge the PETSc bug | Hides a solver bug behind a case layout; fixed in the solver instead. |
| Gate on a version file | FoamWin installs have none; the solver's own text is what changed. |

## Consequences

- Conjugate cases with several fluids, the shell-and-tube exchanger's kind, run on the coupled engines on a CPU, a
  cluster's ranks or one GPU, from the same model as `foamMultiRun`.
- coupledSimpleFoamAmgX stays allowed in the agent for older cases, but Stokes no longer writes it.
- Native Windows needs FoamWin win.19 for multi-region cases on `coupled.simple`, win.18 on `coupled.gpu`.
- Transient multi-region cases on the coupled engines wait for coupledSimpleFoam's transient multi-fluid mode
  (branch `feat/transient-mf`, not yet validated).
