"""The element lists of an unstructured CGNS zone: cells, and the faces boundaries name by number.

Element kinds and their points are the standard's (CGNS SIDS, sections 3.3 and 7.3): the corners
come first, in the order `element_mesh.SHAPES` has them, and points on edges, faces and inside after
them. Every element of a zone has a number, which is what a boundary lists.

Headless; numpy only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from stokes.mesh.cgns_poly import Poly, places, sides_of, sides_of_parents
from stokes.mesh.cgns_tree import CgnsFileError, Node

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

    I64 = npt.NDArray[np.int64]

#: Element kind -> how many points it has, for each shape, by the corners of the shape.
_LINES = {2: 1, 3: 2, 4: 3, 24: 4, 40: 5}
_FACES = {
    3: {5: 3, 6: 6, 25: 9, 26: 10, 41: 12, 42: 15},
    4: {7: 4, 8: 8, 9: 9, 27: 12, 28: 16, 43: 16, 44: 25},
}
_CELLS = {
    4: {10: 4, 11: 10, 29: 16, 30: 20, 45: 22, 46: 34, 47: 35},
    5: {12: 5, 13: 14, 21: 13, 31: 21, 32: 29, 33: 30, 48: 29, 49: 50, 50: 55},
    6: {14: 6, 15: 15, 16: 18, 34: 24, 35: 38, 36: 40, 51: 33, 52: 66, 53: 75},
    8: {17: 8, 18: 20, 19: 27, 37: 32, 38: 56, 39: 64, 54: 44, 55: 98, 56: 125},
}
_MIXED, _NGON, _NFACE = 20, 22, 23
#: Kind -> (corners, points, whether it is a cell).
_KINDS = {
    kind: (corners, points, solid)
    for table, solid in ((_FACES, False), (_CELLS, True))
    for corners, kinds in table.items()
    for kind, points in kinds.items()
}
_POINTS = {**_LINES, **{kind: points for kind, (_, points, _s) in _KINDS.items()}}


@dataclass
class Elements:
    """What a zone is made of. Points count from nought within the zone."""

    cells: list[tuple[I64, I64]] = field(default_factory=list)
    """Blocks of one shape: the corners and the element number of each cell."""
    shells: list[tuple[I64, I64]] = field(default_factory=list)
    """Face elements: their numbers, and their corners padded to four with -1."""
    poly: Poly | None = None
    sections: list[tuple[str, I64]] = field(default_factory=list)
    """The lists of faces by the names the file gives them."""
    second: bool = False
    last: int = 0
    """The highest element number."""

    def __post_init__(self) -> None:
        self._sorted: tuple[I64, I64] | None = None

    def loops(self, wanted: I64) -> I64:
        """The corners of the faces of these numbers, padded with -1; a row of -1 for a number that
        is no face."""
        import numpy as np

        if self.poly is not None:
            at = places(self.poly.numbers, wanted)
            count = np.where(at >= 0, np.diff(self.poly.offsets)[at], 0)
            rows = np.full((wanted.size, int(count.max(initial=1))), -1, dtype=np.int64)
            held = np.arange(rows.shape[1]) < count[:, None]
            start = np.repeat(self.poly.offsets[:-1][at], count)
            rows[held] = self.poly.nodes[
                start + np.broadcast_to(np.arange(rows.shape[1]), rows.shape)[held]
            ]
            return rows
        if self._sorted is None:
            numbers = np.concatenate([n for n, _ in self.shells] or [np.empty(0, dtype=np.int64)])
            corners = np.concatenate([c for _, c in self.shells] or [np.empty((0, 4), np.int64)])
            order = np.argsort(numbers)
            self._sorted = numbers[order], corners[order]
        numbers, corners = self._sorted
        at = places(numbers, wanted)
        found = np.full((wanted.size, corners.shape[1]), -1, dtype=np.int64)
        found[at >= 0] = corners[at[at >= 0]]
        return found


def read_elements(zone: Node, points: int, cells: int) -> Elements:
    """The elements of a zone that says it has so many points and cells."""
    import numpy as np

    out = Elements()
    polygons: list[tuple[int, str, I64, I64, Node]] = []
    polyhedra: list[tuple[int, I64, I64]] = []
    for node in zone.children("Elements_t"):
        kind = int(node.whole().ravel()[0])
        first, last = _range(node)
        listed = node.named("ElementConnectivity")
        if listed is None:
            raise CgnsFileError(f"the element list {node.name!r} is empty")
        out.last = max(out.last, last)
        flat, numbers = listed.whole().ravel(), np.arange(first, last + 1)
        if kind in (_NGON, _NFACE):
            flat, offsets = _split(node, flat, numbers.size)
            if kind == _NGON:
                polygons.append((first, node.name, flat - 1, offsets, node))
            else:
                polyhedra.append((first, flat, offsets))
        elif kind == _MIXED:
            _, offsets = _split(node, flat, numbers.size, mixed=True)
            kinds = flat[offsets[:-1]]
            for one in np.unique(kinds).tolist():
                rows = np.flatnonzero(kinds == one)
                count = _POINTS.get(one, 0)
                if (np.diff(offsets)[rows] != count + 1).any():
                    raise CgnsFileError(f"the element list {node.name!r} does not add up")
                _add(
                    out,
                    one,
                    flat[offsets[rows][:, None] + 1 + np.arange(count)],
                    numbers[rows],
                    node,
                )
        else:
            count = _POINTS.get(kind, 0)
            if not count or flat.size != count * numbers.size:
                raise CgnsFileError(
                    f"the element list {node.name!r} is of a kind Stokes cannot read"
                )
            _add(out, kind, flat.reshape(-1, count), numbers, node)
    if polygons:
        out.poly = _poly(out, polygons, polyhedra, points, cells)
    if len(out.sections) < 2:
        out.sections = []  # one list of every face names nothing
    found = out.poly.cells if out.poly else sum(len(c) for c, _ in out.cells)
    if not found:
        raise CgnsFileError("the file has no volume cells in it; this looks like a surface mesh")
    if found != cells:
        raise CgnsFileError(
            f"the zone {zone.name!r} says it has {cells} cells and lists {found}; save it again"
        )
    return out


def _range(node: Node) -> tuple[int, int]:
    held = node.named("ElementRange")
    ends = held.whole().ravel().tolist() if held else []
    if len(ends) != 2 or not 0 < ends[0] <= ends[1]:
        raise CgnsFileError(f"the element list {node.name!r} has no usable range")
    return int(ends[0]), int(ends[1])


def _add(out: Elements, kind: int, rows: I64, numbers: I64, node: Node) -> None:
    import numpy as np

    if kind in _LINES:
        return
    corners, points, solid = _KINDS[kind]
    out.second = out.second or points > corners
    held = rows[:, :corners] - 1
    if solid:
        out.cells.append((held, numbers))
        return
    out.shells.append((numbers, np.pad(held, ((0, 0), (0, 4 - corners)), constant_values=-1)))
    out.sections.append((node.name, numbers))


def _split(node: Node, flat: I64, count: int, *, mixed: bool = False) -> tuple[I64, I64]:
    """The values of a list whose entries differ in length, and where each entry starts.

    Files from before CGNS 4 have no list of starts: each entry begins with its length, or in a
    mixed list with its kind, and the only way through is from one to the next.
    """
    import numpy as np

    held = node.named("ElementStartOffset")
    if held is not None:
        starts = held.whole().ravel()
        good = starts.size == count + 1 and starts[0] == 0 and starts[-1] == flat.size
        if not good or (np.diff(starts) < 1).any():
            raise CgnsFileError(f"the element list {node.name!r} does not add up")
        return flat, starts
    values, at, places_ = flat.tolist(), 0, [0]
    for _ in range(count):
        size = (_POINTS.get(values[at], -1) if mixed else values[at]) if at < len(values) else -1
        if size < 1:
            raise CgnsFileError(f"the element list {node.name!r} does not add up")
        at += size + 1
        places_.append(at)
    if at != len(values):
        raise CgnsFileError(f"the element list {node.name!r} does not add up")
    starts = np.array(places_, dtype=np.int64)
    if mixed:
        return flat, starts
    kept = np.ones(flat.size, dtype=bool)
    kept[starts[:-1]] = False
    return flat[kept], starts - np.arange(count + 1)


def _poly(
    out: Elements,
    polygons: list[tuple[int, str, I64, I64, Node]],
    polyhedra: list[tuple[int, I64, I64]],
    points: int,
    cells: int,
) -> Poly:
    import numpy as np

    if out.cells:
        raise CgnsFileError("a zone has polyhedra beside plain elements; save it with one kind")
    polygons.sort(key=lambda held: held[0])
    polyhedra.sort(key=lambda held: held[0])
    numbers = np.concatenate([f + np.arange(o.size - 1) for f, _, _, o, _ in polygons])
    nodes = np.concatenate([n for _, _, n, _, _ in polygons])
    if (np.diff(numbers) < 1).any():
        raise CgnsFileError("two faces of the mesh have one number")
    if nodes.min() < 0 or nodes.max() >= points:
        raise CgnsFileError("a face names a point that is not in the file")
    out.sections = [(name, f + np.arange(o.size - 1)) for f, name, _, o, _ in polygons]
    offsets = _end_to_end([o for _, _, _, o, _ in polygons])
    if polyhedra:
        refs = np.concatenate([r for _, r, _ in polyhedra])
        starts = _end_to_end([o for _, _, o in polyhedra])
        held = np.concatenate([f + np.arange(o.size - 1) for f, _, o in polyhedra])
        sides = sides_of(numbers, refs, starts)
        return Poly(numbers, nodes, offsets, *sides, held.size, held)
    parents = [node.named("ParentElements") for *_, node in polygons]
    both = [p.whole() for p in parents if p is not None]
    if len(both) != len(polygons) or any(p.ndim != 2 or p.shape[0] != 2 for p in both):
        raise CgnsFileError("the file has faces and does not say which cells they belong to")
    sides = sides_of_parents(np.concatenate(both, axis=1), cells)
    if sides[0].max() >= numbers.size:
        raise CgnsFileError("the file has faces and does not say which cells they belong to")
    return Poly(numbers, nodes, offsets, *sides, cells, np.empty(0, dtype=np.int64))


def _end_to_end(offsets: list[I64]) -> I64:
    import numpy as np

    counts = np.concatenate([np.diff(o) for o in offsets])
    return np.concatenate([[0], np.cumsum(counts)])
