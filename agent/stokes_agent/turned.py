"""A run whose mesh turned, laid on the surfaces that are drawn (ADR-0057 addendum).

The surfaces of a mesh are drawn from the mesh job, once, and a field is one value for each of their
points. In a run with a sliding mesh some of them have moved by the time of the fields, and a wall
that crosses the rotor's edge has more points than it had: the cut gave each side its own. So each
patch is one of three:

- it stands where it stood: its values are as they are;
- it turned as a whole, a blade: its values are as they are, and the artifact's header says how far
  the drawn surface is to be turned (`turn`);
- it lies partly in the rotor, an end wall. It must then be a surface of revolution about the axis,
  or the mesh could not slide on it, so it covers the same place at every angle, and its values are
  taken at the drawn points from the nearest of the run's.

Nothing here parses OpenFOAM in general: the motion is read from the dictionary Stokes wrote.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import numpy as np

_NUM = r"[-+0-9.eE]+"
_VECTOR = rf"\(\s*({_NUM})\s+({_NUM})\s+({_NUM})\s*\)"
_MOTION = re.compile(
    rf"\borigin\s+{_VECTOR}\s*;\s*axis\s+{_VECTOR}\s*;\s*omega\s+({_NUM})\s+\[rad/s\]\s*;"
)
#: The two patches a rotor's edge was made into: no boundary of the set-up, so none that is drawn.
SIDES = frozenset({"slide_inside", "slide_outside"})
#: Two points are the same within this share of the patch's size: the case is written in six digits.
SAME = 1e-4
#: The run's points a value is taken from, weighted by how near they are.
NEAREST = 3


def turn_at(case: Path, time: float) -> dict[str, Any] | None:  # Any: JSON
    """``{origin, axis, angle (rad), patches: []}`` of a case whose mesh turns, or None."""
    try:
        text = (case / "constant" / "dynamicMeshDict").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    found = _MOTION.search(text)
    if found is None:
        return None
    x, y, z, a, b, c, speed = (float(v) for v in found.groups())
    size = math.hypot(a, b, c)
    if size <= 0.0:
        return None
    axis = [a / size, b / size, c / size]
    return {"origin": [x, y, z], "axis": axis, "angle": speed * float(time), "patches": []}


def spun(points: np.ndarray, turn: dict[str, Any]) -> np.ndarray:  # Any: JSON
    """``points`` turned about the axis (Rodrigues' formula)."""
    origin, axis = np.asarray(turn["origin"]), np.asarray(turn["axis"])
    cos, sin = math.cos(turn["angle"]), math.sin(turn["angle"])
    p = np.asarray(points, dtype="float64") - origin
    along = (p @ axis)[:, None] * axis
    out: np.ndarray = along + cos * (p - along) + sin * np.cross(axis, p) + origin
    return out


def lay_on_drawn(
    patches: list[dict[str, Any]],  # Any: `extract_fields`' patches
    drawn: dict[str, np.ndarray],
    turn: dict[str, Any],
) -> None:
    """Give each patch the drawn surface's points and its values there, and name the patches that
    turned as a whole in ``turn``."""
    for patch in patches:
        was = drawn.get(str(patch["name"]))
        if was is None:
            continue  # the check of the patches' order says so
        now = np.asarray(patch["points"], dtype="float64")
        near = SAME * float(np.ptp(was, axis=0).max(initial=0.0))
        if len(now) == len(was):
            if np.abs(now - was).max(initial=0.0) <= near:
                continue
            if np.abs(now - spun(was, turn)).max(initial=0.0) <= near:
                turn["patches"].append(str(patch["name"]))
                patch["points"] = was
                continue
        rows, weights = _nearest(now, was)
        patch["fields"] = {
            name: np.einsum("ij,ij...->i...", weights, np.asarray(values)[rows])
            for name, values in patch["fields"].items()
        }
        patch["points"] = was


def _nearest(points: np.ndarray, at: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For each place in ``at`` the rows of its nearest ``points`` and their weights."""
    from vtkmodules.util import numpy_support
    from vtkmodules.vtkCommonCore import vtkIdList, vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkPolyData, vtkStaticPointLocator

    as_vtk: Any = numpy_support.numpy_to_vtk  # Any: typed in some releases of VTK and not in others
    held = vtkPoints()
    held.SetData(as_vtk(np.ascontiguousarray(points), deep=True))
    data = vtkPolyData()
    data.SetPoints(held)
    locator = vtkStaticPointLocator()
    locator.SetDataSet(data)
    locator.BuildLocator()
    count, found = min(NEAREST, len(points)), vtkIdList()
    rows = np.empty((len(at), count), dtype="int64")
    for i, place in enumerate(np.asarray(at, dtype="float64").tolist()):
        locator.FindClosestNPoints(count, place, found)
        rows[i] = [found.GetId(k) for k in range(count)]
    away = np.linalg.norm(points[rows] - np.asarray(at)[:, None, :], axis=2)
    weights = 1.0 / np.maximum(away, 1e-12)
    return rows, weights / weights.sum(axis=1, keepdims=True)
