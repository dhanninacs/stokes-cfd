"""`zone.*`: a heat source, a porous resistance or a rotating frame in one body (ADR-0057).

A zone is a node at `/regions/<region>/zones/<name>` that names one body. **A body the region holds
is a whole mesh region**, and the zone covers it; **a body no region holds is a volume inside the
region's flow**, laid over the fluid body, whose cells the mesher sets apart. `zone.create` works
out which: a body that its region holds beside the one it lies in leaves the region in the same undo
step, so it is never meshed twice.

Each change is one undo step and one journal record, with what the geometry decided recorded
(``region``, ``placement``, ``node_id``), so a journal replays without the bodies' meshes.

Contract: `docs/engineering/setup-schema.md`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from stokes.api.commands.setup_plan import (
    GROUP_TYPE,
    Plan,
    boundary_nodes,
    find_region,
    region_nodes,
)
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError, UnknownNode, ValidationError
from stokes.geometry.model import REGION_TYPE
from stokes.model.ids import stable_id
from stokes.physics.zones.model import (
    HEAT_EXCHANGER,
    HEAT_SOURCE,
    POROUS_ZONE,
    ROTATING_ZONE,
    ZONE_TYPES,
    ZONES_GROUP,
    zone_specs,
)
from stokes.physics.zones.placement import INSIDE, WHOLE, Placed, held_parts, placed_zones

if TYPE_CHECKING:
    from stokes.mesh.zone_walls import ZoneWall
    from stokes.model import Node, Project

#: What a heat exchanger's other side needs when it changes temperature.
OTHER_SIDE = ("other_flow", "other_specific_heat", "arrangement")

#: The parameters each kind (and way of giving it) reads, in the order a form shows them.
USES: dict[str, dict[str, tuple[str, ...]]] = {
    HEAT_SOURCE: {"power": ("power",), "power_density": ("power_density",)},
    POROUS_ZONE: {
        "coefficients": (
            "direction_1",
            "direction_2",
            "darcy_1",
            "forchheimer_1",
            "darcy_2",
            "forchheimer_2",
            "darcy_3",
            "forchheimer_3",
        ),
        "curve": (
            "direction_1",
            "curve",
            "thickness",
            "curve_density",
            "curve_viscosity",
            "cross_factor",
        ),
        "perforated_plate": ("direction_1", "open_area", "thickness", "cross_factor"),
    },
    HEAT_EXCHANGER: {
        "conductance": ("conductance", "other_temperature", *OTHER_SIDE, "rated_flow"),
        "effectiveness": ("effectiveness", "rated_flow", "other_temperature", *OTHER_SIDE),
    },
    ROTATING_ZONE: {"": ("origin", "axis", "speed", "motion", "stationary")},
}
_PLACEMENTS = (WHOLE, INSIDE)
_ARRAYS = frozenset({"direction_1", "direction_2", "origin", "axis", "curve", "stationary"})


def _values() -> tuple[ParamDef, ...]:
    """Every kind's parameters as optional command parameters, from their own documentation."""
    seen: dict[str, ParamDef] = {}
    for spec in zone_specs():
        for param in spec.params:
            if param.name == "body":
                continue
            kind: Literal["array", "string", "any"] = "array" if param.name in _ARRAYS else "any"
            if param.kind == "enum":
                kind = "string"
            if param.name == "given":
                text = "How it is given. " + "; ".join(
                    f"{node}: {', '.join(ways)}" for node, ways in USES.items() if "" not in ways
                )
            else:
                text = f"{spec.label}: {param.doc}"
            seen.setdefault(
                param.name, ParamDef(param.name, kind, required=False, description=text)
            )
    return tuple(seen.values())


VALUES = _values()
ZONE = ParamDef("zone", "string", description="The zone's id, path or name.")
BODY = ParamDef("body", "string", description="The body: its id, path or name.")


# ---------------------------------------------------------------- lookups


def _find(project: Project, ref: str) -> Node:
    node = project.find(ref)
    if node is None or node.type not in ZONE_TYPES:
        named = [z.node for z in placed_zones(project) if z.node.name == ref]
        if len(named) > 1:
            raise ValidationError(
                f"{len(named)} zones are called {ref!r}: give its id or path",
                details={"parameter": "zone"},
            )
        node = named[0] if named else None
    if node is None:
        raise UnknownNode(f"no zone {ref!r}", details={"parameter": "zone", "ref": ref})
    return node


def _part(project: Project, ref: str) -> Node:
    node = project.find(ref)
    if node is None or node.type != "part":
        named = [n for n in project.nodes() if n.type == "part" and n.name == ref]
        node = named[0] if len(named) == 1 else None
    if node is None:
        raise UnknownNode(f"no body {ref!r}", details={"parameter": "body", "ref": ref})
    return node


def _given_region(project: Project, ref: str | None) -> Node | None:
    if ref is None:
        return None
    node = find_region(project, ref)
    if node is None or node.type != REGION_TYPE:
        raise UnknownNode(f"no region {ref!r}", details={"parameter": "region", "ref": ref})
    return node


# ---------------------------------------------------------------- where the body is


def _place(
    ctx: CommandContext, kind: str, part: Node, region: Node | None, placement: str | None
) -> tuple[Node, str]:
    """The region a zone on ``part`` belongs to and what it covers (the module docstring)."""
    from stokes.mesh.inner_zones import flow_bodies

    project = ctx.session.require_project()
    if placement is not None and placement not in _PLACEMENTS:
        raise ValidationError(
            f"placement is one of {', '.join(_PLACEMENTS)}; got {placement!r}",
            details={"parameter": "placement"},
        )
    holder = held_parts(project).get(part.id)
    if holder is not None:
        if region is not None and region.id != holder.id and placement != INSIDE:
            raise ValidationError(
                f"{part.name} is a body of {holder.name}, not of {region.name}",
                details={"parameter": "region", "region": holder.path},
            )
        target = region or holder
        if placement is None:
            others = flow_bodies(ctx.session, part, [target]) if _fluid(target) else []
            placement = INSIDE if others else WHOLE
    else:
        if placement == WHOLE:
            raise ValidationError(
                f"{part.name} is in no region: give it a material first (region.assign), or lay "
                "it inside a fluid body",
                details={"parameter": "body"},
            )
        placement = INSIDE
        target = region or _host(ctx, part)
    if kind != HEAT_SOURCE and not _fluid(target):
        raise ValidationError(
            f"{target.name} is solid, and a {kind.replace('_', ' ')} is for a fluid",
            details={"parameter": "body", "region": target.path},
        )
    return target, placement


def _fluid(region: Node) -> bool:
    return str(region.params.get("kind")) == "fluid"


def _host(ctx: CommandContext, part: Node) -> Node:
    """The fluid region whose flow ``part`` lies in."""
    from stokes.mesh.inner_zones import flow_bodies

    project = ctx.session.require_project()
    fluids = [r for r in region_nodes(project) if _fluid(r)]
    inside = flow_bodies(ctx.session, part, fluids)
    if len(inside) == 1:
        return next(r for r in fluids if r.id == inside[0])
    if not inside:
        raise ValidationError(
            f"{part.name} is in no region and not inside a fluid body: give it a material first "
            "(region.assign), or lay it over the fluid",
            details={"parameter": "body"},
        )
    raise ValidationError(
        f"{part.name} lies in {len(inside)} fluid regions: name one with region",
        details={"parameter": "region", "regions": inside},
    )


def _leave(plan: Plan, part: Node) -> None:
    """An inside body leaves the region that holds it: it is not a mesh region of its own."""
    from stokes.api.commands.setup_plan import plan_leave_regions

    plan_leave_regions(plan, [part.id], "", None)


# ---------------------------------------------------------------- the values


def _stored(project: Project, kind: str, region: Node, values: dict[str, Any]) -> dict[str, Any]:
    """The given values the kind has, with the stationary walls resolved to boundary ids."""
    spec = project.registry.get(kind)
    known = {param.name for param in spec.params}
    out: dict[str, Any] = {}
    for name, value in values.items():
        if value is None:
            continue
        if name not in known:
            raise ValidationError(
                f"a {spec.label.lower()} has no {name.replace('_', ' ')}; it takes "
                f"{', '.join(n for ways in USES[kind].values() for n in ways)}",
                details={"parameter": name},
            )
        out[name] = _wall_ids(project, region, value) if name == "stationary" else value
    return out


def _from_body(part: Node, kind: str) -> dict[str, Any]:  # Any: JSON
    """What a new zone takes from its body's box when it is not given: a rotating zone's axis (the
    one the box is square across, else z) through its middle, and a porous zone's thickness (its
    extent along x, the default direction)."""
    box = _box(part)
    if box is None:
        return {}
    extent = [box[i + 3] - box[i] for i in range(3)]
    if kind == POROUS_ZONE:
        return {"thickness": extent[0]} if extent[0] > 0 else {}
    if kind != ROTATING_ZONE:
        return {}
    across = [(extent[(a + 1) % 3], extent[(a + 2) % 3]) for a in range(3)]
    square = [a for a, (u, v) in enumerate(across) if abs(u - v) <= 0.02 * max(u, v)]
    along = square[0] if len(square) == 1 else 2
    return {
        "origin": [0.5 * (box[i] + box[i + 3]) for i in range(3)],
        "axis": [1.0 if i == along else 0.0 for i in range(3)],
    }


def _box(part: Node) -> list[float] | None:
    box = part.params.get("bbox")
    return [float(v) for v in box] if isinstance(box, (list, tuple)) and len(box) == 6 else None


def _wall_ids(project: Project, region: Node, value: Any) -> list[str]:  # Any: JSON
    from stokes.mesh.zone_walls import UNASSIGNED

    if not isinstance(value, list):
        raise ValidationError(
            "stationary is a list of wall boundaries", details={"parameter": "stationary"}
        )
    walls = {b.id: b for b in boundary_nodes(project, region)}
    names = {b.name: b.id for b in walls.values()}
    out: list[str] = []
    for ref in value:
        if ref == UNASSIGNED:
            out.append(UNASSIGNED)
            continue
        found = names.get(str(ref), str(ref))
        wall = walls.get(found)
        if wall is None or str(wall.params.get("kind")) != "wall":
            raise ValidationError(
                f"{region.name} has no wall {ref!r}", details={"parameter": "stationary"}
            )
        out.append(wall.id)
    return list(dict.fromkeys(out))


def _check_values(node_id: str) -> Any:  # Any: a Plan check
    """The rules of the stored values, once the step has applied: each quantity's own (the model
    runs a parameter's rule on every kind but a quantity), and two porous directions that cross."""

    def check(project: Project) -> None:
        import math

        node = project.get(node_id)
        for param in project.registry.get(node.type).params:
            if param.kind == "quantity" and param.validate is not None:
                param.validate(node, node.params.get(param.name))
        if node.type != POROUS_ZONE or str(node.params.get("given")) != "coefficients":
            return
        one, two = node.params["direction_1"], node.params["direction_2"]
        cosine = sum(a * b for a, b in zip(one, two, strict=True))
        if abs(cosine) > 0.9999995 * math.hypot(*one) * math.hypot(*two):
            raise ValidationError(
                "the two directions are along one line; give two that cross",
                details={"parameter": "direction_2"},
            )

    return check


# ---------------------------------------------------------------- create, set, delete


@command(
    "zone.create",
    params=(
        ParamDef("kind", "string", description="One of " + ", ".join(ZONE_TYPES) + "."),
        BODY,
        ParamDef(
            "region",
            "string",
            required=False,
            description="Region: id, path or name. Default: the one that holds the body, or whose "
            "fluid it lies in.",
        ),
        ParamDef("name", "string", required=False, description="Default: the body's and kind's."),
        *VALUES,
        ParamDef(
            "placement",
            "string",
            required=False,
            description="whole: the body is a region's own and the zone covers it; inside: the "
            "body is laid over the fluid's and only marks a volume of it. Default: from the "
            "geometry.",
        ),
        ParamDef("node_id", "string", required=False, description="Reuse an id (journals)."),
    ),
)
def zone_create(
    ctx: CommandContext,
    kind: str,
    body: str,
    region: str | None = None,
    name: str | None = None,
    placement: str | None = None,
    node_id: str | None = None,
    **values: Any,  # Any: JSON, by VALUES
) -> dict[str, Any]:  # Any: JSON
    """Add heat, a flow resistance or a rotating frame to a body, as one undo step; replies its
    zone.list entry.

    heat_source takes power or power_density (a solid or a fluid; needs the energy equation).
    porous_zone takes Darcy and Forchheimer coefficients, a measured curve, or a perforated plate's
    open area. heat_exchanger takes a conductance (UA), or an effectiveness at a rated flow, and the
    other side's temperature; other_flow and rated_flow as well when that changes on its way
    through. A porous zone on the same body gives its pressure drop. rotating_zone takes origin and
    axis (default: through the body's middle, along the axis it is round about), speed
    ('1500 [rpm]') and motion (frozen, or sliding for a mesh that turns in a transient run); the
    walls inside turn unless listed in stationary. A body inside the fluid needs snappyHexMesh, or
    structured blocks when all is square. An empty `problem` in the reply means it can run."""
    if kind not in ZONE_TYPES:
        raise ValidationError(
            f"kind is one of {', '.join(ZONE_TYPES)}; got {kind!r}", details={"parameter": "kind"}
        )
    plan = Plan(ctx)
    project = plan.project
    part = _part(project, body)
    target, placed = _place(ctx, kind, part, _given_region(project, region), placement)
    params = _stored(project, kind, target, values)
    for key, value in _from_body(part, kind).items():
        params.setdefault(key, value)
    group = target.child(ZONES_GROUP)
    if group is None:
        group_id = plan.add(
            target.id, GROUP_TYPE, ZONES_GROUP, node_id=stable_id("g", f"{target.id}/zones")
        )
    else:
        group_id = group.id
    word = kind.split("_")[1 if kind == HEAT_EXCHANGER else 0]  # "heat" is the source's
    stem = f"{part.name}_{word}"
    chosen = plan.free(name, group_id) if name is not None else plan.unique(stem, group_id)
    added = plan.add(group_id, kind, chosen, {"body": part.id, **params}, node_id=node_id)
    if placed == INSIDE:
        _leave(plan, part)
    plan.region_changed(target)
    plan.label = f"add {kind.replace('_', ' ')} {chosen}"
    plan.push(_check_values(added))
    ctx.record(node_id=added, name=chosen, region=target.id, placement=placed, body=part.id)
    return _entry_of(ctx, added)


@command(
    "zone.set",
    params=(
        ZONE,
        ParamDef("name", "string", required=False, description="Rename it."),
        ParamDef("body", "string", required=False, description="Move it to another body."),
        *VALUES,
    ),
)
def zone_set(
    ctx: CommandContext,
    zone: str,
    name: str | None = None,
    body: str | None = None,
    **values: Any,  # Any: JSON, by VALUES
) -> dict[str, Any]:  # Any: JSON
    """Change a zone: any of its values, its name or its body, as one undo step; replies its
    zone.list entry. Another body must be of the same region, or lie in its fluid."""
    plan = Plan(ctx)
    project = plan.project
    node = _find(project, zone)
    region = _region_of(node)
    for key, value in _stored(project, node.type, region, values).items():
        plan.set(node.id, key, value)
    if body is not None:
        part = _part(project, body)
        _target, placed = _place(ctx, node.type, part, region, None)
        plan.set(node.id, "body", part.id)
        if placed == INSIDE:
            _leave(plan, part)
    if name is not None and name != node.name and node.parent is not None:
        plan.rename(node, plan.free(name, node.parent.id))
    plan.region_changed(region)
    plan.label = f"change zone {name or node.name}"
    if not plan.commands:
        raise ValidationError("nothing to change: give a value, a name or a body")
    plan.push(_check_values(node.id))
    return _entry_of(ctx, node.id)


@command("zone.delete", params=(ZONE,))
def zone_delete(ctx: CommandContext, zone: str) -> dict[str, Any]:  # Any: JSON
    """Delete a zone, as one undo step: {id, name, body, in_region}. Its body stays in the model;
    in_region is false when no region holds it, so it is then no part of the simulation."""
    plan = Plan(ctx)
    node = _find(plan.project, zone)
    region = _region_of(node)
    found = {"id": node.id, "name": node.name, "body": node.params.get("body")}
    plan.remove(node)
    plan.region_changed(region)
    plan.label = f"delete zone {node.name}"
    plan.push()
    ctx.record(zone=node.id)
    return {**found, "in_region": found["body"] in held_parts(plan.project)}


def _region_of(node: Node) -> Node:
    group = node.parent
    region = group.parent if group is not None else None
    if region is None or region.type != REGION_TYPE:
        raise ValidationError(f"{node.path} is not in a region", details={"node": node.path})
    return region


# ---------------------------------------------------------------- list, kinds


@command("zone.list", params=(), mutates=False)
def zone_list(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """The zones: {zones: [{id, name, path, kind, region, body, placement, box, given, uses, values,
    fit, walls, problem}]}. `values` are in SI and `box` is the body's, in metres. `fit` is a porous
    zone's coefficients from its curve or plate, with each point given and fitted. `walls` are the
    walls in a rotating zone: turns, still, or partly in it. `problem` is empty or says what must
    change before it can run."""
    project = ctx.session.require_project()
    return {"zones": [_entry(ctx, zone) for zone in placed_zones(project)]}


@command("zone.kinds", params=(), mutates=False)
def zone_kinds(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """What a zone can be: {kinds: [{kind, label, doc, given, uses, engines}]}. `uses` is
    the parameters each way of giving it reads; `engines` those that take it in a case of one
    region."""
    from stokes.physics.zones.support import engines_for

    ctx.session.require_project()
    return {
        "kinds": [
            {
                "kind": spec.type,
                "label": spec.label,
                "doc": spec.doc,
                "given": [way for way in USES[spec.type] if way],
                "uses": {way: list(names) for way, names in USES[spec.type].items()},
                "engines": list(engines_for(spec.type)),
            }
            for spec in zone_specs()
        ]
    }


def _entry_of(ctx: CommandContext, node_id: str) -> dict[str, Any]:  # Any: JSON
    project = ctx.session.require_project()
    return next(_entry(ctx, z) for z in placed_zones(project) if z.node.id == node_id)


def _entry(ctx: CommandContext, zone: Placed) -> dict[str, Any]:  # Any: JSON
    from stokes.physics.zones.checks import problem_of

    node = zone.node
    given = str(node.params.get("given") or "")
    uses = USES[node.type].get(given, ())
    if node.type == HEAT_EXCHANGER and not _si(node, "other_flow"):
        # What only a side with a flow of its own reads comes up once it has one
        idle = {*OTHER_SIDE[1:], *(("rated_flow",) if given == "conductance" else ())}
        uses = tuple(name for name in uses if name not in idle)
    problem = problem_of(ctx.session.require_project(), zone)
    entry: dict[str, Any] = {
        "id": node.id,
        "name": node.name,
        "path": node.path,
        "kind": node.type,
        "region": {"id": zone.region.id, "name": zone.region.name},
        "body": {"id": zone.part.id, "name": zone.part.name} if zone.part is not None else None,
        "placement": zone.placement,
        "box": _box(zone.part) if zone.part is not None else None,
        "given": given,
        "uses": list(uses),
        "values": {name: _si(node, name) for name in uses if name != "stationary"},
        "fit": None,
        "walls": [],
        "problem": problem,
    }
    if node.type == POROUS_ZONE and given != "coefficients":
        entry["fit"], why = _fit(ctx, zone)
        entry["problem"] = problem or why
    if node.type == ROTATING_ZONE and zone.part is not None:
        from stokes.mesh.zone_walls import zone_walls

        walls = zone_walls(ctx.session, zone)
        entry["walls"] = [wall.to_json() for wall in walls]
        entry["problem"] = problem or _walls_problem(walls)
    return entry


def _walls_problem(walls: list[ZoneWall]) -> str:
    """What the solve would refuse about the walls in a rotating zone; nothing while none is known
    (a body's display mesh may not be loaded)."""
    from stokes.mesh.zone_walls import PARTLY, TURNS

    for wall in walls:
        if wall.state == PARTLY:
            return (
                f"the wall {wall.patch} is only partly inside: give the part that turns its own "
                "boundary, or let the wall stand still"
            )
    if walls and not any(wall.state == TURNS for wall in walls):
        return "no wall inside it turns, so it would move nothing"
    return ""


def _si(node: Node, name: str) -> Any:  # Any: JSON
    if name == "origin":
        return [_si(node, f"origin.{axis}") for axis in "xyz"]
    value = node.params.get(name)
    value = getattr(value, "value", value)
    return list(value) if isinstance(value, tuple) else value


def _fit(ctx: CommandContext, zone: Placed) -> tuple[dict[str, Any] | None, str]:  # Any: JSON
    """The coefficients a curve or a plate gives with the region's material, or why not."""
    from stokes.api.commands.setup_plan import bodies_of, ref_node
    from stokes.run.snapshot import _evaluate
    from stokes.run.zones import resistance_of

    project = ctx.session.require_project()
    node = zone.node
    if str(node.params.get("given")) == "curve" and not node.params.get("curve"):
        return None, ""
    density = viscosity = 1.0
    if str(node.params.get("given")) == "curve":
        held = bodies_of(ref_node(project, zone.region, "tag", "tag"))
        try:
            density, viscosity = _evaluate(ctx.session, project, held[0] if held else "")
        except StokesError as exc:
            if not (_si(node, "curve_density") and _si(node, "curve_viscosity")):
                return None, str(exc)
    try:
        fit = resistance_of(node, density, viscosity)
    except StokesError as exc:
        return None, str(exc)
    return (fit.to_json() if fit is not None else None), ""
