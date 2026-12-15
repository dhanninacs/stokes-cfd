"""Foundation 14's generalised-Newtonian laws for a snapshot's :class:`ViscosityLaw` (ADR-0018
slice 5): the viscosity follows the local strain rate.

The laws belong to the ``laminar`` momentum model ``generalisedNewtonian``, so they go to
``constant/momentumTransport`` and the zero-shear viscosity stays the ``nu`` (``mu`` with energy)
of ``constant/physicalProperties``. Where the words come from: the model names and keys are the
ones FoamWin v14.0.0-win.19's ``libmomentumTransportModels.dll`` registers and reads (``powerLaw``:
``k n nuMin nuMax``; ``BirdCarreau``: ``nuInf k n a``; ``CrossPowerLaw``: ``nuInf m n``;
``HerschelBulkley``: ``k n tau0``; ``Casson``: ``m tau0 nuMin nuMax``), and each was run on a plane
channel and compared with the profile its own law gives
(``tests/engine/test_non_newtonian_channel_engine.py``).

Everything is kinematic (divided by the density), so the density has to be one number: an ideal gas
is refused, as is every solver that would read ``nu`` and ignore the law.
"""

from __future__ import annotations

import math

from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.foam import Dict, Entry, Word
from stokes.compile.snapshot import SolveSnapshot, ViscosityLaw

#: law -> (the model's name, ((its key, our parameter), ...)); parameters are kinematic SI.
MODELS: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "shear_power_law": (
        "powerLaw",
        (
            ("k", "consistency"),
            ("n", "exponent"),
            ("nuMin", "viscosity_min"),
            ("nuMax", "viscosity_max"),
        ),
    ),
    "carreau": (
        "BirdCarreau",
        (
            ("nuInf", "viscosity_infinite"),
            ("k", "time_constant"),
            ("n", "exponent"),
            ("a", "transition_exponent"),
        ),
    ),
    "cross": (
        "CrossPowerLaw",
        (("nuInf", "viscosity_infinite"), ("m", "time_constant"), ("n", "exponent")),
    ),
    "herschel_bulkley": (
        "HerschelBulkley",
        (("k", "consistency"), ("n", "exponent"), ("tau0", "yield_stress")),
    ),
    "casson": (
        "Casson",
        (
            ("m", "consistency"),
            ("tau0", "yield_stress"),
            ("nuMin", "viscosity_min"),
            ("nuMax", "viscosity_max"),
        ),
    ),
}
#: The engines whose solver reads `momentumTransport`'s generalised-Newtonian model.
ENGINES: tuple[str, ...] = ("of14.incompressibleFluid", "of14.fluid")


def _validate_one(snap: SolveSnapshot, law: ViscosityLaw) -> None:
    label = law.name.replace("_", " ")
    if law.name not in MODELS:
        raise CompileUnsupported(
            f"the viscosity law {law.name!r} has no Foundation 14 model",
            details={"viscosity_law": law.name},
        )
    if snap.engine not in ENGINES:
        raise CompileUnsupported(
            f"the {label} viscosity needs the laminar incompressible or fluid engine; "
            f"{snap.engine} would solve a constant viscosity instead. Choose another engine, or a "
            "constant viscosity",
            details={"viscosity_law": law.name, "engine": snap.engine},
        )
    if snap.turbulence != "laminar":
        raise CompileUnsupported(
            f"the {label} viscosity is a laminar model and cannot be combined with "
            f"{snap.turbulence}; choose Laminar, or a constant viscosity",
            details={"viscosity_law": law.name, "turbulence": snap.turbulence},
        )
    if snap.density_model == "ideal_gas" or snap.species is not None:
        raise CompileUnsupported(
            f"the {label} viscosity is written per unit density, so it needs a constant or "
            "Boussinesq density, not an ideal gas",
            details={"viscosity_law": law.name, "density_model": snap.density_model},
        )
    given = law.values
    for _key, name in MODELS[law.name][1]:
        value = given.get(name)
        if value is None or not math.isfinite(value) or value < 0:
            raise CompileInvalid(
                f"the {label} viscosity needs a finite {name.replace('_', ' ')} of zero or more",
                details={"viscosity_law": law.name, "parameter": name},
            )


def validate(snap: SolveSnapshot) -> None:
    """Refuse a law the case cannot carry, in the case itself and in each fluid region of it.

    Called before any writer (`case_for`), so a solver that only knows `nu` never runs a
    non-Newtonian fluid as a Newtonian one."""
    if snap.viscosity_law is not None and not snap.regions:
        _validate_one(snap, snap.viscosity_law)
    for region in snap.regions:
        fluid = region.fluid
        if fluid is None or fluid.viscosity_law is None:
            continue
        if snap.engine.startswith("coupled."):
            raise CompileUnsupported(
                f"the region {region.name!r} has a viscosity that follows the strain rate, which "
                f"{snap.engine} does not solve; use the fluid engine",
                details={"region": region.name, "engine": snap.engine},
            )
        _validate_one(fluid, fluid.viscosity_law)


def laminar_model(law: ViscosityLaw) -> Dict:
    """`constant/momentumTransport` for a fluid with this law."""
    name, keys = MODELS[law.name]
    given = law.values
    return Dict(
        (
            Entry("simulationType", Word("laminar")),
            Entry(
                "laminar",
                Dict(
                    (
                        Entry("model", Word("generalisedNewtonian")),
                        Entry("viscosityModel", Word(name)),
                        *(Entry(key, given[parameter]) for key, parameter in keys),
                    )
                ),
            ),
        )
    )
