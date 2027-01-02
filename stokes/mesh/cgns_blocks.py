"""The regular blocks of a CGNS file: cells, boundary faces and joints from index ranges.

A structured zone has no list of cells. Its points are numbered with the first index running
fastest, a cell is the eight points from one index to the next in each direction, and a boundary is
a range of points with one index held still (CGNS SIDS, sections 3 and 9).

Headless; numpy only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from stokes.mesh.cgns_tree import CgnsFileError

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

    I64 = npt.NDArray[np.int64]


def _numbers(size: I64) -> I64:
    """The number of every point, by ``[i, j, k]``."""
    import numpy as np

    return np.arange(int(size.prod()), dtype=np.int64).reshape(tuple(size), order="F")


def cells(size: I64) -> I64:
    """The corners of every cell, in the order an element of eight corners has them."""
    import numpy as np

    at = _numbers(size)
    low, high = slice(None, -1), slice(1, None)
    ring = ((low, low), (high, low), (high, high), (low, high))
    corners = [at[i, j, k] for k in (low, high) for i, j in ring]
    return np.stack([c.ravel(order="F") for c in corners], axis=1)


def points_of(size: I64, index: I64) -> I64:
    """The numbers of points given by one-based ``(n, 3)`` indices."""
    if (index < 1).any() or (index > size).any():
        raise CgnsFileError("a boundary names a point outside its block")
    at = index - 1
    numbers: I64 = at[:, 0] + size[0] * (at[:, 1] + size[1] * at[:, 2])
    return numbers


def faces(size: I64, ends: I64, still: int | None) -> I64:
    """The faces in a range of points, or none when it is not a piece of one side of a grid plane.

    ``still`` is the direction whose index is held, where the range is one of faces: those are
    numbered by their lowest corner, so the range ends one short of the last point.
    """
    import numpy as np

    low, high = np.minimum(ends[0], ends[1]), np.maximum(ends[0], ends[1])
    if still is not None:
        high = high + (np.arange(3) != still)
    held = np.flatnonzero(low == high)
    if (low < 1).any() or (high > size).any():
        raise CgnsFileError("a boundary names a point outside its block")
    if held.size != 1:
        return np.empty((0, 4), dtype=np.int64)
    plane = _numbers(size)[tuple(slice(a - 1, b) for a, b in zip(low, high, strict=True))]
    plane = plane.squeeze(axis=int(held[0]))
    rows = (plane[:-1, :-1], plane[1:, :-1], plane[1:, 1:], plane[:-1, 1:])
    return np.stack([r.ravel() for r in rows], axis=1)


def joint(size: I64, other: I64, ends: I64, donor: I64, turn: I64) -> tuple[I64, I64]:
    """The points of a joint between two blocks, and for each the point of the other block it is.

    ``turn`` says which direction of the other block each direction of this one runs along, and
    which way: ``other = T (this - begin) + its begin``.
    """
    import numpy as np

    if sorted(np.abs(turn).tolist()) != [1, 2, 3]:
        raise CgnsFileError("a joint between two blocks has no usable directions")
    step = np.where(ends[1] >= ends[0], 1, -1)
    runs = [np.arange(a, b + s, s) for a, b, s in zip(ends[0], ends[1], step, strict=True)]
    here = np.stack([g.ravel() for g in np.meshgrid(*runs, indexing="ij")], axis=1)
    there = np.empty_like(here)
    for axis, to in enumerate(turn.tolist()):
        way = 1 if to > 0 else -1
        there[:, abs(to) - 1] = way * (here[:, axis] - ends[0, axis]) + donor[0, abs(to) - 1]
    return points_of(size, here), points_of(other, there)
