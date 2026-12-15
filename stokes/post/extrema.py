"""Where a field is lowest and highest over surfaces: the value, the point and its surface.

The values are the results' own **point values** (a boundary patch's or a cut's, as the colours show
them), so the extreme is one of them and its location is that point; nothing is interpolated. A
field is often flat at its end (no-slip walls hold the speed at zero), and then no one point is
*the* minimum: ``points`` counts how many share the value, and the point given is the first.

The extreme over a set of surfaces is not the extreme of the flow: the fluid between them is not
looked at. The caller says so.

Pure and headless: numpy only, imported inside the function.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from stokes.post.integrals import ReportInvalid, Surface

if TYPE_CHECKING:  # pragma: no cover - typing only
    import numpy as np


@dataclass(frozen=True)
class Extreme:
    """One end of a field: ``index`` names the surface in the list given."""

    value: float
    position: tuple[float, float, float]
    index: int
    points: int


def extrema(surfaces: list[tuple[Surface, np.ndarray]]) -> tuple[Extreme, Extreme]:
    """The lowest and the highest value over the surfaces, each with where it is.

    Values that are not finite (a field stored on other surfaces only) are left out; with none
    left there is nothing to mark, and that is refused.
    """
    import numpy as np

    ends: list[Extreme | None] = [None, None]
    for index, (surface, values) in enumerate(surfaces):
        surface.check()
        if values.ndim != 1:
            raise ReportInvalid("a minimum and maximum need one component")
        if values.shape[0] != surface.positions.shape[0]:
            raise ReportInvalid(
                f"{surface.name}: the field has {values.shape[0]} values for "
                f"{surface.positions.shape[0]} points"
            )
        # Only points a triangle uses are drawn, so only those can be pointed at.
        used = np.zeros(values.shape[0], dtype=bool)
        used[surface.triangles.astype(np.int64, copy=False).ravel()] = True
        at = np.flatnonzero(used & np.isfinite(values))
        if at.size == 0:
            continue
        here = values[at]
        for side, low in enumerate((True, False)):
            value = float(here.min() if low else here.max())
            held = ends[side]
            same = int(np.count_nonzero(here == value))
            if held is not None and value == held.value:
                ends[side] = Extreme(held.value, held.position, held.index, held.points + same)
            elif held is None or (value < held.value if low else value > held.value):
                point = surface.positions[at[int(np.argmax(here == value))]]
                where = (float(point[0]), float(point[1]), float(point[2]))
                ends[side] = Extreme(value, where, index, same)
    lowest, highest = ends
    if lowest is None or highest is None:
        raise ReportInvalid("the field has no finite value on these surfaces")
    return lowest, highest
