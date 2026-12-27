"""Add fluid records to the built-in material catalogue from CoolProp (ADR-0018 decision 4).

Every built-in fluid is generated, never typed in: this fits CoolProp's values with the same code a
library material uses (`stokes.physics.materials.fit`) and writes the record with its errors, its
references and six check values. `tests/test_materials_regenerate.py` runs the fits again.

    python tools/add_fluid_records.py            # the FLUIDS below that the catalogue lacks
    python tools/add_fluid_records.py --dry-run  # say what each fit gives, write nothing
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from stokes.physics.materials.fit import FITTED_PROPERTIES, FitInput, fit_property
from stokes.physics.materials.fit import verification_grid as grid_of

CATALOGUE = Path(__file__).parents[1] / "stokes/physics/materials/data/materials.json"
P_REF, TOLERANCE, MAX_DEGREE = 101325.0, 0.01, 4


@dataclass(frozen=True)
class Fluid:
    id: str
    name: str
    coolprop: str
    phase: str
    span: tuple[float, float]
    formula: str
    cas: str
    aliases: tuple[str, ...]
    data: str = ""
    """What an INCOMP solution is, as it has no equation of state to cite."""
    T_ref: float = 300.0


FLUIDS: tuple[Fluid, ...] = (
    Fluid(
        "ethanol",
        "Ethanol",
        "HEOS::Ethanol",
        "liquid",
        (255.0, 345.0),
        "C2H6O",
        "64-17-5",
        ("ethanol", "ethyl alcohol", "alcohol"),
    ),
    Fluid(
        "methanol",
        "Methanol",
        "HEOS::Methanol",
        "liquid",
        (255.0, 333.0),
        "CH4O",
        "67-56-1",
        ("methanol", "methyl alcohol"),
    ),
    Fluid(
        "propylene_glycol_50",
        "Propylene glycol and water, 50 % by mass",
        "INCOMP::MPG[0.5]",
        "liquid",
        (260.0, 360.0),
        "C3H8O2 + H2O",
        "57-55-6",
        ("MPG", "propylene glycol", "glycol", "MPG 50%"),
        "CoolProp INCOMP MPG (aqueous propylene glycol, mass-based)",
    ),
    Fluid(
        "heat_transfer_oil",
        "Heat-transfer oil (Therminol 66)",
        "INCOMP::T66",
        "liquid",
        (330.0, 600.0),
        "",
        "",
        ("thermal oil", "T66", "Therminol 66"),
        "CoolProp INCOMP T66 (Therminol 66)",
        450.0,
    ),
    Fluid(
        "ammonia",
        "Ammonia (gas)",
        "HEOS::Ammonia",
        "gas",
        (290.0, 600.0),
        "NH3",
        "7664-41-7",
        ("ammonia", "NH3", "R717"),
    ),
    Fluid(
        "propane",
        "Propane (gas)",
        "HEOS::n-Propane",
        "gas",
        (290.0, 600.0),
        "C3H8",
        "74-98-6",
        ("propane", "C3H8", "R290"),
    ),
    Fluid(
        "r134a",
        "R134a (gas)",
        "HEOS::R134a",
        "gas",
        (290.0, 450.0),
        "C2H2F4",
        "811-97-2",
        ("R134a", "refrigerant", "1,1,1,2-tetrafluoroethane"),
    ),
)
KEYS = {
    "density": "D",
    "viscosity": "V",
    "specific_heat": "C",
    "thermal_conductivity": "L",
}


def references(fluid: Fluid) -> dict[str, str]:
    from CoolProp import CoolProp

    backend, name = fluid.coolprop.split("::")
    if backend == "INCOMP":
        return {"data": fluid.data}
    keys = {"eos": "EOS", "viscosity": "VISCOSITY", "conductivity": "CONDUCTIVITY"}
    return {ours: CoolProp.get_BibTeXKey(name, theirs) for ours, theirs in keys.items()}


def record(fluid: Fluid) -> dict[str, Any]:  # Any: JSON
    from CoolProp import CoolProp

    version = CoolProp.get_global_param_string("version")
    backend, name = fluid.coolprop.split("::")
    low, high = fluid.span

    def values(prop: str, t: Any) -> Any:  # Any: arrays
        return np.array(
            [CoolProp.PropsSI(KEYS[prop], "T", x, "P", P_REF, fluid.coolprop) for x in t]
        )

    molar = float(CoolProp.PropsSI("M", name)) if backend == "HEOS" else 0.0
    grid = grid_of(low, high)
    check = np.linspace(low, high, 6)
    properties: dict[str, Any] = {}  # Any: JSON
    fits: dict[str, Any] = {}  # Any: JSON
    checks: dict[str, Any] = {}  # Any: JSON
    for prop in FITTED_PROPERTIES:
        found = fit_property(
            FitInput(
                kind=prop,
                phase=fluid.phase,
                t=grid,
                values=values(prop, grid),
                p_ref=P_REF,
                T_ref=fluid.T_ref,
                at_ref=float(values(prop, [fluid.T_ref])[0]),
                molar_mass=molar,
                tolerance=TOLERANCE,
                max_degree=MAX_DEGREE,
            )
        )
        properties[prop] = found.entry()
        fits[prop] = {
            "method": found.method,
            "degree": found.degree,
            "max_rel_err": found.max_rel_err,
            "rms_rel_err": found.rms_rel_err,
        }
        checks[prop] = values(prop, check).tolist()
    properties["molar_mass"] = {"method": "constant", "value": molar}
    properties["formation_enthalpy"] = {"method": "constant", "value": 0.0}
    source = f"CoolProp {version} ({fluid.coolprop}) at {P_REF} Pa"
    return {
        "id": fluid.id,
        "name": fluid.name,
        "kind": "fluid",
        "phase": fluid.phase,
        "formula": fluid.formula,
        "cas": fluid.cas,
        "aliases": list(fluid.aliases),
        "description": f"{fluid.name}, 101325 Pa, {low:g} K to {high:g} K; fitted to "
        f"CoolProp {version} ({fluid.coolprop}) at {P_REF} Pa.",
        "state": {
            "T_ref": fluid.T_ref,
            "p_ref": P_REF,
            "T_min": low,
            "T_max": high,
            "tolerance": TOLERANCE,
            "max_degree": MAX_DEGREE,
        },
        "properties": properties,
        "generated": {
            "provider": "coolprop" if backend == "HEOS" else "coolprop_incomp",
            "library": "CoolProp",
            "version": version,
            "revision": CoolProp.get_global_param_string("gitrevision"),
            "backend": backend,
            "fluid": name,
            "phase": fluid.phase,
            "p": P_REF,
            "points": 101,
            "verification_points": 201,
            "date": datetime.date.today().isoformat(),
            "references": references(fluid),
            "fits": fits,
        },
        "check": {"source": source, "T": check.tolist(), **checks},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    arguments = parser.parse_args()
    raw = CATALOGUE.read_bytes()
    held = json.loads(raw)
    known = {r["id"] for r in held["records"]}
    added = [record(f) for f in FLUIDS if f.id not in known]
    for new in added:
        fits = new["generated"]["fits"]
        said = ", ".join(f"{p} {f['method']} {f['max_rel_err']:.2%}" for p, f in fits.items())
        sys.stdout.write(f"{new['id']}: {said}\n")
    if arguments.dry_run or not added:
        return 0
    first_solid = next(i for i, r in enumerate(held["records"]) if r["kind"] == "solid")
    held["records"][first_solid:first_solid] = added
    text = json.dumps(held, indent=1, ensure_ascii=False) + "\n"
    newline = "\r\n" if b"\r\n" in raw else "\n"
    CATALOGUE.write_bytes(text.replace("\n", newline).encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
