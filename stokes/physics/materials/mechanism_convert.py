"""A Cantera mechanism as the files OpenFOAM's ``chemkinToFoam`` reads (ADR-0052 decision 2).

Runs **inside the materials worker** (``worker_main``'s ``mechanism`` request): Cantera is imported
in the functions here and nowhere in the API process.

Cantera writes CHEMKIN (``Solution.write_chemkin``), and four things in its dialect stop
``chemkinToFoam`` (FoamWin 14, measured 2026-12-05). Each is rewritten:

- ``!`` comment lines: a quote in a comment opened a string in its lexer.
- ``THERMO`` without ``ALL``, with free-format default temperatures; it wants ``THERMO ALL`` and
  3F10.
- Mixed-case element symbols (``Ar``) in the ``ELEM`` block and the thermo records: it reads
  upper case.
- ``REACTIONS CAL/MOLE MOLE``: it knows ``MOLES``.

The transport file ``chemkinToFoam`` takes is an OpenFOAM dictionary of Sutherland coefficients,
not CHEMKIN's ``tran.dat``. Each species' ``As`` and ``Ts`` are fitted to Cantera's own
pure-species viscosity between 300 and 2500 K. ``sqrt(T)/mu`` is linear in ``1/T`` for
Sutherland's law, so the fit is one least-squares line. A mechanism without transport data gets
air's coefficients for every species and says so in ``warnings``.
"""

from __future__ import annotations

import hashlib
import math
import re
import tempfile
from pathlib import Path
from typing import Any

#: The mechanisms Cantera ships that Stokes offers by name: id -> (file, label).
BUILTIN: dict[str, tuple[str, str]] = {
    "gri30": ("gri30.yaml", "GRI-Mech 3.0: methane and natural gas"),
    "h2o2": ("h2o2.yaml", "Hydrogen-oxygen (GRI-Mech 3.0 subset)"),
}
#: The temperatures the Sutherland fit spans, K.
FIT_RANGE = (300.0, 2500.0)
FIT_POINTS = 45
#: Air's Sutherland coefficients, for a mechanism with no transport data.
AIR_SUTHERLAND = (1.458e-06, 110.4)


def convert(source: str, text: str | None = None) -> dict[str, Any]:  # Any: JSON reply
    """The converted mechanism: species, molar masses (kg/mol), counts and the three file texts."""
    import cantera as ct  # the worker only (module docstring)

    warnings: list[str] = []
    if source in BUILTIN:
        gas = ct.Solution(BUILTIN[source][0])
        label = BUILTIN[source][1]
    elif source == "file" and text:
        gas = ct.Solution(yaml=text)
        label = "Mechanism from file"
    else:
        raise ValueError(f"unknown mechanism source {source!r}")
    if gas.n_species < 2:
        raise ValueError("a mechanism needs at least two species")
    with tempfile.TemporaryDirectory(prefix="stokes-mech-") as folder:
        chem_path = Path(folder) / "chem.inp"
        therm_path = Path(folder) / "therm.dat"
        gas.write_chemkin(
            str(chem_path),
            thermo_path=str(therm_path),
            transport_path=str(Path(folder) / "tran.dat"),  # not read: see sutherland_dictionary
            overwrite=True,
            quiet=True,
        )
        chem = chem_path.read_text(encoding="utf-8")
        therm = therm_path.read_text(encoding="utf-8")
    transport, fitted = sutherland_dictionary(gas)
    if not fitted:
        warnings.append(
            "the mechanism has no transport data: every species takes air's Sutherland viscosity"
        )
    chem, therm = openfoam_chemkin(chem), openfoam_thermo(therm)
    digest = hashlib.sha256("\0".join((chem, therm, transport)).encode("utf-8")).hexdigest()
    return {
        "source": source,
        "label": label,
        "species": list(gas.species_names),
        "molar_masses": [float(w) / 1000.0 for w in gas.molecular_weights],
        "elements": list(gas.element_names),
        "reactions": int(gas.n_reactions),
        "chemkin": chem,
        "thermo": therm,
        "transport": transport,
        "digest": digest,
        "warnings": warnings,
        # The span every species' thermo covers in the file OpenFOAM reads (its low end widened
        # by LOW_MARGIN): the mixture clips, and warns on every cell of every step, outside it,
        # so the case refuses temperatures beyond it (ADR-0052).
        "temperature_range": [
            max(float(sp.thermo.min_temp) for sp in gas.species()) - LOW_MARGIN,
            min(float(sp.thermo.max_temp) for sp in gas.species()),
        ],
    }


def _plain(lines: list[str]) -> list[str]:
    """Without comment lines, blank lines or trailing comments."""
    out = []
    for raw in lines:
        if raw.lstrip().startswith("!"):
            continue
        line = raw.split("!", 1)[0].rstrip()
        if line.strip():
            out.append(line)
    return out


def openfoam_chemkin(text: str) -> str:
    """Cantera's mechanism file in the dialect ``chemkinToFoam`` reads (module docstring)."""
    lines = _plain(text.splitlines())
    out: list[str] = []
    in_elements = False
    for line in lines:
        word = line.strip().upper()
        if word.startswith(("ELEM", "ELEMENTS")):
            in_elements = True
            out.append(line.strip().upper())
            continue
        if in_elements:
            out.append(line.upper())
            if word == "END" or word.endswith(" END"):
                in_elements = False
            continue
        if word.startswith("REACTIONS"):
            out.append(re.sub(r"(?<![/\w])MOLE\b", "MOLES", line, flags=re.IGNORECASE))
            continue
        out.append(line)
    return "\n".join(out) + "\n"


def openfoam_thermo(text: str) -> str:
    """Cantera's thermo file with ``THERMO ALL``, 3F10 default temperatures and upper-case
    element symbols in each record's composition columns (25 to 44)."""
    lines = [line.rstrip() for line in text.splitlines()]
    lines = [line for line in lines if line.strip() and not line.lstrip().startswith("!")]
    out: list[str] = []
    expect_temperatures = False
    for line in lines:
        if line.strip().upper().startswith("THERMO"):
            out.append("THERMO ALL")
            expect_temperatures = True
            continue
        if expect_temperatures:
            expect_temperatures = False
            values = line.split()
            if len(values) == 3 and all(_number(v) for v in values):
                out.append("".join(f"{float(v):10.3f}" for v in values))
                continue
        if len(line) >= 80 and line[79] == "1":
            out.append(
                line[:24] + line[24:44].upper() + line[44] + _widened(line[45:65]) + line[65:]
            )
            continue
        out.append(line)
    return "\n".join(out) + "\n"


#: Kelvin the low end of every species' range is lowered by, in the file OpenFOAM reads only.
#: OpenFOAM warns on every cell of every step a temperature is outside the range; a mixing layer
#: undershoots an inlet at the floor by round-off (299.9997 K against 300 K, measured: 26,543
#: warnings in 5 ms of a hydrogen flame). The NASA low polynomial is smooth across 10 K; the true
#: range still decides what a case may set (`temperature_range`, `of14/species.py`).
LOW_MARGIN = 10.0


def _widened(columns: str) -> str:
    """A record's columns 46-65 (Tlow and Thigh, 2F10) with Tlow lowered by `LOW_MARGIN`."""
    values = [columns[:10], columns[10:20]]
    if len(columns) != 20 or not all(_number(v) for v in values):
        return columns
    low = max(float(values[0]) - LOW_MARGIN, 1.0)
    # Keep the writer's own alignment within the field (Cantera left-justifies).
    text = f"{low:<10.3f}" if not values[0].startswith(" ") else f"{low:>10.3f}"
    return text + values[1]


def _number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def sutherland_dictionary(gas: Any) -> tuple[str, bool]:  # Any: a cantera.Solution
    """The OpenFOAM transport dictionary, and whether it came from the mechanism's own data."""
    import numpy as np

    if str(gas.transport_model).lower() in ("none", "", "unity-lewis-number-none"):
        return _blocks(gas.species_names, [AIR_SUTHERLAND] * gas.n_species), False
    coefficients: list[tuple[float, float]] = []
    temperatures = np.linspace(FIT_RANGE[0], FIT_RANGE[1], FIT_POINTS)
    for k in range(gas.n_species):
        viscosity = []
        fractions = np.zeros(gas.n_species)
        fractions[k] = 1.0
        for temperature in temperatures:
            gas.TPX = float(temperature), 101325.0, fractions
            viscosity.append(float(gas.species_viscosities[k]))
        coefficients.append(fit_sutherland(temperatures, np.array(viscosity)))
    return _blocks(gas.species_names, coefficients), True


def _blocks(names: Any, coefficients: list[tuple[float, float]]) -> str:  # Any: names sequence
    """One ``"<species>" { transport { As; Ts; } }`` block per species."""
    blocks = []
    for name, (a_s, t_s) in zip(names, coefficients, strict=True):
        blocks.append(
            f'"{name}"\n{{\n    transport\n    {{\n        As              {a_s:.6g};\n'
            f"        Ts              {t_s:.6g};\n    }}\n}}\n"
        )
    return "\n".join(blocks)


def fit_sutherland(temperatures: Any, viscosity: Any) -> tuple[float, float]:  # Any: arrays
    """``(As, Ts)`` with ``mu = As*sqrt(T)/(1 + Ts/T)``, from a least-squares line of
    ``sqrt(T)/mu`` against ``1/T`` (slope ``Ts/As``, intercept ``1/As``)."""
    import numpy as np

    slope, intercept = np.polyfit(1.0 / temperatures, np.sqrt(temperatures) / viscosity, 1)
    a_s = 1.0 / float(intercept)
    t_s = float(slope) * a_s
    if not (math.isfinite(a_s) and math.isfinite(t_s) and a_s > 0):
        return AIR_SUTHERLAND
    return a_s, max(t_s, 0.0)
