"""Thermal radiation in a Foundation 14 fluid case: P1 and fvDOM (ADR-0058).

The energy equation gets OpenFOAM's `radiation` fvModel, which solves for the incident radiation
and adds the gas's absorption less its emission. Two models:

* **P1** solves one diffusion equation for the incident radiation `G`. It suits an absorbing gas
  (absorption coefficient times size of about 1 or more). Its diffusion coefficient is `1/(3a)`,
  so it has no answer for a transparent gas, and `validate` refuses one.
* **fvDOM** solves the intensity along a set of directions, at any absorption, zero included.

**The wall has to be told.** OpenFOAM puts the radiative flux into a wall in the field `qr`
(positive into the wall) and a temperature condition reads it only where it is named. Left alone,
`zeroGradient` and `coupledTemperature` ignore it: the radiation reaching the wall disappears from
the energy balance and nothing warns. So with radiation on, `wall_temperature` writes an adiabatic,
heat-flux or convection wall as `externalTemperature` with `qr qr`, the fluid side of a conjugate
wall as `coupledTemperature` with `qr qr`, and `solid_interface` gives the solid side `qrNbr qr`.

**Where the keywords come from:** FoamWin win.19's `etc/templates/nonConformalCHT`
(`templates/materials/air/radiationProperties`, `templates/0/fluid/G` and `IDefault`,
`constant/thermalRadiation`), OpenFOAM 14's tutorials `fluid/hotRadiationRoom` and
`hotRadiationRoomFvDOM`, and the usage tables in the headers of `fvDOM`, `MarshakRadiation`,
`MarshakRadiationFixedTemperature`, `greyDiffusiveRadiation`, `coupledTemperature`,
`externalTemperature`, `wallHeatFlux` and `uniform`. The tutorials' `libs` entry is left out (the
case lint refuses it); the agent loads the library (`stokes_agent.jobs.wants_radiation`).

Pure functions of the snapshot; standard library only.
"""

from __future__ import annotations

import math
from typing import Any

from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.foam import Dict, Entry, FuncInclude, Raw, Word, render_file
from stokes.compile.snapshot import (
    CONSTRAINT_KINDS,
    MULTI_REGION_ENGINE,
    PatchCondition,
    RadiationCase,
    SolveSnapshot,
)

#: In the run basis of a case with radiation, so a change here marks only those runs stale.
WRITER_VERSION = "of14-radiation/1"

MODELS: tuple[str, ...] = ("P1", "fvDOM")
#: The engines radiation runs on: the thermal engine, and its multi-region case.
ENGINES: tuple[str, ...] = ("of14.fluid", MULTI_REGION_ENGINE)

#: The most ray directions a case may ask for (3D): each one is a field and an equation.
MAX_RAYS = 512
#: fvDOM's own loop over the directions: it repeats while reflections between walls settle.
DOM_TOLERANCE = 1e-3
DOM_MAX_ITERATIONS = 5

#: The walls whose temperature follows the radiation they take in.
WALL_KINDS: tuple[str, ...] = ("wall", "slip_wall", "unassigned")
#: The under-relaxation of a wall temperature with none given; `stokes.run.radiation` works one out
#: for each wall (`PatchCondition.radiation_relaxation`), and says why it is needed.
WALL_RELAXATION = 0.05

#: The function that integrates a patch's heat: `postProcessing/[<region>/]heat_<patch>/`, rows
#: `time, wallHeatFlux, qr` in W (`stokes.api.commands.results_heat` reads them).
HEAT_PREFIX = "heat_"
#: The field an opening's own radiation temperature is kept in (`functions`).
OPENING_FIELD = "Tradiation_"

_DIMS_FLUX = Raw("[1 0 -3 0 0 0 0]")
_DIMS_TEMPERATURE = Raw("[0 0 0 1 0 0 0]")


def basis(snap: SolveSnapshot) -> str:
    """This writer's part of the run basis: empty without radiation, so no other run moves."""
    fluids = (snap, *(region.fluid for region in snap.regions if region.fluid is not None))
    on = any(fluid.radiation is not None for fluid in fluids)
    return f"+{WRITER_VERSION}" if on else ""


def rays(case: RadiationCase) -> int:
    """fvDOM's directions in 3D (a planar 2D mesh uses `4 * azimuthal`)."""
    return 4 * case.azimuthal * case.polar


# ---------------------------------------------------------------------- what a case can carry


def validate(snap: SolveSnapshot) -> None:
    """Refuse a radiation case the engine cannot run, or would answer wrongly, by name."""
    case = snap.radiation
    if case is None:
        return
    refuse_engine(snap.engine)
    validate_case(case)
    for condition in snap.patches:
        _validate_patch(case, condition)


def validate_case(case: RadiationCase) -> None:
    """The model's own values, whatever the mesh (`solve.check` asks this before there is one)."""
    if case.model not in MODELS:
        raise CompileUnsupported(
            f"{case.model!r} is not a radiation model; use {' or '.join(MODELS)}",
            details={"code": "compile.unsupported", "radiation": case.model},
        )
    if not math.isfinite(case.absorption) or case.absorption < 0:
        raise CompileInvalid(
            f"the absorption coefficient must be zero or more; got {case.absorption}",
            details={"code": "compile.invalid", "absorption_coefficient": case.absorption},
        )
    if not 0 < case.emissivity <= 1:
        raise _emissivity("the default wall emissivity", case.emissivity)
    if case.interval < 1:
        raise CompileInvalid(
            f"the radiation is solved every 1 iteration or more; got {case.interval}",
            details={"code": "compile.invalid", "radiation_interval": case.interval},
        )
    if case.model == "P1" and case.absorption == 0:
        raise CompileUnsupported(
            "the P1 radiation model needs a gas that absorbs: with an absorption coefficient of "
            "zero the gas is transparent, which P1 cannot represent. Use fvDOM, or give the "
            "gas's absorption coefficient",
            details={"code": "compile.unsupported", "radiation": "P1", "absorption": 0.0},
        )
    # **An even number of polar angles.** With an odd one the middle band of directions straddles
    # the xy plane, its mean direction has no z component, and a wall facing z emits and receives
    # too little: 9.5 % less at the 5 bands OpenFOAM's tutorial uses (the sum of `n . dAve` over
    # the outgoing directions, against pi).
    if case.model == "fvDOM" and (
        case.azimuthal < 1 or case.polar < 2 or case.polar % 2 or rays(case) > MAX_RAYS
    ):
        raise CompileInvalid(
            "fvDOM needs at least 1 azimuthal angle per quarter turn and an even number of polar "
            f"angles, at most {MAX_RAYS} directions in all; got {case.azimuthal} and {case.polar}",
            details={
                "code": "compile.invalid",
                "radiation_azimuthal": case.azimuthal,
                "radiation_polar": case.polar,
            },
        )


def _validate_patch(case: RadiationCase, condition: PatchCondition) -> None:
    """A patch's own values, and the two kinds of patch fvDOM has no condition for.

    **No symmetry plane.** A scalar field's `symmetry` condition is zero gradient, so a ray meets
    the plane and passes on instead of coming back as its mirror image; **no wedge**, which fvDOM
    itself stops on.
    """
    value, at = condition.emissivity, condition.radiation_temperature
    if value is not None and not 0 < value <= 1:
        raise _emissivity(f"the emissivity of {condition.name!r}", value)
    if at is not None and not 0 < at < math.inf:
        raise CompileInvalid(
            f"the opening {condition.name!r} needs a radiation temperature above 0 K; got {at}",
            details={"code": "compile.invalid", "patch": condition.name},
        )
    if case.model == "fvDOM" and condition.kind in ("symmetry", "wedge"):
        what = "a symmetry plane" if condition.kind == "symmetry" else "an axisymmetric wedge"
        raise CompileUnsupported(
            f"fvDOM does not reflect its rays at {what} ({condition.name!r}): mesh the whole "
            "shape, or use the P1 radiation model if the gas absorbs",
            details={
                "code": "compile.unsupported",
                "radiation": "fvDOM",
                "patch": condition.name,
                "kind": condition.kind,
            },
        )


def refuse_other_engines(snap: SolveSnapshot) -> None:
    """Refuse a case with radiation anywhere in it on an engine that does not solve it."""
    fluids = (snap, *(region.fluid for region in snap.regions if region.fluid is not None))
    if any(fluid.radiation is not None for fluid in fluids):
        refuse_engine(snap.engine)


def refuse_engine(engine: str) -> None:
    """Refuse radiation on an engine that does not solve it, naming the engine."""
    if engine not in ENGINES:
        raise CompileUnsupported(
            f"{engine} does not solve radiation; use of14.fluid, or set Radiation to none",
            details={"code": "compile.unsupported", "engine": engine, "radiation": True},
        )


def _emissivity(what: str, value: float) -> CompileInvalid:
    return CompileInvalid(
        f"{what} must be above 0 and at most 1; got {value}",
        details={"code": "compile.invalid", "emissivity": value},
    )


# ---------------------------------------------------------------------- the files


def files(snap: SolveSnapshot) -> dict[str, str]:
    """`constant/radiationProperties` and the model's own field, or nothing without radiation."""
    case = snap.radiation
    if case is None:
        return {}
    name = "G" if case.model == "P1" else "IDefault"
    field = Dict(
        (
            Entry("dimensions", _DIMS_FLUX),
            Entry("internalField", Raw("uniform 0")),
            Entry(
                "boundaryField",
                Dict(tuple(Entry(c.name, _radiation_patch(case, c)) for c in snap.patches)),
            ),
        )
    )
    return {
        "constant/radiationProperties": render_file(
            "radiationProperties", _properties(case), location="constant"
        ),
        f"0/{name}": render_file(name, field, cls="volScalarField", location="0"),
    }


def _properties(case: RadiationCase) -> Dict:
    items: list[Any] = [
        Entry("radiationModel", Word(case.model)),
        Entry("solverFreq", case.interval),
        Entry("absorptionEmissionModel", Word("constant")),
        # A grey gas emits as it absorbs (Kirchhoff), so both coefficients are the one given.
        Entry(
            "constant",
            Dict(
                (
                    Entry("absorptivity", float(case.absorption)),
                    Entry("emissivity", float(case.absorption)),
                    Entry("E", 0),
                )
            ),
        ),
    ]
    if case.model == "fvDOM":
        items.append(
            Entry(
                "fvDOM",
                Dict(
                    (
                        Entry("nPhi", case.azimuthal),
                        Entry("nTheta", case.polar),
                        Entry("tolerance", DOM_TOLERANCE),
                        Entry("maxIter", DOM_MAX_ITERATIONS),
                    )
                ),
            )
        )
    items += [Entry("scatterModel", Word("none")), Entry("sootModel", Word("none"))]
    return Dict(tuple(items))


def _radiation_patch(case: RadiationCase, condition: PatchCondition) -> Dict:
    """A grey diffuse wall, or a black opening at its own or its given temperature."""
    if condition.kind in CONSTRAINT_KINDS:
        return Dict((Entry("type", Word(condition.patch_type)),))
    wall = condition.kind in WALL_KINDS
    value = case.emissivity if condition.emissivity is None else condition.emissivity
    at = None if wall else condition.radiation_temperature
    items: list[Entry]
    if case.model == "P1":
        items = [Entry("type", Word("MarshakRadiation"))]
        if at is not None:
            items = [
                Entry("type", Word("MarshakRadiationFixedTemperature")),
                Entry("Trad", Raw(f"uniform {float(at)}")),
            ]
    else:
        items = [Entry("type", Word("greyDiffusiveRadiation"))]
        if at is not None:
            items.append(Entry("T", Word(OPENING_FIELD + condition.name)))
    items += [
        Entry("emissivityMode", Word("lookup")),
        Entry("emissivity", Raw(f"uniform {float(value if wall else 1.0)}")),
        Entry("value", Raw("uniform 0")),
    ]
    return Dict(tuple(items))


def models(snap: SolveSnapshot) -> tuple[Entry, ...]:
    """The radiation's entry of `constant/fvModels`, which the body zones' writer puts with the
    devices' heat and its own (`zones.files`): one file, so one writer."""
    if snap.radiation is None:
        return ()
    return (Entry("radiation", Dict((Entry("type", Word("radiation")),))),)


# ---------------------------------------------------------------------- the wall temperature


def wall_temperature(snap: SolveSnapshot, condition: PatchCondition, start: Raw) -> Dict | None:
    """The `0/T` entry of a wall that takes the radiative flux in, or None for the usual one.

    A wall held at a temperature and an opening need nothing: the flux leaves through them whatever
    it is. Every other wall balances it against conduction, so it has to read `qr`.
    """
    own = snap.radiation is not None
    if condition.thermal == "coupled" and (own or condition.neighbour_radiates):
        # A fluid left out of the radiation still takes the flux of a radiating one beside it.
        both = bool(condition.neighbour_radiates)
        return _coupled(start, own=own, neighbour=both, relaxation=relaxation_of(condition))
    if not own or condition.kind not in WALL_KINDS:
        return None
    given: tuple[Entry, ...]
    if condition.thermal == "zeroGradient":
        given = (Entry("q", Raw("constant 0")),)
    elif condition.thermal == "heatFlux":
        given = (Entry("q", Raw(f"constant {float(condition.heat_flux or 0.0)}")),)
    elif condition.thermal == "convection":
        given = (
            Entry("h", Raw(f"uniform {float(condition.heat_transfer_coefficient or 0.0)}")),
            Entry("Ta", Raw(f"constant {float(condition.ambient_temperature or 0.0)}")),
        )
    else:
        return None
    return Dict(
        (
            Entry("type", Word("externalTemperature")),
            *given,
            Entry("qr", Word("qr")),
            Entry("relaxation", relaxation_of(condition)),
            Entry("value", start),
        )
    )


def relaxation_of(condition: PatchCondition) -> float:
    given = condition.radiation_relaxation
    return WALL_RELAXATION if given is None else given


def solid_interface(wall: PatchCondition | None, start: Raw) -> Dict:
    """A solid's side of a conjugate wall: the fluid's `qr` arrives from the other side.
    ``wall`` is the radiating fluid's side of it, None beside a fluid that does not radiate."""
    if wall is None:
        return _coupled(start, own=False, neighbour=False)
    return _coupled(start, own=False, neighbour=True, relaxation=relaxation_of(wall))


def _coupled(start: Raw, *, own: bool, neighbour: bool, relaxation: float = 1.0) -> Dict:
    flux = (
        *((Entry("qr", Word("qr")),) if own else ()),
        *((Entry("qrNbr", Word("qr")),) if neighbour else ()),
    )
    relaxed = (Entry("qrRelaxation", relaxation),) if flux else ()
    return Dict(
        (
            Entry("type", Word("coupledTemperature")),
            *flux,
            *relaxed,
            Entry("value", start),
        )
    )


# ---------------------------------------------------------------------- system/


def augment_schemes(base: Dict, snap: SolveSnapshot) -> Dict:
    """The ray equations' convection (the tutorial's), first order on a non-orthogonal mesh."""
    if snap.radiation is None or snap.radiation.model != "fvDOM":
        return base
    scheme = "upwind" if snap.non_orthogonal else "linearUpwind grad(Ii_h)"
    return _append(base, "divSchemes", (Entry("div(Ji,Ii_h)", Raw(f"bounded Gauss {scheme}")),))


def augment_solution(base: Dict, snap: SolveSnapshot) -> Dict:
    """The radiation's linear solver, and its field in a steady run's convergence test."""
    case = snap.radiation
    if case is None:
        return base
    p1 = case.model == "P1"
    solver = Dict(
        (
            Entry("solver", Word("PCG" if p1 else "PBiCGStab")),
            Entry("preconditioner", Word("DIC" if p1 else "DILU")),
            Entry("tolerance", 1e-8),
            Entry("relTol", 0.01),
        )
    )
    result = _append(base, "solvers", (Entry('"G.*"' if p1 else '"Ii.*"', solver),))
    if snap.transient:
        return result
    field = "G" if p1 else '"ILambda.*"'
    target = Entry(field, snap.residual_target)
    result = _append_in(result, "PIMPLE", "residualControl", (target,))
    if p1:  # P1 solves G without relaxing it
        return result
    # The directions hardly depend on each other, so relaxing them only slows them.
    return _append_in(result, "relaxationFactors", "equations", (Entry(field, 1),))


def _append(base: Dict, section: str, entries: tuple[Entry, ...]) -> Dict:
    """``base`` with ``entries`` added at the end of one of its sub-dictionaries."""
    return Dict(
        tuple(
            Entry(item.key, Dict((*item.value.items, *entries)))
            if isinstance(item, Entry) and item.key == section and isinstance(item.value, Dict)
            else item
            for item in base.items
        )
    )


def _append_in(base: Dict, outer: str, inner: str, entries: tuple[Entry, ...]) -> Dict:
    return Dict(
        tuple(
            Entry(item.key, _append(item.value, inner, entries))
            if isinstance(item, Entry) and item.key == outer and isinstance(item.value, Dict)
            else item
            for item in base.items
        )
    )


def functions(snap: SolveSnapshot, region: str = "") -> tuple[Any, ...]:
    """The heat through every patch, split, each iteration; and the openings' own temperatures.

    `wallHeatFlux` is conduction into the fluid less `qr`, so its integral is a wall's whole heat
    and the second column says how much of it is radiation. On an opening the first column is zero
    (it is not a wall) and the second is what radiates out through it.

    **An opening at a given temperature (fvDOM).** `greyDiffusiveRadiation` reads its temperature
    from a field by name, so the `uniform` function makes one of that name. It runs before the
    first iteration, and its library is the one `wallHeatFlux`'s own configuration loads.
    """
    case = snap.radiation
    if case is None:
        return ()
    tail = f", region={region}" if region else ""
    items: list[Any] = [
        FuncInclude(
            f"wallHeatFlux(executeControl=timeStep, writeControl=none{tail})",
            "the heat each wall gives the fluid",
        )
    ]
    for condition in snap.patches:
        if condition.kind in CONSTRAINT_KINDS:
            continue
        if case.measured and condition.name not in case.measured:
            continue
        items.append(
            FuncInclude(
                f"patchIntegrate(funcName={HEAT_PREFIX}{condition.name}, patch={condition.name}, "
                f"fields=(wallHeatFlux qr){tail})",
                f"heat through {condition.name}: all of it, and the radiation into it",
            )
        )
        at = condition.radiation_temperature
        if case.model == "fvDOM" and at is not None and condition.kind not in WALL_KINDS:
            items.append(_uniform_temperature(OPENING_FIELD + condition.name, at, region))
    return tuple(items)


def _uniform_temperature(name: str, value: float, region: str) -> Entry:
    return Entry(
        name,
        Dict(
            (
                Entry("type", Word("uniform")),
                *((Entry("region", Word(region)),) if region else ()),
                Entry("fieldType", Word("volScalarField")),
                Entry("field", Word(name)),
                Entry("dimensions", _DIMS_TEMPERATURE),
                Entry("value", float(value)),
                Entry("executeControl", Word("timeStep")),
                Entry("writeControl", Word("none")),
            )
        ),
    )
