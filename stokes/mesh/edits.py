"""Changes to the finished mesh: thin plates, copies, a mirror half, extensions (ADR-0070).

A `mesh_edit` node under `/mesh/edits` is one change, made in tree order after the mesher and
before `checkMesh`, by `stokesmesh` on the job's own case. Each is a step with pinned arguments:
plain numbers and patch names only.

* ``plate``: a wall of no thickness, a rectangle square to an axis. The cells it crosses are cut in
  two, so it lies exactly where it was drawn. Its faces join an existing wall and take its
  conditions, on both sides.
* ``repeat``: copies in a row or round an axis, joined where they touch.
* ``mirror``: the mesh and its reflection, joined on the plane: half a model made whole.
* ``mend``: the cells round a point taken out and made again, for bad cells in one place.
* ``extrude``: a boundary carried outwards along its own normal, for a longer inlet or outlet.
* ``shift``: a boundary moved, turned or scaled, and the cells round it with it: a new shape without
  meshing again. The boundaries that do not touch it stay.
* ``reassign``: the faces of a boundary inside a box given to another one.
* ``join``, ``collapse``, ``nudge``: by hand, at a place: a cell made part of its neighbour, a short
  edge taken out, a point moved. The place, not a number, since numbers change with every mesh.
* ``place``: another body with a mesh of its own (`stokes.mesh.placed`), turned and moved into this
  one.
* ``split``: every cell divided at its corners, a cube into eight: the whole mesh finer, layers and
  all, with nothing meshed again.
* ``mark``: faces given a name, as a face zone of the mesh: those of a rectangle, whose cells are
  cut so that they lie on it, or those of a boundary. ``open``: a marked rectangle made a wall.

The part in the project stays as it is; only the mesh changes. Standard library only.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from stokes.mesh.controls import TOOL, number_text
from stokes.mesh.errors import MeshInvalid

if TYPE_CHECKING:
    from stokes.model.schema import NodeSpec

EDITS_PATH = "/mesh/edits"
KINDS: tuple[str, ...] = (
    "plate",
    "repeat",
    "mirror",
    "extrude",
    "shift",
    "reassign",
    "mend",
    "join",
    "collapse",
    "nudge",
    "place",
    "split",
    "mark",
    "open",
)
AXES: tuple[str, ...] = ("x", "y", "z")
#: The parameters each kind reads.
USED: dict[str, tuple[str, ...]] = {
    "plate": ("axis", "centre", "size", "tag"),
    "repeat": ("count", "step", "axis", "angle", "centre"),
    "mirror": ("axis", "centre"),
    "extrude": ("tag", "length", "layers", "growth"),
    "shift": ("tag", "step", "scale", "angle", "axis", "centre"),
    "reassign": ("tag", "into", "centre", "size"),
    "mend": ("centre", "radius"),
    "join": ("centre",),
    "collapse": ("centre",),
    "nudge": ("centre", "step"),
    "place": ("body", "tag", "step", "angle", "axis", "centre"),
    "split": ("count",),
    "mark": ("axis", "centre", "size", "tag"),
    "open": ("marked", "tag"),
}
#: The kinds after which the mesh is not meant to have the part's own volume.
OTHER_VOLUME = frozenset({"repeat", "mirror", "extrude", "shift", "place"})
MAX_COPIES = 200
#: Times over a mesh is split: three make about five hundred cells of one.
MAX_SPLITS = 3
#: How far a plate's box reaches across its own plane, in metres: past any part.
ACROSS = 1000.0


def edit_spec() -> NodeSpec:
    """`mesh_edit`: one type with the union of the kinds' parameters."""
    from stokes.model.schema import NodeSpec, ParamSpec, validate_number_between

    def vector(name: str, label: str, default: float, doc: str) -> ParamSpec:
        return ParamSpec(
            name, "vector", label=label, dimension="length", default=(default,) * 3, doc=doc
        )

    def count(name: str, label: str, default: int, high: int, doc: str) -> ParamSpec:
        return ParamSpec(
            name,
            "int",
            label=label,
            default=default,
            validate=validate_number_between(label.lower(), 1, high),
            doc=doc,
        )

    return NodeSpec(
        "mesh_edit",
        "Change to the mesh",
        params=(
            ParamSpec(
                "kind",
                "enum",
                label="Kind",
                default="plate",
                choices=KINDS,
                doc="plate: a wall of no thickness. repeat: copies in a row, or round an axis. "
                "mirror: the other half. extrude: a boundary carried outwards. "
                "shift: a boundary moved, turned or scaled, its cells with it. "
                "reassign: faces in a box given to another boundary. "
                "mend: the cells round a point made again. join: one cell into its neighbour. "
                "collapse: a short edge taken out. nudge: one point moved. mark: faces given a "
                "name (a face zone). open: marked faces made a wall. place: another body, meshed "
                "by itself, put into this mesh. split: every cell into eight.",
            ),
            ParamSpec(
                "axis",
                "enum",
                label="Axis",
                default="z",
                choices=AXES,
                doc="Plate and mirror: the axis across the plane. Repeat with an angle: the axis "
                "turned about, as for a shift.",
            ),
            vector(
                "centre",
                "Centre",
                0.0,
                "Plate, mend, box: its middle. Mirror, turns, scaling: a point that stays. "
                "Join, collapse, nudge: the place.",
            ),
            vector("size", "Size", 0.01, "Plate, box: its lengths; a plate's across is not used."),
            vector("step", "Step", 0.0, "Repeat: from one copy to the next. Shift, nudge: by."),
            ParamSpec(
                "angle",
                "quantity",
                label="Angle",
                dimension="angle",
                default=0.0,
                doc="Repeat: the turn about the axis from one copy to the next. Shift: the turn.",
            ),
            ParamSpec(
                "scale",
                "number",
                label="Scale",
                default=1.0,
                validate=validate_number_between("scale", 0.1, 10.0),
                doc="Shift: larger or smaller, from the centre.",
            ),
            count(
                "count",
                "Count",
                2,
                MAX_COPIES,
                "Repeat: how many in all. Split: how many times over, up to three.",
            ),
            ParamSpec(
                "tag",
                "ref",
                label="Boundary",
                ref_type="tag",
                default=None,
                doc="Extrude, shift, reassign: the boundary changed. Plate, open: the wall its "
                "faces join; empty takes the first. Mark: the boundary whose faces are named; "
                "empty marks the rectangle. Place: the body's whole outside, which goes away; "
                "empty is what has no name.",
            ),
            ParamSpec(
                "body",
                "ref",
                label="Body",
                ref_type="part",
                default=None,
                doc="Place: a small volume of fluid round the thing that is placed.",
            ),
            ParamSpec(
                "marked",
                "ref",
                label="Marked faces",
                ref_type="mesh_edit",
                default=None,
                doc="Open: the change that marked the faces.",
            ),
            ParamSpec(
                "into",
                "ref",
                label="Into",
                ref_type="tag",
                default=None,
                doc="Reassign: the boundary that gets the faces.",
            ),
            ParamSpec(
                "length",
                "quantity",
                label="Length",
                dimension="length",
                default=0.01,
                doc="Extrude: how far.",
            ),
            ParamSpec(
                "radius",
                "quantity",
                label="Radius",
                dimension="length",
                default=0.01,
                doc="Mend: cells with their middle this near are made again; about four cells.",
            ),
            count("layers", "Cells along", 10, 1000, "Extrude: cells along the length."),
            ParamSpec(
                "growth",
                "number",
                label="Growth",
                default=1.0,
                validate=validate_number_between("growth", 0.2, 5.0),
                doc="Extrude: each cell's length over the one before it.",
            ),
        ),
        doc="A change to the finished mesh. Added with mesh.edit_add; lives in /mesh/edits.",
    )


def edit_nodes(project: Any) -> list[Any]:  # Any: Project, Node
    """The project's `mesh_edit` nodes, in the order they are made."""
    group = project.find(EDITS_PATH)
    return [] if group is None else [n for n in group.children if n.type == "mesh_edit"]


def _refuse(node: Any, why: str, parameter: str) -> MeshInvalid:
    return MeshInvalid(
        f"the mesh change {node.name!r} {why}",
        details={"code": "mesh.invalid", "edit": str(node.id), "parameter": parameter},
    )


def _si(node: Any, name: str) -> float:
    value = node.params.get(name)
    found = getattr(value, "value", value)
    if isinstance(found, bool) or not isinstance(found, (int, float)) or not math.isfinite(found):
        raise _refuse(node, f"has no usable {name.replace('_', ' ')}", name)
    return float(found)


def _vector(node: Any, name: str) -> list[float]:
    return [_si(node, f"{name}.{axis}") for axis in AXES]


def edit_records(project: Any, patch_types: dict[str, str]) -> list[dict[str, Any]]:
    """Every change as plain numbers, checked against the patches the mesh will have."""
    out: list[dict[str, Any]] = []
    for node in edit_nodes(project):
        kind = str(node.params.get("kind"))
        if kind not in KINDS:
            raise _refuse(node, f"is of no kind known here; got {kind!r}", "kind")
        out.append({"kind": kind, **_READERS[kind](project, node, patch_types)})
    return out


def _axis(node: Any) -> str:
    axis = str(node.params.get("axis"))
    if axis not in AXES:
        raise _refuse(node, f"has no axis {axis!r}", "axis")
    return axis


def _patch(project: Any, node: Any, patch_types: dict[str, str], of: str = "tag") -> str:
    ref = str(node.params.get(of) or "")
    tag = project.find(ref) if ref else None  # an empty path is the project itself
    name = str(tag.name) if tag is not None else ""
    if name and name not in patch_types:
        raise _refuse(node, f"names {name!r}, which is not a boundary of this mesh", of)
    return name


def _plate(project: Any, node: Any, patch_types: dict[str, str]) -> dict[str, Any]:
    axis, centre, size = _axis(node), _vector(node, "centre"), _vector(node, "size")
    if any(s <= 0.0 for i, s in enumerate(size) if AXES[i] != axis):
        raise _refuse(node, "needs a size above zero along its plane", "size")
    wall = _wall(project, node, patch_types)
    return {"axis": axis, "centre": centre, "size": size, "wall": wall}


def _wall(project: Any, node: Any, patch_types: dict[str, str]) -> str:
    """The wall new faces belong to: the one named, or the first."""
    walls = [name for name, kind in patch_types.items() if kind == "wall"]
    wall = _patch(project, node, patch_types)
    if wall and wall not in walls:
        raise _refuse(node, f"would join {wall!r}, which is not a wall", "tag")
    if not walls:
        raise _refuse(node, "needs a wall to belong to, and this mesh has none", "tag")
    return wall or walls[0]


def _place_body(project: Any, node: Any, _patch_types: dict[str, str]) -> dict[str, Any]:
    from stokes.mesh.conjugate import region_word
    from stokes.mesh.placed import MAIN

    ref = str(node.params.get("body") or "")
    part = project.find(ref) if ref else None
    if part is None or part.type != "part":
        raise _refuse(node, "names no body; choose the one to put into the mesh", "body")
    tag = project.find(str(node.params.get("tag") or "")) if node.params.get("tag") else None
    name = region_word(str(part.name))
    if name in (MAIN, "polyMesh", "geometry"):
        name = f"{name}_body"
    return {
        "name": name,
        "body": str(part.id),
        "outer": "unassigned" if tag is None else str(tag.name),
        "step": _vector(node, "step"),
        "degrees": math.degrees(_si(node, "angle")),
        "axis": _axis(node),
        "centre": _vector(node, "centre"),
    }


def _mark(project: Any, node: Any, patch_types: dict[str, str]) -> dict[str, Any]:
    name = str(node.name)  # a word OpenFOAM takes, and the only change of that name
    if patch := _patch(project, node, patch_types):
        return {"name": name, "tag": patch}
    axis, centre, size = _axis(node), _vector(node, "centre"), _vector(node, "size")
    if any(s <= 0.0 for i, s in enumerate(size) if AXES[i] != axis):
        raise _refuse(node, "needs a size above zero along its plane", "size")
    return {"name": name, "tag": "", "axis": axis, "centre": centre, "size": size}


def _open(project: Any, node: Any, patch_types: dict[str, str]) -> dict[str, Any]:
    ref = str(node.params.get("marked") or "")
    mark = project.find(ref) if ref else None
    if mark is None or mark.type != "mesh_edit" or mark.params.get("kind") != "mark":
        raise _refuse(node, "names no marked faces; choose the change that marks them", "marked")
    if mark.params.get("tag"):
        raise _refuse(node, "opens the faces of a boundary, which are open already", "marked")
    order = [n.id for n in edit_nodes(project)]
    if order.index(mark.id) > order.index(node.id):
        raise _refuse(node, f"comes before {mark.name!r}, which marks its faces", "marked")
    return {"name": str(mark.name), "wall": _wall(project, node, patch_types)}


def _repeat(_project: Any, node: Any, _patch_types: dict[str, str]) -> dict[str, Any]:
    count, step, angle = int(_si(node, "count")), _vector(node, "step"), _si(node, "angle")
    if not 2 <= count <= MAX_COPIES:
        raise _refuse(node, f"needs a count between 2 and {MAX_COPIES}", "count")
    if not any(step) and not angle:
        raise _refuse(node, "needs a step or an angle between its copies", "step")
    return {
        "count": count,
        "step": step,
        "degrees": math.degrees(angle),
        "axis": _axis(node),
        "centre": _vector(node, "centre"),
    }


def _split(_project: Any, node: Any, _patch_types: dict[str, str]) -> dict[str, Any]:
    times = int(_si(node, "count"))
    if not 1 <= times <= MAX_SPLITS:
        raise _refuse(node, f"splits the cells 1 to {MAX_SPLITS} times over", "count")
    return {"times": times}


def split_factor(records: list[dict[str, Any]]) -> int:
    """How many cells the splits among these changes make of one: eight each time."""
    return int(8 ** sum(int(r["times"]) for r in records if r["kind"] == "split"))


def _mirror(_project: Any, node: Any, _patch_types: dict[str, str]) -> dict[str, Any]:
    return {"axis": _axis(node), "centre": _vector(node, "centre")}


def _extrude(project: Any, node: Any, patch_types: dict[str, str]) -> dict[str, Any]:
    patch = _patch(project, node, patch_types)
    if not patch:
        raise _refuse(node, "names no boundary; choose the one to carry outwards", "tag")
    length, layers, growth = _si(node, "length"), int(_si(node, "layers")), _si(node, "growth")
    if length <= 0.0:
        raise _refuse(node, "needs a length above zero", "length")
    if not 1 <= layers <= 1000 or not 0.2 <= growth <= 5.0:
        raise _refuse(node, "needs 1 to 1000 cells and a growth between 0.2 and 5", "layers")
    return {"patch": patch, "length": length, "layers": layers, "growth": growth}


def _mend(_project: Any, node: Any, _patch_types: dict[str, str]) -> dict[str, Any]:
    radius = _si(node, "radius")
    if radius <= 0.0:
        raise _refuse(node, "needs a radius above zero", "radius")
    return {"centre": _vector(node, "centre"), "radius": radius}


def _shift(project: Any, node: Any, patch_types: dict[str, str]) -> dict[str, Any]:
    patch = _patch(project, node, patch_types)
    if not patch:
        raise _refuse(node, "names no boundary; choose the one to move", "tag")
    step, angle, scale = _vector(node, "step"), _si(node, "angle"), _si(node, "scale")
    if not 0.1 <= scale <= 10.0:
        raise _refuse(node, "needs a scale between 0.1 and 10", "scale")
    if not any(step) and not angle and scale == 1.0:
        raise _refuse(node, "moves nothing: give it a step, an angle or a scale", "step")
    return {
        "patch": patch,
        "step": step,
        "scale": scale,
        "degrees": math.degrees(angle),
        "axis": _axis(node),
        "centre": _vector(node, "centre"),
    }


def _reassign(project: Any, node: Any, patch_types: dict[str, str]) -> dict[str, Any]:
    patch = _patch(project, node, patch_types)
    into = _patch(project, node, patch_types, "into")
    if not patch or not into or patch == into:
        raise _refuse(node, "needs two boundaries: whose faces, and which gets them", "into")
    size = _vector(node, "size")
    if any(s <= 0.0 for s in size):
        raise _refuse(node, "needs a box with three lengths above zero", "size")
    return {"patch": patch, "into": into, "centre": _vector(node, "centre"), "size": size}


def _place(_project: Any, node: Any, _patch_types: dict[str, str]) -> dict[str, Any]:
    return {"centre": _vector(node, "centre")}


def _nudge(_project: Any, node: Any, _patch_types: dict[str, str]) -> dict[str, Any]:
    step = _vector(node, "step")
    if not any(step):
        raise _refuse(node, "needs a step to move the point by", "step")
    return {"centre": _vector(node, "centre"), "step": step}


_READERS = {
    "plate": _plate,
    "repeat": _repeat,
    "mirror": _mirror,
    "extrude": _extrude,
    "mend": _mend,
    "shift": _shift,
    "reassign": _reassign,
    "join": _place,
    "collapse": _place,
    "nudge": _nudge,
    "place": _place_body,
    "split": _split,
    "mark": _mark,
    "open": _open,
}
#: The kinds that are one cell or one point, by what the tool calls them.
BY_HAND = {"join": "merge-cells", "collapse": "merge-points", "nudge": "move-point"}


def _point(values: list[float]) -> str:
    return ",".join(number_text(v) for v in values)


def _unit(axis: str) -> str:
    return ",".join("1" if a == axis else "0" for a in AXES)


def _box(record: dict[str, Any], half: list[float]) -> list[str]:
    centre = record["centre"]
    low = _point([c - h for c, h in zip(centre, half, strict=True)])
    return ["--box", low, _point([c + h for c, h in zip(centre, half, strict=True)])]


def _extrude_argv(record: dict[str, Any]) -> list[str]:
    argv = ["extrude", ".", "--patch", record["patch"]]
    argv += ["--thickness", number_text(record["length"])]
    return [*argv, "--layers", str(record["layers"]), "--ratio", number_text(record["growth"])]


def _mend_argv(record: dict[str, Any]) -> list[str]:
    argv = ["refill", ".", "--around", _point(record["centre"])]
    return [*argv, "--radius", number_text(record["radius"])]


def _by_hand_argv(record: dict[str, Any]) -> list[str]:
    argv = [BY_HAND[record["kind"]], ".", "--near", _point(record["centre"])]
    return [*argv, "--by", _point(record["step"])] if "step" in record else argv


def _reassign_argv(record: dict[str, Any]) -> list[str]:
    box = _box(record, [0.5 * s for s in record["size"]])
    return ["split-patch", ".", "--patch", record["patch"], *box, "--name", record["into"]]


def _shift_argv(record: dict[str, Any]) -> list[str]:
    argv = ["morph", ".", "--patch", record["patch"]]
    if any(record["step"]):
        argv += ["--by", _point(record["step"])]
    if record["scale"] != 1.0:
        argv += ["--scale", number_text(record["scale"])]
    if record["degrees"]:
        argv += ["--turn", _unit(record["axis"]), number_text(record["degrees"])]
    if record["degrees"] or record["scale"] != 1.0:
        argv += ["--about", _point(record["centre"])]
    return argv


def _mirror_argv(record: dict[str, Any]) -> list[str]:
    across, centre = _unit(record["axis"]), _point(record["centre"])
    return ["reflect", ".", "--normal", across, "--about", centre]


def _repeat_argv(record: dict[str, Any]) -> list[str]:
    argv = ["repeat", ".", "--count", str(record["count"])]
    if any(record["step"]):
        argv += ["--by", _point(record["step"])]
    if record["degrees"]:
        turn = number_text(record["degrees"])
        argv += ["--turn", _unit(record["axis"]), turn, "--about", _point(record["centre"])]
    return argv


def _place_argv(record: dict[str, Any]) -> list[str]:
    argv = ["insert", ".", "--mesh", record["name"], "--region", "--outer", record["outer"]]
    if record["degrees"]:
        argv += ["--turn", _unit(record["axis"]), number_text(record["degrees"])]
        argv += ["--about", _point(record["centre"])]
    return [*argv, "--by", _point(record["step"])] if any(record["step"]) else argv


def _split_argv(record: dict[str, Any]) -> list[str]:
    return ["multiply", ".", "--levels", str(record["times"]), "--ascii"]


def _mark_argv(record: dict[str, Any]) -> list[str]:
    if record["tag"]:
        return ["zone-from-patch", ".", "--patch", record["tag"], "--name", record["name"]]
    return [*_plane_argv(record), "--name", record["name"]]


def _open_argv(record: dict[str, Any]) -> list[str]:
    zone = ["open-faces", ".", "--zone", record["name"]]
    return [*zone, "--patches", record["wall"], "--type", "wall"]


def _plate_argv(record: dict[str, Any]) -> list[str]:
    return [*_plane_argv(record), "--wall", record["wall"]]


def _plane_argv(record: dict[str, Any]) -> list[str]:
    axis = record["axis"]
    half = [ACROSS if a == axis else 0.5 * s for a, s in zip(AXES, record["size"], strict=True)]
    argv = ["cut-plane", ".", "--point", _point(record["centre"]), "--normal", _unit(axis)]
    return [*argv, *_box(record, half)]


_WRITERS = {
    "plate": _plate_argv,
    "repeat": _repeat_argv,
    "mirror": _mirror_argv,
    "extrude": _extrude_argv,
    "shift": _shift_argv,
    "reassign": _reassign_argv,
    "mend": _mend_argv,
    "place": _place_argv,
    "split": _split_argv,
    "mark": _mark_argv,
    "open": _open_argv,
    **dict.fromkeys(BY_HAND, _by_hand_argv),
}


def edit_steps(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The steps that make the changes, one each, in their order."""
    return [
        {
            "name": f"{record['kind']}{number}",
            "argv": [TOOL, *_WRITERS[record["kind"]](record)],
            "timeout_s": 3600,
        }
        for number, record in enumerate(records, start=1)
    ]
