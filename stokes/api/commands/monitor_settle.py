"""``monitor.settle``: end a steady run once the numbers one is after stand still (ADR-0023).

A steady run goes on to its residual target, and some flows never reach it: they spend every
iteration allowed while the pressure drop has not moved for hundreds. This turns that end on in one
step. The project's own monitors are watched, or, when it has none, the ones its openings suggest:
the pressure drop of each flow (its flow rate where the pressure is given at both ends) and, with
heat, the temperature it leaves at.

The run then ends when every watched number and the residuals have settled, or at the residual
target, whichever comes first (``stop_rule`` ``watched``).

Errors: ``monitor.cannot_stop``, ``monitor.nothing_to_watch``, and `monitor.create`'s.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError
from stokes.model import AddNode, Command, Composite, SetParam

if TYPE_CHECKING:
    from stokes.model.nodes import Node
    from stokes.model.project import Project

#: Settled: less than this much of itself over `WINDOW` iterations. Replayed on finished runs
#: (ADR-0023 addendum 2027-01-02).
TOLERANCE = 0.002
WINDOW = 50
#: A temperature is read in kelvin, so a part of it is large beside the rise one is after.
TEMPERATURE_SHARE = 0.05


@command(
    "monitor.settle",
    params=(
        ParamDef(
            "on", "boolean", required=False, default=True, description="False: to the target again."
        ),
        ParamDef(
            "tolerance",
            "number",
            required=False,
            default=TOLERANCE,
            description="Settled: it moved by less than this part of itself (a temperature by a "
            "twentieth of it).",
        ),
        ParamDef(
            "window",
            "integer",
            required=False,
            default=WINDOW,
            description="The iterations that is held over; the first stop is at twice as many.",
        ),
        ParamDef("node_ids", "array", required=False, description="Reuse ids (journals)."),
    ),
)
def monitor_settle(
    ctx: CommandContext,
    on: bool = True,
    tolerance: float = TOLERANCE,
    window: int = WINDOW,
    node_ids: list[str] | None = None,
) -> dict[str, Any]:  # Any: JSON
    """End a steady run once every watched number has settled, with the residuals, or at its
    residual target if that comes first: `{on, monitors, made}`, by name.

    All the project's monitors are watched; make one for what you are after first (a force, a
    temperature). With none, the pressure drop and outlet temperature of each flow are made. One
    undo step. A transient run and an engine that reads monitors after the run refuse it."""
    from stokes.run.monitor_specs import monitor_nodes

    project = ctx.session.require_project()
    settings = project.find("/solver/settings")
    if settings is None:
        raise ValidationError(
            "choose the solver's settings first (solve.configure)", code="monitor.cannot_stop"
        )
    if not 0 < tolerance < 1 or window < 2:
        raise ValidationError(
            "tolerance is between 0 and 1, over a window of 2 iterations or more",
            code="monitor.invalid",
            details={"parameter": "tolerance" if not 0 < tolerance < 1 else "window"},
        )
    if on:
        _can_stop(settings)
    known = monitor_nodes(project)
    steps: list[Command] = []
    for node in known:
        own = tolerance * (TEMPERATURE_SHARE if node.params.get("field") == "T" else 1.0)
        values = {"stop": True, "tolerance": own, "window": window} if on else {"stop": False}
        steps += [SetParam(node.id, key, value) for key, value in values.items()]
    made, added = _suggested(project, tolerance, window, node_ids) if on and not known else ([], [])
    steps += made
    steps.append(SetParam(settings.id, "stop_rule", "watched" if on else "any"))
    label = "End the run when its numbers settle" if on else "Run to the residual target"
    ctx.session.undo.push(Composite(label=label, commands=steps), project)
    ctx.record(node_ids=added)
    for node in known:
        ctx.session.emit("node.changed", node_id=node.id, path=node.path, param="stop")
    for ref in added:
        ctx.session.emit("node.added", node_id=ref, path=project.get(ref).path)
    ctx.session.emit("node.changed", node_id=settings.id, path=settings.path, param="stop_rule")
    return {
        "on": on,
        "monitors": [node.name for node in monitor_nodes(project)] if on else [],
        "made": [project.get(ref).name for ref in added],
    }


def _can_stop(settings: Node) -> None:
    from stokes.compile.monitors import AFTER_RUN_ENGINES

    engine = str(settings.params.get("engine") or "")
    why = (
        f"{engine} reads monitors only after it has finished; use an OpenFOAM 14 engine"
        if engine in AFTER_RUN_ENGINES
        else "a transient run ends at its end time"
        if settings.params.get("transient")
        else ""
    )
    if why:
        raise ValidationError(
            f"this run cannot end when its numbers settle: {why}",
            code="monitor.cannot_stop",
            details={"engine": engine},
        )


def _suggested(
    project: Project, tolerance: float, window: int, node_ids: list[str] | None
) -> tuple[list[Command], list[str]]:
    """The steps that make a monitor or two for each flow, and the ids they get."""
    from stokes.api.commands.monitors import _default_name, _settings_params
    from stokes.engines.catalogue import solves_species
    from stokes.model.ids import is_id, new_id, stable_id
    from stokes.model.monitors import MONITOR_TYPE, MONITORS_GROUP, MONITORS_PATH

    params = _settings_params(project)
    heat = bool(params.get("energy")) or solves_species(str(params.get("engine") or ""))
    wanted: list[dict[str, Any]] = []  # Any: node params
    for inlets, outlets in _flows(project):
        given = all(b.params.get("kind") == "pressure_inlet" for b in inlets)
        ends = {"boundaries": [b.id for b in inlets]}
        wanted.append(
            {"operation": "flow_rate", **ends}
            if given
            else {
                "operation": "difference",
                "field": "p",
                **ends,
                "against": [b.id for b in outlets],
            }
        )
        if heat:
            leaves = [b.id for b in outlets]
            wanted.append({"operation": "mass_average", "field": "T", "boundaries": leaves})
    if not wanted:
        raise ValidationError(
            "there is no inlet and outlet to watch; make a monitor of the number you are after "
            "first (monitor.create)",
            code="monitor.nothing_to_watch",
        )
    ids = list(node_ids or [])
    if ids and (
        len(ids) != len(wanted)
        or not all(is_id(ref) and project.find(ref) is None for ref in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValidationError("these are not free node ids", details={"parameter": "node_ids"})
    ids = ids or [new_id() for _ in wanted]
    steps: list[Command] = []
    if project.find(MONITORS_PATH) is None:
        steps.append(AddNode("/", "group", MONITORS_GROUP, node_id=stable_id("g", MONITORS_PATH)))
    taken: set[str] = set()
    for ref, one in zip(ids, wanted, strict=True):
        own = tolerance * (TEMPERATURE_SHARE if one.get("field") == "T" else 1.0)
        name = base = _default_name(project, "surface", one)
        while name in taken:
            name = f"{base[:36]}_{len(taken) + 1}"
        taken.add(name)
        values = {"kind": "surface", **one, "stop": True, "tolerance": own, "window": window}
        steps.append(AddNode(MONITORS_PATH, MONITOR_TYPE, name, values, node_id=ref))
    return steps, ids


def _flows(project: Project) -> list[tuple[list[Node], list[Node]]]:
    """The inlets and the outlets of each region that has both."""
    from stokes.api.commands.results_streams import INLETS, OUTLETS
    from stokes.api.commands.setup_plan import boundary_nodes

    held: dict[str, tuple[list[Node], list[Node]]] = {}
    for node in boundary_nodes(project):
        ends = held.setdefault(node.path.rsplit("/", 1)[0], ([], []))
        kind = node.params.get("kind")
        if kind in INLETS:
            ends[0].append(node)
        elif kind in OUTLETS:
            ends[1].append(node)
    return [ends for ends in held.values() if ends[0] and ends[1]]
