"""What the solid-modelling operations share (ADR-0065): reading their parameters, the frame of a
plane, the history of a feature and the checks on what came out.

The features themselves are one module each: ``solid_sketch``, ``pipe``, ``transition``,
``edge_blend``, ``hollow``, ``push_pull``, ``hole``, ``split_solid`` and ``pattern_solid``. All
work on exact B-reps in millimetres, so what they make exports to STEP as it was modelled.

Import rule: OCP inside the functions, as everywhere in the package.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from stokes.geometry.errors import OperationFailed, OperationInvalid
from stokes.geometry.operations import repair_common as rm
from stokes.geometry.operations.base import MM_PER_M, OpContext, OpOutput, OpResult

Vec = tuple[float, float, float]
AXES: dict[str, Vec] = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}
PLANES: dict[str, tuple[Vec, Vec, Vec]] = {
    "xy": (AXES["x"], AXES["y"], AXES["z"]),
    "yz": (AXES["y"], AXES["z"], AXES["x"]),
    "zx": (AXES["z"], AXES["x"], AXES["y"]),
}
"""Each sketch plane's u, v and normal, as the implicit sketches have them (ADR-0035)."""
TOLERANCE = 1e-3
"""Millimetres: the tolerance the offsets are built to."""


# ------------------------------------------------------------------ parameters
def three(ctx: OpContext, name: str, default: Vec = (0.0, 0.0, 0.0)) -> Vec:
    """Three SI lengths in mm."""
    raw = ctx.params.get(name)
    if raw is None:
        return default
    if not isinstance(raw, list | tuple) or len(raw) != 3:
        raise OperationInvalid(f"{name} must be three lengths", details={"parameter": name})
    a, b, c = (ctx.mm(rm.number(v, name)) for v in raw)
    return a, b, c


def positive(ctx: OpContext, name: str, default: float, what: str) -> float:
    """A length in mm that must be above zero; ``what`` names it in the refusal."""
    value = rm.length(ctx, name, default)
    if not value > 0.0:
        raise OperationInvalid(f"{what} must be positive", details={"parameter": name})
    return value


def number(ctx: OpContext, name: str, default: float) -> float:
    raw = ctx.params.get(name)
    return default if raw is None else rm.number(raw, name)


def choice(ctx: OpContext, name: str, known: Sequence[str]) -> str:
    value = str(ctx.params.get(name) or known[0])
    if value not in known:
        raise OperationInvalid(
            f"{name} must be one of {', '.join(known)}; got {value!r}", details={"parameter": name}
        )
    return value


def direction(text: str) -> Vec:
    """``x``, ``+x`` or ``-x`` as a unit vector."""
    axis = AXES.get(text.lstrip("+-"))
    if axis is None:
        raise OperationInvalid(f"unknown direction {text!r}", details={"direction": text})
    sign = -1.0 if text.startswith("-") else 1.0
    return axis[0] * sign, axis[1] * sign, axis[2] * sign


def members(ctx: OpContext, name: str) -> list[dict[str, Any]]:  # Any: JSON
    """A parameter in the stored form of a tag: ``[{"part", "faces"|"edges": [...]}]``."""
    raw = ctx.params.get(name)
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise OperationInvalid(f"{name} must be a list of members", details={"parameter": name})
    return [m for m in raw if isinstance(m, dict)]


def one_body(ctx: OpContext, what: str) -> Any:  # Any: OpInput
    """The one input a feature changes."""
    if len(ctx.inputs) != 1:
        raise OperationInvalid(
            f"{what} works on one body; it was given {len(ctx.inputs)}",
            details={"inputs": len(ctx.inputs)},
        )
    return ctx.inputs[0]


# ------------------------------------------------------------------ geometry
def add(p: Vec, d: Vec, t: float) -> Vec:
    return p[0] + d[0] * t, p[1] + d[1] * t, p[2] + d[2] * t


def cross(a: Vec, b: Vec) -> Vec:
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def unit(v: Vec) -> Vec:
    length = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
    if length <= 0.0:
        raise OperationInvalid("a direction has no length")
    return v[0] / length, v[1] / length, v[2] / length


def across(normal: Vec) -> tuple[Vec, Vec]:
    """Two unit vectors that make a right-handed frame with ``normal``, u along a world axis when
    the normal is one, so a rectangle's width and height lie where a person expects them."""
    u, v, _ = next(
        (
            p
            for p in PLANES.values()
            if abs(sum(a * b for a, b in zip(p[2], normal, strict=True))) > 0.999
        ),
        (None, None, None),
    )
    if u is not None and v is not None:
        return u, unit(cross(normal, u))
    seed = AXES["z"] if abs(normal[2]) < 0.9 else AXES["x"]
    first = unit(cross(seed, normal))
    return first, unit(cross(normal, first))


def planar(face: Any) -> tuple[Vec, Vec] | None:  # Any: TopoDS_Face
    """A flat face's centre and OUTWARD normal in mm, or None when the face is curved."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp
    from OCP.GeomAbs import GeomAbs_SurfaceType
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_Orientation

    surface = BRepAdaptor_Surface(face)
    if surface.GetType() != GeomAbs_SurfaceType.GeomAbs_Plane:
        return None
    d = surface.Plane().Axis().Direction()
    # A plane whose frame is left-handed points its own axis the other way round.
    sign = 1.0 if surface.Plane().Direct() else -1.0
    if face.Orientation() == TopAbs_Orientation.TopAbs_REVERSED:
        sign = -sign
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    c = props.CentreOfMass()
    return (c.X(), c.Y(), c.Z()), (d.X() * sign, d.Y() * sign, d.Z() * sign)


def listed(shapes: Sequence[Any]) -> Any:  # Any: OCP shapes in, List_TopoDS_Shape out
    import OCP.collections as occ

    out = occ.List_TopoDS_Shape()
    for shape in shapes:
        out.Append(shape)
    return out


def boolean(op: str, base: Any, tools: Sequence[Any]) -> tuple[Any, Any]:  # Any: OCP
    """``base`` joined with (``fuse``), cut by (``cut``) or kept inside (``common``) ``tools``, with
    the faces on one surface merged: the shape and its history. A patch marked on a flat face of
    ``base`` stays one: it lies on the surface around it on purpose."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse

    from stokes.geometry.operations import unify

    kinds = {"fuse": BRepAlgoAPI_Fuse, "cut": BRepAlgoAPI_Cut, "common": BRepAlgoAPI_Common}
    algo: Any = kinds[op]()  # Any: OCP BRepAlgoAPI_BooleanOperation
    algo.SetArguments(listed([base]))
    algo.SetTools(listed(tools))
    algo.SetRunParallel(False)
    algo.SetToFillHistory(True)
    algo.Build()
    if not algo.IsDone():
        raise OperationFailed(f"OCCT could not {op} the feature with the body")
    history = algo.History()
    keep = [new for face in patches(base) for new in now(history, face)]
    shape, merged = unify.merge(algo.Shape(), 1e-3, unify.DEFAULT_ANGULAR_TOLERANCE, keep)
    history.Merge(merged)
    return shape, history


def now(history: Any, shape: Any) -> list[Any]:  # Any: BRepTools_History and OCP shapes
    """What a face became: itself when nothing touched it, nothing when it went."""
    if history.IsRemoved(shape):
        return []
    return list(history.Modified(shape)) or [shape]


def patches(shape: Any) -> list[Any]:  # Any: OCP shape in, TopoDS_Face out
    """The flat faces that lie in one plane with a face they share an edge with: what ``imprint``
    leaves. All but the largest of each such set, which is the surface they were marked on."""
    from stokes.geometry.operations.faces import face_list, subshape_list

    flat: dict[tuple[float, ...], list[tuple[float, Any, set[int]]]] = {}
    for face in face_list(shape):
        found = planar(face)
        if found is None:
            continue
        centre, normal = found
        level = sum(a * b for a, b in zip(centre, normal, strict=True))
        key = (*(round(k, 5) for k in normal), round(level, 3))
        edges = {hash(e) for e in subshape_list(face, "edge")}
        flat.setdefault(key, []).append((area_of(face), face, edges))
    out = []
    for group in flat.values():
        for area, face, edges in group:
            touching = [a for a, other, theirs in group if other is not face and edges & theirs]
            if touching and max(touching) >= area:
                out.append(face)
    return out


def area_of(face: Any) -> float:  # Any: TopoDS_Face
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    return float(props.Mass())


def history_of(before: Any, maker: Any) -> Any:  # Any: OCP shape and BRepBuilderAPI maker
    """What a feature maker (a fillet, an offset) did to each face, edge and vertex of ``before``,
    as the history the session carries tags with."""
    from OCP.BRepTools import BRepTools_History

    from stokes.geometry.operations.faces import subshape_list

    history = BRepTools_History()
    for kind in ("face", "edge", "vertex"):
        for item in subshape_list(before, kind):
            if maker.IsDeleted(item):
                history.Remove(item)
                continue
            for after in maker.Modified(item):
                if after.ShapeType() == item.ShapeType():
                    history.AddModified(item, after)
    return history


# ------------------------------------------------------------------ where a feature is
def handle(at: Vec, along: Vec) -> dict[str, list[float]]:
    """Where the window puts the arrow that changes the feature's size, and which way it points: a
    point in metres and a unit vector (the operation's report, ``handle``)."""
    return {"at": [k / MM_PER_M for k in at], "along": list(unit(along))}


def middle_of(face: Any) -> tuple[Vec, Vec]:  # Any: TopoDS_Face
    """A point on the face, its middle, and the way out of the body there."""
    flat = planar(face)
    if flat is not None:
        return flat
    from OCP.BRepTools import BRepTools

    low_u, high_u, low_v, high_v = BRepTools.UVBounds_s(face)
    return _out(face, (low_u + high_u) / 2, (low_v + high_v) / 2)


def middle_of_edge(shape: Any, edge: Any) -> tuple[Vec, Vec]:  # Any: OCP shape and edge
    """The middle of an edge, and the way between the two faces it joins."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf

    from stokes.geometry.operations.faces import face_list, subshape_list

    curve = BRepAdaptor_Curve(edge)
    p = curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2)
    at = (p.X(), p.Y(), p.Z())
    total = (0.0, 0.0, 0.0)
    for face in face_list(shape):
        if not any(e.IsSame(edge) for e in subshape_list(face, "edge")):
            continue
        near = GeomAPI_ProjectPointOnSurf(p, BRep_Tool.Surface_s(face))
        if near.NbPoints():
            _, way = _out(face, *near.LowerDistanceParameters())
            total = add(total, way, 1.0)
    return at, total if math.hypot(*total) > 1e-6 else (0.0, 0.0, 1.0)


def _out(face: Any, u: float, v: float) -> tuple[Vec, Vec]:  # Any: TopoDS_Face
    """The point at ``u, v`` of the face's surface and the outward unit normal there."""
    from OCP.BRep import BRep_Tool
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TopAbs import TopAbs_Orientation

    p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
    BRep_Tool.Surface_s(face).D1(u, v, p, du, dv)
    way = cross((du.X(), du.Y(), du.Z()), (dv.X(), dv.Y(), dv.Z()))
    if math.hypot(*way) < 1e-12:
        way = (0.0, 0.0, 1.0)  # a pole: any way is as good
    sign = -1.0 if face.Orientation() == TopAbs_Orientation.TopAbs_REVERSED else 1.0
    x, y, z = unit(way)
    return (p.X(), p.Y(), p.Z()), (x * sign, y * sign, z * sign)


# ------------------------------------------------------------------ results
def finish(
    ctx: OpContext,
    name: str,
    shape: Any,  # Any: OCP TopoDS_Shape
    history: Any | None,  # Any: BRepTools_History
    report: dict[str, Any],  # Any: JSON
    what: str,
) -> OpResult:
    """One output, checked. A result with no volume or no faces is a failure in words, never a
    body the user finds out about later."""
    after = ctx.check(shape)
    if not after["faces"] or not after["solids"]:
        raise OperationFailed(f"{what} left no solid body", details={"check_after": after})
    warnings = (
        [] if after["valid"] else [f"{what} gave a body with faults: check it before meshing"]
    )
    ctx.progress("solid", 1.0, f"{what}: done")
    return OpResult(
        [OpOutput(name, shape, history, report={"check_after": after})],
        report={**report, "check_after": after},
        warnings=warnings,
    )
