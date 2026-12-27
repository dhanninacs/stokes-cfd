"""An incompressible run's pressure in pascals, from the density the run itself used.

An incompressible solver works with the kinematic pressure `p/rho` (m2/s2). A person wants pascals,
and the factor between the two is the fluid's density: **the one the run was started with**, kept on
its record (`RunRecord.density`), never today's material, which may have been edited since. A run
recorded before the density was kept, or one with several fluids, has none, and its pressure stays
kinematic and says so: a pressure is never made up from a guessed density.

Two seams use this module. `in_pascals` rewrites a field artifact's header, so every reader of the
run's `.stkfld` (the legend's ranges, the field and slice routes, the probe, the iso-surface) sees
`p` in Pa. `pascals` converts one named quantity of a report. The files on disk are the solver's and
are not touched.

Formula: `p [Pa] = rho [kg/m3] * (p/rho) [m2/s2]`, the definition of the kinematic pressure. A
constant offset (the reference pressure) is unchanged by it: both are gauge pressures here.

Import rules: standard library only. Headless.
"""

from __future__ import annotations

import math
import re
from typing import Any

KINEMATIC_UNITS = "m2/s2"
PASCAL = "Pa"

#: The engines whose `p` is `p/rho` and whose flow rate is a volume flow.
KINEMATIC_ENGINES: frozenset[str] = frozenset(
    {
        "of14.incompressibleFluid",
        "of14.kOmegaSST",
        "of14.adjoint",
        "coupled.simple",
        "coupled.gpu",
        "gpu.simple",
        "gpu.pimple",
        # ADR-0062 M4b: the adjoint's case is the incompressible one on the GPU too.
        "gpu.adjoint",
    }
)

#: The quantities that are pressures. `k` has the same units and is not one, so the units alone
#: cannot decide.
PRESSURE_FIELDS: frozenset[str] = frozenset({"p", "p_rgh", "pMean", "p_dynamic", "p_total"})


def density_used(snap: Any) -> float:  # Any: a SolveSnapshot
    """The density a run starts with, kg/m3; 0 when there is no single one (several
    regions, or two fluids in one)."""
    if getattr(snap, "regions", ()) or getattr(snap, "two_phase", None) is not None:
        return 0.0
    try:
        rho = float(getattr(snap, "rho", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return rho if math.isfinite(rho) and rho > 0 else 0.0


def known_density(record: Any) -> float | None:  # Any: a RunRecord or None
    """The density on a run's record, or None when it was not kept."""
    rho = float(getattr(record, "density", 0.0) or 0.0)
    return rho if math.isfinite(rho) and rho > 0 else None


def pressure_density(record: Any) -> float | None:  # Any: a RunRecord or None
    """The density that turns this run's pressure into pascals; None when the engine's pressure is
    already in Pa or the density is not known."""
    if str(getattr(record, "engine", "") or "") not in KINEMATIC_ENGINES:
        return None
    return known_density(record)


def scale_of(name: str, units: str, density: float | None) -> float | None:
    """What turns the quantity ``name`` into pascals, or None when it is not a kinematic pressure
    or the density is not known."""
    if density is None or name not in PRESSURE_FIELDS or units != KINEMATIC_UNITS:
        return None
    return density


def in_pascals(header: dict[str, Any], density: float | None) -> dict[str, Any]:
    """A field artifact's header with its pressures in Pa: units, ranges and the array's `scale`.

    `stokes.run.fields.field_array` multiplies by `scale`, so the values and the ranges cannot
    disagree. Returns the header itself when there is nothing to convert; never edits it, because
    the store caches it.
    """
    units = header.get("units")
    if density is None or not isinstance(units, dict):
        return header
    scales = {
        name: factor
        for name, unit in units.items()
        if (factor := scale_of(str(name), str(unit), density)) is not None
    }
    if not scales:
        return header
    out = dict(header)
    out["units"] = {**units, **dict.fromkeys(scales, PASCAL)}
    out["patches"] = [_scaled(entry, scales) for entry in header.get("patches") or []]
    if isinstance(header.get("slice"), dict):
        out["slice"] = _scaled(header["slice"], scales)
    if isinstance(header.get("volume"), dict):
        out["volume"] = {
            name: scaled_range(entry, scales.get(name)) for name, entry in header["volume"].items()
        }
    return out


def _scaled(entry: dict[str, Any], scales: dict[str, float]) -> dict[str, Any]:
    fields = entry.get("fields")
    if not isinstance(fields, dict):
        return entry
    return {
        **entry,
        "fields": {
            name: {**scaled_range(described, scales[name]), "scale": scales[name]}
            if name in scales
            else described
            for name, described in fields.items()
        },
    }


def monitors_in_pascals(monitors: Any, density: float | None) -> Any:  # Any: JSON
    """A record's per-patch monitors with `p_mean_pa` beside an incompressible `p_mean`.

    Added rather than replaced: the record keeps what the solver reported."""
    if density is None or not isinstance(monitors, dict):
        return monitors
    return {
        patch: {**entry, "p_mean_pa": entry["p_mean"] * density}
        if isinstance(entry, dict)
        and isinstance(entry.get("p_mean"), int | float)
        and not isinstance(entry["p_mean"], bool)
        else entry
        for patch, entry in monitors.items()
    }


#: A monitor column that is a pressure: `p`, `areaAverage(p)`, `p_rgh`.
_PRESSURE_COLUMN = re.compile(r"^(?:\w+\()?(?:p|p_rgh)\)?$")


def table_in_pascals(
    columns: dict[str, list[float]], density: float | None
) -> tuple[dict[str, list[float]], dict[str, str]]:
    """A monitor table's columns with its pressures in Pa, and the units of those converted."""
    if density is None:
        return columns, {}
    found = [name for name in columns if _PRESSURE_COLUMN.match(name)]
    out = {n: [v * density for v in c] if n in found else c for n, c in columns.items()}
    return out, dict.fromkeys(found, PASCAL)


def scaled_range(entry: Any, factor: float | None) -> Any:  # Any: a JSON range
    """A `{min, max, p01?, p99?}` entry times ``factor``; anything else comes back as it was."""
    if factor is None or not isinstance(entry, dict):
        return entry
    return {
        key: value * factor
        if key in ("min", "max", "p01", "p99")
        and isinstance(value, int | float)
        and not isinstance(value, bool)
        else value
        for key, value in entry.items()
    }
