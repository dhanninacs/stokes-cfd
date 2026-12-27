"""Cells of a chosen size along the edges of a boundary, smaller towards the edges' ends (ADR-0070).

The mesher takes sizes at points (`automaticSizing`'s ``sizesFrom``), so an edge becomes a line of
points close enough together that no cell on it is missed. The edges are read off the part's
display mesh: an edge of a boundary is where one of its triangles meets a triangle of another. That
works for any part, whether or not it has an exact model behind it. numpy only.
"""

from __future__ import annotations

import itertools
from typing import Any

from stokes.mesh.errors import MeshInvalid

SIZES_FILE = "constant/geometry/sizes.txt"
#: The most points written: about 60 MB of text, minutes of octree searches.
MAX_POINTS = 1_000_000
#: The share of an edge, from each end, over which the size grows from the end's to the middle's.
END_SHARE = 0.25
#: Cells halve, and one never comes out larger than asked, so a size between two halvings gets the
#: smaller. Between the ends and the middle the nearer is wanted: a size up to this much larger.
NEAREST = 1.4
#: Degrees a line turns by at the corner between two edges.
CORNER = 30.0


def edge_lines(
    positions: Any, triangles: Any, mine: Any, theirs: Any | None
) -> list[Any]:  # Any: numpy arrays
    """The lines where the triangles ``mine`` (a mask) meet ``theirs``, or any that are not mine.

    Each is an (n, 3) array of points in order, the first repeated at the end of a closed one, and
    ends where the line turns a corner.
    """
    import numpy as np

    points = np.asarray(positions, dtype="float64")
    span = float(np.linalg.norm(points.max(axis=0) - points.min(axis=0))) or 1.0
    # The display mesh repeats a vertex for every face it is on: weld by place
    _, first, weld = np.unique(
        np.round(points / (1e-7 * span)).astype("int64"),
        axis=0,
        return_index=True,
        return_inverse=True,
    )
    tri = weld.reshape(-1)[np.asarray(triangles).reshape(-1, 3)]
    mine = np.asarray(mine, dtype=bool)
    other = ~mine if theirs is None else np.asarray(theirs, dtype=bool) & ~mine
    pairs = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1)
    keys = pairs[:, 0] * (int(tri.max(initial=0)) + 1) + pairs[:, 1]
    shared = np.intersect1d(keys[np.tile(mine, 3)], keys[np.tile(other, 3)])
    base = int(tri.max(initial=0)) + 1
    links: dict[int, list[int]] = {}
    for key in shared.tolist():
        a, b = divmod(key, base)
        links.setdefault(a, []).append(b)
        links.setdefault(b, []).append(a)

    lines: list[Any] = []
    left = {(min(a, b), max(a, b)) for a, near in links.items() for b in near}
    # From every end first, then what is left is closed loops
    starts = [p for p in sorted(links) if len(links[p]) != 2] + sorted(links)
    for start in starts:
        for step in links[start]:
            if (min(start, step), max(start, step)) not in left:
                continue
            line, at, onward = [start], start, step
            while True:
                left.discard((min(at, onward), max(at, onward)))
                line.append(onward)
                at = onward
                ahead = [p for p in links[at] if (min(at, p), max(at, p)) in left]
                if len(links[at]) != 2 or not ahead:
                    break
                onward = ahead[0]
            lines += _at_corners(points[first[line]])
    return lines


def _at_corners(line: Any) -> list[Any]:
    """The line cut where it turns by more than `CORNER`: the rim of a square face is four edges."""
    import numpy as np

    ways = np.diff(line, axis=0)
    ways /= np.linalg.norm(ways, axis=1)[:, None]
    closed = len(line) > 2 and bool(np.allclose(line[0], line[-1]))
    before = np.roll(ways, 1, axis=0)
    turns = np.flatnonzero(np.einsum("ij,ij->i", before, ways) < np.cos(np.radians(CORNER)))
    if not closed:
        turns = turns[turns > 0]
    if len(turns) == 0:
        return [line]
    if closed:
        # Begin at the first corner, so that no edge runs through the start
        line = np.concatenate([line[turns[0] : -1], line[: turns[0] + 1]])
        turns = turns - turns[0]
    cuts = sorted({0, *turns.tolist(), len(line) - 1})
    return [line[a : b + 1] for a, b in itertools.pairwise(cuts)]


def sizes_along(line: Any, size: float, end_size: float, distance: float) -> Any:
    """Points along one line with the size wanted at each, (n, 4); to ``distance`` round it."""
    import numpy as np

    steps = np.linalg.norm(np.diff(line, axis=0), axis=1)
    at = np.concatenate([[0.0], np.cumsum(steps)])
    length = float(at[-1])
    if length <= 0.0:
        return np.zeros((0, 4))
    closed = bool(np.allclose(line[0], line[-1]))
    graded = 0.0 < end_size < size and not closed

    def wanted(s: float) -> float:
        if not graded:
            return size
        share = min(s, length - s) / (END_SHARE * length)
        between = end_size + (size - end_size) * min(1.0, share)
        return end_size if share <= 0.0 else min(size, NEAREST * between)

    places, s = [], 0.0
    while s < length:
        places.append(s)
        s += 0.5 * wanted(s)
        if len(places) > MAX_POINTS:
            break
    places.append(length)
    where = np.asarray(places)
    middle = np.stack([np.interp(where, at, line[:, i]) for i in range(3)], axis=1)
    values = np.asarray([wanted(x) for x in places])
    if distance <= 0.5 * float(values.min()):
        return np.column_stack([middle, values])
    out: list[Any] = []
    written = 0
    for point, value in zip(middle, values, strict=True):
        n = int(np.ceil(distance / (0.5 * value)))
        written += (2 * n + 1) ** 3
        if written > 2 * MAX_POINTS:  # a ball fills about half of its box
            raise _too_many()
        grid = np.linspace(-distance, distance, 2 * n + 1)
        ball = np.stack(np.meshgrid(grid, grid, grid, indexing="ij"), axis=-1).reshape(-1, 3)
        ball = ball[np.linalg.norm(ball, axis=1) <= distance * 1.0001]
        out.append(np.column_stack([point + ball, np.full(len(ball), value)]))
    return np.concatenate(out)


def _too_many() -> MeshInvalid:
    return MeshInvalid(
        "the edges to refine need too many cells for one mesh; use a larger cell size or a "
        "shorter distance",
        details={"code": "mesh.invalid", "parameter": "distance"},
    )


def sizes_text(chunks: list[Any]) -> str:
    """The file the mesher reads: a count and one ``(x y z size)`` a line."""
    import numpy as np

    from stokes.mesh.drivers.refine_entries import CFMESH_NUDGE

    rows = np.concatenate(chunks) if chunks else np.zeros((0, 4))
    if len(rows) > MAX_POINTS:
        raise _too_many()
    # A hair over the size asked for, as every size given to cfMesh is: at the size itself the
    # octree's halving misses by its rounding and stops a level early.
    rows = rows * np.asarray([1.0, 1.0, 1.0, CFMESH_NUDGE])
    lines = "\n".join(f"({x:.9g} {y:.9g} {z:.9g} {s:.6g})" for x, y, z, s in rows.tolist())
    return f"{len(rows)}\n(\n{lines}\n)\n"


def joined_sizes(text: str, rows: Any) -> str:
    """``text``, a file of :func:`sizes_text` or empty, with ``rows`` of x, y, z and size added."""
    more = sizes_text([rows] if len(rows) else [])
    if not text:
        return more
    held, added = (part.split("\n")[2:-2] for part in (text, more))
    lines = [line for line in (*held, *added) if line]
    if len(lines) > MAX_POINTS:
        raise _too_many()
    return "\n".join([str(len(lines)), "(", *lines, ")", ""])
