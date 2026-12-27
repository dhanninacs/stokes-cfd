"""Cell sizes from the curvature of the exact shape (ADR-0070): points on the curved faces, each
with the largest cell that turns by no more than an angle there.

The triangles of a part say roughly how it bends, and no better than they were cut. The shape itself
says it exactly, down to the smallest fillet. A face is divided, longer side first, until a piece is
no larger than half the cell wanted on it, so that no cell of the octree is missed; one point stands
for each piece. Flat faces, and those too gently curved to matter, give none.

OCP inside the functions; runs in the geometry worker.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

from stokes.geometry.errors import GeometryUnsupported

MAX_POINTS = 400_000
#: Pieces a curved face starts with along each parameter, so that a tight bend in an otherwise
#: gentle face, a blade's nose, is not stepped over; and the most a spline's spans may ask for.
START, MOST = 16, 128
#: The share of the cell a piece may be long: cells halve, so one is at least half its size.
SHARE = 0.5


def curvature_sizes(
    shape: Any,  # Any: OCP TopoDS_Shape
    angle: float,
    largest: float,
    smallest: float,
    most: int = MAX_POINTS,
) -> NDArray[np.float64]:
    """Rows of x, y, z and the size wanted there, in the shape's units.

    ``angle`` is in radians; places that want a cell of ``largest`` or more are left out, and none
    is given a smaller one than ``smallest``.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Plane

    from stokes.geometry.operations.faces import face_list

    rows: list[tuple[float, float, float, float]] = []
    for face in face_list(shape):
        surface = BRepAdaptor_Surface(face, True)
        if surface.GetType() == GeomAbs_Plane:
            continue
        bounds = BRepTools.UVBounds_s(face)
        if not all(math.isfinite(b) and abs(b) < 1e30 for b in bounds):
            continue
        _face(face, surface, bounds, angle, largest, smallest, most, rows)
    return np.asarray(rows, dtype=np.float64).reshape(-1, 4)


def _face(
    face: Any,  # Any: OCP TopoDS_Face
    surface: Any,  # Any: OCP BRepAdaptor_Surface
    bounds: tuple[float, float, float, float],
    angle: float,
    largest: float,
    smallest: float,
    most: int,
    rows: list[tuple[float, float, float, float]],
) -> None:
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.gp import gp_Pnt2d
    from OCP.IntTools import IntTools_Context
    from OCP.TopAbs import TopAbs_OUT

    local = BRepLProp_SLProps(surface, 2, 1e-7)
    trimmed = IntTools_Context()  # keeps the face's outline between questions
    u0, u1, v0, v1 = bounds
    if u1 <= u0 or v1 <= v0:
        return

    def at(u: float, v: float) -> tuple[Any, float, float, float]:
        """The point, the cell wanted there, and how fast the point moves along u and v."""
        local.SetParameters(u, v)
        bend = 0.0
        if local.IsCurvatureDefined():
            bend = max(abs(local.MaxCurvature()), abs(local.MinCurvature()))
        size = largest if not math.isfinite(bend) or bend * largest <= angle else angle / bend
        speed = local.D1U().Magnitude(), local.D1V().Magnitude()
        return local.Value(), max(size, smallest), *speed

    even = str(surface.GetType()).rsplit("_", 1)[-1] in ("Cylinder", "Cone", "Sphere", "Torus")
    seen: dict[tuple[float, float], float] = {}

    def tightest(u: float, v: float, wide: float, high: float, middle: float) -> float:
        """The smallest cell wanted at the middle or a corner of a piece: a face that bends more in
        one place than another is divided towards that place."""
        if even:
            return middle
        least = middle
        for corner in ((u, v), (u + wide, v), (u, v + high), (u + wide, v + high)):
            if corner not in seen:
                seen[corner] = at(*corner)[1]
            least = min(least, seen[corner])
        return least

    nu, nv = _spans(surface, "U"), _spans(surface, "V")
    du, dv = (u1 - u0) / nu, (v1 - v0) / nv
    pieces = [(u0 + i * du, v0 + j * dv, du, dv) for i in range(nu) for j in range(nv)]
    while pieces:
        u, v, wide, high = pieces.pop()
        point, size, along_u, along_v = at(u + 0.5 * wide, v + 0.5 * high)
        length, height = along_u * wide, along_v * high
        least = tightest(u, v, wide, high, size)
        if least < largest and max(length, height) > SHARE * least:
            if length >= height:
                half = 0.5 * wide
                pieces += [(u, v, half, high), (u + half, v, half, high)]
            else:
                half = 0.5 * high
                pieces += [(u, v, wide, half), (u, v + half, wide, half)]
            if len(pieces) + len(rows) > most:
                raise GeometryUnsupported(
                    "the curved faces need too many small cells for one mesh; use a larger "
                    "curvature angle or a larger smallest size",
                    details={"parameter": "curvature_angle"},
                )
            continue
        if size >= largest:
            continue
        middle = gp_Pnt2d(u + 0.5 * wide, v + 0.5 * high)
        if trimmed.StatePointFace(face, middle) == TopAbs_OUT:
            continue
        rows.append((point.X(), point.Y(), point.Z(), size))


def _spans(surface: Any, side: str) -> int:  # Any: OCP BRepAdaptor_Surface
    """The pieces to begin with: a spline's spans, each of which may bend its own way."""
    from OCP.GeomAbs import (
        GeomAbs_BSplineCurve,
        GeomAbs_BSplineSurface,
        GeomAbs_SurfaceOfExtrusion,
        GeomAbs_SurfaceOfRevolution,
    )

    kind, knots = surface.GetType(), 0
    if kind == GeomAbs_BSplineSurface:
        knots = int(getattr(surface, f"Nb{side}Knots")())
    elif (kind, side) in ((GeomAbs_SurfaceOfExtrusion, "U"), (GeomAbs_SurfaceOfRevolution, "V")):
        curve = surface.BasisCurve()
        knots = int(curve.NbKnots()) if curve.GetType() == GeomAbs_BSplineCurve else 0
    return max(START, min(MOST, 2 * (knots - 1)))
