"""The ``transition`` operation: a solid that runs from one section to another (a loft).

Round to round is a reducer, rectangle to round the piece between a duct and a pipe; ``shift`` moves
the far end sideways (an eccentric reducer, an offset duct). ``wall`` makes it hollow and open at
both ends.
"""

from __future__ import annotations

from typing import Any

from stokes.geometry.errors import OperationFailed, OperationInvalid
from stokes.geometry.operations import repair_common as rm
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations.base import OpContext, OpResult
from stokes.geometry.operations.pipe import SECTIONS, section

End = tuple[str, tuple[float, float]]
_FAILED = "OCCT could not loft between these two sections"


def run(ctx: OpContext) -> OpResult:
    """Loft between the two sections."""
    along = sc.direction(str(ctx.params.get("direction") or "+z"))
    start = sc.three(ctx, "position")
    length = sc.positive(ctx, "length", 0.05, "the length")
    shift = sc.three(ctx, "shift")
    # Only the part across the direction shifts: the length stays what was typed.
    slid = sum(a * b for a, b in zip(shift, along, strict=True))
    places = [start, sc.add(sc.add(start, shift, 1.0), along, length - slid)]
    ends = [_end(ctx, "start"), _end(ctx, "end")]
    wall = rm.length(ctx, "wall", 0.0)
    if wall < 0.0:
        raise OperationInvalid("the wall cannot be negative", details={"parameter": "wall"})
    if wall and any(2 * wall >= min(size) for _, size in ends):
        raise OperationInvalid(
            "the wall is as thick as an end: nothing is left inside", details={"parameter": "wall"}
        )
    ctx.progress("solid", 0.3, "lofting")
    shape = _loft(ends, places, along)
    if wall:
        inner = [(kind, (w - 2 * wall, h - 2 * wall)) for kind, (w, h) in ends]
        shape, _ = sc.boolean("cut", shape, [_loft(inner, places, along)])
    report = {"start": ends[0][0], "end": ends[1][0], "check_before": []}
    return sc.finish(ctx, "transition", shape, None, report, "the transition")


def _end(ctx: OpContext, name: str) -> End:
    kind = sc.choice(ctx, f"{name}_section", SECTIONS)
    width = sc.positive(ctx, f"{name}_width", 0.02, f"the {name}'s width")
    if kind == "circle":
        return kind, (width, width)
    return kind, (width, sc.positive(ctx, f"{name}_height", 0.02, f"the {name}'s height"))


def _loft(ends: list[End], places: list[sc.Vec], along: sc.Vec) -> Any:  # Any: OCP TopoDS_Shape
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections

    # Ruled: each point of one section runs in a straight line to the other's.
    maker = BRepOffsetAPI_ThruSections(True, True)
    maker.CheckCompatibility(True)  # a rectangle's corners are matched to points of the circle
    for (kind, size), at in zip(ends, places, strict=True):
        maker.AddWire(section(kind, at, along, size))
    try:
        maker.Build()
        if maker.IsDone():
            return maker.Shape()
    except Exception as exc:  # OCCT's failures share no Python base class
        raise OperationFailed(_FAILED) from exc
    raise OperationFailed(_FAILED)
