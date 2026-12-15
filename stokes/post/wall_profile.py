"""A profile along the normal from a point on a wall: the boundary layer as the mesh resolves it.

The wall is a boundary patch's outward triangles; the fluid is a cut plane that contains the
normal. **The profile's samples are where the line crosses the cut's own triangles**, so there is
one at every cell face on the way (and at the diagonals a cut cell is drawn with) and the first is
as close to the wall as the mesh is: no spacing is chosen, and nothing between two samples is
invented. On each triangle the field is linear, as everywhere in the results
(`stokes.post.integrals`).

Wall units, from any text on turbulent flow (e.g. S. B. Pope, *Turbulent Flows*, 2000, ch. 7):
the friction velocity ``u_tau = sqrt(tau_w / rho)``, ``y+ = y u_tau / nu`` and ``u+ = u / u_tau``,
where ``u`` is the speed along the wall relative to it. In the viscous sublayer ``u+ = y+``.

Pure and headless: numpy only, imported inside the functions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from stokes.errors import StokesError

if TYPE_CHECKING:  # pragma: no cover - typing only
    import numpy as np

    from stokes.post.integrals import Surface

#: How far the cut is moved off the picked point, as a share of the wall's diagonal: a plane through
#: cell corners makes a cutter give doubled or empty polygons (the agent's default plane steps off
#: the faces for the same reason).
NUDGE = 1e-4
#: The farthest a point may be from the wall it is said to be on, as a share of the diagonal.
ON_WALL = 1e-2
#: A break in the cut wider than this share of the diagonal ends the profile.
GAP = 1e-5


class WallProfileInvalid(StokesError):
    """A profile that cannot be taken from the point asked for."""

    code = "results.wall_profile_invalid"


@dataclass(frozen=True)
class WallPoint:
    """The point on the wall nearest the one asked for, and the direction into the fluid there."""

    point: np.ndarray
    #: Unit vector into the fluid (a patch's triangles face out of it).
    inward: np.ndarray
    corners: np.ndarray
    weights: np.ndarray

    def value(self, at_points: np.ndarray) -> float:
        """A point field of the wall, interpolated here."""
        return float(self.weights @ at_points[self.corners])


def _diagonal(surface: Surface) -> float:
    import numpy as np

    pos = surface.positions
    return float(np.linalg.norm(pos.max(axis=0) - pos.min(axis=0)))


def wall_point(surface: Surface, asked: list[float]) -> WallPoint:
    """The nearest point of ``surface`` to ``asked``; refused when it is not on the wall."""
    import numpy as np

    surface.check()
    p = np.asarray(asked, dtype=np.float64)
    if p.shape != (3,) or not np.all(np.isfinite(p)):
        raise WallProfileInvalid("the point is [x, y, z] in metres")
    tri = surface.triangles.astype(np.int64)
    if tri.shape[0] == 0:
        raise WallProfileInvalid(f"{surface.name} has no surface")
    pos = surface.positions.astype(np.float64)
    a, b, c = (pos[tri[:, k]] for k in range(3))
    normal = np.cross(b - a, c - a)
    twice = np.einsum("ij,ij->i", normal, normal)
    safe = np.where(twice > 0, twice, 1.0)
    # Barycentric weights of the point's foot on each triangle's plane.
    wa = np.einsum("ij,ij->i", np.cross(b - p, c - p), normal) / safe
    wb = np.einsum("ij,ij->i", np.cross(c - p, a - p), normal) / safe
    weights = np.stack([wa, wb, 1.0 - wa - wb], axis=1)
    best = np.where((twice > 0) & np.all(weights >= 0, axis=1), 0.0, np.inf)
    inside = np.isfinite(best)
    foot = np.einsum("ij,ijk->ik", weights, np.stack([a, b, c], axis=1))
    best[inside] = np.linalg.norm(foot[inside] - p, axis=1)
    # Outside a triangle the nearest point is on one of its edges.
    for i, j in ((0, 1), (1, 2), (2, 0)):
        start, end = pos[tri[:, i]], pos[tri[:, j]]
        along = end - start
        length = np.einsum("ij,ij->i", along, along)
        t = np.einsum("ij,ij->i", p - start, along) / np.where(length > 0, length, 1.0)
        t = np.clip(t, 0.0, 1.0)
        far = np.linalg.norm(start + t[:, None] * along - p, axis=1)
        nearer = (far < best) & ~inside & (twice > 0)
        best[nearer] = far[nearer]
        edge = np.zeros_like(weights)
        edge[:, i], edge[:, j] = 1.0 - t, t
        weights[nearer] = edge[nearer]
    at = int(np.argmin(best))
    if not best[at] <= ON_WALL * _diagonal(surface):
        raise WallProfileInvalid(f"that point is not on {surface.name}; pick a point on the wall")
    inward = -normal[at] / math.sqrt(float(twice[at]))
    return WallPoint(weights[at] @ pos[tri[at]], inward, tri[at], weights[at])


def cut_through(surface: Surface, wall: WallPoint) -> tuple[list[float], list[float]]:
    """The plane to cut the fluid with, as ``(origin, normal)``: it holds the wall's normal and the
    wall's longest direction, and is a hair off the point, towards the middle of the wall."""
    import numpy as np

    pos = surface.positions.astype(np.float64)
    extents = pos.max(axis=0) - pos.min(axis=0)
    across = extents * np.sqrt(np.clip(1.0 - wall.inward**2, 0.0, None))
    axis = np.zeros(3)
    axis[int(np.argmax(across))] = 1.0
    normal = np.cross(wall.inward, axis)
    normal /= np.linalg.norm(normal)
    side = float((pos.mean(axis=0) - wall.point) @ normal)
    step = NUDGE * _diagonal(surface) * (1.0 if side >= 0 else -1.0)
    return [float(v) for v in wall.point + step * normal], [float(v) for v in normal]


def along_normal(
    cut: Surface, wall: WallPoint, plane_normal: list[float], columns: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Where the normal crosses the cut's triangles: the distances from the wall, increasing from 0,
    and ``columns (P, k)`` there, up to where the line leaves the fluid."""
    import numpy as np

    cut.check()
    scale = _diagonal(cut)
    sideways = np.cross(np.asarray(plane_normal, dtype=np.float64), wall.inward)
    relative = cut.positions.astype(np.float64) - wall.point
    s, q = relative @ wall.inward, relative @ sideways
    # A corner exactly on the line is put a hair to one side, so every triangle the line crosses
    # has exactly two crossed edges.
    hair = 1e-9 * scale
    q = np.where(np.abs(q) < hair, hair, q)
    tri = cut.triangles.astype(np.int64)
    right = q[tri] > 0
    crossed = tri[right.any(axis=1) & ~right.all(axis=1)]
    values = columns.astype(np.float64)
    ends: list[np.ndarray] = []
    for i, j in ((0, 1), (1, 2), (2, 0)):
        one, two = crossed[:, i], crossed[:, j]
        cuts = (q[one] > 0) != (q[two] > 0)
        t = np.where(cuts, q[one] / np.where(cuts, q[one] - q[two], 1.0), np.nan)
        here = np.column_stack([s[one] + t * (s[two] - s[one])])
        there = values[one] + t[:, None] * (values[two] - values[one])
        ends.append(np.where(cuts[:, None], np.hstack([here, there]), np.nan))
    if crossed.shape[0] == 0:
        raise WallProfileInvalid("the fluid beside that point could not be cut; pick another point")
    stacked = np.stack(ends, axis=1)  # (triangles, 3 edges, 1 + k), one edge of each row not cut
    distance = stacked[:, :, 0]
    low, high = np.nanmin(distance, axis=1), np.nanmax(distance, axis=1)
    gap = GAP * scale
    reach, first = -math.inf, None
    for start, end in sorted(zip(low.tolist(), high.tolist(), strict=True)):
        if end < -10 * gap:
            continue  # fluid behind the wall (a thin wall, or a bend): not this profile's
        if first is None:
            if start > ON_WALL * scale:
                break
            first = reach = start
        if start > reach + gap:
            break
        reach = max(reach, end)
    if first is None:
        raise WallProfileInvalid("there is no fluid on the wall's normal there; pick another point")
    rows = stacked[~np.isnan(distance)]
    rows = rows[(rows[:, 0] >= first - gap) & (rows[:, 0] <= reach + gap)]
    rows = rows[np.argsort(rows[:, 0], kind="stable")]
    # Two triangles share each crossed edge and give it twice: one sample each.
    new = np.concatenate([[True], np.diff(rows[:, 0]) > 1e-7 * scale])
    group = np.cumsum(new) - 1
    counts = np.bincount(group)
    merged = np.stack(
        [np.bincount(group, weights=rows[:, k]) / counts for k in range(rows.shape[1])], axis=1
    )
    return merged[:, 0] - merged[0, 0], merged[:, 1:]


def clip(distance: np.ndarray, columns: np.ndarray, length: float) -> tuple[np.ndarray, np.ndarray]:
    """The profile up to ``length``, with a sample there when the profile goes past it."""
    import numpy as np

    if length >= float(distance[-1]):
        return distance, columns
    keep = distance < length
    last = [np.interp(length, distance, columns[:, k]) for k in range(columns.shape[1])]
    return np.append(distance[keep], length), np.vstack([columns[keep], last])


def wall_units(
    distance: np.ndarray, velocity: np.ndarray, inward: np.ndarray, stress: float, nu: float
) -> tuple[float, np.ndarray, np.ndarray]:
    """``(u_tau, y+, u+)`` from the kinematic wall shear stress ``stress`` = tau_w / rho (m2/s2),
    the kinematic viscosity and the velocity ``(n, 3)``, whose first row is the wall's own."""
    import numpy as np

    if not (math.isfinite(stress) and stress > 0 and math.isfinite(nu) and nu > 0):
        raise WallProfileInvalid("the wall shear stress is zero there, so y+ and u+ have no value")
    friction = math.sqrt(stress)
    relative = velocity - velocity[0]
    along = relative - (relative @ inward)[:, None] * inward
    return friction, distance * friction / nu, np.linalg.norm(along, axis=1) / friction
