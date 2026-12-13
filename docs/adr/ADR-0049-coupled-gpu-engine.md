# ADR-0049 · The coupled solver on one NVIDIA GPU (`coupled.gpu`)

**Status:** proposed · 2026-11-27 · (ADR-0011, ADR-0044, ADR-0042, B5)

> **Superseded in part by ADR-0055 (2026-12-13):** `coupled.gpu` now runs gpuSimpleFoam's coupled mode instead of
> coupledSimpleFoamAmgX, and multi-region cases on either coupled engine are written by
> `stokes/compile/coupled/regions.py`; `conjugate.py` is gone.

## Context

`docs/05` reserved `coupled.gpu` for "the CUDA build via the `-gpu` layer": coupledSimpleFoam linked
against a CUDA PETSc. That route was measured in August 2026 (coupledSimpleFoam-gpu,
`doc/BENCHMARKS-GPU.md`) at one GPU worth ten CPU cores and not faster, and re-measured here on a
public 2.1M-cell square duct with PETSc 3.26 and hypre 3.2 on the device: its device preconditioner
did not converge (80 outer iterations at a residual of ~0.95, against 13 on the CPU). The bottleneck
it documented - PETSc's fieldsplit extracts submatrices on the host, and PETSc 3.26's CUSPARSE matrix
still has no device `MatCreateSubMatrix` - is structural.

The research of 2026-11-26 (ESI, SPUMA, OGL, AmgX, Fluent) found one approach that removes it: solve
the whole coupled block system with one block-AMG on the GPU (the amgxCoupled4Foam approach,
Leonardo/Politecnico di Milano, reported 4-5x). That was built into coupledSimpleFoam (branch
`feat/amgx-backend`, its `doc/GPU-AMGX.md`): NVIDIA AmgX (BSD-3-Clause), the coupled p-U system as
one 4x4 block-CSR matrix, the temperature (and any scalar equation) through an AmgX `lduMatrix`
solver, and a conjugate mode that solves fluid and solid temperatures as one system.

Measured on this workstation (RTX 4000 Ada, i9-13900, 2026-11-27), public cases, wall clock, CPU on
10 ranks, GPU on one:

| Case (2.1 M cells) | GPU, FoamWin | Coupled CPU | x | Stokes' default engine | x |
| --- | ---: | ---: | ---: | ---: | ---: |
| Square duct, isothermal | 45.8 s | 166.9 s | 3.6 | 904.3 s (`foamRun incompressibleFluid`) | 19.7 |
| Square duct, heated | 73.3 s | 245.8 s | 3.4 | 1710.9 s (`foamRun fluid`) | 23.3 |
| Conjugate duct | 33.7 s | - | - | 474.8 s (`foamMultiRun`) | 14.1 |

with the same answers (heated wall heat flux 76.70728 on every coupled path; conjugate interface
temperature within 7e-5 K of foamMultiRun's on the same mesh). WSL/Linux measured 2.7-3.2x and
12-18x.

## Decision

1. **`coupled.gpu` is a built engine**: coupledSimpleFoam's AmgX build, same models (laminar,
   k-epsilon, k-omega SST), same limits (steady, passive temperature, no buoyancy), and energy
   allowed (`ENERGY_ENGINES`). It replaces the reserved CUDA-PETSc meaning of the id.
2. **The coupled writer writes it** with `linearSolver AmgX`, `amgxReuse resetup` and the parallel
   backend's outer-loop settings (pseudo-transient 50, Eisenstat-Walker 1e-8..1e-2, preconditioner
   rebuilt every 8), and `T { solver AmgX; }`. **One rank whatever the cores**: nothing is
   decomposed; one process drives the one GPU. The serial direct solver's cell limit does not apply.
3. **The program is `coupledSimpleFoamAmgX`**: on Linux and WSL that name on the OpenFOAM PATH
   (`FOAM_USER_APPBIN`); on FoamWin `bin/amgx/coupledSimpleFoam.exe` (coupledSimpleFoam's
   `tools/build-foamwin-amgx.sh`, beside `amgxsh.dll`). It takes no argument (`flags.py`), as the
   CPU build.
4. **On FoamWin the CUDA toolkit's folder joins that run's PATH**: AmgX imports cuBLAS, cuSPARSE and
   cuSOLVER, and a native run's PATH is otherwise only the install's folders. The folder is
   `%CUDA_PATH%\bin` or `%CUDA_PATH%` itself, whichever holds `cublas64_*.dll` (this workstation's
   `CUDA_PATH` names the `bin` folder).
   *Amended 2026-11-28:* the folders may also come from FoamWin's handshake (`gpu.cudaBin`, win.10+) or `FOAMWIN_CUDA_BIN` (`;`-separated, e.g. pip wheels' bin folders), before `CUDA_PATH`; every folder holding a CUDA runtime DLL joins the PATH once cuBLAS, cuSPARSE and cuSOLVER are all found.
5. **A host without the build says how to get it** (`missing_utility_reason`), as for the CPU build.

## Alternatives considered

| Alternative | Why not |
| --- | --- |
| The CUDA PETSc build (the reserved meaning) | Measured: one GPU at best ties ten cores (August), and on the public duct its device preconditioner did not converge. |
| A GPU switch on `coupled.simple` | A second dimension on one engine (cores and device) that every engine list, check and the run basis would have to read; a separate id flows through the catalogue, the settings UI and the run basis as engines already do. |
| An OpenFOAM GPU port (SPUMA, ESI-based) | ESI-only, segregated, unified memory (not supported under WSL2), needs native Linux and a datacentre GPU; Stokes runs Foundation 14. |
| Fluent's GPU solver | Paid, and Stokes has no Fluent engine yet. |

## Consequences

- The fastest Stokes engine on a workstation with an NVIDIA GPU: 3-4x the coupled CPU engine on 10
  cores, about 20x the default SIMPLE engine, on the cases measured.
- One GPU, one rank: a mesh must fit the card (2.1M cells used under 8 GB of 20). Multi-GPU is not
  built.
- **Conjugate heat transfer is a Stokes engine path** (2026-11-27): a multi-region mesh with
  `coupled.gpu` chosen keeps the engine id (`stokes.run.regions`) and is written by
  `stokes/compile/coupled/conjugate.py`: the fluid region by the coupled writer plus
  `COUPLED/solidRegions`, solids as ADR-0042 with `fixedValue` interfaces, steps
  `coupledSimpleFoamAmgX -region <fluid>`, `foamPostProcess -latestTime -region <fluid>`, merge.
  One fluid region only, no solid-solid walls (refused by name; foamMultiRun covers those). The agent
  allows `-region <word>` for those two programs. Checked on a public duct-over-slab case (80 k
  cells, Re 20, top wall 350 K) written by both Stokes writers on one split mesh: GPU 14 iterations,
  5.3 s FoamWin / 5.7 s WSL against foamMultiRun 89 s; outlet T 338.677 vs 338.665 K, interface
  318.222 vs 318.216 K (the reference stopped at its 1e-6 residual target).
- Verified end to end through Stokes on both hosts: `tests/engine/test_coupled_heated_duct_engine.py`
  with `STOKES_COUPLED_ENGINE=coupled.gpu` builds the heated duct with Stokes' commands, meshes,
  solves and reproduces Nu 7.5407 within 1% (FoamWin and WSL, 2026-11-27).
- The solver work lives in coupledSimpleFoam (`main` since 2026-11-27). FoamWin builds and ships it
  (`bin/amgx`, `scripts/build-amgx.ps1`, `build-coupled.sh`) since v14.0.0-win.7; **use v14.0.0-win.8 or
  later**, where every executable is Terminal-Server aware (the GPU solver crashed in `cuInit` on
  Windows Server over Remote Desktop without it, FoamWin #1), the CPU builds run conjugate cases
  (`conjugateSolver Eigen`, without CUDA), cyclic patches are coupled in the conjugate temperature,
  and the Eigen BiCGSTAB backend is about 10x faster. The GPU build needs an NVIDIA GPU and the CUDA
  Toolkit 12; AmgX has no AMD or other-vendor backend.
