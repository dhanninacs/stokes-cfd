"""The under-relaxation each engine writes when the user sets none, and which factors it reads.

The writers own these numbers (ADR-0045); this module states them once for a person: the settings
form shows them as placeholders and `stokes.run.diagnose` starts from them when it proposes smaller
ones. `tests/test_relaxation_defaults.py` writes each engine's case and reads the factors back, so a
writer that changes its own value fails there.

Import rules: the compile layer only. Headless.
"""

from __future__ import annotations

from stokes.compile.of14.gpu_simple import RELAX_EQUATIONS, RELAX_PRESSURE
from stokes.engines.catalogue import COUPLED_ENGINES, GPU_SIMPLE_ENGINE, THERMAL_ENGINES
from stokes.engines.catalogue import SPECIES_ENGINE as _SPECIES

#: The incompressible writer's SIMPLEC (`of14._steady_relaxation`): pressure is not relaxed.
SIMPLEC_EQUATIONS = 0.9
#: `of14.fluid._relaxation`: (pressure, equations), and the pair for a non-orthogonal mesh.
FLUID = (0.3, 0.7)
FLUID_NON_ORTHOGONAL = (0.2, 0.5)
#: 1 is "not relaxed".
NONE = 1.0


def defaults(
    engine: str,
    *,
    turbulent: bool = False,
    energy: bool = False,
    transient: bool = False,
    non_orthogonal: bool = False,
) -> dict[str, float]:
    """`{relax_*: factor}` for the factors this run reads; empty for a transient run.

    The names and the values follow the writers: pressure and velocity for the segregated engines
    only (the coupled solve relaxes neither), turbulence with a turbulence model, energy with the
    energy equation.
    """
    if transient:
        return {}
    if engine in COUPLED_ENGINES:
        out: dict[str, float] = {}
        if turbulent:
            out["relax_turbulence"] = SIMPLEC_EQUATIONS
        if energy:
            out["relax_energy"] = NONE
        return out
    if engine in (*THERMAL_ENGINES, _SPECIES):
        pressure, equations = FLUID_NON_ORTHOGONAL if non_orthogonal else FLUID
    elif engine == GPU_SIMPLE_ENGINE:
        pressure, equations = RELAX_PRESSURE, RELAX_EQUATIONS
    else:
        pressure, equations = NONE, SIMPLEC_EQUATIONS
    out = {"relax_pressure": pressure, "relax_velocity": equations}
    if turbulent:
        out["relax_turbulence"] = equations
    if energy:
        out["relax_energy"] = equations
    return out
