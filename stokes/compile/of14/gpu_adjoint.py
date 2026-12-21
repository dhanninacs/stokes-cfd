"""The `gpu.adjoint` engine: the pressure-loss adjoint by gpuAdjointFoam on one GPU (ADR-0062 M4b).

gpuAdjointFoam (github.com/dhanninacs/gpuSimpleFoam, `src/gpuAdjointFoam`) is OpenFOAM 14's legacy
`adjointShapeOptimisationFoam` with the whole iteration on the GPU: one primal SIMPLE pass and one
adjoint pass an iteration, and the porosity update. **It is experimental and is not on that
repository's default branch yet**: this module mirrors the support matrix of the README on its
adjoint branch (2026-12), and **one case written here has been run with it** against
`adjointShapeOptimisationFoam` (ADR-0062, the M4b addendum). The adjoint writer (`adjoint`)
writes the case, the pressure-loss objective's, with its porosity off; what differs for this
engine is below.

Refused here by name, before a file is written (the adjoint writer's own refusals, laminar,
steady, one core and its boundary kinds, come first):

* **the flow split**: its program is `adjointFoam`, which has no GPU build;
* symmetry and wedge patches (it reads `patch`, `wall` and `empty`);
* **a case with no patch named `inlet`**: the program, like the reference solver, zeroes the
  adjoint's transpose convection in the cells of the patch of that name, and stops without one.
  Stokes does not rename a mesh's patches, so the inlet must be called `inlet` where the mesh is
  made;
* a mesh above the non-orthogonality limit (`limited` Laplacians are refused).

The program also has RAS `kEpsilon` and a porosity; neither can be reached here. The adjoint
writer is laminar only (the Foundation adjoint was measured unstable for turbulent flow without
its porosity, ADR-0038), and Stokes reads the wall sensitivity with the porosity off.

**What the case differs in:**

1. **A pressure outlet's velocity is `inletOutlet` with a zero inflow value**, not
   `pressureInletOutletVelocity`, which the program refuses (`gpu_simple.outlet_velocity`, as
   `gpu.simple` writes it). Where the flow leaves, both are a
   zero gradient; where it comes back in, this one holds it at rest instead of letting it in
   normal to the face. The reference run of the check took the same files.
2. The pressure solvers are its own gpuAMG, or AmgX with `pressure_solver: gpu`; `gpuAMG` is
   always written (`yes` or `no`) in `p` and `pa`.

The rest of the case is read as written (measured): `consistent yes` in `SIMPLE` (the legacy
solvers have no SIMPLEC and both ignore it), and the relaxation factors' regular expressions.

**Results** are read as the reference solver's are: its fields are the incompressible ones, and
it writes no sensitivity, so the agent reconstructs the wall sensitivity from `U` and `Ua`
(`stokes_agent.sensitivity`). Monitors are not written for any adjoint run
(`stokes.compile.monitors.for_writer`).
"""

from __future__ import annotations

from stokes.compile.errors import CompileUnsupported
from stokes.compile.foam import Entry, Word
from stokes.compile.snapshot import SolveSnapshot

ENGINE = "gpu.adjoint"
#: The program the agent runs: built beside gpuSimpleFoam, in FoamWin's `bin/amgx` once shipped.
APPLICATION = "gpuAdjointFoam"
#: The condition kinds it reads (the adjoint writer's, without symmetry and wedge).
KINDS: tuple[str, ...] = (
    "velocity_inlet",
    "volume_flow_inlet",
    "pressure_outlet",
    "wall",
    "unassigned",
    "empty",
)
#: The mesh patch types it reads.
PATCH_TYPES = frozenset({"wall", "patch", "empty"})
#: The patch the program (and the reference solver) needs by this name.
INLET = "inlet"
#: Where a run it cannot do should go instead.
ALTERNATIVE = "choose the OpenFOAM 14 adjoint engine (of14.adjoint)"


def on_gpu_adjoint(snap: SolveSnapshot) -> bool:
    return snap.engine == ENGINE


def _refuse(message: str, fix: str = "", **details: object) -> CompileUnsupported:
    """A refusal that names the program, what it cannot do, and the ways out (``fix`` first)."""
    way_out = f"{fix}, or {ALTERNATIVE}" if fix else ALTERNATIVE
    return CompileUnsupported(
        f"{APPLICATION} {message}; {way_out}",
        details={"code": "compile.unsupported", "engine": ENGINE, **details},
    )


def validate(snap: SolveSnapshot) -> None:
    """Refuse what gpuAdjointFoam does not implement, naming it (see the module docstring).
    Called after the adjoint writer's own refusals."""
    if snap.adjoint_objective != "pressure_loss":
        raise _refuse(
            f"solves the pressure-loss objective only, not {snap.adjoint_objective!r} (the flow "
            "split's adjoint is adjointFoam, which has no GPU build)",
            objective=snap.adjoint_objective,
        )
    for c in snap.patches:
        if c.kind not in KINDS:
            raise _refuse(
                f"reads inlets, outlets, walls and 2D empty patches, and no condition for the "
                f"{c.kind.replace('_', ' ')} {c.name!r}",
                patch=c.name,
            )
        if c.patch_type not in PATCH_TYPES:
            raise _refuse(f"does not read {c.patch_type} patches ({c.name!r})", patch=c.name)
    if not any(c.name == INLET for c in snap.patches):
        raise _refuse(
            f"needs a patch named {INLET!r}, as adjointShapeOptimisationFoam does (it zeroes the "
            "adjoint's transpose convection beside it), and this mesh has none",
            f"name the inlet {INLET!r} where the mesh is made",
        )
    if snap.non_orthogonal:
        raise _refuse(
            "reads corrected or uncorrected Laplacians, and this mesh's non-orthogonality needs "
            "the limited ones"
        )


def gpu_amg(snap: SolveSnapshot) -> Entry:
    """`gpuAMG yes|no;` in `p` and `pa`: gpuAMG, the program's own default, unless AmgX is asked
    for (`pressure_solver: gpu`). Always written."""
    return Entry("gpuAMG", Word("no" if snap.pressure_solver == "gpu" else "yes"))
