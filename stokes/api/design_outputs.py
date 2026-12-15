"""What a solved design point measures (ADR-0016 addendum): the list from the set-up, and the
values of one finished run.

The numbers are the ones the results commands give: each stream's pressure drop, outlet
temperature, heat and flow (`results.streams`), each outlet's share of its stream's flow, the
user's monitors, and the force on the walls (`results.forces`). :func:`measures` names them from
the model, before anything has run, so a response can be defined and unit-checked;
:func:`read_measures` reads those a study asks for. A value whose unit is not the one the list
promised (the set-up has changed since) is refused, never converted by guess.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from stokes.api.session import Session
from stokes.errors import StokesError
from stokes.explore.engine_run import UNIT_DIMENSIONS, Measure

AXES = ("x", "y", "z")
MAX_SHARES = 12
"""Outlets beyond this get no share of their own in the list: it is for a person to pick from."""


class MeasureMissing(StokesError):
    """A run that did not give what a response asks for."""

    code = "study.not_measured"


def measures(session: Session) -> list[Measure]:
    """Every number a run of the case as it is set up now gives."""
    return [*_stream_measures(session), *_monitor_measures(session), *_force_measures(session)]


def _params(session: Session) -> dict[str, Any]:  # Any: JSON
    node = session.require_project().find("/solver/settings")
    return dict(node.params) if node is not None else {}


def _streams(session: Session) -> dict[str, dict[str, Any]]:
    """The fluid regions with an inlet and an outlet, as `results.streams` groups them."""
    from stokes.api.commands.results_streams import _openings

    found = _openings(session.require_project())
    return {name: e for name, e in found.items() if e["inlets"] and e["outlets"]}


def _volume_flow(session: Session) -> bool:
    """Whether the engine reports a volume flow (`results.streams`' own rule)."""
    from stokes.api.commands.results_streams import _openings
    from stokes.run.pressure import KINEMATIC_ENGINES

    engine = str(_params(session).get("engine") or "")
    return engine in KINEMATIC_ENGINES and len(_openings(session.require_project())) < 2


def _stream_measures(session: Session) -> list[Measure]:
    streams = _streams(session)
    params = _params(session)
    heated = bool(params.get("energy"))
    flow = "volume_flow" if _volume_flow(session) else "mass_flow"
    out: list[Measure] = []
    for region, entry in streams.items():
        end = f".{region}" if len(streams) > 1 else ""
        of = f" of {region}" if end else ""
        out.append(Measure(f"pressure_drop{end}", f"pressure drop{of}", "pressure"))
        if heated:
            out += [
                Measure(f"outlet_temperature{end}", f"outlet temperature{of}", "temperature"),
                Measure(f"heat{end}", f"heat gained{of}", "power"),
            ]
        out.append(Measure(f"flow{end}", f"flow{of}", flow))
        outlets = entry["outlets"]
        if 1 < len(outlets) <= MAX_SHARES:
            out += [
                Measure(f"flow_share.{p}", f"share of the flow through {p}", "dimensionless")
                for p in outlets
            ]
    return out


def _monitor_measures(session: Session) -> list[Measure]:
    from stokes.run.monitor_specs import monitor_nodes

    out = []
    for node in monitor_nodes(session.require_project()):
        unit = _monitor_unit(session, node)
        dim = None if unit is None else UNIT_DIMENSIONS.get(unit)
        if dim is not None:
            out.append(Measure(f"monitors.{node.name}", f"monitor {node.name}", dim))
    return out


def _monitor_unit(session: Session, node: Any) -> str | None:  # Any: Node
    """The unit a monitor's record will have, from the node alone (`monitor_specs` needs a mesh);
    None for one with no name in `UNIT_DIMENSIONS`. "" is dimensionless and is kept apart."""
    from stokes.run.monitor_specs import _INTEGRAL_UNITS, fields_of

    params = node.params
    if params.get("kind") == "force":
        quantity = str(params.get("quantity"))
        if quantity.endswith("_coefficient"):
            return ""
        return "N m" if quantity.startswith("moment") else "N"
    operation = str(params.get("operation"))
    if operation == "flow_rate":
        return "m3/s" if _volume_flow(session) else "kg/s"
    settings = _params(session)
    choices = fields_of(bool(settings.get("energy")), str(settings.get("turbulence") or "laminar"))
    unit = next((c.unit for c in choices if c.name == params.get("field")), None)
    if unit is None or operation != "integral":
        return unit
    return _INTEGRAL_UNITS.get(unit)


def _force_measures(session: Session) -> list[Measure]:
    """The force on every wall together, for a fluid of one density: a gas's varies and is not
    written, so `results.forces` refuses it (a force monitor measures those)."""
    from stokes.api.commands.setup_plan import boundary_nodes
    from stokes.run.monitor_specs import WALL_KINDS
    from stokes.run.snapshot import density_law

    params = _params(session)
    varies = bool(params.get("energy")) and density_law(params) == "ideal_gas"
    walls = [
        b for b in boundary_nodes(session.require_project()) if b.params.get("kind") in WALL_KINDS
    ]
    if varies or not walls:
        return []
    return [Measure(f"force.{a}", f"force on the walls along {a}", "force") for a in AXES]


# ------------------------------------------------------------------------------------ one run


def read_measures(session: Session, run: str, wanted: Iterable[Measure]) -> dict[str, float]:
    """The values (SI) of ``wanted`` in one finished run of the session, by measure key."""
    asked = {m.key: m for m in wanted}
    found: dict[str, tuple[float, str]] = {}
    if any(k.split(".")[0] not in ("monitors", "force") for k in asked):
        found.update(_stream_values(session, run))
    if any(k.startswith("monitors.") for k in asked):
        found.update(_monitor_values(session, run))
    if any(k.startswith("force.") for k in asked):
        total = session.execute("results.forces", run=run, wait=True)["total"]["total"]
        found.update({f"force.{a}": (float(v), "N") for a, v in zip(AXES, total, strict=True)})
    out: dict[str, float] = {}
    for key, measure in asked.items():
        if key not in found:
            raise MeasureMissing(f"the run did not give the {measure.label}")
        value, unit = found[key]
        if UNIT_DIMENSIONS.get(unit) != measure.dimension:
            raise MeasureMissing(
                f"the {measure.label} came in {unit or 'no unit'}, not as a "
                f"{measure.dimension.replace('_', ' ')}; add the response again"
            )
        out[key] = value
    return out


def _stream_values(session: Session, run: str) -> dict[str, tuple[float, str]]:
    found = session.execute("results.streams", run=run)
    monitors = session.execute("run.status", run=run).get("monitors") or {}
    units, streams = found["units"], found["streams"]
    several = len(_streams(session)) > 1
    out: dict[str, tuple[float, str]] = {}
    for stream in streams:
        end = f".{stream['region']}" if several else ""
        rows = (
            ("pressure_drop", stream["pressure_drop"], units["pressure"]),
            ("outlet_temperature", stream["T_out"], units["temperature"]),
            ("heat", stream["heat"], units["heat"]),
            ("flow", stream["mass_flow"], units["mass_flow"]),
        )
        out.update({f"{k}{end}": (float(v), str(u)) for k, v, u in rows if v is not None})
        flows = {p: float(monitors[p].get("flow_rate") or 0.0) for p in stream["outlets"]}
        total = sum(flows.values())
        if total != 0.0:
            out.update({f"flow_share.{p}": (q / total, "") for p, q in flows.items()})
    return out


def _monitor_values(session: Session, run: str) -> dict[str, tuple[float, str]]:
    status = session.execute("run.status", run=run)
    return {
        f"monitors.{m['name']}": (float(m["value"]), str(m.get("unit") or ""))
        for m in status.get("user_monitors") or []
        if m.get("value") is not None
    }
