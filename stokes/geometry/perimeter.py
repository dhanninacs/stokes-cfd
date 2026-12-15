"""The wetted perimeter of an opening, from the display mesh (the Reynolds number's hydraulic
diameter, ``solve.flow_regime``).

The outline of a set of faces is the triangle edges only one of their triangles lies on, after
welding by position. **Wetted** means the part of it that touches a wall: an outline edge shared
with a *dry* face (a symmetry plane, a slip wall, another opening, a 2D side) is left out, so half a
pipe cut by a symmetry plane has the hydraulic diameter of the whole pipe. A circle is measured as
the polygon the display mesh makes of it, whose area and perimeter are both a little small; their
ratio, which is what the diameter needs, is off by the same small order (tested).

Only the opening's and the dry faces' triangles are welded, so a large part costs little.

Import rule: numpy and ``topology``.
"""

from __future__ import annotations

from collections.abc import Collection

import numpy as np

from stokes.geometry.mesh import PartMesh
from stokes.geometry.topology import Surface, edges_of, facets_of, surface_of


def opening(
    mesh: PartMesh, faces: Collection[int], dry: Collection[int] = ()
) -> tuple[float, float]:
    """``(area m2, wetted perimeter m)`` of ``faces``; the outline shared with ``dry`` faces does
    not count. The perimeter is 0 when no wall touches the opening."""
    whole = surface_of([mesh])
    inside = np.isin(whole.face, np.asarray(list(faces), dtype=np.int64))
    beside = np.isin(whole.face, np.asarray(list(dry), dtype=np.int64)) & ~inside
    keep = np.flatnonzero(inside | beside)
    if not inside.any():
        return 0.0, 0.0
    used, corners = np.unique(whole.triangles[keep], return_inverse=True)
    part = Surface(
        whole.positions[used],
        corners.reshape(-1, 3).astype(np.int64),
        whole.face[keep],
        whole.owner[keep],
        np.array([0, used.shape[0]], dtype=np.int64),
        whole.face_offset,
    )
    is_inside = inside[keep]
    area = float(facets_of(part).area[is_inside].sum())
    edges = edges_of(part)
    if edges.edge_count == 0:
        return area, 0.0
    sides_inside = is_inside[edges.side // 3].astype(np.int64)
    of_opening = np.add.reduceat(sides_inside, edges.start)
    outline = (of_opening == 1) & (edges.count == 1)
    return area, float(edges.length[outline].sum())


def faces_across(mesh: PartMesh, axis: int, within_degrees: float = 5.0) -> list[int]:
    """The faces whose mean normal lies along coordinate ``axis``: the two sides of a 2D domain."""
    surface = surface_of([mesh])
    facets = facets_of(surface)
    total = surface.face_total
    held = surface.face >= 0
    weighted = facets.normal[held] * facets.area[held][:, None]
    summed = np.zeros((total, 3), dtype=np.float64)
    np.add.at(summed, surface.face[held], weighted)
    length = np.linalg.norm(summed, axis=1)
    along = np.abs(summed[:, axis]) >= np.cos(np.radians(within_degrees)) * length
    return [int(f) for f in np.flatnonzero(along & (length > 0.0))]
