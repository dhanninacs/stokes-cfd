"""The ``split_solid`` operation: one exact solid cut by a plane into the two sides of it.

The B-rep counterpart of ``implicit_split``: the same parameters, and the same names for the two
parts, ``<body>_below`` (behind the normal) and ``<body>_above``. Faces keep their tags. ``keep``
leaves one side only, under the body's own name: the half of a symmetric case that is solved.
"""

from __future__ import annotations

from typing import Any

from stokes.geometry.errors import OperationFailed, OperationInvalid
from stokes.geometry.operations import repair_common as rm
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations.base import OpContext, OpOutput, OpResult


def run(ctx: OpContext) -> OpResult:
    """Cut the one input by the plane."""
    body = sc.one_body(ctx, "a split")
    normal = sc.direction(str(ctx.params.get("normal") or "+z"))
    at = sc.three(ctx, "position")
    reach = _reach(body.shape, at)
    ctx.progress("solid", 0.2, "splitting")
    outputs = []
    # Each side is what is left when a block over the other side has been cut away.
    for name, sign in (("below", 1.0), ("above", -1.0)):
        away = (normal[0] * sign, normal[1] * sign, normal[2] * sign)
        shape, history = sc.boolean("cut", body.shape, [_block(at, away, reach)])
        after = ctx.check(shape)
        if not after["solids"]:
            raise OperationInvalid(
                "the plane misses the body: move the point it goes through",
                details={"parameter": "position"},
            )
        report = {"check_after": after}
        outputs.append(OpOutput(f"{body.name}_{name}", shape, history, report=report))
    before = ctx.check(body.shape)
    keep = sc.choice(ctx, "keep", ("both", "below", "above"))
    total = sum(o.report["check_after"]["volume"] for o in outputs)
    if abs(total - before["volume"]) > 1e-6 * abs(before["volume"]):
        raise OperationFailed("the two sides do not add up to the body", details={"volume": total})
    ctx.progress("solid", 1.0, "split")
    if keep != "both":
        side = outputs[0 if keep == "below" else 1]
        outputs = [OpOutput(body.name, side.shape, side.history, report=side.report)]
    return OpResult(outputs, report={"check_before": [before]})


def _reach(shape: Any, at: sc.Vec) -> float:  # Any: OCP TopoDS_Shape
    """A length from ``at`` that is past every point of the body, in mm."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    lo, hi = box.CornerMin(), box.CornerMax()
    ends = ((lo.X(), hi.X()), (lo.Y(), hi.Y()), (lo.Z(), hi.Z()))
    far = max(abs(e - c) for pair, c in zip(ends, at, strict=True) for e in pair)
    return float(2.0 * far + rm.diagonal(shape) + 1.0)


def _block(at: sc.Vec, normal: sc.Vec, reach: float) -> Any:  # Any: OCP TopoDS_Shape
    """A box standing on the plane, on the side the normal points to."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    u, v = sc.across(normal)
    corner = sc.add(sc.add(at, u, -reach), v, -reach)
    frame = gp_Ax2(gp_Pnt(*corner), gp_Dir(*normal), gp_Dir(*u))
    return BRepPrimAPI_MakeBox(frame, 2 * reach, 2 * reach, reach).Shape()
