"""The `gpu.species` engine: inert ideal-gas mixing run by gpuSpeciesFoam on one GPU (ADR-0062 M4b).

gpuSpeciesFoam (github.com/dhanninacs/gpuSimpleFoam, `src/gpuSpeciesFoam`) is `foamRun -solver
multicomponentFluid` for **inert** species with each time step on the GPU. **It is experimental
and is not on that repository's default branch yet**: this module mirrors the support matrix of
the README on its species branch (2026-12), and **one case written here has been run with it**
against `foamRun` (ADR-0062, the M4b addendum). The species engine's writer (`fluid` with
`species`) writes the case; what differs for this engine is below.

The program has two paths. The first (`rhoConst`, buoyant, `p_rgh`, a closed box) cannot be
reached from here: the species writer writes an ideal gas without gravity only. **The second is
this engine**: `hePsiThermo`, `multicomponentMixture`, `sutherland`, `janaf`, `perfectGas`,
`sensibleEnthalpy` (what the species writer writes, ADR-0052 decision 3), with inlets and
outlets, `Euler`, a fixed or an adaptive step. Everything else is refused here by name, before a
file is written:

* **reactions**: `reactionModel none` only. The writer's `chemistryProperties` (`chemistry off`)
  stays in the case; the program does not refuse it (measured);
* a steady run, more than one core, several regions, a turbulence model, time averages;
* a mesh above the non-orthogonality limit (its limited gradient and Laplacian are refused);
* boundaries other than still walls, velocity inlets and pressure outlets, and 2D `empty`
  patches: a pressure inlet (the writer's `totalPressure` on an ideal gas names `psi`, which the
  program refuses), mass-flow inlets and outlets (`flowRateInletVelocity`), slip
  walls, symmetry and wedge patches, devices, moving or rough walls;
* an inlet or outlet value that varies in time, a developed or swirling inlet, an inlet that faces
  several ways (`surfaceNormalFixedValue`). A volume-flow inlet is written as its mean velocity
  (`fixed_velocity`), as the other GPU engines are given it;
* a wall temperature that is not one fixed value or adiabatic (a heat flux, convection);
* body zones and radiation (their own checks refuse any engine not on their lists).

**What the case differs in** (each because the program refuses the writer's own choice, measured
on the run-through case):

1. `nOuterCorrectors 1` (the writer's is 2) with `nCorrectors 2`: PISO.
2. **No `system/fvConstraints`**: it refuses the file, so the temperature limit
   (`fluid.T_LIMITS`, 1 K to 5000 K) is not there. The mechanism's own thermo range still refuses
   a fixed temperature outside it (`species._check_temperatures`).
3. The pressure solver is its own gpuAMG, or AmgX with `pressure_solver: gpu`; `gpuAMG` is
   always written (`yes` or `no`) in `p` and `pFinal`.

**Monitors are read after the run** (`stokes.compile.monitors.AFTER_RUN_ENGINES`): the program
copies its fields off the GPU only when it writes them. The openings' own flow functions stay in
the case; between written times their rows repeat the last written fields.
"""

from __future__ import annotations

import dataclasses

from stokes.compile.errors import CompileUnsupported
from stokes.compile.foam import Entry, Word
from stokes.compile.snapshot import PatchCondition, SolveSnapshot

from .features import used_by

ENGINE = "gpu.species"
#: The program the agent runs: built beside gpuSimpleFoam, in FoamWin's `bin/amgx` once shipped.
APPLICATION = "gpuSpeciesFoam"
#: The momentum models it reads: laminar (`Stokes`).
TURBULENCE: tuple[str, ...] = ("laminar",)
#: The condition kinds it has a condition for (a volume-flow inlet reaches the writer as a velocity
#: inlet with its mean speed).
KINDS: tuple[str, ...] = (
    "velocity_inlet",
    "volume_flow_inlet",
    "pressure_outlet",
    "wall",
    "unassigned",
    "empty",
)
#: The mesh patch types it reads (no symmetry, wedge, cyclic or processor patches).
PATCH_TYPES = frozenset({"wall", "patch", "empty"})
#: The temperature conditions it reads: a fixed value, adiabatic, and an outlet's backflow value.
THERMAL: tuple[str, ...] = ("fixedValue", "zeroGradient", "inletOutlet")
#: PISO correctors a step: the writer's, and within the program's 1 to 8.
CORRECTORS = 2
#: Where a run it cannot do should go instead.
ALTERNATIVE = "choose the OpenFOAM 14 species engine (of14.multicomponentFluid)"


def on_gpu_species(snap: SolveSnapshot) -> bool:
    return snap.engine == ENGINE


def _refuse(message: str, fix: str = "", **details: object) -> CompileUnsupported:
    """A refusal that names the program, what it cannot do, and the ways out (``fix`` first)."""
    way_out = f"{fix}, or {ALTERNATIVE}" if fix else ALTERNATIVE
    return CompileUnsupported(
        f"{APPLICATION} {message}; {way_out}",
        details={"code": "compile.unsupported", "engine": ENGINE, **details},
    )


def validate(snap: SolveSnapshot) -> None:
    """Refuse what gpuSpeciesFoam does not implement, naming it (see the module docstring)."""
    if snap.species is not None and snap.species.reactions:
        raise _refuse(
            "transports inert species only (reactionModel none), and this case has reactions",
            "turn the reactions off",
            setting="reactions",
        )
    if not snap.transient:
        raise _refuse("is transient only", "enable Transient simulation", setting="transient")
    if snap.cores != 1:
        raise _refuse(f"runs in one process on one GPU; set Cores to 1 (got {snap.cores})")
    if snap.regions:
        raise _refuse("solves one fluid region")
    if snap.turbulence not in TURBULENCE:
        raise _refuse(
            f"is offered for laminar flow only ({snap.turbulence} was asked for)",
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
    for c in snap.patches:
        if c.kind not in KINDS:
            raise _refuse(
                "has still walls, velocity inlets and pressure outlets, and no condition for the "
                f"{c.kind.replace('_', ' ')} {c.name!r}",
                patch=c.name,
            )
        if c.patch_type not in PATCH_TYPES:
            raise _refuse(f"does not read {c.patch_type} patches ({c.name!r})", patch=c.name)
        for words in used_by(c):
            raise _refuse(f"has no condition for {words} ({c.name!r})", patch=c.name)
        if c.kind == "velocity_inlet" and c.normal_speed is not None:
            raise _refuse(
                f"reads a fixed inlet velocity, and {c.name!r} faces several ways (a speed normal "
                "to each face)",
                "split it into one boundary per plane",
                patch=c.name,
            )
        if (
            c.velocity_profile is not None
            or c.pressure_profile is not None
            or c.temperature_profile is not None
        ):
            raise _refuse(
                f"takes constant boundary values; a value on {c.name!r} varies in time",
                patch=c.name,
            )
        if c.kind not in ("empty",) and c.thermal not in THERMAL:
            raise _refuse(
                f"reads a temperature that is a fixed value, adiabatic or an outlet's backflow "
                f"value; {c.name!r} has {c.thermal}",
                patch=c.name,
                thermal=c.thermal,
            )


def fixed_velocity(condition: PatchCondition) -> PatchCondition:
    """A volume-flow inlet as its mean velocity: the program refuses `flowRateInletVelocity`.
    The snapshot already does this for an engine that is not OpenFOAM's own (`exact_flow`); this
    is for a snapshot built for the CPU engine and handed to this writer."""
    if condition.volume_flow is None:
        return condition
    return dataclasses.replace(condition, volume_flow=None)


def gpu_amg(snap: SolveSnapshot) -> Entry:
    """`gpuAMG yes|no;` in a pressure solver's dictionary: gpuAMG, the program's own default,
    unless AmgX is asked for (`pressure_solver: gpu`). Always written."""
    return Entry("gpuAMG", Word("no" if snap.pressure_solver == "gpu" else "yes"))
