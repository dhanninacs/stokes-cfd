"""What :mod:`stokes.geometry.details` asks of a body, read from its exact B-rep (ADR-0073).

Face ids are the display mesh's (``TopExp_Explorer`` order), edge ids the topology record's
(``TopExp.MapShapes`` order), so a detail's faces and edges can be shown and picked as they are.

Import rule: OCP inside the functions, as everywhere in the package.
"""

from __future__ import annotations

import math
from typing import Any

from stokes.geometry.details import Body, Edge, Face, Vec
from stokes.geometry.operations.base import MM_PER_M
from stokes.geometry.operations.pick_facts import _box, _metres, _word
from stokes.log import get_logger

log = get_logger(__name__)

ROUND = ("cylinder", "cone", "sphere", "torus")
MOST_FACES = 20_000
"""A body of more faces is not searched for details: it takes minutes."""
MOST_TOLD = 200
"""Details of one kind that are sent, the smallest first; the count is of all of them."""


def details_of(shape: Any) -> dict[str, Any]:  # Any: TopoDS_Shape in mm; JSON out
    """Every kind of detail of ``shape`` with its count and its smallest ones, for the check's
    answer: ``{"kinds": {kind: {"count", "list"}}}``, or ``{"skipped": why}``. Never raises: a body
    whose details cannot be read is still checked."""
    from stokes.geometry.details import KINDS, find
    from stokes.geometry.operations.repair_common import faces

    count = len(faces(shape))
    if count > MOST_FACES:
        return {"skipped": f"the body has {count} faces; details are searched up to {MOST_FACES}"}
    try:
        found = find(body_of(shape))
    except Exception:  # OCCT's failures share no base class
        log.warning("details could not be read", exc_info=True)
        return {"skipped": "OCCT could not read the faces of this body one by one; heal it first"}
    kinds: dict[str, Any] = {kind: {"count": 0, "list": []} for kind in KINDS}
    for detail in found:
        kinds[detail.kind]["count"] += 1
        if len(kinds[detail.kind]["list"]) < MOST_TOLD:
            kinds[detail.kind]["list"].append(detail.to_json())
    return {"kinds": kinds}


def body_of(shape: Any) -> Body:  # Any: TopoDS_Shape, in mm
    """The faces and edges of ``shape`` with their sizes, angles and loops, in metres."""
    from OCP.TopAbs import TopAbs_ShapeEnum

    from stokes.geometry.operations.faces import face_list
    from stokes.geometry.topology_brep import _map_of

    faces = face_list(shape)
    table = _map_of(shape, TopAbs_ShapeEnum.TopAbs_EDGE)
    lengths = [_length(table.FindKey(i)) for i in range(1, table.Extent() + 1)]
    sides: list[list[tuple[int, Any, Any]]] = [[] for _ in lengths]  # face id, face, edge in it
    out = []
    for index, face in enumerate(faces):
        own = _edges_in(face, table)
        for number, edge in own:
            sides[number].append((index, face, edge))
        out.append(_face(index, face, own, lengths, table))
    edges = [
        _edge(i, table.FindKey(i + 1), lengths[i], around)
        for i, around in enumerate(sides)
        if lengths[i] > 0.0
    ]
    voids, solids = _bodies(shape, faces)
    return Body(out, edges, voids, solids)


def _face(
    index: int,
    face: Any,
    own: list[tuple[int, Any]],
    lengths: list[float],
    table: Any,
) -> Face:  # Any: TopoDS_Face, (edge id, TopoDS_Edge) pairs, the edge map
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    surface = BRepAdaptor_Surface(face, True)
    word = _word(surface.GetType(), "GeomAbs_")
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    centre = props.CentreOfMass()
    low, high = _box(face)
    flat = word == "plane"
    facts: dict[str, Any] = {}
    if flat:
        facts["normal"] = _normal(face, surface, *_middle_uv(surface))
        facts["rims"] = _rims(face, table)
    elif word in ROUND:
        facts = _round(face, surface, word)
    return Face(
        index,
        word if flat or word in ROUND else "other",
        _metres((centre.X(), centre.Y(), centre.Z())),
        props.Mass() / MM_PER_M**2,
        sum(lengths[number] for number, _edge in own),
        low,
        high,
        corners=_corners(face),
        **facts,
    )


def _middle_uv(surface: Any) -> tuple[float, float]:  # Any: BRepAdaptor_Surface
    return (
        0.5 * (surface.FirstUParameter() + surface.LastUParameter()),
        0.5 * (surface.FirstVParameter() + surface.LastVParameter()),
    )


def _normal(face: Any, surface: Any, u: float, v: float) -> Vec | None:  # Any: OCP
    """The way out of the solid at a place on the face, or None where the surface has a point."""
    found = _natural(surface, u, v)
    if found is None:
        return None
    return found if _forward(face) else (-found[0], -found[1], -found[2])


def _forward(shape: Any) -> bool:  # Any: TopoDS_Shape
    from OCP.TopAbs import TopAbs_Orientation

    return bool(shape.Orientation() != TopAbs_Orientation.TopAbs_REVERSED)


def _natural(surface: Any, u: float, v: float) -> Vec | None:  # Any: BRepAdaptor_Surface
    from OCP.gp import gp_Pnt, gp_Vec

    point, along, across = gp_Pnt(), gp_Vec(), gp_Vec()
    surface.D1(u, v, point, along, across)
    n = along.Crossed(across)
    size = n.Magnitude()
    if size <= 1e-12 * max(along.Magnitude() * across.Magnitude(), 1e-300) or size <= 0.0:
        return None
    return (n.X() / size, n.Y() / size, n.Z() / size)


def _round(face: Any, surface: Any, word: str) -> dict[str, Any]:  # Any: OCP
    """A round face's radius, axis, how far it goes round, and which side of it the solid is."""
    u, v = _middle_uv(surface)
    turn = surface.LastUParameter() - surface.FirstUParameter()
    tube = surface.LastVParameter() - surface.FirstVParameter()
    value = surface.Value(u, v)
    at = (value.X(), value.Y(), value.Z())
    radius: float | None = None
    axis: Vec | None = None
    sweep = turn
    if word == "sphere":
        ball = surface.Sphere()
        c = ball.Location()
        centre, radius, sweep = (c.X(), c.Y(), c.Z()), ball.Radius(), tube
    else:
        held = {"cylinder": surface.Cylinder, "cone": surface.Cone, "torus": surface.Torus}[word]()
        d, o = held.Axis().Direction(), held.Axis().Location()
        axis, origin = (d.X(), d.Y(), d.Z()), (o.X(), o.Y(), o.Z())
        along = sum((p - q) * a for p, q, a in zip(at, origin, axis, strict=True))
        centre = (
            origin[0] + along * axis[0],
            origin[1] + along * axis[1],
            origin[2] + along * axis[2],
        )
        if word == "cylinder":
            radius = held.Radius()
        if word == "torus":
            radius, sweep = held.MinorRadius(), tube
            # The middle of the tube there, not of the ring
            out = _unit((at[0] - centre[0], at[1] - centre[1], at[2] - centre[2]))
            ring = held.MajorRadius()
            centre = (
                origin[0] + ring * out[0],
                origin[1] + ring * out[1],
                origin[2] + ring * out[2],
            )
    away = _unit((at[0] - centre[0], at[1] - centre[1], at[2] - centre[2]))
    outward = _normal(face, surface, u, v) or away
    return {
        "radius": None if radius is None else radius / MM_PER_M,
        "axis": axis,
        "normal": away,
        "sweep": sweep,
        "hollow": sum(a * b for a, b in zip(away, outward, strict=True)) < 0.0,
    }


def _unit(v: Vec) -> Vec:
    size = math.hypot(*v)
    return (v[0] / size, v[1] / size, v[2] / size) if size > 0.0 else (0.0, 0.0, 0.0)


def _length(edge: Any) -> float:  # Any: a key of the edge map
    """An edge's length in metres; 0 for the point where a cone or a sphere closes."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopoDS import TopoDS

    if BRep_Tool.Degenerated_s(TopoDS.Edge(edge)):
        return 0.0
    props = GProp_GProps()
    BRepGProp.LinearProperties_s(edge, props)
    return float(props.Mass()) / MM_PER_M


def _edges_in(face: Any, table: Any) -> list[tuple[int, Any]]:  # Any: TopoDS_Face, the edge map
    """The edges of a face as they lie in it, a seam twice, each with its id."""
    from OCP.TopAbs import TopAbs_Orientation, TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    natural = face.Oriented(TopAbs_Orientation.TopAbs_FORWARD)
    walk = TopExp_Explorer(natural, TopAbs_ShapeEnum.TopAbs_EDGE)
    out = []
    while walk.More():
        edge = TopoDS.Edge(walk.Current())
        out.append((table.FindIndex(edge) - 1, edge))
        walk.Next()
    return out


def _edge(index: int, edge: Any, length: float, around: list[tuple[int, Any, Any]]) -> Edge:
    """One edge with the angle of solid between its two faces. Any: TopoDS shapes."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.LinearProperties_s(edge, props)
    c = props.CentreOfMass()
    ids = tuple(sorted({one for one, _face, _edge in around}))
    angle = _angle(around) if len(ids) == 2 and len(around) == 2 else None
    return Edge(index, length, _metres((c.X(), c.Y(), c.Z())), ids, angle)


def _angle(around: list[tuple[int, Any, Any]]) -> float | None:  # Any: TopoDS shapes
    """Degrees of solid between two faces at the middle of their edge."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.gp import gp_Pnt, gp_Vec

    found = []
    for _index, face, edge in around:
        try:
            curve = BRepAdaptor_Curve(edge)
            first, last = curve.FirstParameter(), curve.LastParameter()
            # Off the middle, where two halves of a face may have a point
            at = first + 0.47 * (last - first)
            flat = BRep_Tool.CurveOnSurface_s(edge, face, first, last)
            uv = flat.Value(at)
            surface = BRepAdaptor_Surface(face, False)
            natural = _natural(surface, uv.X(), uv.Y())
            point, along = gp_Pnt(), gp_Vec()
            curve.D1(at, point, along)
        except Exception:  # OCCT's failures share no base class; an edge without one has no angle
            return None
        if natural is None or along.Magnitude() <= 0.0:
            return None
        sign = 1.0 if _forward(edge) else -1.0
        t = _unit((sign * along.X(), sign * along.Y(), sign * along.Z()))
        # A face lies to the left of its edges, seen from its natural side
        n = natural
        inwards = (
            n[1] * t[2] - n[2] * t[1],
            n[2] * t[0] - n[0] * t[2],
            n[0] * t[1] - n[1] * t[0],
        )
        out = n if _forward(face) else (-n[0], -n[1], -n[2])
        found.append((out, inwards))
    (one, inwards), (other, _) = found
    turn = math.degrees(math.acos(max(-1.0, min(1.0, _dot(one, other)))))
    return 180.0 - turn if _dot(inwards, other) < 0.0 else 180.0 + turn


def _dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _rims(face: Any, table: Any) -> tuple[tuple[int, ...], ...]:  # Any: TopoDS_Face, edge map
    """The edge ids of each inner loop of a face."""
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer

    outer = BRepTools.OuterWire_s(face)
    walk = TopExp_Explorer(face, TopAbs_ShapeEnum.TopAbs_WIRE)
    out = []
    while walk.More():
        wire = walk.Current()
        if not wire.IsSame(outer):
            edges = TopExp_Explorer(wire, TopAbs_ShapeEnum.TopAbs_EDGE)
            ids = set()
            while edges.More():
                ids.add(table.FindIndex(edges.Current()) - 1)
                edges.Next()
            out.append(tuple(sorted(ids)))
        walk.Next()
    return tuple(out)


def _corners(face: Any, below: float = 45.0) -> tuple[tuple[float, Vec], ...]:  # Any: TopoDS_Face
    """The corners of a face sharper than ``below`` degrees: the angle between the two edges, and
    where. A curve that closes on itself has none."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    out: list[tuple[float, Vec]] = []
    wires = TopExp_Explorer(face, TopAbs_ShapeEnum.TopAbs_WIRE)
    while wires.More():
        ends: list[tuple[Vec, Vec, Vec, Vec]] = []  # start, way in; end, way back
        walked: list[Any] = []
        walk = BRepTools_WireExplorer(TopoDS.Wire(wires.Current()), face)
        while walk.More():
            edge = walk.Current()
            if not BRep_Tool.Degenerated_s(edge):
                curve = BRepAdaptor_Curve(edge)
                found = []
                for at, sign in ((curve.FirstParameter(), 1.0), (curve.LastParameter(), -1.0)):
                    p, d = gp_Pnt(), gp_Vec()
                    curve.D1(at, p, d)
                    way = _unit((sign * d.X(), sign * d.Y(), sign * d.Z()))
                    found.append(((p.X(), p.Y(), p.Z()), way))
                if not _forward(edge):
                    found.reverse()
                ends.append((*found[0], *found[1]))
                walked.append(edge)
            walk.Next()
        for i, (start, onwards, _end, _back) in enumerate(ends):
            _s, _o, last, back = ends[i - 1]
            if len(ends) < 2 or math.dist(start, last) > 1e-3 or walked[i].IsSame(walked[i - 1]):
                continue  # one edge, parted, or a seam gone along both ways
            angle = math.degrees(math.acos(max(-1.0, min(1.0, _dot(onwards, back)))))
            if angle < below:
                out.append((angle, _metres(start)))
        wires.Next()
    return tuple(out)


def _bodies(
    shape: Any, faces: list[Any]
) -> tuple[list[tuple[float, Vec, tuple[int, ...]]], list[tuple[float, Vec, tuple[int, ...]]]]:
    """Every closed hollow, and every solid: size across, middle and faces. Any: TopoDS shapes."""
    from OCP.BRepClass3d import BRepClass3d
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    numbers: dict[int, list[int]] = {}
    for i, face in enumerate(faces):
        numbers.setdefault(hash(face), []).append(i)

    def one(part: Any) -> tuple[float, Vec, tuple[int, ...]]:
        walk = TopExp_Explorer(part, TopAbs_ShapeEnum.TopAbs_FACE)
        ids = set()
        while walk.More():
            face = walk.Current()
            ids |= {i for i in numbers.get(hash(face), ()) if faces[i].IsSame(face)}
            walk.Next()
        low, high = _box(part)
        middle = (0.5 * (low[0] + high[0]), 0.5 * (low[1] + high[1]), 0.5 * (low[2] + high[2]))
        return math.dist(low, high), middle, tuple(sorted(ids))

    voids, solids = [], []
    walk = TopExp_Explorer(shape, TopAbs_ShapeEnum.TopAbs_SOLID)
    while walk.More():
        solid = TopoDS.Solid(walk.Current())
        solids.append(one(solid))
        outer = BRepClass3d.OuterShell_s(solid)
        shells = TopExp_Explorer(solid, TopAbs_ShapeEnum.TopAbs_SHELL)
        while shells.More():
            if not shells.Current().IsSame(outer):
                voids.append(one(shells.Current()))
            shells.Next()
        walk.Next()
    return voids, solids
