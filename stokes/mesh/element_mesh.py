"""Cells given by their corners, and named sets of faces, made into the mesh `fluent_file` works on.

Most programs write a volume mesh as a list of tetrahedra, pyramids, prisms and hexahedra, with the
boundaries as triangles and quadrilaterals lying on them. OpenFOAM, and everything after the import
here, works with faces that know the cell on either side. This module finds them.

The input is untrusted: a corner that is no point, a cell of no volume and a face between more than
two cells are refused by name.

Headless; numpy only.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import pairwise
from typing import TYPE_CHECKING

from stokes.mesh.fluent_file import FluentMesh, VolumeFileError, Zone

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

    F64 = npt.NDArray[np.float64]
    I64 = npt.NDArray[np.int64]

#: Corners -> the faces of a cell with that many, each turned outwards or each inwards. Which of the
#: two is found from the cell's volume, since programs differ.
SHAPES: dict[int, tuple[tuple[int, ...], ...]] = {
    4: ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)),
    5: ((0, 3, 2, 1), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)),
    6: ((0, 2, 1), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)),
    8: ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)),
}
#: The name of outside faces that are in no set of the file.
REST = "unnamed"
#: What a boundary is when its name does not say: the person decides (`mesh.use_zones`).
UNKNOWN = "named"
_WORDS = (
    ("inlet", "velocity-inlet"),
    ("inflow", "velocity-inlet"),
    ("outlet", "pressure-outlet"),
    ("outflow", "pressure-outlet"),
    ("symm", "symmetry"),
    ("wall", "wall"),
)


@dataclass(frozen=True)
class Volume:
    """One body of the file."""

    name: str
    kind: str
    """``fluid`` or ``solid``."""


@dataclass(frozen=True)
class FaceSet:
    """One named boundary: its faces' corners, padded to four with -1."""

    name: str
    corners: I64
    type: str = ""
    """The boundary type where the file says one; else the name decides (`type_of`)."""
    inside: str = "wall"
    """What its faces between two cells are: a sheet drawn inside the mesh keeps the cells on its
    two sides apart. "" leaves them out of the set."""


@dataclass(frozen=True)
class NamedFaces:
    """A `FaceSet` whose faces have been found in the mesh."""

    name: str
    type: str
    inside: str
    members: I64


def type_of(name: str) -> str:
    """The boundary type a name says, or `UNKNOWN`."""
    low = name.lower()
    return next((kind for word, kind in _WORDS if word in low), UNKNOWN)


def assemble(
    points: F64, cells: list[tuple[I64, I64]], volumes: list[Volume], sets: list[FaceSet]
) -> tuple[FluentMesh, int]:
    """The mesh, and how many of the sets' faces lie on no cell.

    ``cells`` holds blocks of one shape: the corners, a row for each cell, and the index of each
    cell's volume. Points that no cell has are left out.
    """
    import numpy as np

    if not cells:
        raise VolumeFileError("the file has no volume cells in it; this looks like a surface mesh")
    points, cells, sets = _compact(points, cells, sets)
    total = sum(len(corners) for corners, _ in cells)
    of = np.concatenate([volume for _, volume in cells])
    faces, cell = _faces(points, cells)
    keys = np.sort(faces, axis=1)
    order = np.lexsort((cell, *keys.T[::-1]))
    keys, faces, cell = keys[order], faces[order], cell[order]
    same = (keys[1:] == keys[:-1]).all(axis=1)
    if (same[1:] & same[:-1]).any():
        raise VolumeFileError("a face of the mesh belongs to more than two cells")
    # Of a pair the lower-numbered cell comes first, and its face is the one kept
    first = np.flatnonzero(np.concatenate([[True], ~same]))
    paired = np.concatenate([same, [False]])[first]
    neighbour = np.full(first.size, -1, dtype=np.int64)
    neighbour[paired] = cell[first[paired] + 1]
    faces, keys, owner = faces[first], keys[first], cell[first]

    corners = (faces >= 0).sum(axis=1)
    offsets = np.concatenate([[0], np.cumsum(corners)])
    mesh = FluentMesh(points, faces[faces >= 0], offsets, owner, neighbour, total)
    lost = _zones(mesh, keys, of, volumes, sets)
    for index, volume in enumerate(volumes):
        held = np.flatnonzero(of == index)
        if held.size:
            mesh.domains.append(Zone(index, volume.name, volume.kind, held))
    return mesh, lost


def _compact(
    points: F64, cells: list[tuple[I64, I64]], sets: list[FaceSet]
) -> tuple[F64, list[tuple[I64, I64]], list[FaceSet]]:
    import numpy as np

    used = np.zeros(len(points), dtype=bool)
    for corners, _ in cells:
        if corners.min() < 0 or corners.max() >= len(points):
            raise VolumeFileError("a cell names a point that is not in the file")
        ranked = np.sort(corners, axis=1)
        if (ranked[:, 1:] == ranked[:, :-1]).any():
            raise VolumeFileError("a cell names one point twice; save it as the shape it really is")
        used[corners.ravel()] = True
    # The last entry stands for -1, the place of the corner a triangle does not have. A point that
    # no cell has becomes -2, which no face of a cell holds either.
    where = np.full(len(points) + 1, -2, dtype=np.int64)
    where[-1] = -1
    where[:-1][used] = np.arange(int(used.sum()))
    blocks = [(where[corners], volume) for corners, volume in cells]
    return points[used], blocks, [replace(s, corners=where[s.corners]) for s in sets]


def _faces(points: F64, cells: list[tuple[I64, I64]]) -> tuple[I64, I64]:
    """Every cell's faces, padded to four corners and turned outwards, and the cell of each."""
    import numpy as np

    rows, owners, begin = [], [], 0
    for corners, _ in cells:
        count = len(corners)
        # About the first corner, or a small cell far from the origin loses its digits
        at = points[corners] - points[corners[:, :1]]
        volume = np.zeros(count)
        made = []
        for shape in SHAPES[corners.shape[1]]:
            for second, third in pairwise(shape[1:]):
                normal = np.cross(at[:, second], at[:, third])
                volume += np.einsum("ij,ij->i", at[:, shape[0]], normal)
            held = np.full((count, 4), -1, dtype=np.int64)
            held[:, : len(shape)] = corners[:, shape]
            made.append(held)
        if not np.isfinite(volume).all() or (volume == 0.0).any():
            raise VolumeFileError("a cell of the mesh has no volume")
        inwards = volume < 0.0
        for held, shape in zip(made, SHAPES[corners.shape[1]], strict=True):
            back = [0, *range(len(shape) - 1, 0, -1), *range(len(shape), 4)]
            held[inwards] = held[inwards][:, back]
            rows.append(held)
            owners.append(np.arange(begin, begin + count))
        begin += count
    return np.concatenate(rows), np.concatenate(owners)


def _zones(mesh: FluentMesh, keys: I64, of: I64, volumes: list[Volume], sets: list[FaceSet]) -> int:
    """Put every face in one zone, and count the sets' faces that are on no cell."""
    import numpy as np

    found, lost = [], 0
    for held in sets:
        at = _places(keys, np.sort(held.corners, axis=1), len(mesh.points))
        lost += int((at < 0).sum())
        members = np.unique(at[at >= 0])
        found.append(NamedFaces(held.name, held.type or type_of(held.name), held.inside, members))
    name_faces(mesh, of, volumes, found)
    return lost


def name_faces(mesh: FluentMesh, of: I64, volumes: list[Volume], sets: list[NamedFaces]) -> None:
    """Put every face in one zone: the file's sets first, then what lies between two bodies, the
    outside that has no name, and the faces inside a body."""
    import numpy as np

    free = np.ones(mesh.owner.size, dtype=bool)
    outside = mesh.neighbour < 0

    def add(name: str, kind: str, members: I64) -> None:
        if members.size:
            mesh.faces.append(Zone(len(mesh.faces) + 1, name, kind, members))
            free[members] = False

    for held in sets:
        found = held.members[free[held.members]]
        add(held.name, held.type, found[outside[found]])
        if held.inside:
            add(held.name, held.inside, found[~outside[found]])
    mine = of[mesh.owner]
    theirs = np.where(outside, -1, of[mesh.neighbour])
    between = np.flatnonzero(free & ~outside & (mine != theirs))
    pairs = np.stack([mine[between], theirs[between]], axis=1)
    for a, b in np.unique(pairs, axis=0).tolist():
        kind = "interior" if volumes[a].kind == volumes[b].kind == "fluid" else "wall"
        name = f"{volumes[a].name}_to_{volumes[b].name}"
        add(name, kind, between[(pairs == (a, b)).all(axis=1)])
    add(REST, UNKNOWN, np.flatnonzero(free & outside))
    add("interior", "interior", np.flatnonzero(free))


def outside_faces(points: F64, cells: list[tuple[I64, I64]]) -> I64:
    """The faces that only one of these cells has, padded to four corners with -1."""
    import numpy as np

    faces, _ = _faces(points, cells)
    _, first, times = np.unique(
        np.sort(faces, axis=1), axis=0, return_index=True, return_counts=True
    )
    once: I64 = faces[first[times == 1]]
    return once


def _places(keys: I64, wanted: I64, points: int) -> I64:
    """The row of ``keys`` (each there once) that equals each row of ``wanted``, or -1."""
    import numpy as np

    # A boundary is a small part of the mesh, so only the faces on its own points are compared
    on = np.zeros(points + 2, dtype=bool)
    on[wanted.ravel()] = True
    near = np.flatnonzero(on[keys].all(axis=1))
    _, number = np.unique(np.concatenate([keys[near], wanted]), axis=0, return_inverse=True)
    number = number.reshape(-1)
    row = np.full(number.size, -1, dtype=np.int64)
    row[number[: near.size]] = near
    return row[number[near.size :]]
