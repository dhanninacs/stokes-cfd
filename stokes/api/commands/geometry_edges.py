"""geometry.edges: the B-rep edges of a part, with where each is, how long and what curve.

**Why** (ADR-0065): a fillet or a chamfer needs edges, and only the 3D view could name one. An
agent could list a part's faces (`geometry.faces`) and nothing under them, so it could model a body
and never round it. The filters are the ways a person says which edges: round a face, along an
axis, the circles, the short ones, the ones in this corner. `members` go straight into
`operation.create`.

Read-only and not journaled. Import rule: the geometry store and `selection`'s helpers, as
`geometry_faces`.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from stokes.api.commands.geometry_faces import MAX_LIMIT, _vector
from stokes.api.commands.selection import _Geometry
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError
from stokes.geometry.errors import MeshUnavailable

if TYPE_CHECKING:
    from stokes.geometry.topology_brep import TopoEdge

#: The curves an edge can be asked for by, as OCCT calls them.
CURVES = {
    "line": "GeomAbs_Line",
    "circle": "GeomAbs_Circle",
    "ellipse": "GeomAbs_Ellipse",
    "spline": "GeomAbs_BSplineCurve",
}
FILTERS = frozenset({"faces", "curve", "along", "angle_deg", "length_min", "length_max", "box"})


@command(
    "geometry.edges",
    params=(
        ParamDef("part", "string", description="The part: id or path."),
        ParamDef(
            "where",
            "object",
            required=False,
            description="Filters, all optional: faces [ids], edges that bound any of them (from "
            "geometry.faces); curve: line, circle, ellipse or spline; along [x,y,z] with "
            "angle_deg (default 5), straight edges parallel to it either way; length_min and "
            "length_max (metres, or a quantity such as '5 [mm]'); box {min, max} on the centre.",
        ),
        ParamDef(
            "limit", "integer", required=False, default=2000, description="At most this many."
        ),
        ParamDef("offset", "integer", required=False, default=0, description="Skip this many."),
    ),
    mutates=False,
)
def geometry_edges(
    ctx: CommandContext,
    part: str,
    where: dict[str, Any] | None = None,  # Any: JSON filters
    limit: int = 2000,
    offset: int = 0,
) -> dict[str, Any]:  # Any: JSON
    """The part's edges (after the filters), each `{id, curve, length, centre, start, end,
    direction, faces}` in SI, with `total`, `count` and `members` for `operation.create`'s `edges`
    (a fillet, a chamfer) and `tag.create`."""
    from stokes.geometry.topology_transport import unpack_topology

    if not 1 <= int(limit) <= MAX_LIMIT or int(offset) < 0:
        raise ValidationError(
            f"limit must be 1 to {MAX_LIMIT} and offset 0 or more", details={"parameter": "limit"}
        )
    geo = _Geometry(ctx)
    nodes = geo.part_nodes(part)
    if len(nodes) != 1:
        raise ValidationError(
            f"{part} names {len(nodes)} parts; name one part", details={"part": part}
        )
    node = nodes[0]
    payload = geo.store.topology(node.id)
    if payload is None:
        raise MeshUnavailable(
            f"{node.path} has no exact edges: it is a mesh, an implicit body, or not built yet",
            details={"part": node.path},
        )
    edges = [e for e in unpack_topology(payload).edges if e.pickable]
    passes = _filter(dict(where or {}))
    chosen = [e for e in edges if passes(e)]
    page = chosen[int(offset) : int(offset) + int(limit)]
    ids = [e.edge_id for e in page]
    return {
        "part": node.id,
        "path": node.path,
        "total": len(edges),
        "count": len(chosen),
        "edges": [
            {
                "id": e.edge_id,
                "curve": _word(e.curve),
                "length": e.length,
                "centre": list(e.centre),
                "start": list(e.start),
                "end": list(e.end),
                "direction": list(e.tangent),
                "faces": list(e.faces),
            }
            for e in page
        ],
        "members": [{"part": node.id, "edges": ids}] if ids else [],
    }


def _word(curve: str) -> str:
    return next((word for word, name in CURVES.items() if name == curve), "other")


def _filter(where: dict[str, Any]) -> Any:  # Any: JSON in; a predicate on TopoEdge out
    """The filters as one test, each checked here so a wrong one is refused before any work."""
    unknown = set(where) - FILTERS
    if unknown:
        raise ValidationError(
            f"unknown filter {sorted(unknown)[0]!r}", details={"parameter": "where"}
        )
    curve = where.get("curve")
    if curve is not None and curve not in CURVES:
        raise ValidationError(
            f"curve must be one of {', '.join(CURVES)}", details={"parameter": "where.curve"}
        )
    faces = where.get("faces")
    if faces is not None and (
        not isinstance(faces, list) or not all(isinstance(f, int) for f in faces)
    ):
        raise ValidationError(
            "faces must be a list of face ids", details={"parameter": "where.faces"}
        )
    around = None if faces is None else set(faces)
    low = _length(where.get("length_min"), "where.length_min", 0.0)
    high = _length(where.get("length_max"), "where.length_max", math.inf)
    along = None
    if where.get("along") is not None:
        along = _vector(where["along"], "where.along")
        size = math.hypot(*along)
        if size == 0.0:
            raise ValidationError("along must not be zero", details={"parameter": "where.along"})
        along = (along[0] / size, along[1] / size, along[2] / size)
    cosine = math.cos(math.radians(float(where.get("angle_deg", 5.0))))
    box = where.get("box")
    if box is not None and (not isinstance(box, dict) or "min" not in box or "max" not in box):
        raise ValidationError("box needs min and max", details={"parameter": "where.box"})
    corner = _vector(box["min"], "where.box.min") if box else None
    other = _vector(box["max"], "where.box.max") if box else None

    def passes(edge: TopoEdge) -> bool:
        if curve is not None and edge.curve != CURVES[curve]:
            return False
        if around is not None and not around.intersection(edge.faces):
            return False
        if not low <= edge.length <= high:
            return False
        if along is not None:
            facing = abs(sum(a * b for a, b in zip(edge.tangent, along, strict=True)))
            if edge.curve != CURVES["line"] or facing < cosine:
                return False
        if corner is None or other is None:
            return True
        return all(a <= c <= b for a, c, b in zip(corner, edge.centre, other, strict=True))

    return passes


def _length(value: Any, name: str, default: float) -> float:  # Any: JSON
    """A length limit in metres: a number (SI) or a quantity text such as '5 [mm]'."""
    from stokes.units import dimension, parse_quantity, to_si

    if value is None:
        return default
    if isinstance(value, str):
        dim = dimension("length")
        return float(to_si(parse_quantity(value, dim), dim))
    if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    raise ValidationError(f"{name} needs a length", details={"parameter": name})
