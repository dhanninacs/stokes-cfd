"""The species engine's part of a solve snapshot (ADR-0052 decisions 2, 4 to 6).

`species_case` turns the settings into a `SpeciesCase`: it loads the mechanism through the
materials worker, cached, and checks the inert species and the initial composition against it.
`patch_composition` turns a boundary's composition text into mass fractions for its kind: an
inlet's inflow or a pressure outlet's backflow. Empty text takes the initial composition, which
keeps a simple case to one typed mixture. Every refusal is a `SolveInvalid` that names the
setting or the boundary, so `solve.check` can say what to fix.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.compile.snapshot import SpeciesCase
from stokes.errors import StokesError
from stokes.run.errors import SolveInvalid

if TYPE_CHECKING:
    from stokes.api.session import Session

#: The kinds whose inflow carries a composition, and the parameter each reads.
COMPOSITION_PARAM: dict[str, str] = {
    "velocity_inlet": "composition",
    "mass_flow_inlet": "composition",
    "pressure_inlet": "composition",
    "pressure_outlet": "backflow_composition",
}


def _project_dir(session: Session) -> Path | None:
    path = session.project_path
    if path is None:
        return None
    return path if path.is_dir() else path.parent


def species_case(
    session: Session, params: Mapping[str, Any], reference_temperature: float
) -> SpeciesCase:  # Any: params
    """The mechanism and starting state the settings name, checked."""
    from stokes.physics.species import composition, mechanism

    try:
        mech = mechanism.load(
            str(params.get("mechanism") or "gri30"),
            str(params.get("mechanism_file") or ""),
            _project_dir(session),
        )
    except StokesError as exc:
        raise SolveInvalid(str(exc), code="solve.species_mechanism", details=exc.details) from exc
    inert = str(params.get("inert_specie") or "N2")
    if inert not in mech.species:
        raise SolveInvalid(
            f"the inert species {inert!r} is not in the mechanism ({mech.label})",
            code="solve.species_invalid",
            details={"setting": "inert_specie", "species": inert},
        )
    basis = str(params.get("composition_basis") or "mass")
    try:
        initial = composition.normalised(
            str(params.get("initial_composition") or ""),
            mech.species,
            mech.molar_mass(),
            basis,
        )
    except StokesError as exc:
        raise SolveInvalid(
            f"Initial composition: {exc}",
            code="solve.species_invalid",
            details={"setting": "initial_composition"},
        ) from exc
    # A quantity parameter holds a `QuantityValue` (SI in `.value`); a bare number is accepted too.
    temperature = getattr(
        params.get("initial_temperature"), "value", params.get("initial_temperature")
    )
    start = float(temperature) if isinstance(temperature, int | float) and temperature > 0 else 0.0
    return SpeciesCase(
        mechanism=mech.source,
        species=mech.species,
        molar_masses=mech.molar_masses,
        chemkin=mech.chemkin,
        thermo=mech.thermo,
        transport=mech.transport,
        digest=mech.digest,
        inert=inert,
        reactions=bool(params.get("reactions", True)),
        combustion_model=str(params.get("combustion_model") or "laminar"),
        initial=initial,
        initial_temperature=start or reference_temperature,
        temperature_range=mech.temperature_range,
        chemistry_solver="gpu"
        if params.get("chemistry_solver") == "gpu" and bool(params.get("reactions", True))
        else None,
    )


def patch_composition(
    case: SpeciesCase,
    boundary: Mapping[str, Any] | None,  # Any: the boundary node's params
    kind: str,
    patch: str,
    basis: str,
) -> tuple[tuple[str, float], ...] | None:
    """A patch's mass fractions, or None for a kind that takes no inflow."""
    from stokes.physics.species import composition

    name = COMPOSITION_PARAM.get(kind)
    if name is None:
        return None
    text = str((boundary or {}).get(name) or "").strip()
    if not text:
        return case.initial
    try:
        return composition.normalised(
            text, case.species, dict(zip(case.species, case.molar_masses, strict=True)), basis
        )
    except StokesError as exc:
        raise SolveInvalid(
            f"the composition of {patch!r}: {exc}",
            code="solve.species_invalid",
            details={"patch": patch, "parameter": name},
        ) from exc
