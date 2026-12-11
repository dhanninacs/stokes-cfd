"""Where a foamRun case solves its pressure (ADR-0051): GAMG on the CPU, or on the GPU with NVIDIA
AmgX or gpuAMG.

FoamWin v14.0.0-win.9 and later ship `bin/amgx/libamgxSolvers.dll` (`solver AmgX;`), and
v14.0.0-win.17 `bin/amgx/libgpuAMGSolvers.dll` (`solver gpuAMG;`, FoamWin's own aggregation AMG in
single precision inside a double-precision CG; symmetric equations only, which the pressure is).
The case names only the solver: **the agent loads the library** at launch (`-libs`, from a fixed
name), because a `libs` entry in a case file is refused by the dictionary lint.

**Parallel and cyclic (ADR-0051 addendum, 2026-12-11).** From win.16 AmgX, and gpuAMG from the
start, run under `-parallel` (the ranks gather the matrix to one GPU) and read cyclic patches. Which
install the run lands on is the agent's to know, so the writer allows any core count and cyclic
patches, and the agent refuses a parallel step on an install older than win.17. Only the coupled
patch types neither library reads (`cyclicAMI`, `cyclicACMI`, non-conformal) are refused here.

Measured on an RTX 4000 Ada (FoamWin 2026-12-11, `foamRun`, seconds per step): a transient 1M-cell
cavity took 7.9 s with AmgX and 7.3 s with gpuAMG on one rank (14.7 s with GAMG), 3.8 and 3.1 s on
four; a steady 1.7M-cell duct 14.0 and 9.2 s on one rank, 3.3 and 2.9 s on four. On meshes of tens
of thousands of cells the CPU is faster: each GPU solve has a fixed latency.
"""

from __future__ import annotations

from stokes.compile.errors import CompileUnsupported
from stokes.compile.foam import Entry, Word
from stokes.compile.snapshot import SolveSnapshot

GPU = "gpu"
GPU_AMG = "gpu_amg"
#: The GPU choices, and the solver name each writes.
SOLVER_NAMES: dict[str, str] = {GPU: "AmgX", GPU_AMG: "gpuAMG"}
#: Coupled patch types neither GPU library reads (cyclic and processor patches they do).
UNREAD_PATCH_TYPES = frozenset({"cyclicAMI", "cyclicACMI", "nonConformalCyclic"})


def on_gpu(snap: SolveSnapshot) -> bool:
    return snap.pressure_solver in SOLVER_NAMES


def validate(snap: SolveSnapshot) -> None:
    """A GPU pressure run's mesh may not hold a coupled patch type the libraries do not read."""
    if not on_gpu(snap):
        return
    unread = sorted({c.name for c in snap.patches if c.patch_type in UNREAD_PATCH_TYPES})
    if unread:
        raise CompileUnsupported(
            f"the GPU pressure solver does not read cyclicAMI or non-conformal patches "
            f"({', '.join(unread)}); choose the CPU pressure solver",
            details={
                "code": "compile.unsupported",
                "patches": unread,
                "pressure_solver": snap.pressure_solver,
            },
        )


def gpu_solver(snap: SolveSnapshot, tolerance: float, rel_tol: float) -> tuple[Entry, ...]:
    """A pressure equation's GPU solver (each library configures its own AMG and Krylov method).
    The CPU's GAMG entries stay each writer's own, so a CPU case is written exactly as before."""
    return (
        Entry("solver", Word(SOLVER_NAMES[snap.pressure_solver or GPU])),
        Entry("tolerance", tolerance),
        Entry("relTol", rel_tol),
    )
