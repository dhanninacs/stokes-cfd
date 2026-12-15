"""A non-Newtonian material's law for the solve snapshot (ADR-0018 slice 5).

The solver's laws are per unit density, so every viscosity, consistency and yield stress is divided
by the density at the material's reference temperature here, once. A constant or
temperature-dependent viscosity gives None: the run then solves the one number `nu`.

Import rule: the materials package's evaluation inside the function (it loads numpy).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from stokes.compile.snapshot import ViscosityLaw

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.model.nodes import Node

#: The parameters that are a stress, a viscosity or a consistency, and so are divided by density.
_PER_DENSITY = frozenset(
    {
        "value",
        "viscosity_infinite",
        "viscosity_min",
        "viscosity_max",
        "consistency",
        "yield_stress",
    }
)


def law_of(name: str, values: Mapping[str, float], rho: float) -> ViscosityLaw:
    """The catalogue method ``name`` with its SI ``values``, over the density ``rho``."""
    from stokes.physics.materials.catalogue import method

    return ViscosityLaw(
        name,
        tuple(
            (key, float(values.get(key, 0.0)) / (rho if key in _PER_DENSITY else 1.0))
            for key in method("viscosity", name).param_names
        ),
    )


def viscosity_law(material: Node | None, rho: float) -> ViscosityLaw | None:
    """The strain-rate law of a ``material`` node, or None when its viscosity has none."""
    if material is None or material.type != "material":
        return None
    from stokes.physics.materials.catalogue import method
    from stokes.physics.materials.evaluate import definitions_of

    held = definitions_of(material).get("viscosity")
    if held is None or method("viscosity", held.method).independent != "strain_rate":
        return None
    return law_of(held.method, held.values, rho)
