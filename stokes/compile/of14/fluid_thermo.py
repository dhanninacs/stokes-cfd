"""Pure Foundation 14 thermodynamics for constant-density, Boussinesq and ideal-gas fluids.

The snapshot selects the equation of state explicitly. Material density is never used as a
phase classifier. The ideal-gas path solves sensible enthalpy and absolute pressure; the
constant-density path retains the validated internal-energy and buoyant-pressure formulation,
and the Boussinesq path is that formulation with `rho = rho0 (1 - beta (T - T0))`, so a
temperature difference drives a buoyant flow (ADR-0027, addendum 2026-12-13).
"""

from __future__ import annotations

import math

from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.foam import Comment, Dict, Entry, Word
from stokes.compile.snapshot import SolveSnapshot

GAS_CONSTANT = 8.31446261815324


def is_gas(snap: SolveSnapshot) -> bool:
    """Whether density depends on pressure and temperature through the ideal-gas law."""
    return snap.density_model == "ideal_gas"


def energy_field(snap: SolveSnapshot) -> str:
    """The field solved by the chosen thermodynamic formulation."""
    return "h" if is_gas(snap) else "e"


def pressure_field(snap: SolveSnapshot) -> str:
    """The pressure equation's field; both formulations store pressure in pascals."""
    return "p" if is_gas(snap) else "p_rgh"


def validate(snap: SolveSnapshot) -> None:
    """Refuse unsupported laws and thermodynamically impossible ideal-gas states."""
    if snap.density_model not in ("constant", "ideal_gas", "boussinesq"):
        raise CompileUnsupported(
            f"density model {snap.density_model!r} has no Foundation 14 fluid writer",
            details={"density_model": snap.density_model},
        )
    if snap.density_model == "boussinesq":
        beta = snap.thermal_expansion
        if not math.isfinite(beta) or beta <= 0:
            raise CompileInvalid(
                "a Boussinesq fluid needs a positive, finite expansion coefficient",
                details={"thermal_expansion": beta},
            )
        if not math.isfinite(snap.T_ref) or snap.T_ref <= 0:
            raise CompileInvalid("a Boussinesq fluid needs a positive reference temperature")
        if not stored_heat(snap) > 0:
            raise CompileInvalid(
                "the material's specific heat is too small for its expansion at the operating "
                "pressure; check the specific heat, the density and the operating pressure",
                details={"cp": snap.cp, "pressure": snap.p_ref},
            )
        return
    if not is_gas(snap):
        return
    if any(component != 0.0 for component in snap.gravity):
        raise CompileUnsupported(
            "ideal-gas flow with gravity needs a variable-density buoyant pressure formulation; "
            "this writer supports ideal gases with zero gravity",
            details={"density_model": snap.density_model, "gravity": list(snap.gravity)},
        )
    if not math.isfinite(snap.molar_mass) or snap.molar_mass <= 0:
        raise CompileInvalid("ideal-gas molar mass must be positive and finite")
    gas_constant = GAS_CONSTANT / snap.molar_mass
    if snap.cp <= gas_constant:
        raise CompileInvalid(
            "ideal-gas specific heat Cp must exceed R/M so that Cv is positive",
            details={"cp": snap.cp, "gas_constant": gas_constant},
        )
    for patch in snap.patches:
        if patch.kind == "pressure_outlet":
            absolute = snap.p_ref + (patch.pressure or 0.0)
            if not math.isfinite(absolute) or absolute <= 0:
                raise CompileInvalid(
                    f"pressure outlet {patch.name!r} needs positive absolute pressure",
                    details={"patch": patch.name, "absolute_pressure": absolute},
                )


def stored_heat(snap: SolveSnapshot) -> float:
    """The specific heat the thermo dictionary holds, J/(kg K): the material's Cp, but for a
    Boussinesq fluid the Cv that belongs to it.

    That fluid solves internal energy, and the equation carries the pressure work of an absolute
    pressure. With ``e = Cv T`` and ``rho = rho0 (1 - beta (T - T0))`` the enthalpy ``e +
    p/rho`` changes with temperature at ``Cv + p beta / rho0``, which has to be the material's
    Cp. So ``Cv = Cp - p beta / rho0``: 720 J/(kg K) for air, its real one. With Cv = Cp the air
    carried 1.29 times its heat (measured: ADR-0027, addendum 2026-12-15).
    """
    if snap.density_model != "boussinesq":
        return snap.cp
    return snap.cp - snap.p_ref * snap.thermal_expansion / snap.rho


def physical_properties(snap: SolveSnapshot) -> Dict:
    """Return an original thermo dictionary from SI material inputs.

    OpenFOAM's specie molWeight uses kg/kmol while the model stores kg/mol. Constant-density
    fluids keep Cv = Cp, the established approximation for this energy formulation; a Boussinesq
    fluid takes :func:`stored_heat`.
    """
    gas = is_gas(snap)
    heat = stored_heat(snap)
    boussinesq = snap.density_model == "boussinesq"
    entries: list[Comment | Entry] = []
    if not gas:
        entries.append(
            Comment(
                "sensibleInternalEnergy: the liquid form (OpenFOAM water template); "
                "sensibleEnthalpy is the gas form and would need hConst with Cp."
            )
        )
    entries.append(
        Entry(
            "thermoType",
            Dict(
                (
                    Entry("type", Word("hePsiThermo" if gas else "heRhoThermo")),
                    Entry("mixture", Word("pureMixture")),
                    Entry("transport", Word("const")),
                    Entry("thermo", Word("hConst" if gas else "eConst")),
                    Entry(
                        "equationOfState",
                        Word("perfectGas" if gas else "Boussinesq" if boussinesq else "rhoConst"),
                    ),
                    Entry("specie", Word("specie")),
                    Entry(
                        "energy",
                        Word("sensibleEnthalpy" if gas else "sensibleInternalEnergy"),
                    ),
                )
            ),
        )
    )
    mixture = [
        Entry("specie", Dict((Entry("molWeight", snap.molar_mass * 1000 if gas else 1),))),
    ]
    if boussinesq:
        mixture.append(
            Entry(
                "equationOfState",
                Dict(
                    (
                        Entry("rho0", snap.rho),
                        Entry("T0", snap.T_ref),
                        Entry("beta", snap.thermal_expansion),
                    )
                ),
            )
        )
    elif not gas:
        mixture.append(Entry("equationOfState", Dict((Entry("rho", snap.rho),))))
    mixture.extend(
        (
            Entry("thermodynamics", Dict((Entry("Cp" if gas else "Cv", heat), Entry("hf", 0)))),
            Entry(
                "transport",
                Dict((Entry("mu", snap.mu), Entry("Pr", snap.mu * heat / snap.kappa))),
            ),
        )
    )
    entries.append(Entry("mixture", Dict(tuple(mixture))))
    return Dict(tuple(entries))
