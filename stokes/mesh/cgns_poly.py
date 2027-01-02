"""Cells of any shape in a CGNS file: faces as loops of points, cells as lists of faces.

``NGON_n`` holds the faces and ``NFACE_n`` the cells, each face with a sign that says whether its
normal leaves the cell (CGNS SIDS, section 7.3). Older files have only the faces, with the two cells
of each in ``ParentElements``.

The signs are not trusted: programs differ. Every cell's volume is worked out from them, and when
one is not positive the faces are turned by where the cells lie.

Headless; numpy only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from stokes.mesh.cgns_tree import CgnsFileError
from stokes.mesh.fluent_file import FluentMesh

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

    F64 = npt.NDArray[np.float64]
    I64 = npt.NDArray[np.int64]


@dataclass(frozen=True)
class Poly:
    """One zone's faces and cells. Points, faces and cells count from nought within the zone."""

    numbers: I64
    """The element number of each face, rising."""
    nodes: I64
    offsets: I64
    of_face: I64
    """Every side of a face that a cell has: the face, the cell, and 1 or -1 for its way round."""
    of_cell: I64
    way: I64
    cells: int
    cell_numbers: I64


def places(numbers: I64, wanted: I64) -> I64:
    """Where each wanted element is in the rising list of numbers, or -1."""
    import numpy as np

    if not numbers.size:
        return np.full(wanted.size, -1, dtype=np.int64)
    at = np.minimum(np.searchsorted(numbers, wanted), numbers.size - 1)
    return np.where(numbers[at] == wanted, at, -1)


def sides_of(numbers: I64, refs: I64, offsets: I64) -> tuple[I64, I64, I64]:
    """The sides of the faces from the cells' lists of signed face numbers."""
    import numpy as np

    face = places(numbers, np.abs(refs))
    if (face < 0).any():
        raise CgnsFileError("a cell names a face that is not in the file")
    return face, np.repeat(np.arange(offsets.size - 1), np.diff(offsets)), np.sign(refs)


def sides_of_parents(parents: I64, cells: int) -> tuple[I64, I64, I64]:
    """The sides of the faces from the two cells each names; the normal leaves the first."""
    import numpy as np

    held = parents > 0
    first = int(parents[held].min()) if held.any() else 0
    row, face = np.nonzero(held)
    cell = parents[row, face] - first
    if not cell.size or cell.max() >= cells:
        raise CgnsFileError("a face names a cell that is not in the file")
    return face, cell, np.where(row == 0, 1, -1)


def joined(points: F64, zones: list[Poly], first_point: list[int], same: I64) -> FluentMesh:
    """All the zones as one mesh, still apart where they meet: `fluent_file.bodies` joins them.

    ``same`` gives the one number of points that are the same point.
    """
    import numpy as np

    nodes, offsets, sides, at_face, at_cell, at_node = [], [], [], 0, 0, 0
    for zone, begin in zip(zones, first_point, strict=True):
        nodes.append(same[zone.nodes + begin])
        offsets.append(zone.offsets[:-1] + at_node)
        sides.append(np.stack([zone.of_face + at_face, zone.of_cell + at_cell, zone.way]))
        at_face += zone.offsets.size - 1
        at_cell += zone.cells
        at_node += zone.nodes.size
    every = np.concatenate(nodes)
    starts = np.concatenate([*offsets, [at_node]])
    face, cell, way = np.concatenate(sides, axis=1)
    order = np.lexsort((cell, face))
    face, cell, way = face[order], cell[order], way[order]
    times = np.bincount(face, minlength=at_face)
    if (times < 1).any() or (times > 2).any():
        raise CgnsFileError("a face of the mesh belongs to no cell, or to more than two")
    begin_ = np.cumsum(times) - times
    owner, neighbour = cell[begin_], np.full(at_face, -1, dtype=np.int64)
    neighbour[times == 2] = cell[begin_[times == 2] + 1]
    if (owner == neighbour).any():
        raise CgnsFileError("a cell has one face twice")
    turn = _inwards(points, every, starts, owner, neighbour, at_cell, way[begin_] < 0)
    used, every = np.unique(_turned(every, starts, turn), return_inverse=True)
    return FluentMesh(points[used], every.reshape(-1), starts, owner, neighbour, at_cell)


def _turned(nodes: I64, offsets: I64, turn: npt.NDArray[np.bool_]) -> I64:
    """The faces' points, some faces the other way round from their first point."""
    import numpy as np

    counts = np.diff(offsets)
    rank = np.arange(nodes.size) - np.repeat(offsets[:-1], counts)
    back = np.where(rank == 0, 0, np.repeat(counts, counts) - rank)
    taken: I64 = nodes[
        np.repeat(offsets[:-1], counts) + np.where(np.repeat(turn, counts), back, rank)
    ]
    return taken


def _inwards(
    points: F64,
    nodes: I64,
    offsets: I64,
    owner: I64,
    neighbour: I64,
    cells: int,
    said: npt.NDArray[np.bool_],
) -> npt.NDArray[np.bool_]:
    """The faces whose normal enters their owner: as the file says, where that gives every cell a
    volume, or else by which side of the face the owner's middle is on."""
    import numpy as np

    area, middle = _areas(points, nodes, offsets)
    inner = np.flatnonzero(neighbour >= 0)
    cell = np.concatenate([owner, neighbour[inner]])
    count = np.bincount(cell, minlength=cells)
    every = np.concatenate([middle, middle[inner]])
    centre = np.stack([np.bincount(cell, every[:, k], cells) for k in range(3)], axis=1)
    centre /= count[:, None]

    def usable(turn: npt.NDArray[np.bool_]) -> bool:
        flux = np.where(turn, -1.0, 1.0)[:, None] * area
        out = np.einsum("ij,ij->i", flux, middle - centre[owner])
        into = -np.einsum("ij,ij->i", flux[inner], middle[inner] - centre[neighbour[inner]])
        volume = np.bincount(cell, np.concatenate([out, into]), cells)
        return bool((volume > 0.0).all())

    if usable(said):
        return said
    if usable(~said):
        return ~said
    seen: npt.NDArray[np.bool_] = np.einsum("ij,ij->i", area, middle - centre[owner]) < 0.0
    if not usable(seen):
        raise CgnsFileError("a cell of the mesh has no volume")
    return seen


def _areas(points: F64, nodes: I64, offsets: I64) -> tuple[F64, F64]:
    """Every face's area as a vector along its normal, and the mean of its points."""
    import numpy as np

    counts = np.diff(offsets)
    if (counts < 3).any():
        raise CgnsFileError("a face of the mesh has fewer than three points")
    first = np.repeat(points[nodes[offsets[:-1]]], counts, axis=0)
    at = points[nodes]
    after = np.arange(nodes.size) + 1
    after[offsets[1:] - 1] = offsets[:-1]
    # From the first point of each face, or a small face far from the origin loses its digits
    area = np.add.reduceat(np.cross(at - first, at[after] - first), offsets[:-1], axis=0) / 2.0
    return area, np.add.reduceat(at, offsets[:-1], axis=0) / counts[:, None]
