"""The ``pattern_solid`` operation: copies of a solid along an axis (``linear``), about one
(``polar``) or in rows along two (``grid``), every other row moved by half a pitch when it is
``staggered``: a tube bank, a field of pin fins.

``merge`` makes one body of them, for copies that touch; otherwise every copy is a body of its own,
and the first is the original in its place, with its tags.
"""

from __future__ import annotations

import math
from typing import Any

from stokes.geometry.errors import OperationInvalid
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations import transform as move
from stokes.geometry.operations.base import OpContext, OpOutput, OpResult

KINDS = ("linear", "polar", "grid")
MOST = 200
"""Copies at most: each is a body in the tree, or a boolean."""


def run(ctx: OpContext) -> OpResult:
    """Copy the one input."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform

    body = sc.one_body(ctx, "a pattern")
    kind = sc.choice(ctx, "kind", KINDS)
    count = round(sc.number(ctx, "count", 3))
    if not 2 <= count <= MOST:
        raise OperationInvalid(f"a pattern has 2 to {MOST} copies", details={"parameter": "count"})
    if kind == "grid":
        rows = round(sc.number(ctx, "rows", 3))
        if rows < 1 or count * rows > MOST:
            raise OperationInvalid(
                f"a grid has 1 row or more and at most {MOST} copies; this one has {count * rows}",
                details={"parameter": "rows"},
            )
        count *= rows
    before = ctx.check(body.shape)
    shapes: list[Any] = []  # Any: OCP TopoDS_Shape
    for index, trsf in enumerate(_moves(ctx, kind, count)):
        ctx.progress("solid", index / count * 0.6, f"copy {index + 1} of {count}")
        shapes.append(BRepBuilderAPI_Transform(body.shape, trsf, True).Shape())
    history = move.copy_history(body.shape, shapes[0])
    report = {"kind": kind, "count": count, "check_before": [before]}
    if bool(ctx.params.get("merge", False)):
        shape, joined = sc.boolean("fuse", shapes[0], shapes[1:])
        history.Merge(joined)
        return sc.finish(ctx, body.name, shape, history, report, "the pattern")
    outputs = [
        OpOutput(
            body.name if i == 0 else f"{body.name}_{i + 1}",
            shape,
            history if i == 0 else None,
            report={"check_after": ctx.check(shape)},
        )
        for i, shape in enumerate(shapes)
    ]
    ctx.progress("solid", 1.0, f"{count} bodies")
    return OpResult(outputs, report=report)


def _moves(ctx: OpContext, kind: str, count: int) -> list[Any]:  # Any: gp_Trsf
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec

    axis = sc.AXES[sc.choice(ctx, "axis", tuple(sc.AXES))]
    out = []
    if kind == "grid":
        return _grid(ctx, axis, count)
    if kind == "linear":
        pitch = ctx.mm(sc.number(ctx, "pitch", 0.02))
        if pitch == 0.0:
            raise OperationInvalid("the pitch is zero", details={"parameter": "pitch"})
        for i in range(count):
            trsf = gp_Trsf()
            trsf.SetTranslation(gp_Vec(*(pitch * i * k for k in axis)))
            out.append(trsf)
        return out
    angle = sc.number(ctx, "angle", 2 * math.pi)
    if angle == 0.0:
        raise OperationInvalid("the angle is zero", details={"parameter": "angle"})
    # A full turn spaces the copies evenly round it; a part of one puts the last copy at its end.
    full = abs(abs(angle) - 2 * math.pi) < 1e-9
    step = angle / (count if full else count - 1)
    line = gp_Ax1(gp_Pnt(*sc.three(ctx, "centre")), gp_Dir(*axis))
    for i in range(count):
        trsf = gp_Trsf()
        trsf.SetRotation(line, step * i)
        out.append(trsf)
    return out


def _grid(ctx: OpContext, axis: sc.Vec, count: int) -> list[Any]:  # Any: gp_Trsf
    """Rows of copies along ``axis``, one row after another along ``row_axis``."""
    from OCP.gp import gp_Trsf, gp_Vec

    rows = round(sc.number(ctx, "rows", 3))
    second = sc.AXES[sc.choice(ctx, "row_axis", ("y", "x", "z"))]
    if second == axis:
        raise OperationInvalid(
            "the rows run along the copies: choose another axis for them",
            details={"parameter": "row_axis"},
        )
    pitch = ctx.mm(sc.number(ctx, "pitch", 0.02))
    apart = ctx.mm(sc.number(ctx, "row_pitch", 0.02))
    if pitch == 0.0 or apart == 0.0:
        raise OperationInvalid("a pitch is zero", details={"parameter": "pitch"})
    stagger = bool(ctx.params.get("staggered", False))
    out = []
    for row in range(rows):
        shift = pitch / 2 if stagger and row % 2 else 0.0
        for i in range(count // rows):
            step = pitch * i + shift
            trsf = gp_Trsf()
            trsf.SetTranslation(
                gp_Vec(*(step * a + apart * row * b for a, b in zip(axis, second, strict=True)))
            )
            out.append(trsf)
    return out
