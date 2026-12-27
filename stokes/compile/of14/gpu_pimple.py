"""The `gpu.pimple` engine: a transient incompressible case run by gpuPimpleFoam on one GPU
(ADR-0061).

gpuPimpleFoam (github.com/dhanninacs/gpuSimpleFoam, `src/gpuPimpleFoam`) is gpuSimpleFoam's front
end and library built for transient cases: `foamRun -solver incompressibleFluid` with one outer
corrector (PISO), every time step on the GPU. It reads the transient case the incompressible
writer already writes - `Euler`, `PIMPLE` with `nCorrectors 2`, `pFinal`/`UFinal`, a fixed step or
`adjustTimeStep` with `maxCo` - and matched `foamRun` on OpenFOAM's tutorials to 1e-10 of each
field's range at tight tolerances (its README). The differences from the `of14.incompressibleFluid`
case are gpuSimpleFoam's (`gpu_simple`):

1. **`inletOutlet` at a pressure outlet** for U, in place of `pressureInletOutletVelocity`.
2. **The pressure solver** is AmgX unless the user picks gpuAMG: `gpuAMG yes;` or `gpuAMG no;` in
   `p` and `pFinal`, always written (`gpu_simple.gpu_amg`). The solver name stays GAMG, which
   gpuPimpleFoam does not read, so the agent loads no pressure library for it.

What it refuses is refused here by name: a steady run (that is `gpu.simple`), more than one core,
energy, a model other than laminar, kEpsilon, realizableKE or kOmegaSST, and the boundary kinds
gpuSimpleFoam does not read. Unlike gpuSimpleFoam it takes an inlet velocity and an outlet pressure
that vary in time (`uniformFixedValue`), evaluated at every step.
"""

from __future__ import annotations

from stokes.compile.errors import CompileUnsupported
from stokes.compile.snapshot import SolveSnapshot

from . import gpu_simple

ENGINE = "gpu.pimple"
#: The program the agent runs; FoamWin installs it in `bin/amgx` beside gpuSimpleFoam.
APPLICATION = "gpuPimpleFoam"
#: The momentum models gpuPimpleFoam implements: gpuSimpleFoam's.
TURBULENCE: tuple[str, ...] = gpu_simple.TURBULENCE
#: Where a run it cannot do should go instead.
ALTERNATIVE = "choose the OpenFOAM 14 incompressible engine"


def on_gpu_pimple(snap: SolveSnapshot) -> bool:
    return snap.engine == ENGINE


def _refuse(message: str, alternative: str = ALTERNATIVE, **details: object) -> CompileUnsupported:
    return CompileUnsupported(
        f"{APPLICATION} {message}; {alternative}",
        details={"code": "compile.unsupported", "engine": ENGINE, **details},
    )


def validate(snap: SolveSnapshot) -> None:
    """Refuse what gpuPimpleFoam does not implement, naming it."""
    if not snap.transient:
        raise _refuse(
            "solves transient runs only", "choose the gpuSimpleFoam engine for a steady run"
        )
    if snap.cores != 1:
        raise _refuse(f"runs in one process on one GPU; set Cores to 1 (got {snap.cores})")
    if snap.turbulence not in TURBULENCE:
        raise _refuse(
            f"implements {', '.join(TURBULENCE)}, not {snap.turbulence}",
            turbulence=snap.turbulence,
        )
    if snap.energy:
        raise _refuse("does not solve energy")
    gpu_simple.validate_patches(
        snap.patches,
        ALTERNATIVE,
        ENGINE,
        initial=snap.initial,
        program=APPLICATION,
        time_varying=True,
    )
