"""What each cell of a finished mesh is: its shape, the boundary layer it is in, and its size.

OpenFOAM's files name no cell types: they list the points of every face and the cells on its two
sides. The shape follows from the number of faces of each kind (`fluent_mesh.cell_shapes`).

A **layer** cell is found by walking off the walls: from a face on a wall through its cell to the
face across from it, one with as many points that shares none of them, and on into the next cell,
for as long as the cells are prisms (about a side for each edge of the wall's face, and both ends
alike) and flat against the wall. The first cell that is about as high as it is wide ends the
stack, and so does one much thinner or higher than the one below it: layers grow outwards, slowly.

The input is untrusted and checked by the reader. Works on whole arrays.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    import numpy as np
    import numpy.typing as npt

    from stokes_agent.fluent_mesh import FoamMesh

    F64 = npt.NDArray[np.float64]
    I64 = npt.NDArray[np.int64]
    U8 = npt.NDArray[np.uint8]

#: The shapes, by the number that stands for each.
SHAPES: tuple[str, ...] = ("polyhedron", "tetrahedron", "pyramid", "prism", "hexahedron")
#: Fluent's numbers for them, as `fluent_mesh.cell_shapes` answers.
_FROM_FLUENT = {7: 0, 2: 1, 5: 2, 6: 3, 4: 4}
#: A cell higher than this share of its width along the wall is no layer.
FLAT = 0.75
#: Layers grow outwards, and not by much: the height of one over that of the one below it.
SHRINK, GROW = 0.6, 2.0
#: Two sides of a layer cell may be one face, or one side two, where a stack meets an opening.
UNEVEN = 2
#: The far face is about as large as the near one (the logarithm of their ratio), which the first
#: polyhedra above the layers are not.
SPREAD = 0.25
MOST_LAYERS = 100


@dataclass(frozen=True)
class CellKinds:
    """One entry per cell."""

    shape: U8
    layer: U8
    """1 for the cell on the wall, 2 for the next; 0 for a cell in no layer."""
    size: F64
    """The longest side of the box round the cell, in metres."""

    def counts(self) -> dict[str, int]:
        """How many cells of each kind there are; a cell in a layer counts as that only."""
        import numpy as np

        free = self.layer == 0
        out = {"layer": int(np.count_nonzero(~free))}
        out |= {n: int(np.count_nonzero(free & (self.shape == k))) for k, n in enumerate(SHAPES)}
        return {name: count for name, count in out.items() if count}


def _spread(first: I64, count: I64) -> tuple[I64, I64]:
    """`first[i] .. first[i] + count[i]` for every i, one after the other, and which i
    each is of."""
    import numpy as np

    of = np.repeat(np.arange(count.size), count)
    start = np.repeat(first - np.concatenate([[0], np.cumsum(count)[:-1]]), count)
    return start + np.arange(of.size), of


def _across(mesh: FoamMesh, sides: tuple[I64, I64], face: I64, cell: I64) -> I64:
    """The face of each cell across from the one given: as many points, none of them shared.
    -1 where there is no such face, or more than one."""
    import numpy as np

    first, faces = sides
    count = np.diff(mesh.offsets)
    sides_of = first[cell + 1] - first[cell]
    closed = np.abs(sides_of - count[face] - 2) <= UNEVEN
    at, of = _spread(first[cell], first[cell + 1] - first[cell])
    other = faces[at]
    same = (other != face[of]) & (count[other] == count[face[of]]) & closed[of]
    other, of = other[same], of[same]
    points = max(mesh.points.shape[0], 1)
    mine, whose = _spread(mesh.offsets[face], count[face])
    theirs, pair = _spread(mesh.offsets[other], count[other])
    held = whose * points + mesh.nodes[mine]
    met = np.isin(of[pair] * points + mesh.nodes[theirs], held)
    apart = np.bincount(pair[met], minlength=other.size) == 0
    other, of = other[apart], of[apart]
    out = np.full(face.size, -1, dtype=np.int64)
    out[of] = other
    out[np.bincount(of, minlength=face.size) != 1] = -1
    return out


def _layers(mesh: FoamMesh, centre: F64, area: F64) -> U8:
    """The layer of every cell, 0 for none."""
    import numpy as np

    n = mesh.neighbour.size
    cell_of = np.concatenate([mesh.owner, mesh.neighbour])
    face_of = np.concatenate([np.arange(mesh.owner.size), np.arange(n)])
    order = np.argsort(cell_of, kind="stable")
    first = np.concatenate([[0], np.cumsum(np.bincount(cell_of, minlength=mesh.cells))])
    sides = (first, face_of[order])

    walls = [
        np.arange(p.start, p.start + p.size)
        for p in mesh.patches
        if p.type.lower().endswith("wall")
    ]
    face = np.concatenate(walls) if walls else np.zeros(0, dtype=np.int64)
    layer = np.zeros(mesh.cells, dtype=np.uint8)
    cell = mesh.owner[face]
    below = np.zeros(face.size)
    size = np.linalg.norm(area, axis=1)
    for depth in range(1, MOST_LAYERS + 1):
        if not face.size:
            break
        top = _across(mesh, sides, face, cell)
        ok = top >= 0
        face, cell, top, below = face[ok], cell[ok], top[ok], below[ok]
        across = np.einsum("ij,ij->i", centre[top] - centre[face], area[face])
        height = np.abs(across) / np.maximum(size[face], 1e-300)
        ok = (height < FLAT * np.sqrt(size[face])) & (height > SHRINK * below) & (layer[cell] == 0)
        ok &= (depth == 1) | (height < GROW * below)
        ok &= np.abs(np.log(np.maximum(size[top], 1e-300) / size[face])) < SPREAD
        face, cell, top, height = face[ok], cell[ok], top[ok], height[ok]
        layer[cell] = depth
        ok = top < n
        face, cell, below = top[ok], cell[ok], height[ok]
        cell = np.where(mesh.owner[face] == cell, mesh.neighbour[face], mesh.owner[face])
    return layer


def kinds_of(mesh: FoamMesh) -> CellKinds:
    """Every cell's shape, layer and size."""
    import numpy as np

    from stokes_agent.fluent_mesh import cell_shapes

    count = np.diff(mesh.offsets)
    starts = mesh.offsets[:-1]
    corner = mesh.points[mesh.nodes]
    centre = np.add.reduceat(corner, starts, axis=0) / count[:, None]
    after = np.arange(1, mesh.nodes.size + 1)
    after[mesh.offsets[1:] - 1] = starts
    area = 0.5 * np.add.reduceat(np.cross(corner, corner[after]), starts, axis=0)

    low, high = (np.full((mesh.cells, 3), v) for v in (np.inf, -np.inf))
    least, most = (f.reduceat(corner, starts, axis=0) for f in (np.minimum, np.maximum))
    n = mesh.neighbour.size
    for cells, faces in ((mesh.owner, slice(None)), (mesh.neighbour, slice(0, n))):
        np.minimum.at(low, cells, least[faces])
        np.maximum.at(high, cells, most[faces])
    fluent = cell_shapes(mesh)
    shape = np.zeros(mesh.cells, dtype=np.uint8)
    for number, mine in _FROM_FLUENT.items():
        shape[fluent == number] = mine
    return CellKinds(shape, _layers(mesh, centre, area), (high - low).max(axis=1))


def read_kinds(case: Path) -> CellKinds:
    """The kinds of the cells of a case's own mesh."""
    from stokes_agent.fluent_mesh import read

    return kinds_of(read(case))
