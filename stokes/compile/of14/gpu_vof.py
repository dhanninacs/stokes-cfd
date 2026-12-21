"""The `gpu.vof` engine: a free-surface case run by gpuVoFFoam on one GPU (ADR-0062 M4).

gpuVoFFoam (github.com/dhanninacs/gpuSimpleFoam, `src/gpuVoFFoam`) is `foamRun -solver
incompressibleVoF` with the time step on the GPU: the phase fraction (interface compression, MULES)
and the PISO flow. **It is experimental and is not on that repository's default branch yet**:
this module mirrors the support matrix of its open changes (the README of the branch that adds the
benchmark harness, 2026-12), and **one case written here has been run with it** (a 16,000-cell
column of water collapsing under an open top, 250 adaptive steps: the same steps as `foamRun` and
within 1e-2 of each field's range at the end; ADR-0062, the M4 addendum's check). The free-surface
writer (`vof`) writes the case, which is already most of what the program reads: laminar, constant
viscosities and surface tension, `momentumPredictor no`, one outer and three pressure correctors,
`interfaceCompression vanLeer 1`, semi-implicit MULES with one sub-cycle, `Euler`, a fixed or an
adaptive step with `maxCo`, `maxAlphaCo` and `maxDeltaT`.

**What the case differs in:**

1. **No non-orthogonal correction**: `laplacianSchemes` is `Gauss linear uncorrected`,
   `snGradSchemes` `uncorrected`, and `nNonOrthogonalCorrectors 0`, all it reads. So the mesh
   must have been measured orthogonal (`SolveSnapshot.orthogonal`), where the correction is zero
   anyway; any other mesh is refused rather than solved without it.
2. The pressure solver is its own gpuAMG, or AmgX with `pressure_solver: gpu`; `gpuAMG` is
   always written (`yes` or `no`) in `p_rgh` and `p_rghFinal`, so the choice holds whatever the
   program's default becomes. (Its README measured gpuAMG faster on every mesh it tried.)

**Refused here by name**, before a file is written: more than one core; a mesh not measured
orthogonal; time averages; an inlet of any kind (its matrix has walls and open boundaries: a
fixed velocity is read on a wall, and was not run as an inflow); slip walls, symmetry and wedge
patches; moving, rotating and rough walls; a contact angle other than 90 degrees. Openings
(pressure outlets and inlets, both written as `prghTotalPressure` with
`pressureInletOutletVelocity`) and 2D cases' `empty` patches it reads.

**Monitors.** The program copies its fields off the GPU only when it writes them. The user's
monitors are therefore read after the run (`stokes.compile.monitors.AFTER_RUN_ENGINES`). The
openings' own flow and pressure functions stay in the case, as the results read their last row,
which is of the final, written time; **between written times their rows repeat the last written
fields**.
"""

from __future__ import annotations

import math

from stokes.compile.errors import CompileUnsupported
from stokes.compile.foam import Entry, Word
from stokes.compile.snapshot import SolveSnapshot
from stokes.compile.two_phase import GPU_ENGINE as ENGINE
from stokes.compile.two_phase import GPU_KINDS as KINDS

from .features import used_by

__all__ = ["APPLICATION", "ENGINE", "KINDS", "gpu_amg", "on_gpu_vof", "validate"]

#: The program the agent runs: built beside gpuSimpleFoam, in FoamWin's `bin/amgx` once shipped.
APPLICATION = "gpuVoFFoam"
#: The mesh patch types it reads (no symmetry, wedge, cyclic or processor patches).
PATCH_TYPES = frozenset({"patch", "wall", "empty"})
#: The schemes it reads in place of the writer's corrected ones.
LAPLACIAN = "Gauss linear uncorrected"
SN_GRAD = "uncorrected"
#: Where a run it cannot do should go instead.
ALTERNATIVE = "choose the OpenFOAM 14 free-surface engine (of14.incompressibleVoF)"
#: An opening is written with the same conditions whichever way the flow goes, so a pressure
#: inlet is not one of the conditions only OpenFOAM has (`features`).
_READ = "a pressure inlet"


def on_gpu_vof(snap: SolveSnapshot) -> bool:
    return snap.engine == ENGINE


def _refuse(message: str, fix: str = "", **details: object) -> CompileUnsupported:
    """A refusal that names the program, what it cannot do, and the ways out (``fix`` first)."""
    way_out = f"{fix}, or {ALTERNATIVE}" if fix else ALTERNATIVE
    return CompileUnsupported(
        f"{APPLICATION} {message}; {way_out}",
        details={"code": "compile.unsupported", "engine": ENGINE, **details},
    )


def validate(snap: SolveSnapshot) -> None:
    """Refuse what gpuVoFFoam does not implement, naming it (see the module docstring)."""
    if snap.cores != 1:
        raise _refuse(f"runs in one process on one GPU; set Cores to 1 (got {snap.cores})")
    if not snap.orthogonal:
        raise _refuse(
            "has no non-orthogonal correction, so it is offered only on a mesh measured "
            "orthogonal (a block or hex-dominant mesh of a box); this mesh is not, or was not "
            "measured"
        )
    if snap.average:
        raise _refuse(
            "copies its fields off the GPU only when it writes them, so a time average taken "
            "every step would be of the written times alone",
            "turn the averages off",
            setting="average",
        )
    for c in snap.patches:
        if c.kind not in KINDS:
            raise _refuse(
                f"has walls and openings, and no condition for the {c.kind.replace('_', ' ')} "
                f"{c.name!r}",
                patch=c.name,
            )
        if c.patch_type not in PATCH_TYPES:
            raise _refuse(f"does not read {c.patch_type} patches ({c.name!r})", patch=c.name)
        for words in used_by(c):
            if words != _READ:
                raise _refuse(f"has no condition for {words} ({c.name!r})", patch=c.name)
        angle = c.contact_angle
        if angle is not None and abs(math.degrees(angle) - 90.0) >= 1e-6:
            raise _refuse(
                f"has no contact angle, and the surface meets {c.name!r} at "
                f"{math.degrees(angle):g} degrees",
                "set it to 90 degrees",
                patch=c.name,
            )


def gpu_amg(snap: SolveSnapshot) -> Entry:
    """`gpuAMG yes|no;` in a pressure solver's dictionary. **gpuAMG unless AmgX is asked for**
    (`pressure_solver: gpu`): the program's own default in transient runs, and several times
    faster a step there on every mesh measured (ADR-0062, the M4 addendum). Always written, so an
    older build's default cannot change what the case asks for."""
    return Entry("gpuAMG", Word("no" if snap.pressure_solver == "gpu" else "yes"))
