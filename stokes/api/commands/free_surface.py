"""`fluids.*`: two fluids with a free surface in one region (ADR-0059).

`fluids.free_surface` is the one decision a person makes ("this tank holds water and air"): the
second fluid, the surface between them and what is filled at the start, with the engine that solves
it, in one undo step. It only writes parameters the model already has - the region's
(`stokes.geometry.two_fluids`) and the solver settings' - so the Full pages and this command can
never disagree.

`fluids.status` says what the choice means before a run: which fluid is the heavier, and the
filled shape in metres, which is what the viewport draws.
"""

from __future__ import annotations

import math
from typing import Any

from stokes.api.commands.region import material_node, typed_region
from stokes.api.commands.setup_plan import bodies_of, ref_node, region_nodes
from stokes.api.commands.solve import run_times, settings_commands
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.engines.free_surface import (
    FREE_SURFACE_ENGINE,
    FREE_SURFACE_ENGINES,
    with_free_surface_settings,
)
from stokes.engines.model import SETTINGS_PATH
from stokes.errors import StokesError, ValidationError
from stokes.geometry.two_fluids import FILL_FLUIDS, FILLS

#: A new shape's extent as a share of the region's box along each axis (as a refinement's).
DEFAULT_SHARE = 0.4
#: The engine a set-up goes back to when the second fluid is taken away.
SINGLE_FLUID_ENGINE = "of14.incompressibleFluid"

Box = tuple[float, float, float, float, float, float]

_FILL = ("level", "centre", "size", "radius", "axis", "length", "body")


def _region(project: Any, ref: str | None) -> Any:  # Any: Project, Node
    """The region named, or the only fluid region."""
    if ref is not None:
        return typed_region(project, ref)
    fluids = [r for r in region_nodes(project) if r.params.get("kind") != "solid"]
    if len(fluids) != 1:
        raise ValidationError(
            "there is no fluid region yet: give a body its fluid first"
            if not fluids
            else "there are several fluid regions; name one with region",
            details={"parameter": "region", "regions": [r.id for r in fluids]},
        )
    return fluids[0]


def box_of(project: Any, region: Any) -> Box | None:  # Any: Project, Node
    """The box around the region's bodies, metres; None before they have one."""
    boxes = []
    for part_id in bodies_of(ref_node(project, region, "tag", "tag")):
        part = project.find(part_id)
        box = None if part is None else part.params.get("bbox")
        if isinstance(box, list | tuple) and len(box) == 6:
            boxes.append([float(v) for v in box])
    if not boxes:
        return None
    low = [min(b[i] for b in boxes) for i in range(3)]
    high = [max(b[i + 3] for b in boxes) for i in range(3)]
    return (low[0], low[1], low[2], high[0], high[1], high[2])


def _heights(box: Box, up: tuple[float, float, float]) -> tuple[float, float]:
    """The lowest and the highest point of a box along ``up``."""
    ends = [sorted((box[i] * up[i], box[i + 3] * up[i])) for i in range(3)]
    return sum(e[0] for e in ends), sum(e[1] for e in ends)


def _up(settings: dict[str, Any]) -> tuple[float, float, float]:
    from stokes.compile.of14.vof_setup import up_of
    from stokes.run.thermal import gravity_of

    gravity = gravity_of(settings.get("gravity"))
    return up_of(gravity) if any(gravity) else (0.0, 0.0, 1.0)


def _number(value: Any) -> float:  # Any: a QuantityValue or a number
    return float(getattr(value, "value", value) or 0.0)


def _first_fill(region: Any, box: Box, up: tuple[float, float, float]) -> dict[str, Any]:
    """Values for a fill that has none yet: half full, and a shape in the middle of the region."""
    low, high = _heights(box, up)
    span = [box[i + 3] - box[i] for i in range(3)]
    out: dict[str, Any] = {}
    if region.params.get("second_material") is None and not _number(
        region.params.get("fill_level")
    ):
        out["fill_level"] = 0.5 * (low + high)
    if not all(_number(region.params.get(f"fill_size.{a}")) for a in "xyz"):
        out["fill_size"] = [DEFAULT_SHARE * s for s in span]
        out["fill_centre"] = [0.5 * (box[i] + box[i + 3]) for i in range(3)]
    if not _number(region.params.get("fill_radius")):
        out["fill_radius"] = 0.5 * DEFAULT_SHARE * min(span)
    if not _number(region.params.get("fill_length")):
        axis = "xyz".index(str(region.params.get("fill_axis") or "z"))
        out["fill_length"] = DEFAULT_SHARE * span[axis]
    return out


def _fill_values(project: Any, raw: dict[str, Any]) -> dict[str, Any]:  # Any: JSON in, params out
    """The command's `fill` object as region parameters."""
    unknown = sorted(set(raw) - {"shape", "with", *_FILL})
    if unknown:
        raise ValidationError(
            f"fill takes shape, with, {', '.join(_FILL)}; not {', '.join(unknown)}",
            details={"parameter": "fill"},
        )
    out: dict[str, Any] = {}
    for name, choices, param in (("shape", FILLS, "fill"), ("with", FILL_FLUIDS, "fill_with")):
        if name in raw:
            if raw[name] not in choices:
                raise ValidationError(
                    f"fill.{name} is one of {', '.join(choices)}; got {raw[name]!r}",
                    details={"parameter": "fill"},
                )
            out[param] = raw[name]
    for name in _FILL:
        if name in raw:
            out[f"fill_{name}"] = raw[name]
    if isinstance(out.get("fill_body"), str):
        body = project.find(out["fill_body"]) or next(
            (n for n in project.nodes() if n.type == "part" and n.name == out["fill_body"]), None
        )
        if body is None or body.type != "part":
            raise ValidationError(
                f"no body {out['fill_body']!r} to fill", details={"parameter": "fill"}
            )
        out["fill_body"] = body.id
        out.setdefault("fill", "body")
    return out


@command(
    "fluids.free_surface",
    params=(
        ParamDef(
            "on",
            "boolean",
            required=False,
            description="False takes the second fluid away and goes back to a single-fluid "
            "engine; default true.",
        ),
        ParamDef(
            "region", "string", required=False, description="Region; default the only fluid one."
        ),
        ParamDef(
            "second_fluid",
            "string",
            required=False,
            description="The other fluid's material: id, path or name. Needed the first time.",
        ),
        ParamDef(
            "surface_tension",
            "any",
            required=False,
            description="'0.072 [N/m]', the default, is water against air at 25 degC.",
        ),
        ParamDef(
            "contact_angle",
            "any",
            required=False,
            description="The angle with every wall, through the heavier fluid: '90 [deg]', the "
            "default. boundary.set gives one wall its own.",
        ),
        ParamDef(
            "fill",
            "object",
            required=False,
            description="What is filled at the start: {shape: level, level: '0.2 [m]'} (below a "
            "height along gravity), {shape: box, centre: [x, y, z], size: [x, y, z]}, {shape: "
            "sphere, centre, radius}, {shape: cylinder, centre, radius, axis, length}, {shape: "
            "body, body: a part} or {shape: none}; with: heavier (default) or lighter. Default: "
            "half full.",
        ),
        ParamDef(
            "gravity",
            "array",
            required=False,
            description="Three accelerations; default 9.81 m/s2 down y, the "
            "viewport's vertical, when none is set.",
        ),
    ),
)
def free_surface_set(
    ctx: CommandContext,
    on: bool = True,
    region: str | None = None,
    second_fluid: str | None = None,
    surface_tension: Any = None,  # Any: a quantity
    contact_angle: Any = None,  # Any: a quantity
    fill: dict[str, Any] | None = None,
    gravity: list[Any] | None = None,
) -> dict[str, Any]:
    """Two fluids with a free surface in a region, or one again, as one undo step.

    Choosing it also chooses the engine (`of14.incompressibleVoF`), a transient run with an adaptive
    step, and gravity when there is none. Only the values given change."""
    from stokes.model.commands import Composite, SetParam

    project = ctx.session.require_project()
    node = _region(project, region)
    if not on:
        changes: dict[str, Any] = {"second_material": None}
        wanted: dict[str, Any] = {"engine": SINGLE_FLUID_ENGINE}
    else:
        changes = _changes(project, node, second_fluid, surface_tension, contact_angle, fill)
        wanted = {"engine": FREE_SURFACE_ENGINE}
        if gravity is not None:
            wanted["gravity"] = gravity
    settings = project.find(SETTINGS_PATH)
    current: Any = settings.params if settings is not None else {}  # Any: node params
    settings_id, commands = settings_commands(project)
    if on and current.get("engine") in FREE_SURFACE_ENGINES:
        wanted.pop("engine")  # already a free-surface engine: keep the one chosen (CPU or GPU)
    if not on and current.get("engine") not in FREE_SURFACE_ENGINES:
        wanted = {}
    with_free_surface_settings(wanted, current)
    if on:
        wanted.update(energy=False, density_model="constant")
        if str(current.get("initial_fields") or "rest") in ("inlets", "potential"):
            wanted["initial_fields"] = "rest"
        box = box_of(project, node)
        if box is not None:
            first = _first_fill(node, box, _up({**dict(current), **wanted}))
            changes = {**first, **changes}
        run_times(project, wanted, current)
    commands += [
        SetParam(node=node.id, param=name, value=value)
        for name, value in changes.items()
        if name in ("fill_size", "fill_centre") or node.params.get(name) != value
    ]
    commands += [
        SetParam(node=settings_id, param=name, value=value)
        for name, value in sorted(wanted.items())
        if current.get(name) != value
    ]
    if commands:
        label = "two fluids with a free surface" if on else "one fluid"
        ctx.session.undo.push(Composite(label=label, commands=list(commands)), project)
    for changed in (node, project.get(settings_id)):
        ctx.session.emit("node.changed", node_id=changed.id, path=changed.path, param="engine")
    return _status(ctx, node)


def _changes(
    project: Any,
    node: Any,
    second_fluid: str | None,
    surface_tension: Any,
    contact_angle: Any,
    fill: dict[str, Any] | None,
) -> dict[str, Any]:  # Any: Project, Node, quantities
    """The region's parameters to write, the second fluid checked."""
    changes: dict[str, Any] = {}
    first = str(node.params.get("material") or "")
    if not first:
        raise ValidationError(
            f"{node.name} has no fluid yet: give it one, then its second",
            details={"region": node.id},
        )
    if second_fluid is not None:
        material = material_node(project, second_fluid)
        if str(material.params.get("kind") or "fluid") != "fluid":
            raise ValidationError(
                f"{material.name} is a solid; a free surface is between two fluids",
                details={"parameter": "second_fluid"},
            )
        if material.id == first:
            raise ValidationError(
                f"{material.name} is already this region's fluid: choose another one for its "
                "second",
                details={"parameter": "second_fluid"},
            )
        changes["second_material"] = material.id
    elif node.params.get("second_material") is None:
        raise ValidationError(
            f"choose the second fluid in {node.name} (second_fluid)",
            details={"parameter": "second_fluid"},
        )
    if surface_tension is not None:
        changes["surface_tension"] = surface_tension
    if contact_angle is not None:
        changes["contact_angle"] = contact_angle
    changes.update(_fill_values(project, fill or {}))
    return changes


@command(
    "fluids.status",
    params=(
        ParamDef(
            "region", "string", required=False, description="Region; default the only fluid one."
        ),
    ),
    mutates=False,
)
def free_surface_status(ctx: CommandContext, region: str | None = None) -> dict[str, Any]:
    """The two fluids of a region and what is filled at the start, as the next run takes them.

    `{on, region, heavier, lighter, surface_tension, contact_angle, gravity, fill, problem}`: each
    fluid with its density and viscosity (SI), and `fill` with the shape in metres (`polygon` is
    where the level cuts the region's box). `problem` says in words what would stop the run, or is
    null; with `on` false the rest is null."""
    return _status(ctx, _region(ctx.session.require_project(), region))


def _status(ctx: CommandContext, node: Any) -> dict[str, Any]:  # Any: Node
    from stokes.run.thermal import gravity_of
    from stokes.run.two_phase import fill_of, fluids_of

    project = ctx.session.require_project()
    settings = project.find(SETTINGS_PATH)
    params = settings.params if settings is not None else {}
    on = params.get("engine") in FREE_SURFACE_ENGINES
    out: dict[str, Any] = {
        "on": on,
        "region": {"id": node.id, "name": node.name},
        "heavier": None,
        "lighter": None,
        "surface_tension": None,
        "contact_angle": None,
        "gravity": None,
        "fill": None,
        "problem": None,
    }
    if not on:
        return out
    gravity = gravity_of(params.get("gravity"))
    out.update(
        gravity=list(gravity),
        surface_tension=_number(node.params.get("surface_tension")),
        contact_angle=_number(node.params.get("contact_angle")),
    )
    if not any(gravity):
        out["problem"] = "a free surface needs gravity: set its direction and size"
    try:
        for name, fluid in zip(("heavier", "lighter"), fluids_of(ctx.session, node), strict=True):
            out[name] = {"name": fluid.label, "density": fluid.rho, "viscosity": fluid.mu}
        fill = fill_of(ctx.session, node, surface=False)
    except StokesError as exc:
        out["problem"] = out["problem"] or str(exc)
        return out
    out["fill"] = _shown(project, node, fill, _up(dict(params)))
    return out


def _shown(
    project: Any, node: Any, fill: Any, up: tuple[float, float, float]
) -> dict[str, Any]:  # Any: Project, Node, Fill
    """The filled shape for the viewport and the cards, metres."""
    shape: dict[str, Any] = {
        "shape": fill.shape,
        "with": "lighter" if fill.inside == "light" else "heavier",
    }
    if fill.shape == "level":
        box = box_of(project, node)
        polygon = [] if box is None else level_polygon(box, up, fill.level)
        bottom, top = (0.0, 0.0) if box is None else _heights(box, up)
        shape.update(level=fill.level, up=list(up), bottom=bottom, top=top, polygon=polygon)
    elif fill.shape == "box":
        shape.update(min=list(fill.low), max=list(fill.high))
    elif fill.shape == "sphere":
        shape.update(centre=list(fill.centre), radius=fill.radius)
    elif fill.shape == "cylinder":
        shape.update(point1=list(fill.point1), point2=list(fill.point2), radius=fill.radius)
    elif fill.shape == "body":
        shape["body"] = str(node.params.get("fill_body") or "")
    return shape


def level_polygon(box: Box, up: tuple[float, float, float], level: float) -> list[list[float]]:
    """Where the plane ``x . up = level`` cuts a box: its corners in order, or [] when it misses."""
    corners = [tuple(box[axis + 3 * ((n >> axis) & 1)] for axis in range(3)) for n in range(8)]
    points: list[tuple[float, ...]] = []
    for a in range(8):
        for axis in range(3):
            b = a | (1 << axis)
            if b == a:
                continue
            at, to = (sum(c * u for c, u in zip(corners[n], up, strict=True)) for n in (a, b))
            if (at - level) * (to - level) > 0 or at == to:
                continue
            share = (level - at) / (to - at)
            point = tuple(p + share * (q - p) for p, q in zip(corners[a], corners[b], strict=True))
            if all(math.dist(point, known) > 1e-12 for known in points):
                points.append(point)
    if len(points) < 3:
        return []
    middle = [sum(p[i] for p in points) / len(points) for i in range(3)]
    # Two directions in the plane, to go round its corners by angle.
    side = (0.0, -up[2], up[1]) if abs(up[0]) < 0.9 else (-up[2], 0.0, up[0])
    other = (
        up[1] * side[2] - up[2] * side[1],
        up[2] * side[0] - up[0] * side[2],
        up[0] * side[1] - up[1] * side[0],
    )

    def angle(point: tuple[float, ...]) -> float:
        away = [p - m for p, m in zip(point, middle, strict=True)]
        return math.atan2(
            sum(x * y for x, y in zip(away, other, strict=True)),
            sum(x * y for x, y in zip(away, side, strict=True)),
        )

    return [list(point) for point in sorted(points, key=angle)]
