"""The ``pipe`` operation: a round or rectangular section swept along a path of points.

Corners of the path are bent to ``bend_radius`` (the centre line's), so a run of pipe is typed as a
fitter would: the points it turns at, and how tightly. ``wall`` makes it a tube; the flow is then
the same pipe with no wall and the inner size.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from stokes.geometry.errors import OperationFailed, OperationInvalid
from stokes.geometry.operations import repair_common as rm
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations.base import OpContext, OpResult

SECTIONS = ("circle", "rectangle")
MOST_POINTS = 200
_FAILED = "OCCT could not sweep the pipe along this path: look for a corner too tight for its size"


def run(ctx: OpContext) -> OpResult:
    """Sweep the section along the path."""
    points = _path(ctx)
    kind = sc.choice(ctx, "section", SECTIONS)
    size = _size(ctx, kind)
    bend = _not_negative(ctx, "bend_radius", "the bend radius")
    wall = _not_negative(ctx, "wall", "the wall")
    if wall and 2 * wall >= min(size):
        raise OperationInvalid(
            "the wall is as thick as the pipe: nothing is left inside",
            details={"parameter": "wall"},
        )
    if bend and bend < max(size) / 2:
        raise OperationInvalid(
            f"a bend radius below half the pipe's size ({max(size) / 2:.4g} mm) folds the pipe "
            "into itself; use a larger one, or 0 for mitred corners",
            details={"parameter": "bend_radius"},
        )
    ctx.progress("solid", 0.2, "sweeping")
    spine = _spine(points, bend)
    shape = _swept(points, spine, not bend, kind, size)
    if wall:
        inner = (size[0] - 2 * wall, size[1] - 2 * wall)
        # The same path: the two ends are flush, so the cut opens both.
        shape, _ = sc.boolean("cut", shape, [_swept(points, spine, not bend, kind, inner)])
    report = {"section": kind, "points": len(points), "check_before": []}
    return sc.finish(ctx, "pipe", shape, None, report, "the pipe")


def _size(ctx: OpContext, kind: str) -> tuple[float, float]:
    if kind == "circle":
        across = sc.positive(ctx, "diameter", 0.01, "the diameter")
        return across, across
    return (
        sc.positive(ctx, "width", 0.01, "the width"),
        sc.positive(ctx, "height", 0.01, "the height"),
    )


def _not_negative(ctx: OpContext, name: str, what: str) -> float:
    value = rm.length(ctx, name, 0.0)
    if value < 0.0:
        raise OperationInvalid(f"{what} cannot be negative", details={"parameter": name})
    return value


def _path(ctx: OpContext) -> list[sc.Vec]:
    raw = ctx.params.get("path")
    if not isinstance(raw, list) or len(raw) < 2:
        raise OperationInvalid(
            "a pipe's path needs two points or more", details={"parameter": "path"}
        )
    if len(raw) > MOST_POINTS:
        raise OperationInvalid(f"a pipe's path has at most {MOST_POINTS} points")
    points: list[sc.Vec] = []
    for index, item in enumerate(raw):
        if not isinstance(item, list | tuple) or len(item) != 3:
            raise OperationInvalid(
                f"point {index + 1} of the path is not three numbers", details={"parameter": "path"}
            )
        x, y, z = (ctx.mm(rm.number(v, "path")) for v in item)
        if points and math.dist(points[-1], (x, y, z)) < 1e-6:
            raise OperationInvalid(f"points {index} and {index + 1} of the path are the same")
        points.append((x, y, z))
    return points


def _swept(
    points: list[sc.Vec], spine: Any, mitred: bool, kind: str, size: Sequence[float]
) -> Any:  # Any: OCP wire in, solid out
    from OCP.BRepBuilderAPI import BRepBuilderAPI_TransitionMode
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell

    along = sc.unit(_minus(points[1], points[0]))
    maker = BRepOffsetAPI_MakePipeShell(spine)
    maker.SetMode(False)  # the corrected Frenet frame: a section does not twist along a bend
    if mitred:
        maker.SetTransitionMode(BRepBuilderAPI_TransitionMode.BRepBuilderAPI_RightCorner)
    maker.Add(section(kind, points[0], along, size), False, False)
    try:
        maker.Build()
        if maker.IsDone() and maker.MakeSolid():
            return maker.Shape()
    except Exception as exc:  # OCCT's failures share no Python base class
        raise OperationFailed(_FAILED) from exc
    raise OperationFailed(_FAILED)


def section(kind: str, at: sc.Vec, normal: sc.Vec, size: Sequence[float]) -> Any:  # Any: OCP wire
    """A circle (``size[0]`` its diameter) or a rectangle centred at ``at``, facing ``normal``."""
    from OCP.BRepBuilderAPI import (
        BRepBuilderAPI_MakeEdge,
        BRepBuilderAPI_MakePolygon,
        BRepBuilderAPI_MakeWire,
    )
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt

    u, v = sc.across(normal)
    if kind == "circle":
        ring = gp_Circ(gp_Ax2(gp_Pnt(*at), gp_Dir(*normal), gp_Dir(*u)), size[0] / 2)
        return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(ring).Edge()).Wire()
    outline = BRepBuilderAPI_MakePolygon()
    for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        outline.Add(gp_Pnt(*sc.add(sc.add(at, u, a * size[0] / 2), v, b * size[1] / 2)))
    outline.Close()
    return outline.Wire()


def _spine(points: list[sc.Vec], bend: float) -> Any:  # Any: OCP TopoDS_Wire
    """The path as lines with an arc of ``bend`` at each corner."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.gp import gp_Pnt

    wire = BRepBuilderAPI_MakeWire()
    here = points[0]

    def straight(to: sc.Vec) -> None:
        if math.dist(here, to) > 1e-7:
            wire.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(*here), gp_Pnt(*to)).Edge())

    for i in range(1, len(points) - 1):
        corner = points[i]
        back = sc.unit(_minus(points[i - 1], corner))
        on = sc.unit(_minus(points[i + 1], corner))
        cosine = max(-1.0, min(1.0, sum(a * b for a, b in zip(back, on, strict=True))))
        if cosine < -1 + 1e-12:
            continue  # straight on: no corner
        if cosine > 1 - 1e-9:
            raise OperationInvalid(f"the path turns back on itself at point {i + 1}")
        if not bend:
            straight(corner)
            here = corner
            continue
        half = math.acos(cosine) / 2
        cut = bend / math.tan(half)
        room = min(math.dist(here, corner), math.dist(corner, points[i + 1]))
        if cut > room + 1e-9:
            raise OperationInvalid(
                f"the bend at point {i + 1} needs {cut:.4g} mm of straight pipe on each side; "
                f"it has {room:.4g} mm",
                details={"parameter": "bend_radius", "point": i + 1},
            )
        start, end = sc.add(corner, back, cut), sc.add(corner, on, cut)
        inward = sc.unit((back[0] + on[0], back[1] + on[1], back[2] + on[2]))
        middle = sc.add(corner, inward, bend / math.sin(half) - bend)
        straight(start)
        arc = GC_MakeArcOfCircle(gp_Pnt(*start), gp_Pnt(*middle), gp_Pnt(*end))
        wire.Add(BRepBuilderAPI_MakeEdge(arc.Value()).Edge())
        here = end
    straight(points[-1])
    return wire.Wire()


def _minus(a: sc.Vec, b: sc.Vec) -> sc.Vec:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]
