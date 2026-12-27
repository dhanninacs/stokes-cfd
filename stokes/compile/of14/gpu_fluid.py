"""The `gpu.fluid` engine: a closed buoyant case run by gpuFluidFoam on one GPU (ADR-0062 M4).

gpuFluidFoam (github.com/dhanninacs/gpuSimpleFoam, `src/gpuFluidFoam`) is `foamRun -solver fluid`
with each time step on the GPU. **It is experimental**: it is on that repository's `main` since
2026-12-20 but in no FoamWin release yet (win.21 ships gpuPimpleFoam only), so on Windows it runs
only from a build of one's own. This module mirrors the support matrix of `main`'s README, and
**one case written here has been run with it** (a closed 8,000-cell air cavity, 100 steps, a fixed
step and upwind: within 5e-5 of each field's range of `foamRun` on the same case; ADR-0062, the M4
addendum's check). The adaptive step, `linearUpwind` velocity and slip walls below follow the
README's own checks against `foamRun` (hotRoomBoussinesq, 2026-12-20), not a run of a case written
here. The fluid writer writes the case; what differs for this engine is below.

It reads far less than `foamRun` does, so this engine takes one kind of case: **a closed volume of
a Boussinesq fluid in laminar flow, transient**, with a fixed or an adaptive time step. Natural
convection in a cavity is that case. Everything else is refused here by name, before a file is
written:

* **a steady run.** The fluid writer's Boussinesq case solves internal energy (`eConst`), and
  gpuFluidFoam's steady path was checked against `foamRun` with enthalpy (`hConst`) only.
* time averages, more than one core, several regions;
* a density that is constant (`rhoConst`) or an ideal gas (this writer's is `hePsiThermo` on `p`;
  gpuFluidFoam's own perfect gas is `heRhoThermo` on `p_rgh`, and steady only);
* a turbulence model. gpuFluidFoam has kEpsilon with wall functions, but the turbulence writer
  starts a model from an inlet or a moving wall (`turbulence.validate`) and gpuFluidFoam takes
  neither, so no turbulent case can reach it from here;
* any boundary that is not a still or slip wall: inlets, outlets, openings, symmetry, moving and
  rough walls;
* a wall temperature that is not one fixed value or adiabatic (a heat flux, convection, a value
  that varies in time, a wall shared with a solid);
* body zones, radiation, a viscosity law (the fluid writer's own checks refuse these for any
  engine not on their lists), and a mesh above the non-orthogonality limit, whose limited
  gradient and Laplacian it does not read.

**What the case differs in** (each because the program refuses the fluid writer's own choice):

1. `div(phi,e)` is `Gauss upwind` (the writer's is `linearUpwind`), and `div(phi,K)` and the
   pressure work `div(phi,(p|rho))` `Gauss linear` (the writer's pressure work is upwind); the
   velocity keeps the writer's `linearUpwind grad(U)`. **First-order energy convection smears a
   thermal plume**: a temperature here is coarser than the CPU engine's on the same mesh.
2. `nOuterCorrectors 1` (the writer's is 2) with `nCorrectors 2`: PISO, as its validation ran.
3. **No `system/fvConstraints`**: it refuses the file, so the temperature limit that keeps a
   Boussinesq density positive (`fluid.temperature_limits`) is not there. A case whose walls are
   far from the reference temperature can leave the approximation unnoticed.
4. The pressure solver is its own gpuAMG, or AmgX with `pressure_solver: gpu`; `gpuAMG` is
   always written (`yes` or `no`), so the choice holds whatever the program's default becomes.

**Monitors are read after the run** (`stokes.compile.monitors.AFTER_RUN_ENGINES`): the program
copies its fields off the GPU only when it writes them, so a function object evaluated every step
would read the last written time.
"""

from __future__ import annotations

from stokes.compile.errors import CompileUnsupported
from stokes.compile.foam import Entry, Word
from stokes.compile.snapshot import SolveSnapshot

from .features import refuse_openfoam_only

ENGINE = "gpu.fluid"
#: The program the agent runs: built beside gpuSimpleFoam, in FoamWin's `bin/amgx` once shipped.
APPLICATION = "gpuFluidFoam"
#: The momentum models a case can reach it with (its kEpsilon cannot: the module docstring).
TURBULENCE: tuple[str, ...] = ("laminar",)
#: The condition kinds it has a condition for: a still wall, or a slip wall (U `slip`, p_rgh
#: `fixedFluxPressure`, both in its README's boundary list).
KINDS: tuple[str, ...] = ("wall", "unassigned", "slip_wall")
#: The mesh patch types it reads.
PATCH_TYPES = frozenset({"wall", "patch"})
#: The wall temperature conditions it reads: one fixed value, or adiabatic.
THERMAL: tuple[str, ...] = ("fixedValue", "zeroGradient")
#: PISO correctors a step, as gpuFluidFoam's transient validation ran.
CORRECTORS = 2
#: The convection scheme of the energy: first-order upwind, all it reads for `e` and `h`.
CONVECTION = "upwind"
#: The velocity's: `linearUpwind` on plain `Gauss linear` gradients, which it reads.
MOMENTUM = "linearUpwind grad(U)"
#: Where a run it cannot do should go instead.
ALTERNATIVE = "choose the OpenFOAM 14 thermal engine (of14.fluid)"

_DENSITY = {
    "constant": "a constant density (rhoConst), which it does not read",
    "ideal_gas": "an ideal gas written on p (hePsiThermo), which it does not read",
}


def on_gpu_fluid(snap: SolveSnapshot) -> bool:
    return snap.engine == ENGINE


def _refuse(message: str, fix: str = "", **details: object) -> CompileUnsupported:
    """A refusal that names the program, what it cannot do, and the ways out (``fix`` first)."""
    way_out = f"{fix}, or {ALTERNATIVE}" if fix else ALTERNATIVE
    return CompileUnsupported(
        f"{APPLICATION} {message}; {way_out}",
        details={"code": "compile.unsupported", "engine": ENGINE, **details},
    )


def validate(snap: SolveSnapshot) -> None:
    """Refuse what gpuFluidFoam does not implement, naming it (see the module docstring)."""
    if not snap.transient:
        raise _refuse(
            "is offered for transient runs only: a steady run of this case solves internal "
            "energy, and its steady path has been checked with enthalpy only"
        )
    if snap.cores != 1:
        raise _refuse(f"runs in one process on one GPU; set Cores to 1 (got {snap.cores})")
    if snap.regions:
        raise _refuse("solves one fluid region")
    if snap.density_model != "boussinesq":
        what = _DENSITY.get(snap.density_model, f"the density model {snap.density_model}")
        raise _refuse(
            f"reads a Boussinesq fluid, and this case has {what}",
            "set the density model to Boussinesq",
            density_model=snap.density_model,
        )
    if snap.turbulence not in TURBULENCE:
        raise _refuse(
            f"is offered for laminar flow only ({snap.turbulence} was asked for): a turbulence "
            "model here starts from an inlet or a moving wall, and it takes neither",
            turbulence=snap.turbulence,
        )
    if snap.average:
        raise _refuse(
            "copies its fields off the GPU only when it writes them, so a time average taken "
            "every step would be of the written times alone",
            "turn the averages off",
            setting="average",
        )
    if snap.non_orthogonal:
        raise _refuse(
            "reads plain Gauss linear gradients and corrected Laplacians, and this mesh's "
            "non-orthogonality needs the limited ones"
        )
    _validate_patches(snap)


def _validate_patches(snap: SolveSnapshot) -> None:
    refuse_openfoam_only(snap.patches, snap.initial, APPLICATION, ALTERNATIVE, ENGINE)
    for c in snap.patches:
        if c.kind not in KINDS:
            raise _refuse(
                "solves a closed volume: every boundary is a still or slip wall, and "
                f"{c.name!r} is a {c.kind.replace('_', ' ')}",
                patch=c.name,
            )
        if c.patch_type not in PATCH_TYPES:
            raise _refuse(f"does not read {c.patch_type} patches ({c.name!r})", patch=c.name)
        if c.thermal not in THERMAL:
            raise _refuse(
                f"reads a wall temperature that is one fixed value or adiabatic; {c.name!r} has "
                f"{c.thermal}",
                patch=c.name,
                thermal=c.thermal,
            )
        if c.temperature_profile is not None:
            raise _refuse(
                f"takes constant boundary values; the temperature of {c.name!r} varies in time",
                patch=c.name,
            )


def gpu_amg(snap: SolveSnapshot) -> Entry:
    """`gpuAMG yes|no;` in a pressure solver's dictionary. **gpuAMG unless AmgX is asked for**
    (`pressure_solver: gpu`): the program's own default in transient runs, and several times
    faster a step there on every mesh measured (ADR-0062, the M4 addendum). Always written, so an
    older build's default cannot change what the case asks for."""
    return Entry("gpuAMG", Word("no" if snap.pressure_solver == "gpu" else "yes"))
