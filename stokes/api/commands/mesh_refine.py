"""`mesh.refine_*`: smaller cells inside a volume or another part, near a boundary, or at a plane.

Each edit is one undo step on a `mesh_refinement` node under `/mesh/refinements`
(`stokes.mesh.refinements` reads them into the case). A region added with nothing but its shape is
placed on the part being meshed - in its middle, or at `centre` when the caller has a picked point -
at half the base size, so it refines something at once.
"""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.mesh.errors import MeshInvalid
from stokes.mesh.model import (
    REFINEMENT_AXES,
    REFINEMENT_SHAPES,
    REFINEMENTS_PATH,
    SETTINGS_PATH,
)

#: The parameters each shape reads; the rest keep their values and are ignored.
USED: dict[str, tuple[str, ...]] = {
    "box": ("cell_size", "centre", "size"),
    "sphere": ("cell_size", "centre", "radius"),
    "cylinder": ("cell_size", "centre", "radius", "inner_radius", "axis", "length"),
    "near": ("cell_size", "tag", "distance"),
    "taper": ("cell_size", "centre", "axis", "length", "near_size", "far_size"),
    "body": ("cell_size", "body"),
    "slab": ("cell_size", "centre", "axis", "distance"),
    "edges": ("cell_size", "tag", "other_tag", "end_size", "distance"),
    "solution": ("cell_size", "run", "field", "share", "coarsen"),
    "directional": ("cell_size", "centre", "size", "axis"),
    "wake": ("cell_size", "tag", "lengths", "spread", "end_size", "direction"),
}
#: A new volume's extent as a share of the part's, along each axis.
DEFAULT_SHARE = 0.4
#: A new near-face region's distance, in base cells.
DEFAULT_REACH = 2.0

_LENGTHS = ("cell_size", "radius", "inner_radius", "length", "distance", "end_size")
#: A cylinder of no radius is a line, and one of no inner radius is not hollow. A sphere's radius is
#: checked where its shape is read.
_MAY_BE_ZERO = ("radius", "inner_radius")
_VECTORS = ("centre", "size", "near_size", "far_size")

NODE = ParamDef("refinement", "string", description="The refinement's id, path or name.")
VALUES: tuple[ParamDef, ...] = (
    ParamDef("cell_size", "any", required=False, description="Wanted cell size: '0.5 [mm]'."),
    ParamDef("centre", "array", required=False, description="Volume centre: three lengths."),
    ParamDef("size", "array", required=False, description="Box: its three edge lengths."),
    ParamDef(
        "radius",
        "any",
        required=False,
        description="Sphere and cylinder; a cylinder of 0 refines the cells its axis goes through.",
    ),
    ParamDef(
        "inner_radius",
        "any",
        required=False,
        description="Cylinder: nothing is refined inside it, so that it is a ring.",
    ),
    ParamDef(
        "axis",
        "string",
        required=False,
        description="x, y or z.",
    ),
    ParamDef("length", "any", required=False, description="Cylinder: length along its axis."),
    ParamDef(
        "tag",
        "string",
        required=False,
        description="Near, edges: the boundary (id or name). Wake: the body's boundary.",
    ),
    ParamDef("distance", "any", required=False, description="Near, slab: how far it reaches."),
    ParamDef("near_size", "array", required=False, description="Taper: size at its low end."),
    ParamDef("far_size", "array", required=False, description="Taper: size at its high end."),
    ParamDef("body", "string", required=False, description="Body: the part to refine inside."),
    ParamDef("run", "string", required=False, description="Solution: a finished run's id."),
    ParamDef(
        "field",
        "string",
        required=False,
        description="Solution: its field, such as T, or wakes, shocks, heat, free_surface.",
    ),
    ParamDef("share", "number", required=False, description="Solution: 0.05 to 0.95."),
    ParamDef(
        "coarsen",
        "boolean",
        required=False,
        description="Solution: small cells no longer needed may grow again.",
    ),
    ParamDef(
        "other_tag",
        "string",
        required=False,
        description="Edges: only those the boundary shares with this one.",
    ),
    ParamDef(
        "end_size",
        "any",
        required=False,
        description="Edges: the cell size at an edge's ends. Wake: at its far end.",
    ),
    ParamDef(
        "direction",
        "array",
        required=False,
        description="Wake: the way the flow goes, [1, 0, 0]; left out, as the inlet blows.",
    ),
    ParamDef(
        "lengths",
        "number",
        required=False,
        description="Wake: how many body widths it reaches behind the body. Default 5.",
    ),
    ParamDef(
        "spread",
        "number",
        required=False,
        description="Wake: how much it widens on each side per length. Default 0.1.",
    ),
)


def _length(project: Any, raw: Any, what: str) -> float:  # Any: Project, JSON
    """A length in metres from a number, quantity text or an expression, for the checks."""
    from stokes.units import dimension, is_quantity_text, parse_quantity, to_si

    dim = dimension("length")
    if isinstance(raw, dict):  # a stored quantity's JSON, as a journal or an undo writes it
        raw = raw.get("expr") or raw.get("value")
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)) or raw == "":
        raise MeshInvalid(f"{what} expects a length such as '2 [mm]'; got {raw!r}")
    if isinstance(raw, str):
        text = raw.strip()
        found = parse_quantity(text, dim) if is_quantity_text(text) else project.evaluate(text, dim)
        return float(to_si(found, dim))
    return float(raw)


def _checked(project: Any, given: dict[str, Any]) -> dict[str, Any]:  # Any: Project, JSON
    """The given values with every size checked positive and the tag resolved to its id."""
    out: dict[str, Any] = {}
    for name, raw in given.items():
        if raw is None:
            continue
        if name in _LENGTHS:
            length = _length(project, raw, name)
            if length < 0.0 or (length == 0.0 and name not in _MAY_BE_ZERO):
                raise MeshInvalid(f"{name} must be greater than zero; got {raw!r}")
        if name in _VECTORS:
            if not isinstance(raw, list) or len(raw) != 3:
                raise MeshInvalid(f"{name} expects three lengths (x, y, z); got {raw!r}")
            values = [_length(project, item, name) for item in raw]
            if name != "centre" and not all(v > 0.0 for v in values):
                raise MeshInvalid(f"each edge of the box must be longer than zero; got {raw!r}")
        if name == "direction":
            usable = isinstance(raw, list) and len(raw) == 3
            if not usable or not all(type(v) in (int, float) for v in raw) or not any(raw):
                raise MeshInvalid(f"direction is three numbers, not all zero; got {raw!r}")
        if name == "axis" and raw not in REFINEMENT_AXES:
            raise MeshInvalid(f"axis is one of {', '.join(REFINEMENT_AXES)}; got {raw!r}")
        if name in ("tag", "other_tag"):
            tag = project.find(str(raw)) or next(
                (n for n in project.nodes() if n.type == "tag" and n.name == raw), None
            )
            # A boundary stands for the tag it is on: the page lists boundaries.
            if tag is not None and tag.type == "boundary":
                tag = project.find(str(tag.params.get("tag") or ""))
            if tag is None or tag.type != "tag":
                raise MeshInvalid(f"no boundary or tag named or id'd {raw!r}")
            out[name] = tag.id
            continue
        if name == "body":
            part = project.find(str(raw)) or next(
                (n for n in project.nodes() if n.type == "part" and n.name == raw), None
            )
            if part is None or part.type != "part":
                raise MeshInvalid(f"no part named or id'd {raw!r}")
            out[name] = part.id
            continue
        out[name] = raw
    return out


def _find(project: Any, ref: str) -> Any:  # Any: Project, Node
    from stokes.mesh.refinements import refinement_nodes

    node = project.find(ref)
    if node is None or node.type != "mesh_refinement":
        node = next((n for n in refinement_nodes(project) if n.name == ref), None)
    if node is None:
        raise MeshInvalid(
            f"no refinement region named or id'd {ref!r}",
            details={"code": "mesh.invalid", "parameter": "refinement"},
        )
    return node


def _base_size(project: Any) -> float:  # Any: Project
    settings = project.find(SETTINGS_PATH)
    value = settings.params.get("base_size") if settings is not None else None
    found = float(getattr(value, "value", value) or 0.0)
    return found if found > 0.0 else 0.005


def _domain_box(project: Any) -> list[float] | None:  # Any: Project
    """The box of what is meshed: the domain part's, else the box domain's; None for neither."""
    settings = project.find(SETTINGS_PATH)
    if settings is None:
        return None
    part = project.find(str(settings.params.get("domain_part") or ""))
    boxes = [part.params.get("bbox") if part is not None else None, settings.params.get("box")]
    for box in boxes:
        if isinstance(box, (list, tuple)) and len(box) == 6:
            return [float(v) for v in box]
    return None


def _centre_of(ctx: CommandContext, picked: list[Any]) -> list[float]:  # Any: JSON
    """The middle of the picked faces' bounding box, from the parts' display meshes."""
    import numpy as np

    from stokes.geometry.store import GeometryStore
    from stokes.mesh.snapshot import _arrays

    project = ctx.session.require_project()
    found = []
    for item in picked:
        if not isinstance(item, dict) or not isinstance(item.get("faces"), list):
            raise MeshInvalid(f"each picked item is {{part, faces}}; got {item!r}")
        part = project.find(str(item.get("part") or ""))
        mesh = GeometryStore.of(ctx.session).mesh(str(part.id)) if part is not None else None
        if mesh is None:
            raise MeshInvalid(f"no part with a display mesh is named or id'd {item.get('part')!r}")
        positions, indices, face_ids = _arrays(mesh)
        rows = np.isin(np.asarray(face_ids).reshape(-1), item["faces"])
        corners = np.asarray(indices).reshape(-1, 3)[rows]
        if len(corners):
            found.append(np.asarray(positions, dtype=np.float64)[corners].reshape(-1, 3))
    if not found:
        raise MeshInvalid("the picked faces are not on the part; pick them again")
    points = np.concatenate(found)
    middle = 0.5 * (points.min(axis=0) + points.max(axis=0))
    return [float(v) for v in middle]


def _wake(session: Any, given: dict[str, Any]) -> dict[str, Any]:  # Any: Session, JSON
    """``given`` with the way the flow goes, from the inlet unless it is said."""
    from stokes.mesh.wakes import flow_direction

    if "tag" not in given:
        raise MeshInvalid(
            "name the body whose wake gets smaller cells: pass its boundary as tag",
            details={"code": "mesh.invalid", "parameter": "tag"},
        )
    given = {"cell_size": 0.5 * _base_size(session.require_project()), **given}
    if "direction" in given:
        return given
    way = flow_direction(session, str(given["tag"]))
    if way is None:
        raise MeshInvalid(
            "no inlet says which way the flow goes: set one up first, or pass direction, such as "
            "[1, 0, 0]",
            details={"code": "mesh.invalid", "parameter": "direction"},
        )
    return {**given, "direction": list(way)}


def _placed(  # noqa: PLR0911 - one return per shape
    project: Any, shape: str, given: dict[str, Any]
) -> dict[str, Any]:  # Any: JSON
    """``given`` with what the shape still needs filled in from the part and the base size."""
    base = _base_size(project)
    out: dict[str, Any] = {"cell_size": 0.5 * base, **given}
    if shape == "near":
        if "tag" not in out:
            raise MeshInvalid(
                "name the boundary to refine near: pass its tag",
                details={"code": "mesh.invalid", "parameter": "tag"},
            )
        out.setdefault("distance", DEFAULT_REACH * base)
        return out
    if shape == "solution":
        if not out.get("run"):
            raise MeshInvalid(
                "name the finished run to follow: pass its id (mesh.adapt takes the current one)",
                details={"code": "mesh.invalid", "parameter": "run"},
            )
        return out
    if shape == "edges":
        if "tag" not in out:
            raise MeshInvalid(
                "name the boundary whose edges get smaller cells: pass its tag",
                details={"code": "mesh.invalid", "parameter": "tag"},
            )
        out.setdefault("distance", out["cell_size"])
        return out
    if shape == "body":
        if "body" not in out:
            raise MeshInvalid(
                "name the part whose inside gets the smaller cells: pass its body",
                details={"code": "mesh.invalid", "parameter": "body"},
            )
        return out
    box = _domain_box(project)
    if box is None:
        if "centre" not in out:
            raise MeshInvalid(
                "choose the body to mesh first, or give the region's centre and size",
                details={"code": "mesh.no_domain"},
            )
        return out
    extent = [box[i + 3] - box[i] for i in range(3)]
    out.setdefault("centre", [0.5 * (box[i] + box[i + 3]) for i in range(3)])
    if shape == "box":
        out.setdefault("size", [DEFAULT_SHARE * e for e in extent])
        return out
    if shape == "sphere":
        out.setdefault("radius", 0.5 * DEFAULT_SHARE * min(extent))
        return out
    axis = out.setdefault("axis", "xyz"[extent.index(max(extent))])
    if shape == "directional":
        out.setdefault("size", [DEFAULT_SHARE * e for e in extent])
        return out
    along = "xyz".index(str(axis))
    if shape == "slab":
        out.setdefault("distance", DEFAULT_REACH * base)
        return out
    if shape == "taper":
        out.setdefault("near_size", [0.5 * DEFAULT_SHARE * e for e in extent])
        out.setdefault("far_size", [DEFAULT_SHARE * e for e in extent])
        out.setdefault("length", DEFAULT_SHARE * extent[along])
        return out
    out.setdefault("length", DEFAULT_SHARE * extent[along])
    out.setdefault("radius", 0.5 * DEFAULT_SHARE * min(extent[:along] + extent[along + 1 :]))
    return out


def _entry(session: Any, node: Any) -> dict[str, Any]:  # Any: Session, Node; JSON
    """One region as a client reads it: SI numbers, the display texts, and the size achieved."""
    from stokes.mesh.levels import level_for
    from stokes.mesh.refinements import shape_of

    project = session.require_project()
    shape = str(node.params.get("shape"))
    size = float(node.params["cell_size"].value)
    choice = level_for(_base_size(project), size) if size > 0.0 else None
    held = str(node.params.get("tag") or "") if "tag" in USED[shape] else ""
    tag = project.find(held) if held else None
    entry = {
        "id": node.id,
        "name": node.name,
        "path": node.path,
        "cell_size": size,
        "uses": list(USED[shape]),
        "level": choice.level if choice is not None else 0,
        "achieved": choice.achieved if choice is not None else 0.0,
        "tag_name": str(tag.name) if tag is not None else "",
        "problem": "",
    }
    try:
        entry.update(shape_of(node))
        if shape == "wake" and tag is not None:
            from stokes.mesh.wakes import faces_of, pieces

            record = {**entry, "node": node.id, "name": node.name, "size": size}
            entry["pieces"] = pieces(record, *faces_of(session, tag))
    except MeshInvalid as exc:  # a size typed as zero in the property grid: listed, and said
        entry.update({"shape": shape, "problem": str(exc)})
    return entry


@command(
    "mesh.refine_add",
    params=(
        ParamDef("shape", "string", description="One of " + ", ".join(REFINEMENT_SHAPES) + "."),
        ParamDef("name", "string", required=False, description="Its name; default: its shape."),
        *VALUES,
        ParamDef(
            "at",
            "array",
            required=False,
            description="Put a volume on picked faces: [{part, faces}]. Used when no centre is "
            "given.",
        ),
        ParamDef("node_id", "string", required=False, description="Reuse an id (journals)."),
    ),
)
def mesh_refine_add(
    ctx: CommandContext,
    shape: str,
    name: str | None = None,
    at: list[Any] | None = None,
    node_id: str | None = None,
    **values: Any,
) -> dict[str, Any]:
    """Ask for smaller cells inside a volume, or within a distance of a boundary's faces.

    Whatever is left out is placed on the part: a volume in its middle, at `centre`, or on the faces
    picked in `at`, covering part of it; a near-face region two base cells deep. Both start at half
    the base size. One undo step. `wake` with the body's boundary as `tag` is the one for the flow
    behind a car, a building or a cylinder: it follows the body and the inlet's direction.
    The cfMesh types make every shape, snappyHexMesh all but taper, slab, edges and
    solution, Gmsh only
    `near`, blockMesh none; the precheck and Generate name a region the chosen mesher cannot make.
    """
    from stokes.mesh.refinements import refinement_nodes
    from stokes.model.commands import AddNode, Composite
    from stokes.model.ids import new_id, stable_id

    project = ctx.session.require_project()
    if shape not in REFINEMENT_SHAPES:
        raise MeshInvalid(f"shape is one of {', '.join(REFINEMENT_SHAPES)}; got {shape!r}")
    if at and shape != "near" and values.get("centre") is None:
        values["centre"] = _centre_of(ctx, at)
    checked = _checked(project, values)
    wake = shape == "wake"
    params = _wake(ctx.session, checked) if wake else _placed(project, shape, checked)
    taken = {n.name for n in refinement_nodes(project)}
    if name is not None and name in taken:
        raise MeshInvalid(f"there is already a refinement region named {name!r}")
    stem = chosen = name or ("near_faces" if shape == "near" else shape)
    number = 1
    while chosen in taken:
        number += 1
        chosen = f"{stem}_{number}"
    chosen_id = node_id or new_id("n")
    commands: list[Any] = []
    if project.find(REFINEMENTS_PATH) is None:
        commands.append(
            AddNode(
                parent="/mesh",
                type="group",
                node_name="refinements",
                params={},
                node_id=stable_id("g", REFINEMENTS_PATH),
            )
        )
    commands.append(
        AddNode(
            parent=REFINEMENTS_PATH,
            type="mesh_refinement",
            node_name=chosen,
            params={"shape": shape, **params},
            node_id=chosen_id,
        )
    )
    ctx.session.undo.push(Composite(label="mesh.refine_add", commands=commands), project)
    ctx.record(node_id=chosen_id, name=chosen, **params)
    node = project.get(chosen_id)
    ctx.session.emit("node.added", node_id=node.id, path=node.path)
    return _entry(ctx.session, node)


@command(
    "mesh.refine_set",
    params=(
        NODE,
        ParamDef(
            "shape", "string", required=False, description="Change it to another volume shape."
        ),
        ParamDef("name", "string", required=False, description="Rename it."),
        *VALUES,
    ),
)
def mesh_refine_set(
    ctx: CommandContext,
    refinement: str,
    shape: str | None = None,
    name: str | None = None,
    **values: Any,
) -> dict[str, Any]:
    """Change a refinement region: any of its values, its shape or its name, as one undo step."""
    from stokes.model.commands import Composite, RenameNode, SetParam

    project = ctx.session.require_project()
    node = _find(project, refinement)
    changes = _checked(project, values)
    if shape is not None:
        if shape not in REFINEMENT_SHAPES:
            raise MeshInvalid(f"shape is one of {', '.join(REFINEMENT_SHAPES)}; got {shape!r}")
        if shape == "near" and "tag" not in changes and not node.params.get("tag"):
            raise MeshInvalid("name the boundary to refine near: pass its tag")
        if shape == "wake" and node.params.get("shape") != "wake":
            held = {"tag": node.params["tag"]} if node.params.get("tag") else {}
            changes = _wake(ctx.session, {**held, **changes})
        changes = {"shape": shape, **changes}
    final = shape or str(node.params.get("shape"))
    unused = [key for key in changes if key != "shape" and key not in USED[final]]
    if unused:
        raise MeshInvalid(
            f"a {final} region has no {', '.join(unused)}; it takes {', '.join(USED[final])}",
            details={"code": "mesh.invalid", "parameters": unused},
        )
    commands: list[Any] = [SetParam(node=node.id, param=k, value=v) for k, v in changes.items()]
    if name is not None and name != node.name:
        commands.append(RenameNode(node=node.id, new_name=name))
    if not commands:
        raise MeshInvalid("nothing to change: give a value, a shape or a name")
    ctx.session.undo.push(Composite(label="mesh.refine_set", commands=commands), project)
    for key in changes:
        ctx.session.emit("node.changed", node_id=node.id, path=node.path, param=key)
    if len(commands) > len(changes):
        ctx.session.emit("node.changed", node_id=node.id, path=node.path, param="name")
    return _entry(ctx.session, node)


@command("mesh.refine_remove", params=(NODE,))
def mesh_refine_remove(ctx: CommandContext, refinement: str) -> dict[str, Any]:
    """Remove a refinement region. One undo step."""
    from stokes.model.commands import RemoveNode

    project = ctx.session.require_project()
    node = _find(project, refinement)
    ctx.record(refinement=node.id)
    found, path = node.id, node.path
    ctx.session.undo.push(RemoveNode(found), project)
    ctx.session.emit("node.removed", node_id=found, path=path)
    return {"removed": found}


@command("mesh.refine_list", params=(), mutates=False)
def mesh_refine_list(ctx: CommandContext) -> dict[str, Any]:
    """The refinement regions: each one's shape in metres (a box's `min`/`max`, a cylinder's two end
    points), the cell size asked for and the size the mesher's halvings reach, and `problem` when
    one cannot be meshed as it stands."""
    from stokes.mesh.refinements import refinement_nodes

    project = ctx.session.require_project()
    return {"refinements": [_entry(ctx.session, n) for n in refinement_nodes(project)]}
