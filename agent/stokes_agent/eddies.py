"""Is a mesh fine enough for a large-eddy simulation? Two fields that say so, and their sums.

* **`eddyCells`, from a steady (RANS) run, before an LES is paid for**: how many cells lie across
  the large eddies, `L / D` with `L = k^(3/2) / epsilon` (or `sqrt(k) / (0.09 omega)`, the same by
  the definition of omega) and `D` the cube root of the cell's volume. At about 5 an LES resolves
  some 80 % of the turbulent energy.
* **`resolvedShare`, from the LES itself**: the energy of the motion it resolved over all of it,
  `k_res / (k_res + k_sgs)`, with `k_res = (u'u' + v'v' + w'w') / 2` from `UPrime2Mean`.
  `k_sgs` is the average of the model's own `k` where it solves one, and else `(nut / (0.094 D))^2`,
  which is how the one-equation model ties the two. 0.8 is the usual aim (Pope, Turbulent Flows,
  2000, and New J. Phys. 6, 2004, 35).

Both are estimates. Beside a wall the eddies shrink to nothing, so no mesh has 5 cells across them
there: an LES either resolves that layer with its own sizes along the wall, or models it.

numpy and VTK only, imported where used. Cell volumes are made here and not by VTK's own filter,
which cuts every polyhedron into tetrahedra first and is slow.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import numpy as np

from stokes.errors import StokesError

from .gradient import _POLYHEDRON, _cell_types, _numbers

EDDY_CELLS, RESOLVED_SHARE = "eddyCells", "resolvedShare"
#: Cells across the large eddies, and the share of their energy, that are enough.
ENOUGH_CELLS, ENOUGH_SHARE = 5.0, 0.8
C_MU, C_K = 0.09, 0.094
MAX_MODEL_BYTES = 256 * 1024

#: The faces of VTK's linear cells by cell type, as the cell's own corners.
_FACES: dict[int, tuple[tuple[int, ...], ...]] = {
    10: ((0, 1, 2), (0, 1, 3), (1, 2, 3), (2, 0, 3)),
    12: ((0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)),
    13: ((0, 1, 2), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)),
    14: ((0, 1, 2, 3), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)),
}


class EddiesUnavailable(StokesError):
    """The run does not hold what the check needs."""

    code = "agent.eddies_unavailable"


def cell_volumes(mesh: Any) -> np.ndarray | None:  # Any: vtkUnstructuredGrid
    """Each cell's volume, from the pyramids between its faces and its middle; None for a cell type
    whose faces are not known here (OpenFOAM's reader makes none)."""
    points = _numbers(mesh.GetPoints().GetData(), np.float64).reshape(-1, 3)
    cells = mesh.GetCells()
    offsets = _numbers(cells.GetOffsetsArray(), np.int64)
    corners = _numbers(cells.GetConnectivityArray(), np.int64)
    types = _cell_types(mesh)
    many = types.shape[0]
    sizes = np.diff(offsets)
    owner = np.repeat(np.arange(many), sizes)
    middle = _mean(points[corners], owner, many)
    volume = np.zeros(many)
    for kind in np.unique(types):
        if kind == _POLYHEDRON:
            continue
        faces = _FACES.get(int(kind))
        if faces is None:
            return None
        own = np.flatnonzero(types == kind)
        for face in faces:
            around = points[corners[offsets[own][:, None] + np.asarray(face)]]
            volume[own] += _pyramid(around, middle[own])
    _add_polyhedra(mesh, points, middle, volume)
    return volume


def _mean(values: np.ndarray, group: np.ndarray, many: int) -> np.ndarray:
    count = np.maximum(np.bincount(group, minlength=many), 1)
    total = [np.bincount(group, values[:, i], many) for i in range(values.shape[1])]
    out: np.ndarray = np.stack(total, axis=1) / count[:, None]
    return out


def _pyramid(around: np.ndarray, top: np.ndarray) -> np.ndarray:
    """The volume between each face `(N, corners, 3)` and a point, whichever way the face turns."""
    base = around.mean(axis=1)
    spokes = around - base[:, None, :]
    area = 0.5 * np.cross(spokes, np.roll(spokes, -1, axis=1)).sum(axis=1)
    out: np.ndarray = np.abs(np.einsum("ij,ij->i", area, base - top)) / 3.0
    return out


def _add_polyhedra(
    mesh: Any, points: np.ndarray, middle: np.ndarray, volume: np.ndarray
) -> None:  # Any: vtkUnstructuredGrid
    faces, held = mesh.GetPolyhedronFaces(), mesh.GetPolyhedronFaceLocations()
    if faces is None or held is None or faces.GetNumberOfCells() == 0:
        return
    around = _numbers(faces.GetConnectivityArray(), np.int64)
    bounds = _numbers(faces.GetOffsetsArray(), np.int64)
    count = bounds.shape[0] - 1
    face = np.repeat(np.arange(count), np.diff(bounds))
    after = np.arange(1, around.size + 1)
    after[bounds[1:] - 1] = bounds[:-1]  # a face's last corner is followed by its first
    base = _mean(points[around], face, count)
    one, two = points[around] - base[face], points[around[after]] - base[face]
    fan = 0.5 * np.cross(one, two)
    area = np.stack([np.bincount(face, fan[:, i], count) for i in range(3)], axis=1)
    which = _numbers(held.GetConnectivityArray(), np.int64)
    cell = np.repeat(
        np.arange(volume.shape[0]), np.diff(_numbers(held.GetOffsetsArray(), np.int64))
    )
    part = np.abs(np.einsum("ij,ij->i", area[which], base[which] - middle[cell])) / 3.0
    volume += np.bincount(cell, part, volume.shape[0])


def point_sizes(mesh: Any) -> np.ndarray | None:  # Any: vtkUnstructuredGrid
    """The mean size (cube root of the volume) of the cells round each point."""
    volume = cell_volumes(mesh)
    if volume is None:
        return None
    cells = mesh.GetCells()
    corners = _numbers(cells.GetConnectivityArray(), np.int64)
    owner = np.repeat(
        np.arange(volume.shape[0]), np.diff(_numbers(cells.GetOffsetsArray(), np.int64))
    )
    return _mean(np.cbrt(volume)[owner][:, None], corners, int(mesh.GetNumberOfPoints()))[:, 0]


def length_scale(k: Any, epsilon: Any, omega: Any) -> np.ndarray | None:
    """The size of the large eddies from a RANS model's own fields; None without them."""
    if k is None or (epsilon is None and omega is None):
        return None
    energy = np.clip(np.asarray(k, dtype=np.float64).reshape(-1), 0.0, None)
    if epsilon is not None:
        up, down = energy**1.5, np.asarray(epsilon, dtype=np.float64).reshape(-1)
    else:
        up, down = np.sqrt(energy), C_MU * np.asarray(omega, dtype=np.float64).reshape(-1)
    out: np.ndarray = np.where(down > 0.0, up / np.where(down > 0.0, down, 1.0), 0.0)
    return out


def resolved_share(spread: Any, k_mean: Any, nut_mean: Any, size: np.ndarray) -> np.ndarray | None:
    """The resolved part of the turbulent energy. ``spread`` is `UPrime2Mean` as VTK orders it: the
    three squares first. None without it or without a measure of the rest."""
    if spread is None or (k_mean is None and nut_mean is None):
        return None
    squares = np.asarray(spread, dtype=np.float64)
    if squares.ndim != 2 or squares.shape[1] != 6:
        return None
    resolved = 0.5 * np.clip(squares[:, :3].sum(axis=1), 0.0, None)
    if k_mean is not None:
        rest = np.clip(np.asarray(k_mean, dtype=np.float64).reshape(-1), 0.0, None)
    else:
        nut = np.asarray(nut_mean, dtype=np.float64).reshape(-1)
        rest = (nut / np.maximum(C_K * size, 1e-300)) ** 2
    whole = resolved + rest
    out: np.ndarray = np.where(whole > 0.0, resolved / np.where(whole > 0.0, whole, 1.0), 1.0)
    return out


def resolves_eddies(case_dir: Path) -> bool:
    """Whether the case is an LES or a hybrid one, whose own `k` is only the part it models."""
    path = Path(case_dir) / "constant" / "momentumTransport"
    try:
        if path.is_symlink() or not path.is_file():
            return False
        with path.open("rb") as handle:
            text = handle.read(MAX_MODEL_BYTES).decode("latin-1")
    except OSError:
        return False
    return re.search(r"(?m)^\s*simulationType\s+LES\s*;", text) is not None


def _arrays(data: Any, names: tuple[str, ...]) -> list[np.ndarray | None]:  # Any: VTK's data
    from vtkmodules.util.numpy_support import vtk_to_numpy

    found = [data.GetArray(name) for name in names]
    return [None if a is None else np.asarray(vtk_to_numpy(a)) for a in found]


def _measure(
    case_dir: Path, data: Any, sizes: Any
) -> tuple[str, np.ndarray] | None:  # Any: VTK's data, a function that gives the sizes
    """Whichever of the two fields these arrays give, by name."""
    if resolves_eddies(case_dir):
        spread, k, nut = _arrays(data, ("UPrime2Mean", "kMean", "nutMean"))
        size = sizes() if spread is not None and (k is not None or nut is not None) else None
        share = None if size is None else resolved_share(spread, k, nut, size)
        return None if share is None else (RESOLVED_SHARE, share)
    eddy = length_scale(*_arrays(data, ("k", "epsilon", "omega")))
    size = sizes() if eddy is not None else None
    if eddy is None or size is None:
        return None
    return EDDY_CELLS, eddy / np.maximum(size, 1e-300)


def add_eddy_fields(mesh: Any, case_dir: Path) -> dict[str, np.ndarray]:
    """Add the field this run gives to the mesh's points, in place, and answer it by name."""
    from vtkmodules.util.numpy_support import numpy_to_vtk

    data = mesh.GetPointData()
    for name in (EDDY_CELLS, RESOLVED_SHARE):
        held = _arrays(data, (name,))[0]
        if held is not None:
            return {name: held}
    found = _measure(case_dir, data, lambda: point_sizes(mesh))
    if found is None:
        return {}
    values = np.ascontiguousarray(found[1], dtype=np.float32)
    array = numpy_to_vtk(values, deep=True)
    array.SetName(found[0])
    data.AddArray(array)
    return {found[0]: values}


def check(case_dir: Path, time: float | None, smallest: float) -> dict[str, Any]:
    """Sums over the volume for one written time, by cell.

    ``{kind, time, cells, enough, share, mean, cells_needed?, reachable?}``: ``kind`` is ``before``
    (a steady run asked about an LES to come) or ``after``; ``share`` is the part of the volume with
    ``enough`` or more; ``cells_needed`` how many cells the mesh would have with the rest brought
    there, none made smaller than ``smallest`` (m), and ``reachable`` the share that then has
    enough. Cells without any turbulence are left out.
    """
    from . import extract

    reader = extract.open_case(case_dir, patches=False, internal=False)
    reader.UpdateTimeStep(extract.latest_time(reader) if time is None else time)
    reader.Update()
    mesh = extract._internal_mesh(reader)
    volume = None if mesh is None or mesh.GetNumberOfCells() == 0 else cell_volumes(mesh)
    if volume is None:
        raise EddiesUnavailable("the run's mesh could not be read")
    size = np.cbrt(volume)
    found = _measure(case_dir, mesh.GetCellData(), lambda: size)
    if found is None:
        raise EddiesUnavailable(
            "the LES has no averages of its velocity's swings: turn on time averages and run again"
            if resolves_eddies(case_dir)
            else "the run has no k with epsilon or omega: use a k-epsilon or k-omega model"
        )
    name, values = found
    before = name == EDDY_CELLS
    counts = np.isfinite(values) & ((values > 0.0) if before else np.ones(len(values), dtype=bool))
    whole = float(volume[counts].sum())
    if whole <= 0.0:
        raise EddiesUnavailable("the run has no turbulence anywhere")
    enough = ENOUGH_CELLS if before else ENOUGH_SHARE
    good = counts & (values >= enough)
    out: dict[str, Any] = {
        "kind": "before" if before else "after",
        "time": float(extract.latest_time(reader) if time is None else time),
        "cells": len(volume),
        "enough": enough,
        "share": float(volume[good].sum()) / whole,
        "mean": float((values[counts] * volume[counts]).sum()) / whole,
    }
    if before:
        fit = size * values / ENOUGH_CELLS
        wanted = np.maximum(fit, smallest)
        out["reachable"] = float(volume[good | (counts & (fit >= smallest))].sum()) / whole
        shrink = counts & (values < enough) & (wanted < size)
        out["cells_needed"] = float(
            len(volume) + ((size[shrink] / wanted[shrink]) ** 3 - 1.0).sum()
        )
    return out
