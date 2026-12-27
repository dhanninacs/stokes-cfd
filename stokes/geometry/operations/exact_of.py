"""An implicit body as an exact solid (ADR-0065): the same operations, on OCCT instead of a field.

An implicit part is a recipe (:func:`stokes.geometry.opplan.implicit_recipe`): the operation that
made it, its sizes, and the recipes of what it was made from. Everything in it that a B-rep can be
is built again here: the shapes, sketches, moves, sharp booleans, splits, patterns, offsets and
shells. So a fillet, a hole or an export to STEP works on a body made with the implicit tools, with
exact surfaces and not the triangles it is shown with.

What has no exact form is refused by name: a lattice, whose surface no B-rep can hold, and a blended
boolean, whose seams are a field's (a fillet on the sharp one is its solid counterpart).

Import rule: OCP inside the functions, as everywhere in the package.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from stokes.geometry.errors import OperationFailed, OperationInvalid
from stokes.geometry.operations import repair_common as rm
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations.base import OpContext, OpInput

MAX_DEPTH = 64
"""Chained operations a recipe may hold, as the implicit builders allow."""


def solid_of(recipe: Any, depth: int = 0) -> Any:  # Any: JSON recipe in, OCP TopoDS_Shape (mm) out
    """The exact solid a recipe describes; :class:`OperationInvalid` says what has none."""
    if depth > MAX_DEPTH:
        raise OperationInvalid(f"a body is built from more than {MAX_DEPTH} chained operations")
    if not isinstance(recipe, dict) or not isinstance(recipe.get("params"), dict):
        raise OperationInvalid("an implicit recipe has no parameters")
    kind = str(recipe.get("type"))
    build = _BUILDERS.get(kind)
    if build is None:
        raise OperationInvalid(
            f"{_NO_SOLID.get(kind, 'this body')} has no exact solid: use the implicit tools on it",
            details={"type": kind},
        )
    inputs = [solid_of(r, depth + 1) for r in recipe.get("inputs") or []]
    tools = [solid_of(r, depth + 1) for r in recipe.get("tools") or []]
    shapes = build(OpContext(recipe["params"], [OpInput("", "body", s) for s in inputs]), tools)
    index = recipe.get("output", 0)
    if not isinstance(index, int) or not 0 <= index < len(shapes):
        raise OperationInvalid("an implicit recipe names an output its operation does not have")
    return shapes[index]


_NO_SOLID = {"implicit_lattice": "a lattice"}


# ------------------------------------------------------------------ the operations
def _primitive(  # noqa: PLR0911 - one return per kind
    ctx: OpContext, _tools: list[Any]
) -> list[Any]:  # Any: OCP shapes
    from OCP.BRepPrimAPI import (
        BRepPrimAPI_MakeBox,
        BRepPrimAPI_MakeCone,
        BRepPrimAPI_MakeCylinder,
        BRepPrimAPI_MakeSphere,
        BRepPrimAPI_MakeTorus,
    )
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    kind = str(ctx.params.get("kind") or "box")
    at = sc.three(ctx, "position")
    axis = sc.AXES[sc.choice(ctx, "axis", ("z", "x", "y"))]
    radius = ctx.mm(sc.number(ctx, "radius", 0.005))
    length = ctx.mm(sc.number(ctx, "length", 0.01))

    def frame(back: float) -> Any:  # Any: gp_Ax2 whose origin is ``back`` behind the centre
        return gp_Ax2(gp_Pnt(*sc.add(at, axis, -back)), gp_Dir(*axis))

    def block(centre: sc.Vec, size: sc.Vec) -> Any:  # Any: TopoDS_Shape
        low = tuple(c - s / 2 for c, s in zip(centre, size, strict=True))
        return BRepPrimAPI_MakeBox(gp_Pnt(*low), *size).Shape()

    size = sc.three(ctx, "size", (10.0, 10.0, 10.0))
    if kind == "box":
        return [block(at, size)]
    if kind == "rounded_box":
        corner = ctx.mm(sc.number(ctx, "corner_radius", 0.001))
        return [_rounded(block(at, size), min(corner, *(s / 2 * 0.999 for s in size)))]
    if kind == "cylinder":
        return [BRepPrimAPI_MakeCylinder(frame(length / 2), radius, length).Shape()]
    if kind == "cone":
        top = ctx.mm(sc.number(ctx, "top_radius", 0.0))
        if abs(top - radius) < 1e-9:
            return [BRepPrimAPI_MakeCylinder(frame(length / 2), radius, length).Shape()]
        return [BRepPrimAPI_MakeCone(frame(length / 2), radius, top, length).Shape()]
    if kind == "sphere":
        return [BRepPrimAPI_MakeSphere(gp_Pnt(*at), radius).Shape()]
    if kind == "torus":
        tube = ctx.mm(sc.number(ctx, "tube_radius", 0.002))
        return [BRepPrimAPI_MakeTorus(frame(0.0), radius, tube).Shape()]
    if kind == "capsule":
        ends = [
            BRepPrimAPI_MakeSphere(gp_Pnt(*sc.add(at, axis, s * length / 2)), radius).Shape()
            for s in (-1, 1)
        ]
        if length <= 0.0:
            return ends[:1]
        body = BRepPrimAPI_MakeCylinder(frame(length / 2), radius, length).Shape()
        return [sc.boolean("fuse", body, ends)[0]]
    if kind == "half_space":
        normal = sc.direction(str(ctx.params.get("normal") or "+z"))
        across = abs(sum(s * n for s, n in zip(size, normal, strict=True)))
        return [block(sc.add(at, normal, -across / 2), size)]
    raise OperationInvalid(f"unknown shape {kind!r}", details={"kind": kind})


def _rounded(shape: Any, radius: float) -> Any:  # Any: TopoDS_Shape
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.TopoDS import TopoDS

    if radius <= 1e-6:
        return shape
    maker = BRepFilletAPI_MakeFillet(shape)
    for edge in rm.subshapes(shape, "EDGE"):
        maker.Add(radius, TopoDS.Edge(edge))
    maker.Build()
    if not maker.IsDone():
        raise OperationFailed("OCCT could not round this box")
    return maker.Shape()


def _runs(module: str, **fixed: Any) -> Callable[[OpContext, list[Any]], list[Any]]:  # Any: JSON
    """The solid operation of the same meaning, run on the same parameters."""

    def build(ctx: OpContext, _tools: list[Any]) -> list[Any]:  # Any: OCP shapes
        from stokes.geometry import operations

        own = OpContext({**ctx.params, **fixed}, ctx.inputs)
        return [output.shape for output in operations.load(module)(own).outputs]

    return build


def _boolean(ctx: OpContext, tools: list[Any]) -> list[Any]:  # Any: OCP shapes
    if sc.number(ctx, "blend_radius", 0.0) > 0.0:
        raise OperationInvalid(
            "a blended boolean has no exact solid: set its blend to 0 and use Fillet on the seam",
            details={"parameter": "blend_radius"},
        )
    op = str(ctx.params.get("op") or "union")
    first, *rest = [item.shape for item in ctx.inputs]
    others = [*rest, *tools]
    if not others:
        return [first]
    if op == "union":
        return [sc.boolean("fuse", first, others)[0]]
    if op == "difference":
        base = sc.boolean("fuse", first, rest)[0] if rest else first
        return [sc.boolean("cut", base, tools)[0]]
    shape = first
    for other in others:
        shape = sc.boolean("common", shape, [other])[0]
    return [shape]


def _offset(ctx: OpContext, _tools: list[Any]) -> list[Any]:  # Any: OCP shapes
    """Grown or shrunk by a distance, corners round as the field makes them, or a closed shell."""
    distance = sc.number(ctx, "distance", 0.001)
    if str(ctx.params.get("kind") or "offset") == "shell":
        return _runs("hollow", thickness=distance, faces=[], where=[])(ctx, [])
    from OCP.BRepOffset import BRepOffset_Mode
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape
    from OCP.GeomAbs import GeomAbs_JoinType

    from stokes.geometry.operations.push_pull import _solid

    maker = BRepOffsetAPI_MakeOffsetShape()
    maker.PerformByJoin(
        ctx.inputs[0].shape,
        ctx.mm(distance),
        sc.TOLERANCE,
        BRepOffset_Mode.BRepOffset_Skin,
        False,
        False,
        GeomAbs_JoinType.GeomAbs_Arc if distance > 0 else GeomAbs_JoinType.GeomAbs_Intersection,
    )
    if not maker.IsDone():
        raise OperationFailed("OCCT could not offset this body as an exact solid")
    return [_solid(maker.Shape())]


def _same(ctx: OpContext, _tools: list[Any]) -> list[Any]:  # Any: OCP shapes
    return [ctx.inputs[0].shape]


_BUILDERS: dict[str, Callable[[OpContext, list[Any]], list[Any]]] = {
    "implicit_primitive": _primitive,
    "implicit_sketch": _runs("solid_sketch", combine="new"),
    "implicit_transform": _runs("transform", copy=False),
    "implicit_boolean": _boolean,
    "implicit_split": _runs("split_solid", keep="both"),
    "implicit_offset": _offset,
    "implicit_pattern": _runs("pattern_solid", merge=True),
    "implicit_convert": _same,
    "implicit_pipe": _runs("pipe"),
    "implicit_coil": _runs("coil"),
    "implicit_transition": _runs("transition"),
}
