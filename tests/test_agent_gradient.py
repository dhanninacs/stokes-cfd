"""The gradient of a point field on the volume mesh (`stokes_agent.gradient`): exact for a linear
field on cells of any shape, the same as VTK's on hexahedra, and quick on polyhedra, where VTK's
filter is neither (a run's results took minutes to read, 2026-12-30)."""

from __future__ import annotations

import time
from typing import Any

import numpy as np
import pytest

pytest.importorskip("vtkmodules")

from stokes_agent import derived
from stokes_agent.gradient import mesh_edges, point_gradient

#: A hexahedron's faces by its corners, as OpenFOAM's polyhedra list theirs.
FACES = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))
SLOPES = np.array([[1.0, 2.0, 3.0], [-1.0, 0.5, 2.0], [0.0, 1.0, -2.0]])


def block(n: int, polyhedra: bool, heights: np.ndarray | None = None) -> Any:
    """`n` cells a side, skewed so that no edge follows an axis, as hexahedra or as polyhedra."""
    from vtkmodules.util.numpy_support import numpy_to_vtk
    from vtkmodules.vtkCommonCore import vtkIdList, vtkPoints
    from vtkmodules.vtkCommonDataModel import VTK_HEXAHEDRON, VTK_POLYHEDRON, vtkUnstructuredGrid

    line = np.linspace(0.0, 1.0, n + 1)
    up = line if heights is None else heights
    z, y, x = np.meshgrid(up, line, line, indexing="ij")
    grid = np.stack([x + 0.3 * y, y + 0.2 * z, z + 0.1 * x], axis=-1).reshape(-1, 3)
    points = vtkPoints()
    points.SetData(numpy_to_vtk(grid, deep=True))
    mesh = vtkUnstructuredGrid()
    mesh.SetPoints(points)
    side = n + 1
    for k in range(up.size - 1):
        for j in range(n):
            for i in range(n):
                low = [
                    (k * side + j + b) * side + i + a for a, b in ((0, 0), (1, 0), (1, 1), (0, 1))
                ]
                corners = [*low, *(p + side * side for p in low)]
                if not polyhedra:
                    mesh.InsertNextCell(VTK_HEXAHEDRON, 8, corners)
                    continue
                stream = vtkIdList()
                stream.InsertNextId(len(FACES))
                for face in FACES:
                    stream.InsertNextId(len(face))
                    for corner in face:
                        stream.InsertNextId(corners[corner])
                mesh.InsertNextCell(VTK_POLYHEDRON, stream)
    return mesh


def places(mesh: Any) -> np.ndarray:
    from vtkmodules.util.numpy_support import vtk_to_numpy

    return np.asarray(vtk_to_numpy(mesh.GetPoints().GetData()), dtype=np.float64)


@pytest.mark.parametrize("polyhedra", [False, True])
def test_a_linear_field_is_exact(polyhedra: bool) -> None:
    mesh = block(3, polyhedra)
    found = point_gradient(mesh, places(mesh) @ SLOPES.T)
    assert found is not None
    assert found == pytest.approx(np.tile(SLOPES, (64, 1, 1)), abs=1e-9)


def test_a_mesh_has_the_same_edges_as_hexahedra_and_as_polyhedra() -> None:
    hexahedra, polyhedra = mesh_edges(block(3, False)), mesh_edges(block(3, True))
    assert hexahedra is not None and polyhedra is not None
    assert hexahedra[0].size == 3 * 3 * 4 * 4
    assert np.array_equal(hexahedra, polyhedra)


def test_it_is_vtks_own_answer_on_hexahedra() -> None:
    """Where VTK's filter is right, the figures stay what they were. Layers thinner and thinner
    towards a wall, and a profile that is far from linear in them."""
    from vtkmodules.util.numpy_support import numpy_to_vtk, vtk_to_numpy
    from vtkmodules.vtkFiltersGeneral import vtkGradientFilter

    heights = np.concatenate([[0.0], np.cumsum(1e-4 * 1.4 ** np.arange(10))])
    mesh = block(4, False, heights)
    level = np.repeat(np.sqrt(heights), 25)
    speed = np.stack([level, 0.5 * level, np.zeros_like(level)], axis=1)
    array = numpy_to_vtk(speed, deep=True)
    array.SetName("U")
    mesh.GetPointData().AddArray(array)
    vtk = vtkGradientFilter()
    vtk.SetInputData(mesh)
    vtk.SetInputArrayToProcess(0, 0, 0, 0, "U")
    vtk.SetResultArrayName("gradient")
    vtk.Update()
    raw = vtk_to_numpy(vtk.GetOutput().GetPointData().GetArray("gradient"))
    theirs = np.asarray(raw, dtype=np.float64).reshape(-1, 3, 3)
    ours = derived.velocity_gradient(mesh)
    assert ours is not None
    size = np.linalg.norm(theirs.reshape(-1, 9), axis=1)
    apart = np.linalg.norm((ours - theirs).reshape(-1, 9), axis=1)
    assert (apart / size).max() < 0.02


def test_a_point_whose_edges_are_in_one_plane_takes_its_neighbours_gradient() -> None:
    """Two more corners on the edges of a tetrahedron's face, joined to nothing outside it."""
    from vtkmodules.util.numpy_support import numpy_to_vtk
    from vtkmodules.vtkCommonCore import vtkIdList, vtkPoints
    from vtkmodules.vtkCommonDataModel import VTK_POLYHEDRON, vtkUnstructuredGrid

    corners = [[0.0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [0.5, 0, 0]]
    points = vtkPoints()
    points.SetData(numpy_to_vtk(np.array(corners), deep=True))
    mesh = vtkUnstructuredGrid()
    mesh.SetPoints(points)
    stream = vtkIdList()
    for value in (4, 4, 0, 2, 1, 4, 4, 0, 4, 1, 3, 3, 1, 2, 3, 3, 2, 0, 3):
        stream.InsertNextId(value)
    mesh.InsertNextCell(VTK_POLYHEDRON, stream)
    found = point_gradient(mesh, places(mesh) @ SLOPES.T)
    assert found is not None
    assert found == pytest.approx(np.tile(SLOPES, (5, 1, 1)), abs=1e-9)


def test_a_scalar_and_a_value_that_is_not_finite() -> None:
    from vtkmodules.util.numpy_support import numpy_to_vtk

    mesh = block(4, True)
    values = places(mesh) @ np.array([2.0, -1.0, 4.0])
    values[0] = np.nan
    array = numpy_to_vtk(values, deep=True)
    array.SetName("T")
    mesh.GetPointData().AddArray(array)
    found = derived.scalar_gradient(mesh, "T")
    assert found is not None
    assert found == pytest.approx(np.tile([2.0, -1.0, 4.0], (125, 1)), abs=1e-9)


def test_polyhedra_do_not_take_minutes() -> None:
    """VTK's filter needs about 2.5 ms for each: 8,000 of them were 20 s. This takes about 0.1 s;
    the limit leaves room for a busy computer."""
    mesh = block(20, True)
    values = np.sin(places(mesh))
    started = time.perf_counter()
    assert point_gradient(mesh, values) is not None
    assert time.perf_counter() - started < 5.0
