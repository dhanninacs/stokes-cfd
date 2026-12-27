"""The ``hole`` operation: a drilled, counterbored or countersunk hole in a flat face.

It goes in at right angles to the picked face, at its centre or moved from there by ``offset``
along the face, to a depth or through everything behind it.
"""

from __future__ import annotations

import math
from typing import Any

from stokes.geometry.errors import OperationInvalid
from stokes.geometry.operations import repair_common as rm
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations.base import MM_PER_M, OpContext, OpResult
from stokes.geometry.operations.pick_facts import picked

KINDS = ("simple", "counterbore", "countersink")
CLEAR = 1.0
"""Millimetres the drill starts above the face, so the cut leaves no skin on it."""


def run(ctx: OpContext) -> OpResult:
    """Drill the one input at the picked face."""
    body = sc.one_body(ctx, "a hole")
    kind = sc.choice(ctx, "kind", KINDS)
    found: dict[str, Any] = {}  # Any: JSON
    at, normal = _place(ctx, found)
    into = (-normal[0], -normal[1], -normal[2])
    radius = sc.positive(ctx, "diameter", 0.005, "the diameter") / 2
    through = bool(ctx.params.get("through", True))
    depth = (
        rm.diagonal(body.shape) * 1.01 if through else sc.positive(ctx, "depth", 0.01, "the depth")
    )
    ctx.progress("solid", 0.3, "drilling")
    tools = [_cylinder(sc.add(at, normal, CLEAR), into, radius, depth + CLEAR)]
    if kind != "simple":
        head = sc.positive(ctx, "head_diameter", 0.01, "the head diameter") / 2
        if head <= radius:
            raise OperationInvalid(
                "the head must be wider than the hole", details={"parameter": "head_diameter"}
            )
        tools.append(_head(ctx, kind, at, normal, radius, head))
    before = ctx.check(body.shape)
    shape, history = sc.boolean("cut", body.shape, tools)
    if ctx.check(shape)["volume"] >= before["volume"] * (1 - 1e-12):
        raise OperationInvalid(
            "the hole misses the body: check its offset from the face's centre",
            details={"parameter": "offset"},
        )
    report = {
        **found,
        "kind": kind,
        "through": through,
        "at": [v / MM_PER_M for v in at],
        "handle": sc.handle(at, normal),
        "check_before": [before],
    }
    return sc.finish(ctx, body.name, shape, history, report, "the hole")


def _place(ctx: OpContext, found: dict[str, Any]) -> tuple[sc.Vec, sc.Vec]:  # Any: JSON
    """Where the hole starts (mm, on the picked face) and the face's outward normal."""
    faces = picked(ctx, "faces", found)
    if len(faces) != 1:
        raise OperationInvalid(
            "pick the one flat face the hole goes into", details={"parameter": "faces"}
        )
    flat = sc.planar(faces[0])
    if flat is None:
        raise OperationInvalid("a hole needs a flat face", details={"parameter": "faces"})
    centre, normal = flat
    offset = sc.three(ctx, "offset")
    # Only the part along the face counts: the hole starts on it, whatever is typed.
    off = sum(a * b for a, b in zip(offset, normal, strict=True))
    along = sc.add(offset, normal, -off)
    return sc.add(centre, along, 1.0), normal


def _head(
    ctx: OpContext, kind: str, at: sc.Vec, normal: sc.Vec, radius: float, head: float
) -> Any:  # Any: OCP TopoDS_Shape
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    into = (-normal[0], -normal[1], -normal[2])
    if kind == "counterbore":
        deep = sc.positive(ctx, "head_depth", 0.003, "the head depth")
        return _cylinder(sc.add(at, normal, CLEAR), into, head, deep + CLEAR)
    angle = sc.number(ctx, "head_angle", math.pi / 2)
    if not 0.1 < angle < math.pi - 0.1:
        raise OperationInvalid(
            "the countersink angle must be between 6 and 174 degrees",
            details={"parameter": "head_angle"},
        )
    slope = math.tan(angle / 2)
    axis = gp_Ax2(gp_Pnt(*sc.add(at, normal, CLEAR)), gp_Dir(*into))
    length = (head - radius) / slope + CLEAR
    return BRepPrimAPI_MakeCone(axis, head + CLEAR * slope, radius, length).Shape()


def _cylinder(at: sc.Vec, along: sc.Vec, radius: float, length: float) -> Any:  # Any: OCP
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*at), gp_Dir(*along)), radius, length).Shape()
