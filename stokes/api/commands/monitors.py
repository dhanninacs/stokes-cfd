"""monitor.* commands: the numbers a user follows while a run solves (ADR-0023 addendum 2026-12-15).

``monitor.create`` adds a `monitor` node (`stokes.model.monitors`) at ``/monitors/<name>``, making
the group in the same undo step; ``monitor.set`` changes or renames one; ``monitor.remove`` removes
one; ``monitor.pick`` reads a click in the view; ``monitor.list`` answers each with its unit, its
words and what is wrong with it now, and what the current settings allow (the fields, and whether a
monitor may stop a run). Each change is one undo step and one journal record with the id it chose.

**A monitor is checked when it is made**, against the model as it is: its boundaries exist (and are
walls for a force), its field is one these settings solve, its point is in the fluid, its direction
and references are usable. A refusal leaves the tree as it was. The same rules run again when a
case is written (`stokes.run.monitor_specs`), since the model can change in between; ``solve.check``
reports those.

``results.forces`` (`stokes.api.commands.results_forces`) is the same quantity for a run that
measured none.

Errors: ``monitor.unknown``, ``monitor.invalid``, ``monitor.name_invalid``, ``monitor.name_taken``,
``monitor.boundary_missing``, ``monitor.field_unavailable``, ``monitor.point_outside``,
``monitor.reference_missing``, ``monitor.region_needed``.

Events: ``node.added``, ``node.changed``, ``node.removed``, as everywhere.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError, ValidationError
from stokes.model import AddNode, Command, Composite, RemoveNode, SetParam

if TYPE_CHECKING:
    from stokes.model.nodes import Node
    from stokes.model.project import Project

MONITOR = ParamDef("monitor", "string", description="A monitor: id, path or name.")
_BOUNDARIES_HELP = "boundaries: ids, paths or names"
#: The settings both `monitor.create` and `monitor.set` take, by the node's own names.
SETTINGS: tuple[ParamDef, ...] = (
    ParamDef(
        "field",
        "string",
        required=False,
        description="p, U_mag, U_x, U_y, U_z, T, a turbulence field or a species "
        "(monitor.list gives the ones this set-up solves).",
    ),
    ParamDef(
        "operation",
        "string",
        required=False,
        description="surface: area_average, mass_average, min, max, integral, flow_rate or "
        "difference (boundaries minus against, a pressure drop); volume: average, min, max.",
    ),
    ParamDef(
        "boundaries", "array", required=False, description=f"What it measures: {_BOUNDARIES_HELP}."
    ),
    ParamDef(
        "against", "array", required=False, description=f"A difference's second {_BOUNDARIES_HELP}."
    ),
    ParamDef(
        "region", "string", required=False, nullable=True, description="volume: id, path or name."
    ),
    ParamDef(
        "position",
        "array",
        required=False,
        description="point: [x, y, z], numbers in metres or quantities such as '5 [mm]'.",
    ),
    ParamDef(
        "quantity",
        "string",
        required=False,
        description="force: force (N), moment (N m), force_coefficient or moment_coefficient.",
    ),
    ParamDef("part", "string", required=False, description="force: total, pressure or viscous."),
    ParamDef(
        "direction",
        "array",
        required=False,
        description="force: the direction, or a moment's axis, [x, y, z]; scaled to length 1.",
    ),
    ParamDef("centre", "array", required=False, description="The point moments are about, metres."),
    ParamDef("reference_velocity", "any", required=False, description="Coefficients: '20 [m/s]'."),
    ParamDef("reference_area", "any", required=False, description="Coefficients: '0.01 [m^2]'."),
    ParamDef("reference_length", "any", required=False, description="A moment's: '10 [mm]'."),
    ParamDef(
        "reference_density",
        "any",
        required=False,
        description="Coefficients: '1.2 [kg/m^3]'; unset, the fluid's own.",
    ),
    ParamDef(
        "stop",
        "boolean",
        required=False,
        description="Let a steady run end once the value has settled "
        "(solve.configure's stop_rule says how it combines with the residual target).",
    ),
    ParamDef(
        "tolerance",
        "number",
        required=False,
        description="Settled: it moved by less than this fraction of itself, such as 1e-3.",
    ),
    ParamDef(
        "window",
        "integer",
        required=False,
        description="The iterations that is held over, and that the final average covers.",
    ),
)
_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$")


# ---------------------------------------------------------------- create, set, remove


@command(
    "monitor.create",
    params=(
        ParamDef("kind", "string", description="point, surface, volume or force."),
        ParamDef(
            "name",
            "string",
            required=False,
            description="Letters, digits and underscores, at most 40; default from what it "
            "measures.",
        ),
        *SETTINGS,
        ParamDef("node_id", "string", required=False, description="Reuse an id (journals)."),
    ),
)
def monitor_create(
    ctx: CommandContext,
    kind: str,
    name: str | None = None,
    node_id: str | None = None,
    **settings: Any,  # Any: JSON, by SETTINGS
) -> dict[str, Any]:  # Any: JSON
    """Add a monitor, as one undo step; replies its `monitor.list` entry.

    A point needs `position` and `field`; a surface `boundaries`, `operation` and (but for a flow
    rate) `field`; a volume `operation` and `field`; a force `boundaries` that are walls and a
    `direction`."""
    from stokes.model.ids import is_id, new_id, stable_id
    from stokes.model.monitors import KINDS, MONITOR_TYPE, MONITORS_GROUP, MONITORS_PATH

    project = ctx.session.require_project()
    if kind not in KINDS:
        raise ValidationError(
            f"kind must be one of {', '.join(KINDS)}; got {kind!r}",
            code="monitor.invalid",
            details={"parameter": "kind"},
        )
    if node_id is not None and (not is_id(node_id) or project.find(node_id) is not None):
        raise ValidationError(
            f"{node_id!r} is not a free node id", details={"parameter": "node_id"}
        )
    params = _stored(project, settings)
    if kind == "volume":
        params.setdefault("operation", "average")
    chosen = _free_name(
        project, name or _default_name(project, kind, params), given=name is not None
    )
    target = node_id or new_id()
    steps: list[Command] = []
    group = project.find(MONITORS_PATH)
    if group is None:
        steps.append(AddNode("/", "group", MONITORS_GROUP, node_id=stable_id("g", MONITORS_PATH)))
    steps.append(
        AddNode(MONITORS_PATH, MONITOR_TYPE, chosen, {"kind": kind, **params}, node_id=target)
    )
    _push(ctx, f"Add monitor {chosen}", steps, target)
    ctx.record(node_id=target, name=chosen)
    if group is None:
        ctx.session.emit("node.added", node_id=stable_id("g", MONITORS_PATH), path=MONITORS_PATH)
    ctx.session.emit("node.added", node_id=target, path=project.get(target).path)
    return _entry(ctx, project.get(target))


@command(
    "monitor.set",
    params=(
        MONITOR,
        ParamDef("name", "string", required=False, description="A new name."),
        ParamDef("kind", "string", required=False, description="point, surface, volume or force."),
        *SETTINGS,
    ),
)
def monitor_set(
    ctx: CommandContext,
    monitor: str,
    name: str | None = None,
    **settings: Any,  # Any: JSON, by SETTINGS
) -> dict[str, Any]:  # Any: JSON
    """Change a monitor (only what is given), as one undo step; replies its `monitor.list` entry."""
    from stokes.model import RenameNode

    project = ctx.session.require_project()
    node = _monitor(project, monitor)
    kind = settings.pop("kind", None)
    params = _stored(project, settings)
    if kind is not None:
        params = {"kind": kind, **params}
    steps: list[Command] = [SetParam(node.id, key, value) for key, value in params.items()]
    if name is not None and name != node.name:
        steps.append(RenameNode(node.id, _free_name(project, name, given=True)))
    if steps:
        _push(ctx, f"Change monitor {node.name}", steps, node.id)
        ctx.session.emit("node.changed", node_id=node.id, path=node.path, param="kind")
    return _entry(ctx, node)


@command("monitor.remove", params=(MONITOR,))
def monitor_remove(ctx: CommandContext, monitor: str) -> dict[str, Any]:  # Any: JSON
    """Remove a monitor, as one undo step: `{id, name}`. Runs that measured it keep its values."""
    project = ctx.session.require_project()
    node = _monitor(project, monitor)
    found = {"id": node.id, "name": node.name}
    cmd = RemoveNode(node.id)
    result = ctx.session.undo.push(cmd, project)
    ctx.session.emit("node.removed", node_id=cmd.node_id, path=result["path"], parent=cmd.parent_id)
    return found


@command("monitor.list", params=(), mutates=False)
def monitor_list(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """The project's monitors and what the current settings allow.

    ``{monitors: [{id, name, kind, label, field, operation, boundaries: [{id, name}], against,
    region, position, quantity, part, direction, centre, reference_*, stop, tolerance, window,
    problem}], fields: [{name, unit}], stop_rule, during_run, can_stop}``. ``problem`` is empty, or
    says what must change before the monitor can be measured. ``during_run`` is false for an engine
    whose monitors are read on the final fields only; ``can_stop`` is false there and for a
    transient run."""
    from stokes.compile.monitors import AFTER_RUN_ENGINES
    from stokes.run.monitor_specs import monitor_nodes

    project = ctx.session.require_project()
    params = _settings_params(project)
    live = str(params.get("engine") or "") not in AFTER_RUN_ENGINES
    return {
        "monitors": [_entry(ctx, node) for node in monitor_nodes(project)],
        "fields": [{"name": f.name, "unit": f.unit} for f in _fields(project)],
        "stop_rule": str(params.get("stop_rule") or "any"),
        "during_run": live,
        "can_stop": live and not params.get("transient", False),
    }


@command(
    "monitor.pick",
    params=(ParamDef("point", "array", description="The clicked point, [x, y, z] in metres."),),
    mutates=False,
)
def monitor_pick(ctx: CommandContext, point: list[Any]) -> dict[str, Any]:  # Any: JSON
    """What a click on the model offers a monitor: `{boundary: {id, name} | null, inside}`.

    `boundary` is the one the clicked face belongs to; `inside` the point halfway through the fluid
    behind the click (a probe on the surface itself would read nothing), or null."""
    from stokes.mesh.locate import pick

    if len(point) != 3 or not all(
        isinstance(v, int | float) and not isinstance(v, bool) for v in point
    ):
        raise ValidationError("point is three numbers", details={"parameter": "point"})
    found = pick(ctx.session, (float(point[0]), float(point[1]), float(point[2])))
    node = ctx.session.require_project().find(found.boundary) if found.boundary else None
    return {
        "boundary": {"id": node.id, "name": node.name} if node is not None else None,
        "inside": list(found.inside) if found.inside is not None else None,
    }


# ---------------------------------------------------------------- the checks


def _push(ctx: CommandContext, label: str, steps: list[Command], node_id: str) -> None:
    """Apply ``steps`` as one undo step once the monitor they give passes `_check`.

    The rules need the parameters read as the model reads them (a position given as "5 [mm]" or as
    an expression), so the steps are applied, checked and taken back, then pushed for good."""
    project = ctx.session.require_project()
    trial = Composite(label=label, commands=steps)
    trial.apply(project)
    try:
        _check(ctx, project.get(node_id))
    finally:
        trial.revert(project)
    ctx.session.undo.push(Composite(label=label, commands=steps), project)


def _check(ctx: CommandContext, node: Node) -> None:
    """Refuse a monitor that could not be measured, from the model alone (no mesh needed)."""
    from stokes.compile.monitors import SURFACE_OPERATIONS, VOLUME_OPERATIONS
    from stokes.mesh.conjugate import is_multi_region
    from stokes.model.monitors import unit_vector
    from stokes.run.monitor_specs import (
        WALL_KINDS,
        check_point,
        number,
        reference,
        refuse,
        vector,
    )

    project = ctx.session.require_project()
    kind, operation = str(node.params["kind"]), str(node.params["operation"])
    allowed = {"surface": SURFACE_OPERATIONS, "volume": VOLUME_OPERATIONS}.get(kind)
    if allowed is not None and operation not in allowed:
        raise refuse(node.name, f"a {kind} monitor's operation is one of {', '.join(allowed)}")
    measured = _referenced(project, node, "boundaries")
    if kind in ("surface", "force") and not measured:
        raise refuse(node.name, "choose at least one boundary for it to measure")
    if (
        kind == "surface"
        and operation == "difference"
        and not _referenced(project, node, "against")
    ):
        raise refuse(node.name, "a difference needs a second set of boundaries (against)")
    if kind == "force":
        other = next((b for b in measured if b.params.get("kind") not in WALL_KINDS), None)
        if other is not None:
            raise refuse(node.name, f"{other.name!r} is not a wall; the force on walls needs walls")
        if unit_vector(vector(node, "direction")) is None:
            raise refuse(node.name, "its direction is zero; give one, such as [1, 0, 0]")
        quantity = str(node.params["quantity"])
        if quantity.endswith("_coefficient"):
            reference(node, number(node, "reference_density") or 1.0, quantity.startswith("moment"))
        return
    if operation != "flow_rate" or kind != "surface":
        field, known = str(node.params["field"]), [f.name for f in _fields(project)]
        if field not in known:
            raise refuse(
                node.name,
                f"this set-up solves no field {field!r}; it has {', '.join(known[:12])}",
                "monitor.field_unavailable",
                field=field,
            )
    if kind == "point":
        check_point(ctx.session, node.name, vector(node, "position"), is_multi_region(project))


def _referenced(project: Project, node: Node, param: str) -> list[Node]:
    """The boundary nodes a list of ids names, refused when one is gone."""
    from stokes.run.monitor_specs import refuse

    out = [project.find(str(ref)) for ref in node.params.get(param) or []]
    found = [b for b in out if b is not None]
    if len(found) != len(out):
        raise refuse(
            node.name,
            "one of its boundaries was deleted; choose its boundaries again",
            "monitor.boundary_missing",
        )
    return found


def _stored(project: Project, given: dict[str, Any]) -> dict[str, Any]:  # Any: JSON
    """The settings as the node stores them: boundaries and the region by id."""
    out = dict(given)
    for name in ("boundaries", "against"):
        if name in out:
            out[name] = [_boundary(project, ref).id for ref in out[name]]
    if out.get("region"):
        from stokes.api.commands.setup_plan import find_region

        region = find_region(project, str(out["region"]))
        if region is None:
            raise ValidationError(
                f"no region {out['region']!r}",
                code="monitor.invalid",
                details={"parameter": "region"},
            )
        out["region"] = region.id
    return out


def _boundary(project: Project, ref: Any) -> Node:  # Any: JSON
    from stokes.api.commands.setup_plan import boundary_nodes

    known = boundary_nodes(project)
    if isinstance(ref, str):
        node = next((b for b in known if ref in (b.id, b.path, b.name)), None)
        if node is not None:
            return node
    raise ValidationError(
        f"no boundary {ref!r}; this set-up has {', '.join(b.name for b in known[:12]) or 'none'}",
        code="monitor.boundary_missing",
        details={"boundary": ref},
    )


def _monitor(project: Project, ref: str) -> Node:
    from stokes.run.monitor_specs import monitor_nodes

    known = monitor_nodes(project)
    node = next((n for n in known if ref in (n.id, n.path, n.name)), None)
    if node is None:
        raise ValidationError(
            f"there is no monitor {ref!r}; there is {', '.join(n.name for n in known) or 'none'}",
            code="monitor.unknown",
            details={"monitor": ref},
        )
    return node


def _free_name(project: Project, name: str, *, given: bool) -> str:
    """``name`` when it is free: a name the user gave is refused when taken, a default is
    numbered."""
    from stokes.model.monitors import MONITORS_PATH

    if not _NAME_RE.match(name):
        raise ValidationError(
            "a monitor's name is a letter or _ followed by letters, digits or _ (at most 40), "
            f"such as outlet_temperature; got {name!r}",
            code="monitor.name_invalid",
            details={"parameter": "name"},
        )
    group = project.find(MONITORS_PATH)
    if group is None or group.child(name) is None:
        return name
    if given:
        raise ValidationError(
            f"there is already a monitor {name!r}",
            code="monitor.name_taken",
            details={"parameter": "name"},
        )
    number = 2
    while group.child(f"{name[:36]}_{number}") is not None:
        number += 1
    return f"{name[:36]}_{number}"


def _default_name(project: Project, kind: str, params: dict[str, Any]) -> str:  # Any: JSON
    """A name that says what is measured: `pressure_drop`, `T_outlet`, `force_walls`."""
    first = project.find(str((params.get("boundaries") or [""])[0]))
    where = first.name if first is not None else ""
    field, operation = str(params.get("field") or "p"), str(params.get("operation") or "")
    if kind == "surface":
        if operation == "difference":
            text = "pressure_drop" if field == "p" else f"{field}_difference"
        elif operation == "flow_rate":
            text = f"flow_{where}"
        else:
            short = {"min": "min_", "max": "max_", "integral": "total_"}.get(operation, "")
            text = f"{short}{field}_{where}"
    elif kind == "force":
        text = f"{params.get('quantity') or 'force'}_{where}"
    else:
        text = f"{field}_point" if kind == "point" else f"{operation}_{field}"
    return re.sub(r"[^A-Za-z0-9_]", "_", text).strip("_")[:40] or "monitor"


# ---------------------------------------------------------------- what a client reads


def _settings_params(project: Project) -> dict[str, Any]:  # Any: node params
    settings = project.find("/solver/settings")
    return settings.params if settings is not None else {}


def _fields(project: Project) -> list[Any]:  # Any: monitor_specs.FieldChoice
    """The fields the current settings solve; with the species engine, also the species its
    mixtures name (the mechanism's whole list is only read for a solve)."""
    from stokes.engines.catalogue import solves_species
    from stokes.engines.free_surface import FREE_SURFACE_ENGINES
    from stokes.run.monitor_specs import fields_of

    params = _settings_params(project)
    energy = bool(params.get("energy")) or solves_species(str(params.get("engine") or ""))
    return fields_of(
        energy,
        str(params.get("turbulence") or "laminar"),
        _species(project, params),
        two_fluids=params.get("engine") in FREE_SURFACE_ENGINES,
    )


def _species(project: Project, params: dict[str, Any]) -> tuple[str, ...]:  # Any: node params
    """The species named by the set-up's mixtures (the inlets' and the starting one's)."""
    from stokes.engines.catalogue import solves_species

    if not solves_species(str(params.get("engine") or "")):
        return ()
    mixtures = [params.get("initial_composition")]
    mixtures += [n.params.get("composition") for n in project.nodes() if n.type == "boundary"]
    found = re.findall(r"([A-Za-z][A-Za-z0-9_]*)\s*:", " ".join(str(m or "") for m in mixtures))
    return tuple(dict.fromkeys(found))


def _entry(ctx: CommandContext, node: Node) -> dict[str, Any]:  # Any: JSON
    """One monitor as `monitor.list` answers it."""
    from stokes.run.monitor_specs import number, vector

    project = ctx.session.require_project()

    def named(param: str) -> list[dict[str, str]]:
        found = ((ref, project.find(str(ref))) for ref in node.params.get(param) or [])
        return [{"id": str(ref), "name": b.name if b is not None else ""} for ref, b in found]

    try:
        _check(ctx, node)
        problem = ""
    except StokesError as exc:
        problem = str(exc)
    ref = node.params.get("region")
    region = project.find(str(ref)) if ref else None
    return {
        "id": node.id,
        "name": node.name,
        "path": node.path,
        "kind": node.params["kind"],
        "field": node.params["field"],
        "operation": node.params["operation"],
        "boundaries": named("boundaries"),
        "against": named("against"),
        "region": {"id": region.id, "name": region.name} if region is not None else None,
        "position": list(vector(node, "position")),
        "quantity": node.params["quantity"],
        "part": node.params["part"],
        "direction": list(vector(node, "direction")),
        "centre": list(vector(node, "centre")),
        **{
            f"reference_{name}": number(node, f"reference_{name}")
            for name in ("velocity", "area", "length", "density")
        },
        "stop": bool(node.params["stop"]),
        "tolerance": node.params["tolerance"],
        "window": node.params["window"],
        "problem": problem,
    }
