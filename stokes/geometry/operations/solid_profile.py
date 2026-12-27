"""A sketch as exact flat faces: lines, arcs, circles and splines stay what they are, where the
implicit modeller's :mod:`stokes.implicit.profile2d` cuts them into chords. The two read the same
entities, chain them by the same rule and refuse the same sketches in the same words, so a drawing
can be pulled into either kind of body.

Import rule: OCP inside the functions, as everywhere in the package.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from typing import Any

from stokes.errors import StokesError
from stokes.geometry.errors import OperationInvalid
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations.base import MM_PER_M, OpContext

Point = tuple[float, float]


def profile_faces(ctx: OpContext, shift: float = 0.0) -> list[Any]:  # Any: TopoDS_Face
    """The faces the sketch parameters describe, on their plane, in mm; ``shift`` moves a named
    profile along u (its distance from a revolve axis)."""
    plane = sc.choice(ctx, "plane", tuple(sc.PLANES))
    origin = sc.three(ctx, "origin")
    if str(ctx.params.get("profile")) == "airfoil":
        return [airfoil(ctx, plane, origin, shift)]
    if str(ctx.params.get("profile")) == "ellipse":
        return [_ellipse(ctx, plane, origin, shift)]
    if str(ctx.params.get("profile")) == "custom":
        entities = ctx.params.get("entities")
    else:
        entities = _named(ctx, shift)
    return faces_of(entities, plane, origin)


def faces_of(entities: Any, plane: str, origin: sc.Vec) -> list[Any]:  # Any: JSON in, faces out
    """One face per outermost loop, with the loops inside it as holes, and again inside those."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pln, gp_Pnt

    from stokes.implicit import profile2d as p2

    try:
        curves = p2.curves_of(entities, MM_PER_M)
        loops = p2.loops_of(curves)  # refuses an open, crossing or touching profile in words
    except StokesError as exc:
        raise OperationInvalid(str(exc), details=getattr(exc, "details", {}) or {}) from exc
    u, v, w = sc.PLANES[plane]

    def world(p: Sequence[float]) -> Any:  # Any: gp_Pnt
        return gp_Pnt(*(origin[k] + u[k] * p[0] + v[k] * p[1] for k in range(3)))

    wires = []
    outlines: list[list[Point]] = []
    for chain in _chains(curves, p2):
        maker = BRepBuilderAPI_MakeWire()
        for index in chain:
            for edge in _edges(entities[index], world, w):
                maker.Add(edge)
        if not maker.IsDone():
            raise OperationInvalid("the profile's curves do not join into one loop")
        wires.append(maker.Wire())
        outlines.append(_outline([curves[i] for i in chain]))
    assert len(wires) == len(loops)
    depth = [
        sum(p2._inside(outline[0], other) for k, other in enumerate(outlines) if k != i)
        for i, outline in enumerate(outlines)
    ]
    surface = gp_Pln(gp_Ax3(world((0.0, 0.0)), gp_Dir(*w), gp_Dir(*u)))
    faces = []
    for i, wire in enumerate(wires):
        if depth[i] % 2:
            continue  # a hole, or the edge of one
        made = BRepBuilderAPI_MakeFace(surface, wire, True)
        for k, hole in enumerate(wires):
            if depth[k] == depth[i] + 1 and p2._inside(outlines[k][0], outlines[i]):
                made.Add(_against(hole, made.Face(), surface))
        if not made.IsDone():
            raise OperationInvalid("the profile does not bound a flat face")
        faces.append(_mended(made.Face()))
    return faces


def _ellipse(ctx: OpContext, plane: str, origin: sc.Vec, shift: float) -> Any:  # Any: TopoDS_Face
    from OCP.BRepBuilderAPI import (
        BRepBuilderAPI_MakeEdge,
        BRepBuilderAPI_MakeFace,
        BRepBuilderAPI_MakeWire,
    )
    from OCP.gp import gp_Ax2, gp_Dir, gp_Elips, gp_Pnt

    a = sc.positive(ctx, "width", 0.01, "the width") / 2
    b = sc.positive(ctx, "height", 0.01, "the height") / 2
    u, v, w = sc.PLANES[plane]
    centre = gp_Pnt(*sc.add(origin, u, shift))
    # OCCT's longer axis comes first: the frame turns when the ellipse stands.
    frame = gp_Ax2(centre, gp_Dir(*w), gp_Dir(*(u if a >= b else v)))
    edge = BRepBuilderAPI_MakeEdge(gp_Elips(frame, max(a, b), min(a, b))).Edge()
    return BRepBuilderAPI_MakeFace(BRepBuilderAPI_MakeWire(edge).Wire(), True).Face()


def airfoil(ctx: OpContext, plane: str, origin: sc.Vec, shift: float) -> Any:  # Any: TopoDS_Face
    """A NACA four-digit section: ``naca`` its digits, ``chord`` its length, ``attack`` the angle
    its nose is raised by, about the quarter chord, which stays at the plane's origin.

    Each side is one curve through cosine-spaced points of the published thickness and camber
    formulas, with the last coefficient that closes the trailing edge."""
    from OCP.BRepBuilderAPI import (
        BRepBuilderAPI_MakeEdge,
        BRepBuilderAPI_MakeFace,
        BRepBuilderAPI_MakeWire,
    )
    from OCP.collections import HArray1_gp_Pnt
    from OCP.GeomAPI import GeomAPI_Interpolate
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pln, gp_Pnt

    digits = str(ctx.params.get("naca") or "0012").strip()
    if len(digits) != 4 or not digits.isdigit() or digits.endswith("00"):
        raise OperationInvalid(
            f"{digits!r} is not a NACA four-digit section: write it as 0012 or 2412",
            details={"parameter": "naca"},
        )
    chord = sc.positive(ctx, "chord", 0.1, "the chord")
    raised = sc.number(ctx, "attack", 0.0)
    u, v, w = sc.PLANES[plane]
    cos, sin = math.cos(raised), math.sin(raised)

    def world(p: Point) -> Any:  # Any: gp_Pnt
        x, y = (p[0] - 0.25) * chord, p[1] * chord
        a, b = shift + x * cos + y * sin, y * cos - x * sin
        return gp_Pnt(*(origin[k] + u[k] * a + v[k] * b for k in range(3)))

    wire = BRepBuilderAPI_MakeWire()
    for side in (1, -1):
        points = naca_side(digits, side)
        row = HArray1_gp_Pnt(1, len(points))
        for index, p in enumerate(points, start=1):
            row.SetValue(index, world(p))
        curve = GeomAPI_Interpolate(row, False, 1e-7)
        curve.Perform()
        if not curve.IsDone():
            raise OperationInvalid("this airfoil could not be drawn", details={"naca": digits})
        wire.Add(BRepBuilderAPI_MakeEdge(curve.Curve()).Edge())
    if not wire.IsDone():
        raise OperationInvalid("this airfoil does not close", details={"naca": digits})
    surface = gp_Pln(gp_Ax3(gp_Pnt(*origin), gp_Dir(*w), gp_Dir(*u)))
    return _mended(BRepBuilderAPI_MakeFace(surface, wire.Wire(), True).Face())


def naca_side(digits: str, side: int, count: int = 41) -> list[Point]:
    """Points of one side from the nose to the tail, on a chord of 1; ``side`` 1 is the upper."""
    camber, place, thick = int(digits[0]) / 100, int(digits[1]) / 10, int(digits[2:]) / 100
    out: list[Point] = []
    for i in range(count):
        x = (1 - math.cos(math.pi * i / (count - 1))) / 2
        half = (
            5
            * thick
            * (0.2969 * math.sqrt(x) - 0.1260 * x - 0.3516 * x**2 + 0.2843 * x**3 - 0.1036 * x**4)
        )
        if camber == 0.0 or place == 0.0:
            mid, slope = 0.0, 0.0
        elif x < place:
            mid = camber / place**2 * (2 * place * x - x**2)
            slope = 2 * camber / place**2 * (place - x)
        else:
            mid = camber / (1 - place) ** 2 * (1 - 2 * place + 2 * place * x - x**2)
            slope = 2 * camber / (1 - place) ** 2 * (place - x)
        lean = math.atan(slope)
        out.append((x - side * half * math.sin(lean), mid + side * half * math.cos(lean)))
    out[0], out[-1] = (0.0, 0.0), (1.0, 0.0)  # both sides meet there exactly
    return out


def _against(hole: Any, face: Any, surface: Any) -> Any:  # Any: OCP wire, face, plane; wire out
    """``hole`` running the other way round from an outer wire: a face's own edge and its holes
    must turn in opposite directions, or the hole is read as material."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.TopAbs import TopAbs_Orientation
    from OCP.TopoDS import TopoDS

    alone = BRepBuilderAPI_MakeFace(surface, hole, True).Face()
    turned = alone.Orientation() == TopAbs_Orientation.TopAbs_REVERSED
    outer_turned = face.Orientation() == TopAbs_Orientation.TopAbs_REVERSED
    return hole if turned != outer_turned else TopoDS.Wire(hole.Reversed())


def _mended(face: Any) -> Any:  # Any: TopoDS_Face
    """The face with its loops oriented (``ShapeFix_Face``): the drawing's own direction is free."""
    from OCP.ShapeFix import ShapeFix_Face

    fix = ShapeFix_Face(face)
    fix.FixOrientation()
    return fix.Face()


def _chains(curves: list[Any], p2: Any) -> list[list[int]]:  # Any: profile2d.Curve, the module
    """The curves of each loop in order, as indices: the walk of ``profile2d.loops_of``, which has
    already refused what does not close."""
    out = [[i] for i, c in enumerate(curves) if c.closed]
    ends: dict[tuple[int, int], list[int]] = {}
    for i, c in enumerate(curves):
        if not c.closed:
            for p in (c.points[0], c.points[-1]):
                ends.setdefault(p2._key(p), []).append(i)
    used: set[int] = set()
    for start, curve in enumerate(curves):
        if curve.closed or start in used:
            continue
        chain, at, here = [], start, p2._key(curve.points[0])
        while at not in used:
            used.add(at)
            chain.append(at)
            first, last = p2._key(curves[at].points[0]), p2._key(curves[at].points[-1])
            here = last if here == first else first
            pair = ends[here]
            at = pair[1] if pair[0] == at else pair[0]
        out.append(chain)
    return out


def _outline(curves: list[Any]) -> list[Point]:  # Any: profile2d.Curve
    """The loop as points, for telling which loop lies in which."""
    points: list[Point] = []
    for curve in curves:
        own = list(curve.points)
        if points and math.dist(points[-1], own[0]) > math.dist(points[-1], own[-1]):
            own.reverse()
        elif not points and len(curves) > 1:
            following = curves[1].points
            near = min(math.dist(own[0], following[0]), math.dist(own[0], following[-1]))
            far = min(math.dist(own[-1], following[0]), math.dist(own[-1], following[-1]))
            if near < far:
                own.reverse()
        points.extend(own if not points else own[1:])
    return points[:-1] if len(points) > 1 and math.dist(points[0], points[-1]) < 1e-9 else points


def _edges(entity: dict[str, Any], world: Any, normal: sc.Vec) -> list[Any]:  # Any: OCP
    """The exact edges of one entity (metres in, mm out)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.collections import Array1_gp_Pnt
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.Geom import Geom_BezierCurve
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir

    def at(p: Sequence[float]) -> Any:  # Any: gp_Pnt
        return world((float(p[0]) * MM_PER_M, float(p[1]) * MM_PER_M))

    kind = entity["kind"]
    if kind == "line":
        return [BRepBuilderAPI_MakeEdge(at(entity["a"]), at(entity["b"])).Edge()]
    if kind == "arc":
        arc = GC_MakeArcOfCircle(at(entity["a"]), at(entity["m"]), at(entity["b"]))
        return [BRepBuilderAPI_MakeEdge(arc.Value()).Edge()]
    if kind == "circle":
        ring = gp_Circ(gp_Ax2(at(entity["c"]), gp_Dir(*normal)), float(entity["r"]) * MM_PER_M)
        return [BRepBuilderAPI_MakeEdge(ring).Edge()]
    # The uniform Catmull-Rom curve the implicit modeller draws, span by span as its cubic Bezier.
    points = [(float(p[0]), float(p[1])) for p in entity["points"]]
    padded = [points[0], *points, points[-1]]
    edges = []
    for i in range(1, len(padded) - 2):
        p0, p1, p2, p3 = padded[i - 1 : i + 3]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        poles = Array1_gp_Pnt(1, 4)
        for k, p in enumerate((p1, c1, c2, p2), start=1):
            poles.SetValue(k, at(p))
        edges.append(BRepBuilderAPI_MakeEdge(Geom_BezierCurve(poles)).Edge())
    return edges


# ------------------------------------------------------------------ the named profiles
def _named(  # noqa: PLR0911 - one return per profile
    ctx: OpContext, shift: float
) -> list[dict[str, Any]]:  # Any: JSON entities
    """A named profile as entities in metres, centred on the plane's origin and moved by ``shift``
    along u (mm)."""
    kind = str(ctx.params.get("profile") or "rectangle")
    du = shift / MM_PER_M

    def size(name: str, default: float, what: str) -> float:
        return sc.positive(ctx, name, default, what) / MM_PER_M

    def loop(points: list[Point]) -> list[dict[str, Any]]:  # Any: JSON
        ring = [(p[0] + du, p[1]) for p in points]
        return [
            {"kind": "line", "a": list(a), "b": list(b)}
            for a, b in itertools.pairwise([*ring, ring[0]])
        ]

    if kind == "circle":
        return [{"kind": "circle", "c": [du, 0.0], "r": size("radius", 0.005, "the radius")}]
    if kind == "polygon":
        r = size("radius", 0.005, "the radius")
        n = round(sc.number(ctx, "sides", 6))
        if not 3 <= n <= 64:
            raise OperationInvalid("a polygon has 3 to 64 sides", details={"sides": n})
        first = -math.pi / 2 + math.pi / n  # a flat side at the bottom, as the implicit one
        angles = [first + 2 * math.pi * k / n for k in range(n)]
        return loop([(r * math.cos(a), r * math.sin(a)) for a in angles])
    if kind == "slot":
        r = size("radius", 0.005, "the radius")
        h = max(sc.number(ctx, "slot_length", 0.01), 0.0) / 2
        if h <= 0.0:
            return [{"kind": "circle", "c": [du, 0.0], "r": r}]
        return _rounded(h + r, r, r, du)
    w = size("width", 0.01, "the width") / 2
    h = size("height", 0.01, "the height") / 2
    if kind == "rectangle":
        return loop([(-w, -h), (w, -h), (w, h), (-w, h)])
    if kind == "rounded_rectangle":
        r = min(max(sc.number(ctx, "corner_radius", 0.0), 0.0), w, h)
        if r < 1e-9:
            return loop([(-w, -h), (w, -h), (w, h), (-w, h)])
        return _rounded(w, h, r, du)
    raise OperationInvalid(f"unknown profile {kind!r}", details={"profile": kind})


def _rounded(w: float, h: float, r: float, du: float) -> list[dict[str, Any]]:  # Any: JSON
    """A rectangle of half sizes ``w`` and ``h`` with corners of radius ``r``; its straight sides
    drop out where the corners meet (a slot has two)."""
    out: list[dict[str, Any]] = []  # Any: JSON
    s = r * math.sqrt(0.5)
    corners = [
        (w - r, -(h - r), 1, -1),
        (w - r, h - r, 1, 1),
        (-(w - r), h - r, -1, 1),
        (-(w - r), -(h - r), -1, -1),
    ]
    arcs = []
    for k, (cu, cv, su, sv) in enumerate(corners):
        side, end = (cu + su * r, cv), (cu, cv + sv * r)
        a, b = (end, side) if k % 2 == 0 else (side, end)
        arcs.append((a, (cu + su * s, cv + sv * s), b))
    for k, (a, m, b) in enumerate(arcs):
        out.append(
            {"kind": "arc", "a": [a[0] + du, a[1]], "m": [m[0] + du, m[1]], "b": [b[0] + du, b[1]]}
        )
        nxt = arcs[(k + 1) % 4][0]
        if math.dist(b, nxt) > 1e-9:
            out.append({"kind": "line", "a": [b[0] + du, b[1]], "b": [nxt[0] + du, nxt[1]]})
    return out
