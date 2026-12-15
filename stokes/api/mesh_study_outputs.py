"""What a mesh independence study compares: the outputs of one solved level, and the answer drawn
from three.

The outputs are the ones the results commands give: each stream's pressure drop, outlet
temperature, heat and flow (`results.streams`), each outlet's share of its stream's flow, and any
surface integral asked for (`results.surface_integrals`). Every one is read at every level, so the
user may look at another afterwards without solving again.

An incompressible run's pressure is kinematic (m²/s²); it is given in Pa with the fluid's density
where the density is known, because that is the number a designer compares.

The grid convergence arithmetic is `stokes.post.gci`; the sentences are written here so the GUI, the
CLI and the assistant say the same thing.
"""

from __future__ import annotations

from typing import Any

from stokes.api.session import Session
from stokes.errors import StokesError, ValidationError
from stokes.log import get_logger
from stokes.post.gci import CONVERGING, UNCHANGED, Gci, convergence

log = get_logger(__name__)

Values = dict[str, dict[str, Any]]  # Any: {label, units, value}
"""Output key -> its label, units and value at one level."""

MAX_SURFACE_OUTPUTS = 16
PREFERRED = ("pressure_drop", "outlet_temperature", "flow_split")
"""The outputs shown when none is chosen: the first of these the case has."""


def check_surfaces(raw: list[Any] | None) -> list[dict[str, str]]:  # Any: JSON
    """The extra surface outputs, checked: `{surface, quantity, field?, plane?}` each."""
    from stokes.post.integrals import QUANTITIES

    out: list[dict[str, str]] = []
    for item in raw or []:
        if not isinstance(item, dict) or set(item) - {"surface", "field", "quantity", "plane"}:
            raise ValidationError(
                f"each surface output is {{surface, quantity, field?, plane?}}; got {item!r}"
            )
        entry = {str(k): str(v) for k, v in item.items() if v is not None}
        if not entry.get("surface"):
            raise ValidationError("a surface output needs its surface (a patch name or 'slice')")
        if entry.get("quantity") not in QUANTITIES:
            raise ValidationError(f"quantity is one of {', '.join(QUANTITIES)}")
        out.append(entry)
    if len(out) > MAX_SURFACE_OUTPUTS:
        raise ValidationError(f"at most {MAX_SURFACE_OUTPUTS} surface outputs in one study")
    return out


def read_outputs(session: Session, surfaces: list[dict[str, str]]) -> Values:
    """Every output of the session's current run."""
    values = _streams(session)
    for index, spec in enumerate(surfaces, start=1):
        given = {key: spec[key] for key in ("field", "plane") if spec.get(key)}
        found = session.execute("results.surface_integrals", surfaces=[spec["surface"]], **given)
        quantity = spec["quantity"]
        words = quantity.replace("_", " ")
        value = found["rows"][0].get(quantity)
        if value is None:
            raise ValidationError(
                f"the run has no {words} on {spec['surface']}", details={"output": spec}
            )
        of = f" of {spec['field']}" if spec.get("field") else ""
        values[f"surface_{index}"] = {
            "label": f"{words}{of} on {spec['surface']}",
            "units": str(found["units"].get(quantity) or ""),
            "value": float(value),
        }
    if not values:
        raise ValidationError(
            "this case gives no output to compare: it needs an inlet and an outlet, or a surface "
            "output named when the study is made"
        )
    return values


def _streams(session: Session) -> Values:
    try:
        found = session.execute("results.streams")
    except ValidationError:  # no inlet or outlet monitors: a closed cavity, say
        return {}
    units = found["units"]
    density = _density(session) if units["pressure"] != "Pa" else None
    monitors = session.execute("run.status").get("monitors") or {}
    values: Values = {}
    for stream in found["streams"]:
        drop = stream["pressure_drop"]
        kinematic = density is not None and drop is not None
        rows: list[tuple[str, str, str, float | None]] = [
            (
                "pressure_drop",
                "pressure drop",
                "Pa" if kinematic else str(units["pressure"]),
                drop * density if kinematic else drop,
            ),
            ("outlet_temperature", "outlet temperature", units["temperature"], stream["T_out"]),
            ("heat", "heat gained", units["heat"], stream["heat"]),
            ("flow", "flow", units["mass_flow"], stream["mass_flow"]),
        ]
        region = str(stream["region"])
        several = len(found["streams"]) > 1
        for key, label, unit, value in rows:
            if value is not None:
                values[f"{key}.{region}" if several else key] = {
                    "label": f"{label} of {region}" if several else label,
                    "units": unit,
                    "value": float(value),
                }
        flows = {p: float(monitors[p].get("flow_rate") or 0.0) for p in stream["outlets"]}
        total = sum(flows.values())
        if len(flows) > 1 and total != 0.0:
            for patch, flow in flows.items():
                values[f"flow_split.{patch}"] = {
                    "label": f"share of the flow through {patch}",
                    "units": "",
                    "value": flow / total,
                }
    return values


def _density(session: Session) -> float | None:
    """The fluid's density, or None when it cannot be read (the drop then stays kinematic)."""
    from stokes.run.snapshot import _domain_part, _evaluate

    project = session.require_project()
    try:
        rho, _mu = _evaluate(session, project, _domain_part(project))
    except StokesError:
        log.info("no density for a mesh study's pressure drop", exc_info=True)
        return None
    return float(rho) if rho > 0 else None


# ------------------------------------------------------------------------------------ the answer


def available(record: dict[str, Any]) -> list[dict[str, str]]:  # Any: JSON
    """The outputs a finished study can show: those every level has."""
    levels = [level.get("values") or {} for level in record["levels"]]
    return [
        {"key": key, "label": entry["label"], "units": entry["units"]}
        for key, entry in levels[0].items()
        if all(key in values for values in levels[1:])
    ]


def chosen(record: dict[str, Any], outputs: list[Any] | None) -> list[str]:  # Any: JSON
    """The output keys to show: those asked for, checked, else the surface outputs the study was
    made with and the first preferred one the case has."""
    keys = [entry["key"] for entry in available(record)]
    if outputs:
        unknown = [str(key) for key in outputs if key not in keys]
        if unknown:
            raise ValidationError(
                f"the study has no output {', '.join(unknown)}; it has {', '.join(keys)}",
                details={"outputs": keys},
            )
        return [str(key) for key in dict.fromkeys(outputs)]
    surfaces = [key for key in keys if key.startswith("surface_")]
    first = next((k for p in PREFERRED for k in keys if k == p or k.startswith(f"{p}.")), None)
    return [*([first] if first is not None else []), *surfaces] or keys[:1]


def answer(record: dict[str, Any], key: str) -> dict[str, Any]:  # Any: JSON
    """One output against the cell count, its grid convergence and the answer in words."""
    cells = [int(level["cells"]) for level in record["levels"]]
    entries = [level["values"][key] for level in record["levels"]]
    values = [float(entry["value"]) for entry in entries]
    label = str(entries[-1]["label"])
    found = convergence(cells, values, int(record["dimensions"]))
    medium_error = None
    if found.verdict == CONVERGING and found.extrapolated:
        medium_error = abs(values[1] - found.extrapolated) / abs(found.extrapolated)
    return {
        "key": key,
        "label": label,
        "units": str(entries[-1]["units"]),
        "cells": cells,
        "values": values,
        **found.to_json(),
        "medium_error": medium_error,
        "sentence": sentence(label, found, medium_error),
    }


def percent(fraction: float) -> str:
    """Two significant digits: 12 %, 1.2 %, 0.034 %; "below 0.001 %" for less."""
    value = 100.0 * fraction
    if value == 0.0:
        return "0 %"
    return "below 0.001 %" if value < 0.001 else f"{float(f'{value:.2g}'):g} %"


def sentence(label: str, found: Gci, medium_error: float | None) -> str:
    """The answer in words, for someone who has not met the index."""
    if found.verdict == UNCHANGED:
        return f"The {label} is the same on all three meshes."
    moved = (
        f"The {label} changes {percent(found.change)} from medium to fine"
        if found.change is not None
        else f"The {label} is zero on the fine mesh"
    )
    if found.verdict != CONVERGING:
        return f"{moved}. No error estimate: {found.reason}."
    error = (
        f"estimated error {percent(found.gci)}"
        if found.gci is not None
        else "no relative error can be given for a value of zero"
    )
    text = f"{moved}; {error}."
    if medium_error is not None:
        text += (
            f" The medium mesh is about {percent(medium_error)} from the value the three tend to."
        )
    if found.reason:
        text += f" Take care: {found.reason}."
    return text
