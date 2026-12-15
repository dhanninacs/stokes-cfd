"""The species engine's dictionaries (ADR-0052): mixture, chemistry, reactions and species fields.

`of14.fluid`'s writer writes the flow and energy of the gas path. For a snapshot that carries
`species`, it asks this module for the rest:

- the three CHEMKIN files `chemkinToFoam` turns into `constant/reactions` and `constant/thermo`
  as the run's first step;
- `physicalProperties`, the multicomponent ideal-gas mixture, which includes `thermo`;
- `chemistryProperties` (`seulex`, which includes `reactions`; `type gpu` for the GPU chemistry of
  ADR-0053) and `reactionProperties`;
- `0/Ydefault`, plus one `0/<species>` for every species with a non-zero value somewhere.

Pure functions of the snapshot, like every writer.

**Why the mixture is `multicomponentMixture` with `sutherland` and `janaf`:** it is the form
`chemkinToFoam` writes thermo for, and the one FoamWin's GRI-Mech counter-flow flame was verified
with (ADR-0052 decision 3).
"""

from __future__ import annotations

import math
from typing import Any

from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.foam import WORD_RE, Dict, Entry, Include, Raw, Word
from stokes.compile.snapshot import CONSTRAINT_KINDS, PatchCondition, SolveSnapshot, SpeciesCase

ENGINE = "of14.multicomponentFluid"
SOLVER = "multicomponentFluid"
#: Where the CHEMKIN inputs are staged, and what `chemkinToFoam` writes from them.
CHEMKIN_FILES = (
    "constant/chemkin/chem.inp",
    "constant/chemkin/therm.dat",
    "constant/chemkin/transport",
)
FOAM_REACTIONS = "constant/reactions"
FOAM_THERMO = "constant/thermo"
#: The `chemkinToFoam` argv after its name: exactly these, the agent allows nothing else.
CHEMKIN_ARGV = (*CHEMKIN_FILES, FOAM_REACTIONS, FOAM_THERMO)
COMBUSTION_MODELS = ("laminar", "EDC")
#: This writer's part of a species run's basis: 2 caps a reacting run's adaptive step.
WRITER_VERSION = "species/2"
#: Seconds: the longest step a reacting run's adaptive step may take (`maxDeltaT`). The Courant
#: limit alone lets a slow flow take steps far longer than ignition: a hydrogen swirl burner at a
#: tenth of its speeds (2026-12-06) grew its step to 1e-4 s at Co 0.8 and the operator-split
#: chemistry overshot to 6200 K on the first step there; 8.5e-5 s ran, and so did a run held near
#: 3.5e-5 s. Five times under the failure, which a flow fast enough to need a shorter step never
#: meets.
REACTING_MAX_DELTA_T = 2e-5
#: Below this, a mass fraction is zero for deciding which species get their own field file.
_ZERO = 1e-12


def validate(snap: SolveSnapshot) -> SpeciesCase:
    """The species block, checked; refuses what this writer cannot express."""
    case = snap.species
    if case is None:
        raise CompileInvalid(
            f"{ENGINE} needs a mechanism and a composition (the snapshot has no species)",
            details={"code": "compile.invalid"},
        )
    if snap.density_model != "ideal_gas":
        raise CompileUnsupported(
            "the species engine writes an ideal-gas mixture only",
            details={"code": "compile.unsupported", "density_model": snap.density_model},
        )
    if any(component != 0.0 for component in snap.gravity):
        raise CompileUnsupported(
            "the species engine has no buoyancy: set gravity to zero",
            details={"code": "compile.unsupported", "gravity": list(snap.gravity)},
        )
    if case.combustion_model not in COMBUSTION_MODELS:
        raise CompileUnsupported(
            f"combustion model {case.combustion_model!r}; known: {', '.join(COMBUSTION_MODELS)}",
            details={"code": "compile.unsupported"},
        )
    if case.reactions and case.combustion_model == "EDC" and snap.turbulence == "laminar":
        raise CompileInvalid(
            "the EDC combustion model needs a RAS turbulence model",
            details={"code": "compile.invalid", "turbulence": snap.turbulence},
        )
    if case.inert not in case.species:
        raise CompileInvalid(f"the inert species {case.inert!r} is not in the mechanism")
    if case.reactions and case.chemistry_solver == "gpu" and snap.cores != 1:
        # The agent loads the GPU chemistry library with -libs, which mpiexec mangles (ADR-0053).
        raise CompileInvalid(
            "the GPU chemistry solver runs in one process; set Cores to 1 "
            f"(got {snap.cores}) or choose the CPU chemistry solver",
            details={"code": "compile.invalid", "cores": snap.cores, "chemistry_solver": "gpu"},
        )
    for name in field_species(snap, case):
        if not WORD_RE.match(name):
            raise CompileUnsupported(
                f"the species {name!r} cannot be given a value: its name is not an OpenFOAM word; "
                "leave it out of the compositions",
                details={"code": "compile.unsupported", "species": name},
            )
    if not math.isfinite(case.initial_temperature) or case.initial_temperature <= 0:
        raise CompileInvalid("the initial temperature must be above 0 K")
    _check_temperatures(snap, case)
    for fractions in (case.initial, *(p.composition for p in snap.patches if p.composition)):
        for name, value in fractions:
            if name not in case.species or not (0.0 <= value <= 1.0 + 1e-9):
                raise CompileInvalid(f"the mass fraction of {name!r} must be in 0..1")
    return case


def _check_temperatures(snap: SolveSnapshot, case: SpeciesCase) -> None:
    """Refuse a fixed temperature the mechanism's thermo does not cover.

    OpenFOAM clips the JANAF polynomials outside their range and warns on every cell of every
    step: measured on a hydrogen flame with 293 K inlets and a 300 K floor, the log reached 64 MiB
    in 2.4 ms of flow time. Refusing here names the setting to change instead.
    """
    low, high = case.temperature_range
    if not high > low:
        return
    named = [("the initial temperature", case.initial_temperature)]
    named += [
        (f"the temperature of {p.name!r}", p.temperature)
        for p in snap.patches
        if p.temperature is not None
    ]
    for what, value in named:
        if not low <= value <= high:
            raise CompileInvalid(
                f"{what} is {value:g} K, outside the {low:g}-{high:g} K the mechanism's thermo "
                "data cover; set it inside that range",
                details={"code": "compile.invalid", "range": [low, high]},
            )


def chemkin_files(case: SpeciesCase) -> dict[str, str]:
    """The three files `chemkinToFoam` reads, as text."""
    return dict(zip(CHEMKIN_FILES, (case.chemkin, case.thermo, case.transport), strict=True))


def physical_properties(case: SpeciesCase) -> Dict:
    """`constant/physicalProperties`: the multicomponent ideal gas, its species from `thermo`."""
    return Dict(
        (
            Entry(
                "thermoType",
                Dict(
                    (
                        Entry("type", Word("hePsiThermo")),
                        Entry("mixture", Word("multicomponentMixture")),
                        Entry("transport", Word("sutherland")),
                        Entry("thermo", Word("janaf")),
                        Entry("energy", Word("sensibleEnthalpy")),
                        Entry("equationOfState", Word("perfectGas")),
                        Entry("specie", Word("specie")),
                    )
                ),
            ),
            Entry("defaultSpecie", Word(case.inert)),
            Include("thermo"),
        )
    )


def time_limit(snap: SolveSnapshot) -> list[Entry]:
    """`maxDeltaT` for a reacting run whose step adapts (`REACTING_MAX_DELTA_T`); nothing for
    inert mixing, a fixed step or a steady run, whose controls stay as they were."""
    case = snap.species
    if case is None or not case.reactions or not snap.transient or snap.max_courant <= 0:
        return []
    return [Entry("maxDeltaT", REACTING_MAX_DELTA_T)]


def chemistry_properties(case: SpeciesCase) -> Dict:
    """`constant/chemistryProperties`: the stiff ODE solver, and the reactions to integrate.

    `seulex` with the tolerances FoamWin's GRI-Mech case was verified with (absolute 1e-8,
    relative 0.1). With reactions off, `chemistry off` still names the reactions, which the
    mixture's reaction model reads, but integrates none.

    `type gpu` (ADR-0053) selects coupledSimpleFoam's GPU chemistry model, which reads the same
    `ode` tolerances and integrates every cell at once; the agent loads its library itself.
    """
    gpu = case.reactions and case.chemistry_solver == "gpu"
    return Dict(
        (
            *((Entry("type", Word("gpu")),) if gpu else ()),
            Entry("chemistry", Word("on" if case.reactions else "off")),
            Entry("initialChemicalTimeStep", 1e-07),
            Entry(
                "ode",
                Dict(
                    (
                        Entry("solver", Word("seulex")),
                        Entry("absTol", 1e-08),
                        Entry("relTol", 0.1),
                    )
                ),
            ),
            Include("reactions"),
        )
    )


def reaction_properties(case: SpeciesCase) -> Dict:
    """`constant/reactionProperties`: the combustion model, or none for inert mixing."""
    if not case.reactions:
        return Dict((Entry("reactionModel", Word("none")),))
    if case.combustion_model == "EDC":
        return Dict(
            (
                Entry("reactionModel", Word("EDC")),
                Entry("EDCCoeffs", Dict((Entry("version", Word("v2005")),))),
            )
        )
    return Dict((Entry("reactionModel", Word("laminar")),))


def _fraction(fractions: tuple[tuple[str, float], ...] | None, name: str) -> float:
    return dict(fractions or ()).get(name, 0.0)


def field_species(snap: SolveSnapshot, case: SpeciesCase) -> tuple[str, ...]:
    """The species that get their own field file: non-zero anywhere, and the inert one."""
    present = {name for name, value in case.initial if value > _ZERO}
    for patch in snap.patches:
        present |= {name for name, value in patch.composition or () if value > _ZERO}
    present.add(case.inert)
    return tuple(name for name in case.species if name in present)


def species_field(
    snap: SolveSnapshot, name: str | None, case: SpeciesCase
) -> dict[str, Any]:  # Any: the volume field's parts
    """One mass-fraction field's internal value and boundary entries; `None` is `Ydefault`."""

    def entry(condition: PatchCondition) -> Dict:
        if condition.kind in CONSTRAINT_KINDS:
            return Dict((Entry("type", Word(condition.patch_type)),))
        value = 0.0 if name is None else _fraction(condition.composition, name)
        if condition.composition is None:
            return Dict((Entry("type", Word("zeroGradient")),))
        if condition.kind in ("pressure_outlet", "pressure_inlet"):
            return Dict(
                (
                    Entry("type", Word("inletOutlet")),
                    Entry("inletValue", Raw(f"uniform {value}")),
                    Entry("value", Raw(f"uniform {value}")),
                )
            )
        return Dict((Entry("type", Word("fixedValue")), Entry("value", Raw(f"uniform {value}"))))

    internal = 0.0 if name is None else _fraction(case.initial, name)
    return {
        "internal": Raw(f"uniform {internal}"),
        "boundary": Dict(tuple(Entry(c.name, entry(c)) for c in snap.patches)),
    }


def chemkin_step() -> dict[str, Any]:  # Any: a job step
    """The run's first step: the mechanism into OpenFOAM's form, serial, before any decompose."""
    return {
        "name": "mechanism",
        "argv": ["chemkinToFoam", *CHEMKIN_ARGV],
        "timeout_s": 600,
    }
