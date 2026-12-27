"""The `gpu.simple` engine: the incompressible case, run by gpuSimpleFoam on one GPU (ADR-0054).

gpuSimpleFoam (github.com/dhanninacs/gpuSimpleFoam; FoamWin `bin/amgx/gpuSimpleFoam.exe` from
v14.0.0-win.13) is `foamRun -solver incompressibleFluid` for steady cases with the whole SIMPLE
iteration on the GPU. It reads the case `foamRun` reads, so the incompressible writer writes it,
with three differences measured on Stokes' own duct (2026-12-11, kEpsilon and realizableKE, 40k
cells: the converged fields matched `foamRun`'s to 0.07 % in U and 0.4 % in p, in 3 s against 15 s):

1. **SIMPLE, not SIMPLEC.** Every FoamWin release up to win.21 has a gpuSimpleFoam that refuses
   `consistent yes`, so the case relaxes the pressure (0.3) and the equations (0.7), the steady
   tutorial's SIMPLE factors; the user's `relax_*` replace them (ADR-0045). gpuSimpleFoam's `main`
   reads SIMPLEC since 2026-12-20 (checked against foamRun to 1e-11 on pitzDailySteady); the case
   moves to it once a FoamWin release carries it and the agent can tell the two builds apart.
2. **`inletOutlet` at a pressure outlet** for U, in place of `pressureInletOutletVelocity`, which
   gpuSimpleFoam does not implement. The two are the same while no flow comes back in.
3. **The pressure solver** is AmgX unless the user picks gpuAMG (`pressure_solver: gpu_amg`; FoamWin
   v14.0.0-win.17). `gpuAMG yes;` or `gpuAMG no;` is always written in the `p` dictionary: the
   programs' own default differs between builds, and must not replace what the case asks for.

Everything gpuSimpleFoam does not implement is refused here by name rather than left to stop the
solver at start-up: a transient run, more than one core, energy, a model other than laminar,
kEpsilon, realizableKE or kOmegaSST (FoamWin win.18; the agent refuses it on an older install), a
mass-flow or several-plane inlet, a velocity varying in time, and the
2D and coupled patch types, and the conditions only OpenFOAM's own solvers have (moving, rotating,
rough and convective walls, developed and swirling inlets, pressure inlets, mass-flow outlets;
`features`). Its support matrix is in its README.
"""

from __future__ import annotations

from stokes.compile.errors import CompileUnsupported
from stokes.compile.foam import Dict, Entry, Raw, Word
from stokes.compile.snapshot import InitialFields, PatchCondition, SolveSnapshot

from .features import refuse_openfoam_only

ENGINE = "gpu.simple"
#: The program the agent runs; FoamWin installs it in `bin/amgx`.
APPLICATION = "gpuSimpleFoam"
#: The momentum models gpuSimpleFoam implements.
TURBULENCE: tuple[str, ...] = ("laminar", "kEpsilon", "realizableKE", "kOmegaSST")
#: The condition kinds whose OpenFOAM conditions gpuSimpleFoam implements.
KINDS: tuple[str, ...] = (
    "velocity_inlet",
    "pressure_outlet",
    "wall",
    "slip_wall",
    "symmetry",
    "unassigned",
)
#: The mesh patch types it reads (no 2D, wedge, cyclic or processor patches).
PATCH_TYPES = frozenset({"patch", "wall", "symmetry", "symmetryPlane"})
#: What its coupled mode reads besides (win.18, its README's support matrix): 2D cases' `empty`
#: patches, and `mappedWall` on the fluid side of a conjugate interface. ADR-0055.
COUPLED_KINDS: tuple[str, ...] = (*KINDS, "empty")
COUPLED_PATCH_TYPES = PATCH_TYPES | {"empty", "mappedWall"}
#: SIMPLE's factors when the user sets none: the steady tutorials' pressure and equations.
RELAX_PRESSURE = 0.3
RELAX_EQUATIONS = 0.7


def on_gpu_simple(snap: SolveSnapshot) -> bool:
    return snap.engine == ENGINE


def gpu_amg(snap: SolveSnapshot) -> Entry:
    """`gpuAMG yes|no;` in a pressure solver's dictionary, for this engine and `gpu.pimple`: AmgX
    unless gpuAMG is asked for (ADR-0054 decision 4). Always written: gpuPimpleFoam's own default
    became gpuAMG on 2026-12-20 and gpuSimpleFoam's is to follow, which would have replaced a
    chosen AmgX without a word."""
    return Entry("gpuAMG", Word("yes" if snap.pressure_solver == "gpu_amg" else "no"))


def _refuse(
    message: str,
    alternative: str = "choose the OpenFOAM 14 incompressible engine",
    engine: str = ENGINE,
    program: str = APPLICATION,
    **details: object,
) -> CompileUnsupported:
    return CompileUnsupported(
        f"{program} {message}; {alternative}",
        details={"code": "compile.unsupported", "engine": engine, **details},
    )


def validate_patches(
    patches: tuple[PatchCondition, ...],
    alternative: str = "choose the OpenFOAM 14 incompressible engine",
    engine: str = ENGINE,
    coupled: bool = False,
    initial: InitialFields | None = None,
    program: str = APPLICATION,
    time_varying: bool = False,
) -> None:
    """Refuse a boundary gpuSimpleFoam cannot read, in either of its modes (SIMPLE, or coupled
    for the `coupled.gpu` engine, ADR-0055): its condition kinds, its patch types, an inlet that
    faces several ways, and values that vary in time. gpuPimpleFoam (`time_varying`, ADR-0061)
    reads the same, and an inlet velocity or outlet pressure that varies in time besides."""
    refuse_openfoam_only(patches, initial, program, alternative, engine)
    kinds = COUPLED_KINDS if coupled else KINDS
    patch_types = COUPLED_PATCH_TYPES if coupled else PATCH_TYPES
    for c in patches:
        if c.kind not in kinds:
            raise _refuse(
                f"has no condition for the {c.kind} boundary {c.name!r}",
                alternative,
                engine,
                program,
                patch=c.name,
            )
        if c.patch_type not in patch_types:
            raise _refuse(
                f"does not read {c.patch_type} patches ({c.name!r})",
                alternative,
                engine,
                program,
                patch=c.name,
            )
        if c.kind == "velocity_inlet" and c.normal_speed is not None:
            raise _refuse(
                f"takes an inlet velocity as one vector; {c.name!r} faces several ways",
                alternative,
                engine,
                program,
                patch=c.name,
            )
        varies = c.velocity_profile is not None or c.pressure_profile is not None
        if varies and not time_varying:
            raise _refuse(
                f"takes constant boundary values; {c.name!r} varies in time",
                alternative,
                engine,
                program,
                patch=c.name,
            )


def validate(snap: SolveSnapshot) -> None:
    """Refuse what gpuSimpleFoam does not implement, naming it."""
    if snap.transient:
        raise _refuse("solves steady cases only")
    if snap.cores != 1:
        raise _refuse(f"runs in one process on one GPU; set Cores to 1 (got {snap.cores})")
    if snap.turbulence not in TURBULENCE:
        raise _refuse(
            f"implements {', '.join(TURBULENCE)}, not {snap.turbulence}",
            turbulence=snap.turbulence,
        )
    if snap.energy:
        raise _refuse("does not solve energy")
    validate_patches(snap.patches, initial=snap.initial)


def outlet_velocity() -> Dict:
    """U at a pressure outlet: zero gradient out, zero velocity back in (see the module)."""
    return Dict(
        (
            Entry("type", Word("inletOutlet")),
            Entry("inletValue", Raw("uniform (0 0 0)")),
            Entry("value", Raw("uniform (0 0 0)")),
        )
    )


def relaxation(snap: SolveSnapshot) -> Dict:
    """SIMPLE's factors, the user's in place of each where set (ADR-0045)."""
    p = RELAX_PRESSURE if snap.relax_pressure is None else snap.relax_pressure
    u = RELAX_EQUATIONS if snap.relax_velocity is None else snap.relax_velocity
    others = RELAX_EQUATIONS if snap.relax_turbulence is None else snap.relax_turbulence
    return Dict(
        (
            Entry("fields", Dict((Entry("p", p),))),
            Entry("equations", Dict((Entry("U", u), Entry('".*"', others)))),
        )
    )
