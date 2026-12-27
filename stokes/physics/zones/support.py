"""Which engine takes which zone, read from the engines' own sources (ADR-0057).

| Engine | heat source | porous | rotating | read in |
|---|---|---|---|---|
| OpenFOAM 14 incompressible | no (no temperature) | yes | yes | `src/fvModels`, `MRFZones` |
| OpenFOAM 14 fluid, species | yes | yes | yes | the same |
| coupledSimpleFoam, one region | no | yes | no | its USAGE 1.6, 1.7 and 9.2 |
| gpuSimpleFoam, SIMPLE or coupled, one region | no | yes | no | `gpuSimpleFoam.C`, fvModels |
| either, several regions | in solids only | no | no | `conjugateEnergy.C`, heat sources |
| OpenFOAM 14 free surface | no | no | no | not tried with two fluids (ADR-0059) |
| gpuFluidFoam, gpuVoFFoam, gpuSpeciesFoam | no | no | no | each refuses `fvModels` (README) |
| the adjoint | no | no | no | neither program's adjoint equations have the terms |

coupledSimpleFoam neither assembles nor warns about a rotating frame, so a case with one would run
and answer another question: that is why this is a refusal before a file is written.

Standard library only.
"""

from __future__ import annotations

from stokes.physics.zones.model import HEAT_EXCHANGER, HEAT_SOURCE, POROUS_ZONE, ROTATING_ZONE

#: What each kind is called in a message.
WORDS: dict[str, str] = {
    HEAT_SOURCE: "a heat source",
    POROUS_ZONE: "a porous zone",
    ROTATING_ZONE: "a rotating zone",
    HEAT_EXCHANGER: "a heat exchanger",
}
_OPENFOAM = ("of14.fluid", "of14.multicomponentFluid")
_POROUS_ONLY = ("coupled.simple", "coupled.gpu", "gpu.simple", "gpu.pimple")
_NAMES: dict[str, str] = {
    "of14.incompressibleFluid": "The OpenFOAM 14 incompressible engine",
    "of14.incompressibleVoF": "The free-surface engine",
    "of14.adjoint": "The adjoint engine",
    "coupled.simple": "The coupled engine (coupledSimpleFoam)",
    "coupled.gpu": "The coupled GPU engine (gpuSimpleFoam)",
    "gpu.simple": "The GPU engine (gpuSimpleFoam)",
    "gpu.pimple": "The transient GPU engine (gpuPimpleFoam)",
    "gpu.fluid": "The buoyant GPU engine (gpuFluidFoam)",
    "gpu.vof": "The free-surface GPU engine (gpuVoFFoam)",
    "gpu.species": "The species GPU engine (gpuSpeciesFoam)",
    "gpu.adjoint": "The adjoint GPU engine (gpuAdjointFoam)",
}
_ALTERNATIVE = "choose an OpenFOAM 14 engine"


def engines_for(kind: str) -> tuple[str, ...]:
    """The engines that take a zone of ``kind`` in a case of one region."""
    if kind in (HEAT_SOURCE, HEAT_EXCHANGER):
        return _OPENFOAM
    if kind == ROTATING_ZONE:
        return ("of14.incompressibleFluid", *_OPENFOAM)
    return ("of14.incompressibleFluid", *_OPENFOAM, *_POROUS_ONLY)


def refusal(  # noqa: PLR0911 - one return per reason
    kind: str, engine: str, *, energy: bool, several: bool = False, solid: bool = False
) -> str | None:
    """Why ``engine`` cannot take the zone, as a sentence, or None when it can.

    ``several`` is a case of several regions and ``solid`` whether this zone's region is a solid.
    """
    what = WORDS[kind]
    if kind != HEAT_SOURCE and solid:
        return f"{what} is for a fluid: the flow passes through it"
    if kind in (HEAT_SOURCE, HEAT_EXCHANGER) and not energy:
        return f"{what} needs the energy equation: turn it on"
    name = _NAMES.get(engine, engine)
    if several and engine in _POROUS_ONLY:
        if kind == HEAT_SOURCE and solid:
            return None
        return (
            f"{name} takes heat sources in solids and no other zone in a case of several "
            f"regions, so not {what}; choose the OpenFOAM 14 fluid engine"
        )
    if several or engine in engines_for(kind):
        return None
    if kind in (HEAT_SOURCE, HEAT_EXCHANGER):
        return f"{name} has no {what.removeprefix('a ')}; choose the OpenFOAM 14 fluid engine"
    return f"{name} has no {what.removeprefix('a ')}; {_ALTERNATIVE}"


def sliding_refusal(engine: str, *, transient: bool, several: bool) -> str | None:
    """Why a rotating zone's mesh cannot turn in this run, as the end of a sentence about the zone;
    None when it can. Only what has been solved and compared is taken (ADR-0057 addendum)."""
    if engine != "of14.incompressibleFluid" or several:
        return (
            "has a sliding mesh, which only the OpenFOAM 14 incompressible engine solves here, in "
            "one region: choose it, or set the zone's motion to frozen"
        )
    if not transient:
        return (
            "has a sliding mesh, which turns in time: make the run transient, or set the zone's "
            "motion to frozen for a steady one"
        )
    return None
