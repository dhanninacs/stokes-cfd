"""The ``coil`` operation: a round pipe wound into a helix, as heat-exchanger coils and springs are.

``radius`` is that of the centre line, ``pitch`` how far one turn climbs, ``turns`` how many there
are (a part of one counts). ``wall`` makes it a tube. Exact in the sense a CAD program means it: the
centre line is a line on a cylinder, and the section stays square to it.
"""

from __future__ import annotations

import math
from typing import Any

from stokes.geometry.errors import OperationFailed, OperationInvalid
from stokes.geometry.operations import repair_common as rm
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations.base import OpContext, OpResult
from stokes.geometry.operations.pipe import section

MOST_TURNS = 200.0


def run(ctx: OpContext) -> OpResult:
    """Wind the pipe."""
    radius = sc.positive(ctx, "radius", 0.02, "the coil's radius")
    pitch = sc.positive(ctx, "pitch", 0.01, "the pitch")
    across = sc.positive(ctx, "diameter", 0.005, "the diameter")
    turns = sc.number(ctx, "turns", 5.0)
    wall = rm.length(ctx, "wall", 0.0)
    if not 0.0 < turns <= MOST_TURNS:
        raise OperationInvalid(
            f"a coil has more than 0 and at most {MOST_TURNS:.0f} turns",
            details={"parameter": "turns"},
        )
    if across >= 2 * radius:
        raise OperationInvalid(
            "the pipe is wider than the coil: use a larger radius", details={"parameter": "radius"}
        )
    if turns > 1.0 and across >= pitch:
        raise OperationInvalid(
            f"the turns touch: the pitch must be more than the pipe's {across:.4g} mm",
            details={"parameter": "pitch"},
        )
    if wall < 0.0 or 2 * wall >= across:
        raise OperationInvalid("the wall leaves nothing inside", details={"parameter": "wall"})
    axis = sc.AXES[sc.choice(ctx, "axis", ("z", "x", "y"))]
    at = sc.three(ctx, "position")
    ctx.progress("solid", 0.2, "winding")
    u, v = sc.across(axis)
    spine = _helix(at, axis, u, radius, pitch, turns)
    start = sc.add(at, u, radius)
    climb = pitch / (2 * math.pi * radius)
    along = sc.unit((v[0] + climb * axis[0], v[1] + climb * axis[1], v[2] + climb * axis[2]))
    shape = _swept(spine, axis, start, along, across)
    if wall:
        shape, _ = sc.boolean("cut", shape, [_swept(spine, axis, start, along, across - 2 * wall)])
    length = turns * math.hypot(2 * math.pi * radius, pitch)
    report = {"length": length / 1000.0, "check_before": []}
    return sc.finish(ctx, "coil", shape, None, report, "the coil")


def _helix(
    at: sc.Vec, axis: sc.Vec, u: sc.Vec, radius: float, pitch: float, turns: float
) -> Any:  # Any: OCP TopoDS_Wire
    """A straight line on an unrolled cylinder is a helix on it."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
    from OCP.BRepLib import BRepLib
    from OCP.Geom import Geom_CylindricalSurface
    from OCP.Geom2d import Geom2d_Line
    from OCP.gp import gp_Ax3, gp_Dir, gp_Dir2d, gp_Pnt, gp_Pnt2d

    frame = gp_Ax3(gp_Pnt(*at), gp_Dir(*axis), gp_Dir(*u))
    surface = Geom_CylindricalSurface(frame, radius)
    turn = 2 * math.pi
    line = Geom2d_Line(gp_Pnt2d(0.0, 0.0), gp_Dir2d(turn, pitch))
    edge = BRepBuilderAPI_MakeEdge(line, surface, 0.0, turns * math.hypot(turn, pitch)).Edge()
    BRepLib.BuildCurves3d_s(edge)
    return BRepBuilderAPI_MakeWire(edge).Wire()


def _swept(
    spine: Any, axis: sc.Vec, start: sc.Vec, along: sc.Vec, across: float
) -> Any:  # Any: OCP wire in, solid out
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell
    from OCP.gp import gp_Dir

    maker = BRepOffsetAPI_MakePipeShell(spine)
    maker.SetMode(gp_Dir(*axis))  # the section keeps its place against the axis, turn after turn
    maker.Add(section("circle", start, along, (across, across)), False, False)
    try:
        maker.Build()
        if maker.IsDone() and maker.MakeSolid():
            return maker.Shape()
    except Exception as exc:  # OCCT's failures share no Python base class
        raise OperationFailed("OCCT could not wind this coil: try a larger radius") from exc
    raise OperationFailed("OCCT could not wind this coil: try a larger radius")
