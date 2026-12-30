"""The gradient of a point field on the volume mesh, by least squares over the mesh's edges.

**Why not `vtkGradientFilter`**: on a polyhedron it is slow and wrong. Measured on VTK 9.6.2 with
the poly-hexcore mesh of a bent pipe (2026-12-30): 2.6 ms for each polyhedron against 0.008 ms for
each hexahedron, so 102,315 cells took 236 s; and for a field that is linear in space, whose
gradient every sound method gives exactly, the median error on the polyhedra was 90 %. On the
hexahedra it is exact, and this module agrees with it there.

**The method**: at each point, the gradient `g` that best fits the change along every mesh edge
that meets there, `min Σ ((g·d - Δf) / |d|)²`. Dividing by the edge's length makes each edge count
by its direction only, so the short edges across a boundary layer are not lost among the long ones
along the wall. It is exact for a linear field on cells of any shape, and on a grid of straight
lines it is the mean of the slopes on both sides, which is what the average over the cells round a
point gives.

A point whose edges all lie in one plane has no answer across it (a corner of a split face can be
one): it takes the mean of its neighbours' gradients. numpy only, but for reading VTK's arrays.
"""

from __future__ import annotations

import warnings
from typing import Any

import numpy as np

from stokes.log import fields, get_logger

log = get_logger(__name__)

#: The edges of VTK's linear cells by cell type, as pairs of the cell's own corners.
_EDGES: dict[int, tuple[tuple[int, int], ...]] = {
    10: ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3)),  # tetrahedron
    12: (  # hexahedron
        *((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4)),
        *((0, 4), (1, 5), (2, 6), (3, 7)),
    ),
    13: ((0, 1), (1, 2), (2, 0), (3, 4), (4, 5), (5, 3), (0, 3), (1, 4), (2, 5)),  # wedge
    14: ((0, 1), (1, 2), (2, 3), (3, 0), (0, 4), (1, 4), (2, 4), (3, 4)),  # pyramid
}
_POLYHEDRON = 42

#: A point's edges are taken to lie in one plane when the smallest eigenvalue of its 3x3 matrix is
#: under this share of the largest: about half a degree out of the plane.
_FLAT = 1e-4


def _numbers(array: Any, kind: type) -> np.ndarray:  # Any: a VTK data array
    from vtkmodules.util.numpy_support import vtk_to_numpy

    return np.asarray(vtk_to_numpy(array), dtype=kind)  # type: ignore[no-untyped-call]


def _cell_types(mesh: Any) -> np.ndarray:  # Any: vtkUnstructuredGrid
    """Each cell's VTK type. VTK 9.6 renamed the call and warns about the old one."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return _numbers(mesh.GetCellTypesArray(), np.int64)


def mesh_edges(mesh: Any) -> tuple[np.ndarray, np.ndarray] | None:  # Any: vtkUnstructuredGrid
    """Every edge of the mesh once, as the two arrays of its ends; None for a cell type whose edges
    are not known here (OpenFOAM's reader makes none)."""
    cells = mesh.GetCells()
    offsets = _numbers(cells.GetOffsetsArray(), np.int64)
    corners = _numbers(cells.GetConnectivityArray(), np.int64)
    types = _cell_types(mesh)
    starts: list[np.ndarray] = [np.zeros(0, dtype=np.int64)]
    ends: list[np.ndarray] = [np.zeros(0, dtype=np.int64)]
    for kind in np.unique(types):
        if kind == _POLYHEDRON:
            continue
        table = _EDGES.get(int(kind))
        if table is None:
            log.warning(
                "no gradient: a cell type without known edges", extra=fields(type=int(kind))
            )
            return None
        pairs = np.asarray(table, dtype=np.int64)
        first = offsets[:-1][types == kind][:, None]
        starts.append(corners[first + pairs[:, 0]].ravel())
        ends.append(corners[first + pairs[:, 1]].ravel())
    faces = mesh.GetPolyhedronFaces()
    if faces is not None and faces.GetNumberOfCells() > 0:
        around = _numbers(faces.GetConnectivityArray(), np.int64)
        bounds = _numbers(faces.GetOffsetsArray(), np.int64)
        after = np.arange(1, around.size + 1)
        after[bounds[1:] - 1] = bounds[:-1]  # a face's last corner is joined to its first
        starts.append(around)
        ends.append(around[after])
    a, b = np.concatenate(starts), np.concatenate(ends)
    many = int(mesh.GetNumberOfPoints())
    a, b = np.divmod(np.unique(np.minimum(a, b) * many + np.maximum(a, b)), max(many, 1))
    real = a != b
    return a[real], b[real]


def point_gradient(mesh: Any, values: np.ndarray) -> np.ndarray | None:  # Any: vtkUnstructuredGrid
    """`∂f_i/∂x_j` at the mesh's points, `(P, C, 3)`, from the point values `(P, C)`; None when the
    mesh's edges are not known. Not finite where a neighbour's value is not."""
    found = mesh_edges(mesh)
    if found is None:
        return None
    a, b = found
    points = _numbers(mesh.GetPoints().GetData(), np.float64).reshape(-1, 3)
    many = points.shape[0]
    step = points[b] - points[a]
    length = np.linalg.norm(step, axis=1)
    apart = length > 0.0  # two points in one place say nothing of a slope
    a, b, length = a[apart], b[apart], length[apart]
    way = step[apart] / length[:, None]

    def at_ends(weights: np.ndarray) -> np.ndarray:
        """The sum over the edges of each point. An edge says the same seen from either end: its
        direction and its change both turn round."""
        total: np.ndarray = np.bincount(a, weights, many) + np.bincount(b, weights, many)
        return total

    matrix = np.empty((many, 3, 3))
    for i in range(3):
        for j in range(i, 3):
            matrix[:, i, j] = matrix[:, j, i] = at_ends(way[:, i] * way[:, j])
    given = np.asarray(values, dtype=np.float64).reshape(many, -1)
    right = np.empty((many, given.shape[1], 3))
    for c in range(given.shape[1]):
        slope = (given[b, c] - given[a, c]) / length
        for j in range(3):
            right[:, c, j] = at_ends(slope * way[:, j])
    size, axes = np.linalg.eigh(matrix)
    seen = size > _FLAT * np.maximum(size[:, -1:], 1e-300)
    inverse = np.where(seen, 1.0 / np.where(seen, size, 1.0), 0.0)
    out: np.ndarray = ((right @ axes) * inverse[:, None, :]) @ axes.transpose(0, 2, 1)
    _fill_flat(out, seen.all(axis=1), a, b)
    return out


def _fill_flat(out: np.ndarray, whole: np.ndarray, a: np.ndarray, b: np.ndarray) -> None:
    """Give each point that is not `whole` the mean of its whole neighbours' gradients, in place;
    one that has none keeps what its own edges say."""
    if whole.all():
        return
    total = np.zeros_like(out)
    count = np.zeros(out.shape[0])
    for here, there in ((a, b), (b, a)):
        use = ~whole[here] & whole[there]
        np.add.at(total, here[use], out[there[use]])
        np.add.at(count, here[use], 1.0)
    fill = count > 0
    out[fill] = total[fill] / count[fill, None, None]
