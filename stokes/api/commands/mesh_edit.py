"""`mesh.edit_*`: changes to the finished mesh (`stokes.mesh.edits`): thin plates, copies, a mirror
half, a boundary carried outwards or moved, repairs by hand. Each call is one undo step on a
`mesh_edit` node."""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.mesh.edits import AXES, BY_HAND, EDITS_PATH, KINDS, USED, edit_nodes
from stokes.mesh.errors import MeshInvalid

EDIT = ParamDef("edit", "string", description="The change's id, path or name.")


def _tag(project: Any, given: str) -> str:  # Any: Project
    """The id of the tag, or of the tag a boundary is on."""
    node = project.find(given) or next(
        (n for n in project.nodes() if n.type in ("tag", "boundary") and n.name == given), None
    )
    if node is not None and node.type == "boundary":
        node = project.find(str(node.params.get("tag") or ""))
    if node is None or node.type != "tag":
        raise MeshInvalid(f"no boundary or tag named or id'd {given!r}")
    return str(node.id)


def _middle(project: Any) -> tuple[list[float], list[float]]:
    """The centre and the lengths of what is meshed, or a 10 mm box at the origin."""
    from stokes.api.commands.mesh_refine import _domain_box

    box = _domain_box(project)
    if box is None:
        return [0.0] * 3, [0.01] * 3
    return [0.5 * (box[i] + box[i + 3]) for i in range(3)], [box[i + 3] - box[i] for i in range(3)]


def _cell_length(project: Any, lengths: list[float]) -> float:
    """About how long a cell of the mesh in use is; a fortieth of the part before there is one."""
    from stokes.mesh.model import RESULTS_PATH, active_result

    result = active_result(project.find(RESULTS_PATH))
    cells = float(result.params.get("cells") or 0) if result is not None else 0.0
    if cells <= 0:
        return max(lengths) / 40.0
    return float((lengths[0] * lengths[1] * lengths[2] / cells) ** (1.0 / 3.0))


def _by_hand(kind: str, out: dict[str, Any]) -> dict[str, Any]:  # Any: JSON
    if "centre" not in out:
        raise MeshInvalid(f"name the place to {kind}: pass its centre, as mesh.quality has it")
    if kind == "nudge" and "step" not in out:
        raise MeshInvalid("say how far to nudge the point: pass its step")
    return out


def _of_boundary(
    kind: str, out: dict[str, Any], centre: list[float], lengths: list[float]
) -> dict[str, Any]:  # Any: JSON
    if "tag" not in out:
        raise MeshInvalid(f"name the boundary to {kind}: pass its tag")
    if kind == "shift":
        if not {"step", "angle", "scale"} & set(out):
            raise MeshInvalid("say how it moves: pass a step, an angle or a scale")
        out.setdefault("centre", centre)
        return out
    if "into" not in out:
        raise MeshInvalid("name the boundary that gets the faces: pass into")
    if "centre" not in out and "size" not in out:
        # The far half of the part, a little wider than it so that its outside is in the box
        long = lengths.index(max(lengths))
        out["centre"] = [c + (0.25 * lengths[i] if i == long else 0) for i, c in enumerate(centre)]
        out["size"] = [x * (0.51 if i == long else 1.02) for i, x in enumerate(lengths)]
    if not {"centre", "size"} <= set(out):
        raise MeshInvalid("say which faces: pass both the centre and the size of a box")
    return out


def _middle_of(ctx: CommandContext, tag: str) -> list[float] | None:
    """The middle of a boundary's own faces: a scale or a turn from anywhere else moves it too."""
    from stokes.api.commands.mesh_refine import _centre_of
    from stokes.api.commands.setup_plan import stored_members

    members = stored_members(ctx.session.require_project().get(tag))
    picked = [
        {"part": str(m.part), "faces": [f for low, high in m.faces for f in range(low, high + 1)]}
        for m in members
        if m.faces
    ]
    try:
        return _centre_of(ctx, picked) if picked else None
    except MeshInvalid:  # a part without a display mesh has no faces to find
        return None


def _of_marked(project: Any, kind: str, out: dict[str, Any]) -> dict[str, Any]:  # Any: JSON
    """A boundary's faces to name, or named faces to open: the last ones unless told which."""
    if kind == "mark":
        return out
    if kind == "place":
        return _of_body(project, out)
    marks = [n for n in edit_nodes(project) if n.params.get("kind") == "mark"]
    wanted = out.get("marked")
    found = [n for n in marks if not n.params.get("tag") and wanted in (None, n.id, n.path, n.name)]
    if not found:
        raise MeshInvalid("mark the faces first: mesh.edit_add with kind mark, then open them")
    return {**out, "marked": str(found[-1].id)}


def _of_body(project: Any, out: dict[str, Any]) -> dict[str, Any]:  # Any: Project, JSON
    given = str(out.get("body") or "")
    part = project.find(given) or next(
        (n for n in project.nodes() if n.type == "part" and n.name == given), None
    )
    if not given or part is None or part.type != "part":
        raise MeshInvalid("name the body to place: pass its part as body")
    return {**out, "body": str(part.id)}


def _placed(ctx: CommandContext, kind: str, given: dict[str, Any]) -> dict[str, Any]:  # Any: JSON
    """``given`` with what was left out placed on the part, so that a bare call does something."""
    project = ctx.session.require_project()
    centre, lengths = _middle(project)
    out = dict(given)
    for name in ("tag", "into"):
        if name in out:
            out[name] = _tag(project, str(out[name]))
    if kind in ("open", "place") or (kind == "mark" and "tag" in out):
        return _of_marked(project, kind, out)
    if kind == "extrude":
        if "tag" not in out:
            raise MeshInvalid("name the boundary to carry outwards: pass its tag")
        out.setdefault("length", 0.5 * max(lengths))
        return out
    if kind == "mend":
        if "centre" not in out:
            raise MeshInvalid("name the place to mend: pass its centre, as mesh.quality has it")
        out.setdefault("radius", 4.0 * _cell_length(project, lengths))
        return out
    if kind in BY_HAND:
        return _by_hand(kind, out)
    if kind == "shift" and "tag" in out and "centre" not in out:
        centre = _middle_of(ctx, out["tag"]) or centre
    if kind in ("shift", "reassign"):
        return _of_boundary(kind, out, centre, lengths)
    axis = out.setdefault("axis", AXES[lengths.index(max(lengths))])
    if axis not in AXES:
        raise MeshInvalid(f"axis is one of {', '.join(AXES)}; got {axis!r}")
    if kind in ("plate", "mark"):
        # A plate leaves room beside it; marked faces go right across
        out.setdefault("centre", centre)
        out.setdefault("size", [(0.5 if kind == "plate" else 1.02) * x for x in lengths])
    if kind == "repeat" and "step" not in out and "angle" not in out:
        out["step"] = [x if a == axis else 0.0 for a, x in zip(AXES, lengths, strict=True)]
    if kind == "mirror" and "centre" not in out:
        # The low end along the axis, where half a model usually has its symmetry plane
        out["centre"] = [
            c - 0.5 * x if a == axis else c for a, c, x in zip(AXES, centre, lengths, strict=True)
        ]
    return out


def _entry(node: Any) -> dict[str, Any]:  # Any: Node
    kind = str(node.params.get("kind"))
    return {"id": node.id, "name": node.name, "kind": kind, "uses": list(USED.get(kind, ()))}


@command(
    "mesh.edit_add",
    params=(
        ParamDef("kind", "string", description="One of " + ", ".join(KINDS) + "."),
        ParamDef("name", "string", required=False, description="Its name; default: its kind."),
        ParamDef(
            "axis",
            "string",
            required=False,
            description="x, y or z: across a plate or mirror plane, or the axis copies turn about.",
        ),
        ParamDef(
            "centre",
            "array",
            required=False,
            description="Three lengths: the middle of a plate, mend or box; a point of the plane "
            "or axis; the place of a join, collapse or nudge.",
        ),
        ParamDef(
            "size", "array", required=False, description="Plate, reassign: lengths along x, y, z."
        ),
        ParamDef(
            "step",
            "array",
            required=False,
            description="Repeat: from copy to copy. Shift, nudge: how far.",
        ),
        ParamDef(
            "angle", "any", required=False, description="Repeat, shift: the turn, '45 [deg]'."
        ),
        ParamDef(
            "scale", "number", required=False, description="Shift: larger or smaller, from centre."
        ),
        ParamDef(
            "count",
            "integer",
            required=False,
            description="Repeat: how many in all. Split: times over, 1 to 3; default 1.",
        ),
        ParamDef(
            "tag",
            "string",
            required=False,
            description="Extrude, shift, reassign, mark: the boundary. Plate, open: the wall it "
            "belongs to.",
        ),
        ParamDef(
            "body",
            "string",
            required=False,
            description="Place: the part, a small volume of fluid round the thing itself.",
        ),
        ParamDef(
            "marked", "string", required=False, description="Open: the change that marked them."
        ),
        ParamDef(
            "into", "string", required=False, description="Reassign: the boundary to get the faces."
        ),
        ParamDef("length", "any", required=False, description="Extrude: how far."),
        ParamDef("radius", "any", required=False, description="Mend: how far round its centre."),
        ParamDef("layers", "integer", required=False, description="Extrude: cells along it."),
        ParamDef("growth", "number", required=False, description="Extrude: cell growth."),
        ParamDef("node_id", "string", required=False, description="Reuse an id (journals)."),
    ),
)
def mesh_edit_add(
    ctx: CommandContext,
    kind: str,
    name: str | None = None,
    node_id: str | None = None,
    **values: Any,
) -> dict[str, Any]:
    """Change the mesh after it is made: a thin `plate` inside the flow, copies (`repeat`), the
    other half (`mirror`), a boundary carried outwards (`extrude`) or moved, turned or scaled with
    the cells round it (`shift`), or faces in a box given to another boundary (`reassign`).

    At one place, with the `centre` that `mesh.quality` gives: bad cells made again (`mend`), one
    cell made part of its neighbour (`join`), a short edge taken out (`collapse`), a point moved by
    `step` (`nudge`). A repair that would turn a face the wrong way fails and says so.

    `place` puts another body into the mesh, meshed by itself with its own sizes and layers: a
    small volume of fluid round a wing or a sensor, whose outside (`tag`, or its faces without a
    name) goes away. Turned by `angle` about `axis` at `centre`, then moved by `step`; placed more
    than once it is meshed once, and a new place alone does not mesh it again.

    `split` divides every cell at its corners, a cube into eight, `count` times over: the same mesh
    twice as fine every way, its layers too, in seconds. The walls keep the shape they had, so give
    curves enough cells first. The way to a very large mesh, and to a second one to compare with.

    `mark` names faces as a face zone: a rectangle through the flow, whose cells are cut to lie on
    it, or the faces of the boundary in `tag`. `open` makes a marked rectangle a wall.

    What is left out is placed on the part. The changes are made in order, before the quality check;
    the part itself stays as it is. A plate is a wall on both sides and takes the conditions of the
    wall it belongs to. Needs StokesMesh on the host. One undo step.
    """
    from stokes.model.commands import AddNode, Composite
    from stokes.model.ids import new_id, stable_id

    project = ctx.session.require_project()
    if kind not in KINDS:
        raise MeshInvalid(f"kind is one of {', '.join(KINDS)}; got {kind!r}")
    given = {key: value for key, value in values.items() if value is not None}
    unused = [key for key in given if key not in USED[kind]]
    if unused:
        raise MeshInvalid(
            f"a {kind} has no {', '.join(unused)}; it takes {', '.join(USED[kind])}",
            details={"code": "mesh.invalid", "parameters": unused},
        )
    params = {"count": 1, **given} if kind == "split" else _placed(ctx, kind, given)
    taken = {n.name for n in edit_nodes(project)}
    if name is not None and name in taken:
        raise MeshInvalid(f"there is already a change named {name!r}")
    chosen, number = name or kind, 1
    while chosen in taken:
        number += 1
        chosen = f"{kind}_{number}"
    chosen_id = node_id or new_id("n")
    commands: list[Any] = []
    if project.find(EDITS_PATH) is None:
        commands.append(
            AddNode(
                parent="/mesh",
                type="group",
                node_name="edits",
                params={},
                node_id=stable_id("g", EDITS_PATH),
            )
        )
    commands.append(
        AddNode(
            parent=EDITS_PATH,
            type="mesh_edit",
            node_name=chosen,
            params={"kind": kind, **params},
            node_id=chosen_id,
        )
    )
    ctx.session.undo.push(Composite(label="mesh.edit_add", commands=commands), project)
    ctx.record(node_id=chosen_id, name=chosen, **params)
    node = project.get(chosen_id)
    ctx.session.emit("node.added", node_id=node.id, path=node.path)
    return _entry(node)


@command("mesh.edit_remove", params=(EDIT,))
def mesh_edit_remove(ctx: CommandContext, edit: str) -> dict[str, Any]:
    """Remove a change to the mesh. One undo step."""
    from stokes.model.commands import RemoveNode

    project = ctx.session.require_project()
    node = project.find(edit)
    if node is None or node.type != "mesh_edit":
        node = next((n for n in edit_nodes(project) if n.name == edit), None)
    if node is None:
        raise MeshInvalid(f"no change to the mesh named or id'd {edit!r}")
    ctx.record(edit=node.id)
    found, path = node.id, node.path
    ctx.session.undo.push(RemoveNode(found), project)
    ctx.session.emit("node.removed", node_id=found, path=path)
    return {"removed": found}


@command(
    "mesh.edit_move",
    params=(EDIT, ParamDef("place", "integer", description="Where it goes in the list, from 1.")),
)
def mesh_edit_move(ctx: CommandContext, edit: str, place: int) -> dict[str, Any]:
    """Make a change earlier or later than the others: copies of a mesh with a plate are not a plate
    in one of the copies. One undo step."""
    from stokes.model.commands import AddNode, Composite, RemoveNode

    project = ctx.session.require_project()
    nodes = edit_nodes(project)
    node = next((n for n in nodes if edit in (n.id, n.path, n.name)), None)
    if node is None:
        raise MeshInvalid(f"no change to the mesh named or id'd {edit!r}")
    if not 1 <= place <= len(nodes):
        raise MeshInvalid(f"place is 1 to {len(nodes)}; got {place}")
    ctx.record(edit=node.id, place=place)
    others = [n for n in nodes if n.id != node.id]
    siblings = [n for n in project.get(EDITS_PATH).children if n.id != node.id]
    index = siblings.index(others[place - 1]) if place <= len(others) else len(siblings)
    again = AddNode(
        parent=EDITS_PATH,
        type="mesh_edit",
        node_name=node.name,
        params=dict(node.params),
        node_id=node.id,
        index=index,
    )
    ctx.session.undo.push(
        Composite(label="mesh.edit_move", commands=[RemoveNode(node.id), again]), project
    )
    ctx.session.emit("history.changed")
    return {"edits": [_entry(n) for n in edit_nodes(project)]}


@command("mesh.edit_list", params=(), mutates=False)
def mesh_edit_list(ctx: CommandContext) -> dict[str, Any]:
    """The changes made to the finished mesh, in order, each with the parameters it uses."""
    return {"edits": [_entry(n) for n in edit_nodes(ctx.session.require_project())]}
