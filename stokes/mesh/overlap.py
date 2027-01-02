"""Bodies that reach into each other, found before they are meshed each on its own.

A body meshed on its own is the whole body. Where two share space both meshes fill it, their facing
walls lie apart, and the run stops at the first coupled step with words about patches that are not
geometrically similar (measured 2027-01-02: a plate 3 mm into a 10 mm channel meshed without a
word). So the walls that face another body are probed a quarter of a cell to each side: a point
inside both bodies is space they share.

Import rule: numpy only. Headless.
"""

from __future__ import annotations

from typing import Any

#: How far off the wall is probed, in base cells: twice what the inside test is good to.
OFFSET = 0.25
#: The share of a pair's facing wall that has to be inside both. A curved wall two bodies were
#: tessellated along differently crosses itself a little everywhere and never this much.
SHARE = 0.2


def shared_space(
    corners: Any, neighbour: Any, index: int, columns: list[Any], base_size: float
) -> dict[int, float]:  # Any: numpy arrays, stokes.geometry.inside.Columns
    """`{other body: share}` of the walls of body ``index`` that lie inside another body.

    ``corners`` is the body's candidate triangles `(n, 3, 3)`, ``neighbour`` the body each faces
    (-1 for none) as :func:`stokes.mesh.conjugate.classify` says it, and ``columns`` the inside test
    of every body. Only shares of `SHARE` and more are returned. Winding does not matter."""
    import numpy as np

    normal = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    length = np.linalg.norm(normal, axis=1)
    step = OFFSET * base_size * normal / np.where(length > 0.0, length, 1.0)[:, None]
    centre = corners.mean(axis=1)
    found: dict[int, float] = {}
    for other in np.unique(neighbour[neighbour >= 0]).tolist():
        rows = np.flatnonzero(neighbour == other)
        both = np.zeros(len(rows), dtype=bool)
        for side in (1.0, -1.0):
            points = centre[rows] + side * step[rows]
            both |= columns[index].inside(points) & columns[other].inside(points)
        area = float(length[rows].sum())
        share = float(length[rows][both].sum()) / area if area > 0.0 else 0.0
        if share >= SHARE:
            found[int(other)] = share
    return found
