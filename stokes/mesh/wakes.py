"""The wake behind a body as the volumes a mesher knows (ADR-0070 addendum 2027-01-02).

A `mesh_refinement` of shape `wake` names a boundary (the body's walls), the way the flow goes, how
many body widths behind it the small cells reach and how fast the region widens. Here it becomes a
row of boxes, or of cylinders when the flow is not along x, y or z: one round the body and the rest
behind it, each wider than the one before. Every mesher that takes volumes takes it, and it is
worked out again for each mesh, so it follows a body whose size is a parameter.

The width of a body is the smaller of its two sizes across the flow: a cylinder's diameter, however
long the cylinder is. A size that fills its part from side to side is not one of them: a cylinder in
a 2D slab is as wide as its diameter, however thin the slab.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from stokes.mesh.errors import MeshInvalid

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.session import Session

#: How far the region reaches out round the body, and ahead of it, in body widths.
MARGIN = 0.25
#: The length of one piece behind the body, in body widths, and the most pieces.
PIECE = 1.25
MOST_PIECES = 16
#: A direction this close to an axis (the sine of the angle between them) is along it.
ALONG_AXIS = 1e-3
#: A body this share of its part's size across the flow goes from side to side.
SPANS = 0.98


def faces_of(session: Session, tag: Any) -> tuple[Any, Any]:  # Any: Node; (n, 3, 3), (8, 3) metres
    """The corners of the triangles of a tag's faces, on every part that has some, and the corners
    of the box of those parts."""
    import numpy as np

    from stokes.api.commands.setup_plan import stored_members
    from stokes.geometry.store import GeometryStore
    from stokes.mesh.snapshot import _arrays

    store = GeometryStore.of(session)
    found, whole = [], []
    for member in stored_members(tag):
        mesh = store.mesh(str(member.part))
        if mesh is None:
            continue
        points, triangles, face_ids = _arrays(mesh)
        face_ids = np.asarray(face_ids).reshape(-1)
        corners = np.asarray(points, dtype=np.float64)[np.asarray(triangles).reshape(-1, 3)]
        whole.append(corners.reshape(-1, 3))
        if not member.whole:
            corners = corners[np.isin(face_ids, member.ids(int(face_ids.max(initial=0)) + 1))]
        found.append(corners)
    if not found or not sum(len(c) for c in found):
        return np.zeros((0, 3, 3)), np.zeros((0, 3))
    points = np.concatenate(whole)
    ends = np.array([points.min(axis=0), points.max(axis=0)])
    box = [[ends[i, 0], ends[j, 1], ends[k, 2]] for i in (0, 1) for j in (0, 1) for k in (0, 1)]
    return np.concatenate(found), np.array(box)


def flow_direction(session: Session, body: str) -> tuple[float, float, float] | None:
    """The way the largest inlet blows, as a unit vector; None without an inlet that says. ``body``
    is the tag of the body itself, which may blow too and is not asked."""
    import numpy as np

    best, found = 0.0, None
    for node in session.require_project().root.walk():
        if node.type != "boundary" or node.params.get("tag") in (None, "", body):
            continue
        kind = str(node.params.get("kind") or "")
        if kind not in ("velocity_inlet", "mass_flow_inlet", "volume_flow_inlet", "pressure_inlet"):
            continue
        tag = session.require_project().find(str(node.params["tag"]))
        corners = faces_of(session, tag)[0] if tag is not None else np.zeros((0, 3, 3))
        outward = 0.5 * np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        area = float(np.linalg.norm(outward, axis=1).sum())
        way = -outward.sum(axis=0)
        given = str(node.params.get("direction") or "normal") if kind == "velocity_inlet" else ""
        if given in ("components", "vector"):
            parts = (
                [node.params.get(f"velocity_{axis}") for axis in "xyz"]
                if given == "components"
                else node.params.get("direction_vector") or (0.0, 0.0, 0.0)
            )
            way = np.array([float(getattr(p, "value", p) or 0.0) for p in parts])
        length = float(np.linalg.norm(way))
        if area > best and length > 1e-9 * max(area, 1e-30):
            best, unit = area, way / length
            unit[np.abs(unit) < ALONG_AXIS] = 0.0
            unit = unit / np.linalg.norm(unit)
            found = (float(unit[0]), float(unit[1]), float(unit[2]))
    return found


def pieces(
    record: dict[str, Any],
    corners: Any,
    around: Any = None,  # Any: JSON, (n, 3) m
) -> list[dict[str, Any]]:
    """A `wake` record as box or cylinder records, from the body's points and the corners of the
    box of the part it is on."""
    import numpy as np

    points = np.asarray(corners, dtype=np.float64).reshape(-1, 3)
    if not len(points):
        raise MeshInvalid(
            "the body whose wake is refined has no faces yet; wait for it to be built, or choose "
            "another boundary",
            details={"code": "mesh.invalid", "refinement": record["node"]},
        )
    way = np.asarray(record["direction"], dtype=np.float64)
    way = way / np.linalg.norm(way)
    axis = int(np.argmax(np.abs(way)))
    straight = math.sqrt(max(0.0, 1.0 - float(way[axis]) ** 2)) < ALONG_AXIS
    if straight:
        way = np.sign(way[axis]) * np.eye(3)[axis]
    side = np.eye(3)[(axis + 1) % 3]
    side = side - way * (side @ way)
    side = side / np.linalg.norm(side)
    up = np.cross(way, side)
    low = np.array([(points @ v).min() for v in (way, side, up)])
    high = np.array([(points @ v).max() for v in (way, side, up)])
    half, middle = 0.5 * (high - low), 0.5 * (high + low)
    across_flow = [float(half[1]), float(half[2])]
    if around is not None and len(around):
        room = [0.5 * float((around @ v).max() - (around @ v).min()) for v in (side, up)]
        free = [h for h, r in zip(across_flow, room, strict=True) if h < SPANS * r]
        across_flow = free or across_flow
    width = 2.0 * min(across_flow)
    if width <= 0.0:  # a plate along the flow has no width: its own length stands for it
        width = 2.0 * float(half[0] or max(half[1:]))
    reach = float(record["lengths"]) * width
    count = min(MOST_PIECES, max(1, math.ceil(float(record["lengths"]) / PIECE)))
    step = reach / count
    spans = [(low[0] - MARGIN * width, high[0])]
    spans += [(high[0] + i * step, high[0] + (i + 1) * step) for i in range(count)]
    near, far = float(record["size"]), float(record["end_size"]) or float(record["size"])
    out = []
    for i, (start, end) in enumerate(spans):
        wider = MARGIN * width + float(record["spread"]) * max(0.0, end - high[0])
        size = near * (far / near) ** (max(0, i - 1) / max(1, count - 1))
        piece = {"node": record["node"], "name": f"{record['name']}_{i + 1}", "size": size}
        centre = middle[1] * side + middle[2] * up
        if straight:
            across = (half[1] + wider) * np.abs(side) + (half[2] + wider) * np.abs(up)
            ends = np.array([start * way, end * way]) + centre
            piece |= {
                "shape": "box",
                "min": tuple(float(v) for v in ends.min(axis=0) - across),
                "max": tuple(float(v) for v in ends.max(axis=0) + across),
            }
        else:
            piece |= {
                "shape": "cylinder",
                "point1": tuple(float(v) for v in start * way + centre),
                "point2": tuple(float(v) for v in end * way + centre),
                "radius": float(math.hypot(half[1], half[2])) + wider,
            }
        out.append(piece)
    return out


def worked_out(
    session: Session,
    tree: Any,  # Any: Project
    regions: tuple[dict[str, Any], ...],
    base_size: float,
    domain: tuple[float, ...] | None,
) -> tuple[dict[str, Any], ...]:
    """``regions`` with every wake as its volumes; those wholly outside the meshed box are left out
    (a wake is often longer than the tunnel), unless all are."""
    from stokes.mesh.levels import level_for
    from stokes.mesh.refinements import volume_in

    out: list[dict[str, Any]] = []
    for region in regions:
        if region["shape"] != "wake":
            out.append(region)
            continue
        made = pieces(region, *faces_of(session, tree.get(region["tag"])))
        for piece in made:
            piece["level"] = level_for(base_size, piece["size"]).level
        if domain is not None:
            box = (domain[0], domain[1], domain[2], domain[3], domain[4], domain[5])
            made = [p for p in made if volume_in(p, box) > 0.0] or made[:1]
        out += made
    return tuple(out)
