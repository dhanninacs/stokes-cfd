"""The ``hollow`` operation: a solid turned into walls of one thickness, open at the picked faces.

With no face picked the body is closed all round and hollow inside. ``outward`` puts the wall
outside the surface, so the inside keeps the body's size: how a duct is made around its flow.
"""

from __future__ import annotations

from typing import Any

from stokes.geometry.errors import OperationFailed
from stokes.geometry.operations import repair_common as rm
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations.base import OpContext, OpResult
from stokes.geometry.operations.pick_facts import picked

_TOO_THICK = "OCCT could not make this wall: try a thinner one, or other faces to open"


def run(ctx: OpContext) -> OpResult:
    """Shell the one input."""
    body = sc.one_body(ctx, "a shell")
    wall = sc.positive(ctx, "thickness", 0.002, "the wall thickness")
    outward = bool(ctx.params.get("outward", False))
    report: dict[str, Any] = {}  # Any: JSON
    openings = picked(ctx, "faces", report)
    ctx.progress("solid", 0.2, f"{len(openings)} opening(s)")
    before = ctx.check(body.shape)
    signed = wall if outward else -wall
    if openings:
        report["handle"] = sc.handle(*sc.middle_of(openings[0]))
    report |= {"openings": len(openings), "check_before": [before]}
    if openings:
        maker = _open(body.shape, openings, signed)
        shape, history = maker.Shape(), sc.history_of(body.shape, maker)
    else:
        shape, history = _closed(body.shape, signed)
    result = sc.finish(ctx, body.name, shape, history, report, "the shell")
    after = result.report["check_after"]
    if not outward and not 0.0 < after["volume"] < before["volume"] * (1 - 1e-9):
        raise OperationFailed(
            f"a wall of {wall:.4g} mm is too thick for {body.name}: nothing would be left inside",
            details={"parameter": "thickness"},
        )
    return result


def _open(shape: Any, openings: list[Any], signed: float) -> Any:  # Any: OCP
    from OCP.BRepOffset import BRepOffset_Mode
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
    from OCP.GeomAbs import GeomAbs_JoinType

    maker = BRepOffsetAPI_MakeThickSolid()
    try:
        maker.MakeThickSolidByJoin(
            shape,
            sc.listed(openings),
            signed,
            sc.TOLERANCE,
            BRepOffset_Mode.BRepOffset_Skin,
            False,
            False,
            GeomAbs_JoinType.GeomAbs_Intersection,
        )
        maker.Build()
        done = maker.IsDone()
    except Exception as exc:  # OCCT's failures share no Python base class
        raise OperationFailed(_TOO_THICK) from exc
    if not done:
        raise OperationFailed(_TOO_THICK)
    return maker


def _closed(shape: Any, signed: float) -> tuple[Any, Any]:  # Any: OCP shape and history
    """The body less its own shrunken copy, or its grown copy less the body."""
    offset = _offset_solid(shape, signed)
    if signed < 0:
        return sc.boolean("cut", shape, [offset])
    cut, _ = sc.boolean("cut", offset, [shape])
    return cut, None


def _offset_solid(shape: Any, distance: float) -> Any:  # Any: OCP TopoDS_Shape
    """``shape`` grown by ``distance`` mm (shrunk when negative)."""
    from OCP.BRepOffset import BRepOffset_Mode
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape
    from OCP.GeomAbs import GeomAbs_JoinType

    maker = BRepOffsetAPI_MakeOffsetShape()
    try:
        maker.PerformByJoin(
            shape,
            distance,
            sc.TOLERANCE,
            BRepOffset_Mode.BRepOffset_Skin,
            False,
            False,
            GeomAbs_JoinType.GeomAbs_Intersection,
        )
        made = maker.Shape() if maker.IsDone() else None
    except Exception as exc:  # OCCT's failures share no Python base class
        raise OperationFailed(_TOO_THICK) from exc
    if made is None:
        raise OperationFailed(_TOO_THICK)
    if rm.solids(made):
        return made
    shells = rm.loose_shells(made)
    if not shells:
        raise OperationFailed(_TOO_THICK)
    return rm.make_solid(shells[0])
