"""Where the free surface is: the heights at which a volume fraction passes one half (ADR-0059).

The surface of a volume-of-fluid run is the iso-surface 0.5 of the fraction. Two readings of it are
numbers a person asks for: its height on the vertical line through a point (a level gauge) and how
far up a wall it reaches (the highest point a wave wets). Both read point values on the mesh's own
triangles and interpolate along their edges, so nothing is resampled; the surface is a ramp about
two cells thick, and its height is good to a fraction of a cell.

Pure functions on arrays; numpy only, imported where used.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

#: The fraction the surface is drawn at.
SURFACE = 0.5


def crossings(
    positions: np.ndarray,
    triangles: np.ndarray,
    values: np.ndarray,
    point: tuple[float, float, float],
    up: tuple[float, float, float],
    normal: tuple[float, float, float],
) -> tuple[list[float], float, float]:
    """The heights where ``values`` passes one half on the line through ``point`` along ``up``, and
    the line's own lowest and highest height inside the cut.

    ``positions`` and ``triangles`` are a plane cut that holds the line, with ``normal`` its own.
    The heights are along ``up`` from the origin, lowest first; an empty line raises ValueError."""
    import numpy as np

    axis = np.asarray(up, dtype="float64")
    side = np.cross(np.asarray(normal, dtype="float64"), axis)
    side /= np.linalg.norm(side)
    place = np.asarray(positions, dtype="float64")
    across = (place - np.asarray(point, dtype="float64")) @ side
    height = place @ axis
    span = float(np.ptp(place, axis=0).max()) if len(place) else 0.0
    across[np.abs(across) <= 1e-7 * span] = 0.0  # a point on an edge is on the line
    corners = np.asarray(triangles, dtype="int64")
    edges = np.concatenate([corners[:, [0, 1]], corners[:, [1, 2]], corners[:, [2, 0]]])
    a, b = edges[:, 0], edges[:, 1]
    cross = across[a] * across[b] <= 0.0
    a, b = a[cross], b[cross]
    gap = across[a] - across[b]
    share = np.divide(across[a], gap, out=np.zeros_like(gap), where=gap != 0.0)
    at = height[a] + share * (height[b] - height[a])
    field = np.asarray(values, dtype="float64").reshape(-1)
    found = field[a] + share * (field[b] - field[a])
    # An edge lying on the line gives its first end above; its other end comes with the next edge.
    along = gap == 0.0
    at, found = np.append(at, height[b[along]]), np.append(found, field[b[along]])
    if not len(at):
        raise ValueError("the line through the point does not meet the fluid")
    order = np.argsort(at, kind="stable")
    at, found = at[order], found[order]
    above = found >= SURFACE
    turns = np.flatnonzero(above[1:] != above[:-1])
    heights = []
    for i in turns:
        step = found[i + 1] - found[i]
        heights.append(float(at[i] + (SURFACE - found[i]) / step * (at[i + 1] - at[i])))
    return heights, float(at[0]), float(at[-1])


def highest(
    positions: np.ndarray,
    triangles: np.ndarray,
    values: np.ndarray,
    up: tuple[float, float, float],
) -> float | None:
    """The greatest height a surface is wetted to by the fluid the fraction counts, along ``up``
    from the origin; None when it is dry."""
    import numpy as np

    height = np.asarray(positions, dtype="float64") @ np.asarray(up, dtype="float64")
    field = np.asarray(values, dtype="float64").reshape(-1)
    wet = field >= SURFACE
    if not wet.any():
        return None
    best = float(height[wet].max())
    corners = np.asarray(triangles, dtype="int64")
    edges = np.concatenate([corners[:, [0, 1]], corners[:, [1, 2]], corners[:, [2, 0]]])
    a, b = edges[:, 0], edges[:, 1]
    cut = wet[a] != wet[b]
    a, b = a[cut], b[cut]
    if len(a):
        share = (SURFACE - field[a]) / (field[b] - field[a])
        best = max(best, float((height[a] + share * (height[b] - height[a])).max()))
    return best
