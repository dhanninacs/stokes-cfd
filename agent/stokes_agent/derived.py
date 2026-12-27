"""Derived quantities the agent computes while it extracts a run's fields: what needs the volume.

The desktop can make a formula of point values (`stokes.post.variables`: total pressure, the
pressure coefficient), but not a gradient: that needs the cells. So the agent, which holds the
solved case, computes:

* **on the internal mesh** (so every slice and cut plane carries them): `vorticity` (the curl of
  `U`, 1/s), its magnitude `vorticity_mag`, and the **Q-criterion** `Q = ½(|Ω|² − |S|²)` (1/s²),
  from one velocity-gradient pass (`vtkGradientFilter` on the cell-to-point `U`);
* **on every wall patch**: the **wall shear stress** `wallShearStress` (vector and `_mag`) and
  **y+** (`yPlus`); with the energy equation, the **wall heat flux** `wallHeatFlux` (W/m²,
  positive into the fluid): `q = −(k + c·α_t) ∂T/∂n` with `n` into the fluid, `k = c·μ/Pr` from the
  case's transport properties (`c` its `Cp`, or its `Cv` for the constant-density fluids Stokes
  writes, where the two are equal) and `α_t` the turbulent thermal diffusivity where the run wrote
  `alphat`. A run with radiation also gets `radiativeHeatFlux` (W/m², positive into the fluid), the
  solver's own `qr` turned round: `wallHeatFlux` is then the part that conduction carries.

The wall quantities use the same gradient at the wall's points, as OpenFOAM's own
`wallShearStress` uses the wall-normal gradient: `τ = ν_eff (∇U + ∇Uᵀ)·n` with `n` into the fluid,
keeping its tangential part, and `ν_eff = ν + ν_t` where the run wrote `nut` (a wall function's
`nut` at the wall is what makes `τ` right on a coarse mesh). `y+ = u_τ y / ν` with `u_τ = √|τ|`
and `y` the wall-normal distance from the wall point to the nearest cell centre. Both are
estimates of the order of the solver's own first-cell values; the viscosity comes from the case's
`constant/physicalProperties` (`nu`, or `mu` over a constant `rho`).

An incompressible run's stress is kinematic (τ/ρ, m²/s²) like its pressure; with the energy
engine it is in Pa when the density is a constant the case states, and is left out otherwise
rather than given a guessed density.

**Nothing is invented**: a field these need and the case lacks (no `U`, no viscosity) means the
derived field is absent, not zero. numpy and VTK only, imported where used (the agent may not
import scipy): VTK's static point locator finds nearest points, those far outside the rest searched
apart (`nearest_points`), and a boundary point is matched to its mesh point exactly, by its
coordinates.
"""

# ruff: noqa: RUF002 - the docstring writes the physics in its own symbols.

from __future__ import annotations

import math
import re
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from stokes.log import get_logger

log = get_logger(__name__)

#: The derived fields, in the order an artifact stores them after the solver's.
VOLUME_FIELDS: tuple[str, ...] = ("vorticity", "Q")
WALL_FIELDS: tuple[str, ...] = ("wallShearStress", "yPlus", "wallHeatFlux", "radiativeHeatFlux")
#: A radiating case's flux into each patch (ADR-0058), as the solver writes it: W/m², positive into
#: the surface. It means nothing inside the volume, where the solver leaves it zero, so only the
#: patches are read for it.
RADIATIVE_SOURCE = "qr"
DERIVED_FIELDS: tuple[str, ...] = (*VOLUME_FIELDS, *WALL_FIELDS)

#: Their units ("1" when dimensionless, as everywhere else); the shear stress is kinematic for an
#: incompressible run (`units_for` overrides).
DERIVED_UNITS: dict[str, str] = {
    "vorticity": "1/s",
    "vorticity_mag": "1/s",
    "Q": "1/s2",
    "wallShearStress": "m2/s2",
    "wallShearStress_mag": "m2/s2",
    "yPlus": "1",
    "wallHeatFlux": "W/m2",
    "radiativeHeatFlux": "W/m2",
}

#: Components of each derived field.
DERIVED_COMPONENTS: dict[str, int] = {
    "vorticity": 3,
    "vorticity_mag": 1,
    "Q": 1,
    "wallShearStress": 3,
    "wallShearStress_mag": 1,
    "yPlus": 1,
    "wallHeatFlux": 1,
    "radiativeHeatFlux": 1,
}

#: The most a viscosity file is read: a physicalProperties is a few hundred bytes.
MAX_PROPERTIES_BYTES = 256 * 1024

_NUMBER = r"([-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?|[-+]?\.\d+(?:[eE][-+]?\d+)?)"


def _entry(text: str, key: str) -> float | None:
    """The last number of `key <optional dimensions> <number>;`, or None."""
    pattern = re.compile(rf"(?<![A-Za-z_]){key}\s+(?:\[[^\]]*\]\s*)?{_NUMBER}\s*;")
    found = pattern.findall(text)
    if not found:
        return None
    value = float(found[-1])
    return value if math.isfinite(value) else None


def read_viscosity(case_dir: Path) -> tuple[float | None, float | None]:
    """`(nu, rho)` from `constant/physicalProperties`: the kinematic viscosity (m²/s), and the
    constant density (kg/m³) when the case states one. Either is None when the file does not say.

    `nu` is read directly, or as `mu / rho` with a constant `rho`. **Read as text, never through a
    link**, and at most `MAX_PROPERTIES_BYTES`.
    """
    path = Path(case_dir) / "constant" / "physicalProperties"
    try:
        if path.is_symlink() or not path.is_file():
            return None, None
        with path.open("rb") as handle:
            text = handle.read(MAX_PROPERTIES_BYTES).decode("latin-1")
    except OSError:
        return None, None
    text = re.sub(r"//[^\n]*", "", text)
    rho = _entry(text, "rho")
    nu = _entry(text, "nu")
    if nu is None:
        mu = _entry(text, "mu")
        if mu is not None and rho is not None and rho > 0:
            nu = mu / rho
    return (nu if nu is not None and nu > 0 else None), (
        rho if rho is not None and rho > 0 else None
    )


def read_conductivity(case_dir: Path) -> tuple[float | None, float | None]:
    """`(k, c)`: the molecular thermal conductivity `c·μ/Pr` (W/m/K) and the specific heat `c`
    (J/kg/K) from `constant/physicalProperties`, or None for what the file does not say."""
    path = Path(case_dir) / "constant" / "physicalProperties"
    try:
        if path.is_symlink() or not path.is_file():
            return None, None
        with path.open("rb") as handle:
            raw = handle.read(MAX_PROPERTIES_BYTES).decode("latin-1")
    except OSError:
        return None, None
    text = re.sub(r"//[^\n]*", "", raw)
    c = _entry(text, "Cp") or _entry(text, "Cv")
    mu = _entry(text, "mu")
    pr = _entry(text, "Pr")
    if c is None or c <= 0:
        return None, None
    if mu is None or pr is None or pr <= 0:
        return None, c
    return c * mu / pr, c


#: The last gradients computed, by `_fingerprint`: one extraction reads the same case at the same
#: time twice (the cut plane's reader and the walls'), and `vtkGradientFilter` costs 150 s for `∇U`
#: on a 526 k-cell mesh with polyhedra (measured on the gyroid heat exchanger, ADR-0042).
_GRADIENTS: OrderedDict[tuple[Any, ...], np.ndarray | None] = OrderedDict()
_GRADIENTS_KEPT = 4


def _fingerprint(mesh: Any, name: str) -> tuple[Any, ...] | None:
    """What identifies a mesh and one of its point arrays, cheaply: counts and sums."""
    from vtkmodules.util.numpy_support import vtk_to_numpy

    points = mesh.GetPoints()
    array = mesh.GetPointData().GetArray(name)
    if points is None or array is None:
        return None
    xyz = vtk_to_numpy(points.GetData())  # type: ignore[no-untyped-call]
    values = vtk_to_numpy(array)  # type: ignore[no-untyped-call]
    return (
        name,
        int(mesh.GetNumberOfPoints()),
        int(mesh.GetNumberOfCells()),
        float(np.asarray(xyz, dtype=np.float64).sum()),
        float(np.asarray(values, dtype=np.float64).sum()),
    )


def _remembered(key: tuple[Any, ...] | None, compute: Any) -> np.ndarray | None:
    """`compute()` once per key, the last few kept."""
    if key is not None and key in _GRADIENTS:
        _GRADIENTS.move_to_end(key)
        return _GRADIENTS[key]
    found: np.ndarray | None = compute()
    if key is not None:
        _GRADIENTS[key] = found
        while len(_GRADIENTS) > _GRADIENTS_KEPT:
            _GRADIENTS.popitem(last=False)
    return found


def scalar_gradient(mesh: Any, name: str) -> np.ndarray | None:
    """`∇f` of a point scalar at the mesh's points, `(P, 3)`; None without the field."""
    if mesh is None or mesh.GetPointData().GetArray(name) is None:
        return None
    return _remembered(_fingerprint(mesh, name), lambda: _scalar_gradient(mesh, name))


def _scalar_gradient(mesh: Any, name: str) -> np.ndarray | None:
    from vtkmodules.util.numpy_support import vtk_to_numpy
    from vtkmodules.vtkCommonDataModel import vtkDataObject
    from vtkmodules.vtkFiltersGeneral import vtkGradientFilter

    if mesh is None or mesh.GetPointData().GetArray(name) is None:
        return None
    gradient = vtkGradientFilter()
    gradient.SetInputData(mesh)
    gradient.SetInputArrayToProcess(0, 0, 0, vtkDataObject.FIELD_ASSOCIATION_POINTS, name)
    gradient.SetResultArrayName(f"grad_{name}")
    gradient.Update()
    array = gradient.GetOutput().GetPointData().GetArray(f"grad_{name}")
    if array is None or int(array.GetNumberOfComponents()) != 3:
        return None
    raw = vtk_to_numpy(array)  # type: ignore[no-untyped-call]
    values = np.asarray(raw, dtype=np.float64).reshape(-1, 3)
    if values.shape[0] != mesh.GetNumberOfPoints():
        return None
    filled = _fill_non_finite(values.reshape(-1, 1, 3), mesh)
    return None if filled is None else filled.reshape(-1, 3)


def wall_heat_flux(
    points: np.ndarray,
    triangles: np.ndarray,
    grad_t: np.ndarray,
    conductivity: float,
    specific_heat: float,
    alphat: np.ndarray | None,
    standing: WallCells | None = None,
    wall_temperature: np.ndarray | None = None,
) -> np.ndarray:
    """The heat flux into the fluid at a wall's points, W/m²: `−(k + c·α_t) ∂T/∂n_in`.

    Like the shear stress (`wall_fields`) it is what the solver used where the cells' temperature is
    known: the wall cell's less the wall's, over the height of the cell's middle. `grad_t`, smoothed
    over the cells round each point, stands in at a point no such cell has.
    """
    n_in = -vertex_normals(points, triangles)
    k_eff = np.full(points.shape[0], float(conductivity))
    if alphat is not None and alphat.shape[0] == points.shape[0]:
        turbulent = np.clip(np.asarray(alphat, dtype=np.float64).reshape(-1), 0.0, None)
        k_eff = k_eff + float(specific_heat) * turbulent
    slope = np.einsum("pi,pi->p", grad_t, n_in)
    if standing is not None and wall_temperature is not None:
        distance, own = wall_temperature_slope(
            points.astype(np.float64), n_in, standing, wall_temperature
        )
        if own is not None:
            slope = np.where(distance > 0.0, own, slope)
    flux: np.ndarray = (-k_eff * slope).astype(np.float32)
    return flux


def radiative_flux(found: dict[str, np.ndarray]) -> None:
    """A patch's `radiativeHeatFlux` from its `qr`, in place: turned round, so it is positive into
    the fluid like `wallHeatFlux` and the two add up to the whole heat."""
    into_wall = found.pop(RADIATIVE_SOURCE, None)
    if into_wall is not None:
        found["radiativeHeatFlux"] = -into_wall


def velocity_gradient(mesh: Any) -> np.ndarray | None:
    """`∇U` at the mesh's points, `(P, 3, 3)`, `[i, j] = ∂U_i/∂x_j`; None without a point `U`."""
    if mesh is None or mesh.GetNumberOfPoints() == 0 or mesh.GetPointData().GetArray("U") is None:
        return None
    return _remembered(_fingerprint(mesh, "U"), lambda: _velocity_gradient(mesh))


def _velocity_gradient(mesh: Any) -> np.ndarray | None:
    from vtkmodules.util.numpy_support import vtk_to_numpy
    from vtkmodules.vtkCommonDataModel import vtkDataObject
    from vtkmodules.vtkFiltersGeneral import vtkGradientFilter

    if mesh is None or mesh.GetNumberOfPoints() == 0 or mesh.GetPointData().GetArray("U") is None:
        return None
    gradient = vtkGradientFilter()
    gradient.SetInputData(mesh)
    gradient.SetInputArrayToProcess(0, 0, 0, vtkDataObject.FIELD_ASSOCIATION_POINTS, "U")
    gradient.SetResultArrayName("gradU")
    gradient.Update()
    array = gradient.GetOutput().GetPointData().GetArray("gradU")
    if array is None or int(array.GetNumberOfComponents()) != 9:
        return None
    raw = vtk_to_numpy(array)  # type: ignore[no-untyped-call]
    values = np.asarray(raw, dtype=np.float64).reshape(-1, 3, 3)
    if values.shape[0] != mesh.GetNumberOfPoints():
        return None
    return _fill_non_finite(values, mesh)


def _fill_non_finite(values: np.ndarray, mesh: Any) -> np.ndarray | None:
    """`values` with each point whose gradient is not finite given its nearest finite neighbour's.

    VTK answers NaN at the odd point of a degenerate polyhedron (measured: 1 point of 43,904 on a
    snapped duct bend). The artifact refuses NaN, and dropping vorticity everywhere for one point
    would be the worse answer; the nearest point's gradient is the local estimate and the count is
    logged. None when no point is finite.
    """
    from vtkmodules.util.numpy_support import vtk_to_numpy

    good = np.isfinite(values).reshape(values.shape[0], -1).all(axis=1)
    if good.all():
        return values
    if not good.any():
        return None
    points = np.asarray(vtk_to_numpy(mesh.GetPoints().GetData()), dtype=np.float64)  # type: ignore[no-untyped-call]
    points = points.reshape(-1, 3)
    nearest = nearest_points(points[good], points[~good])
    out = values.copy()
    out[~good] = values[good][nearest]
    log.info("filled non-finite velocity gradients", extra={"points": int((~good).sum())})
    return out


def vorticity_and_q(grad: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The curl of `U` `(P, 3)` and the Q-criterion `(P,)` from `∇U` `(P, 3, 3)`."""
    curl = np.stack(
        [
            grad[:, 2, 1] - grad[:, 1, 2],
            grad[:, 0, 2] - grad[:, 2, 0],
            grad[:, 1, 0] - grad[:, 0, 1],
        ],
        axis=1,
    )
    strain = 0.5 * (grad + np.transpose(grad, (0, 2, 1)))
    spin = 0.5 * (grad - np.transpose(grad, (0, 2, 1)))
    q = 0.5 * (np.einsum("pij,pij->p", spin, spin) - np.einsum("pij,pij->p", strain, strain))
    return curl, q


def add_volume_fields(mesh: Any) -> np.ndarray | None:
    """Add `vorticity`, `vorticity_mag` and `Q` to the mesh's point data; answer `∇U` (or None).

    In place, so a cutter given the mesh afterwards interpolates them onto its cut like `U`.
    """
    from vtkmodules.util.numpy_support import numpy_to_vtk

    grad = velocity_gradient(mesh)
    if grad is None:
        return None
    curl, q = vorticity_and_q(grad)
    point_data = mesh.GetPointData()
    for name, values in (
        ("vorticity", curl),
        ("vorticity_mag", np.linalg.norm(curl, axis=1)),
        ("Q", q),
    ):
        data = np.ascontiguousarray(values, dtype=np.float32)
        array = numpy_to_vtk(data, deep=True)  # type: ignore[no-untyped-call]
        array.SetName(name)
        point_data.AddArray(array)
    return grad


def vertex_normals(points: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    """Area-weighted unit normals at the points, in the triangles' winding (out of the fluid on an
    OpenFOAM boundary); zero where a point has no triangle."""
    normals = np.zeros((points.shape[0], 3), dtype=np.float64)
    if triangles.shape[0]:
        tri = triangles.astype(np.int64)
        p = points.astype(np.float64)
        face = np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]])
        for k in range(3):
            np.add.at(normals, tri[:, k], face)
    length = np.linalg.norm(normals, axis=1)
    safe = np.where(length > 0, length, 1.0)
    out: np.ndarray = normals / safe[:, None]
    return out


@dataclass(frozen=True)
class WallCells:
    """The cells that stand on a wall patch. Each pair of `rows` and `cells` is one of the patch's
    points and one of these cells that has it."""

    rows: np.ndarray
    cells: np.ndarray
    #: The mean of each cell's corners `(M, 3)`, and its velocity when the run has one there.
    middles: np.ndarray
    velocity: np.ndarray | None = None
    temperature: np.ndarray | None = None


def wall_fields(
    points: np.ndarray,
    triangles: np.ndarray,
    grad: np.ndarray,
    nu: float,
    nut: np.ndarray | None,
    standing: WallCells,
    density: float | None = None,
    wall_velocity: np.ndarray | None = None,
) -> dict[str, np.ndarray]:
    """The wall shear stress and y+ at a wall patch's points.

    `grad` is `∇U` at these points `(N, 3, 3)`; `standing` the cells on the wall
    (`cells_on_wall`); `nut` the turbulent viscosity at the points when the run has it.

    **y+ is that of the cells on the wall**: how far a cell's middle is from the middle of its own
    face there. The centre nearest to a wall point is another thing. On a curved wall with thin
    layers under wide cells it is one several layers up, and y+ 1 read as 20 (2026-12-27).

    **The stress is what the solver used, where the cells' velocity is known**: a wall cell's speed
    along the wall over its height, times the viscosity there with `nut`. The gradient at the points
    is smoothed over the cells round them and reads low on coarse wall cells (a third, at y+ 30).
    With `density`, the stress is in Pa
    (τ = ρ ν_eff ...) and y+ still uses the kinematic `u_τ`.
    """
    n_in = -vertex_normals(points, triangles)
    nu_eff = np.full(points.shape[0], float(nu))
    if nut is not None and nut.shape[0] == points.shape[0]:
        nu_eff = nu_eff + np.clip(np.asarray(nut, dtype=np.float64).reshape(-1), 0.0, None)
    sym = grad + np.transpose(grad, (0, 2, 1))
    slope = np.einsum("pij,pj->pi", sym, n_in)
    distance, own = wall_distance(points.astype(np.float64), n_in, standing, wall_velocity)
    if own is not None:
        slope = np.where((distance > 0.0)[:, None], own, slope)
    traction = slope * nu_eff[:, None]
    tangential = traction - np.einsum("pi,pi->p", traction, n_in)[:, None] * n_in
    magnitude = np.linalg.norm(tangential, axis=1)
    y_plus = np.sqrt(magnitude) * distance / float(nu)
    scale = float(density) if density is not None else 1.0
    return {
        "wallShearStress": (tangential * scale).astype(np.float32),
        "wallShearStress_mag": (magnitude * scale).astype(np.float32),
        "yPlus": y_plus.astype(np.float32),
    }


def cells_on_wall(mesh: Any, index: np.ndarray) -> WallCells:
    """The cells with a face among these mesh points, `index` being the patch's own. Three corners
    make a face; a cell that only touches the wall has fewer."""
    from vtkmodules.util.numpy_support import vtk_to_numpy

    held = mesh.GetCells()
    corners = np.asarray(vtk_to_numpy(held.GetConnectivityArray()), dtype=np.int64)  # type: ignore[no-untyped-call]
    offsets = np.asarray(vtk_to_numpy(held.GetOffsetsArray()), dtype=np.int64)  # type: ignore[no-untyped-call]
    points = np.asarray(vtk_to_numpy(mesh.GetPoints().GetData()), dtype=np.float64).reshape(-1, 3)  # type: ignore[no-untyped-call]
    row = np.full(points.shape[0], -1, dtype=np.int64)
    row[index] = np.arange(index.shape[0])
    on = np.flatnonzero(row[corners] >= 0)
    owner = np.searchsorted(offsets, on, side="right") - 1
    whole = np.bincount(owner, minlength=offsets.shape[0] - 1)[owner] >= 3
    on, owner = on[whole], owner[whole]
    found, cells = np.unique(owner, return_inverse=True)
    middles = np.zeros((found.shape[0], 3), dtype=np.float64)
    size = offsets[found + 1] - offsets[found]
    every = np.repeat(np.arange(found.shape[0]), size)
    start = np.repeat(offsets[found] - np.concatenate([[0], np.cumsum(size)[:-1]]), size)
    np.add.at(middles, every, points[corners[start + np.arange(every.shape[0])]])
    heat = mesh.GetCellData().GetArray("T")
    temperature = None
    if heat is not None and heat.GetNumberOfComponents() == 1:
        temperature = np.asarray(vtk_to_numpy(heat), dtype=np.float64).reshape(-1)[found]  # type: ignore[no-untyped-call]
    speed = mesh.GetCellData().GetArray("U")
    velocity = None
    if speed is not None and speed.GetNumberOfComponents() == 3:
        velocity = np.asarray(vtk_to_numpy(speed), dtype=np.float64).reshape(-1, 3)[found]  # type: ignore[no-untyped-call]
    middles /= np.maximum(size, 1)[:, None]
    return WallCells(row[corners[on]], cells, middles, velocity, temperature)


def wall_distance(
    points: np.ndarray,
    n_in: np.ndarray,
    standing: WallCells,
    wall_velocity: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray | None]:
    """At each wall point the mean height of the middles of the cells that stand on it (0 where none
    does), and the mean of their velocity along the wall over that height, or None."""
    rows, cells = standing.rows, standing.cells
    many = standing.middles.shape[0]
    count, up, height, here = _heights(points, n_in, standing)
    distance = np.bincount(rows, weights=height[cells], minlength=points.shape[0]) / here
    if standing.velocity is None:
        return distance, None
    moving = standing.velocity.copy()
    if wall_velocity is not None and wall_velocity.shape == points.shape:
        wall = np.zeros((many, 3))
        np.add.at(wall, cells, wall_velocity[rows].astype(np.float64))
        moving -= wall / count
    along = moving - np.einsum("ci,ci->c", moving, up)[:, None] * up
    slope = np.zeros(points.shape, dtype=np.float64)
    np.add.at(slope, rows, (along / np.maximum(height, 1e-300)[:, None])[cells])
    return distance, slope / here[:, None]


def wall_temperature_slope(
    points: np.ndarray, n_in: np.ndarray, standing: WallCells, wall_temperature: np.ndarray
) -> tuple[np.ndarray, np.ndarray | None]:
    """The same height, and the mean rise of the temperature from the wall to these middles over it,
    or None when the cells' temperature is not known."""
    rows, cells = standing.rows, standing.cells
    many = standing.middles.shape[0]
    count, _up, height, here = _heights(points, n_in, standing)
    distance = np.bincount(rows, weights=height[cells], minlength=points.shape[0]) / here
    if standing.temperature is None or wall_temperature.shape[0] != points.shape[0]:
        return distance, None
    wall = np.bincount(cells, weights=wall_temperature[rows], minlength=many) / count[:, 0]
    rise = (standing.temperature - wall) / np.maximum(height, 1e-300)
    return distance, np.bincount(rows, weights=rise[cells], minlength=points.shape[0]) / here


def _heights(
    points: np.ndarray, n_in: np.ndarray, standing: WallCells
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Of each cell on the wall: how many of the wall's points it has `(M, 1)`, which way is up from
    its face, and how high its middle is over it. Of each point: how many of these cells it has."""
    rows, cells = standing.rows, standing.cells
    many = standing.middles.shape[0]
    count = np.maximum(np.bincount(cells, minlength=many), 1)[:, None]
    foot, up = np.zeros((many, 3)), np.zeros((many, 3))
    np.add.at(foot, cells, points[rows])
    np.add.at(up, cells, n_in[rows])
    up /= np.maximum(np.linalg.norm(up, axis=1), 1e-300)[:, None]
    height = np.abs(np.einsum("ci,ci->c", standing.middles - foot / count, up))
    here = np.maximum(np.bincount(rows, minlength=points.shape[0]), 1)
    return count, up, height, here


def nearest_points(cloud: np.ndarray, queries: np.ndarray) -> np.ndarray:
    """For each query point, the index of the nearest point of `cloud`; -1 when it has none.

    **Points far outside the rest are searched apart.** VTK's static locator sorts its points into
    equal bins over their bounds, and the centre of a degenerate cell can lie a kilometre outside
    its mesh: the bins then hold the whole mesh in one, and every query walks all of it (measured on
    a 639 k-cell car mesh with 55 such cells: six minutes for the walls, 0.5 s apart). Both groups
    are asked and the nearer answer kept, so it is exact. A point that is not finite is nobody's
    nearest.
    """
    cloud = np.asarray(cloud, dtype=np.float64).reshape(-1, 3)
    queries = np.asarray(queries, dtype=np.float64).reshape(-1, 3)
    usable = np.flatnonzero(np.isfinite(cloud).all(axis=1))
    if usable.size == 0:
        return np.full(queries.shape[0], -1, dtype=np.int64)
    low, high = np.quantile(cloud[usable], [0.01, 0.99], axis=0)
    span = high - low
    inside = ((cloud[usable] >= low - span) & (cloud[usable] <= high + span)).all(axis=1)
    groups = [group for group in (usable[inside], usable[~inside]) if group.size]
    best = groups[0][_locate(cloud[groups[0]], queries)]
    for group in groups[1:]:
        other = group[_locate(cloud[group], queries)]
        nearer = np.linalg.norm(cloud[other] - queries, axis=1) < np.linalg.norm(
            cloud[best] - queries, axis=1
        )
        best = np.where(nearer, other, best)
    return np.asarray(best, dtype=np.int64)


def _locate(cloud: np.ndarray, queries: np.ndarray) -> np.ndarray:
    """`nearest_points` through one VTK static locator over the whole of `cloud`."""
    from vtkmodules.util.numpy_support import numpy_to_vtk
    from vtkmodules.vtkCommonCore import vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkPolyData, vtkStaticPointLocator

    points = vtkPoints()
    points.SetData(numpy_to_vtk(np.ascontiguousarray(cloud, dtype=np.float64), deep=True))  # type: ignore[no-untyped-call]
    data = vtkPolyData()
    data.SetPoints(points)
    locator = vtkStaticPointLocator()
    locator.SetDataSet(data)
    locator.BuildLocator()
    out = np.empty(queries.shape[0], dtype=np.int64)
    for i, q in enumerate(queries):
        out[i] = locator.FindClosestPoint(float(q[0]), float(q[1]), float(q[2]))
    return out


def match_points(
    volume_points: np.ndarray, points: np.ndarray, tolerance: float
) -> np.ndarray | None:
    """Each point's index among the volume's points, or None when any point is not one of them.

    A boundary point IS a mesh point - the reader gives the same coordinates for both - so the match
    is exact and vectorised (rows compared as bytes after sorting); `tolerance` is kept for callers
    and is not needed. None means the two are not the same mesh.
    """
    del tolerance
    if volume_points.shape[0] == 0 or points.shape[0] == 0:
        return None
    row = np.dtype((np.void, 3 * np.dtype(np.float32).itemsize))
    volume = np.ascontiguousarray(volume_points, dtype=np.float32).view(row).ravel()
    asked = np.ascontiguousarray(points, dtype=np.float32).view(row).ravel()
    order = np.argsort(volume, kind="stable")
    ranked = volume[order]
    at = np.searchsorted(ranked, asked)
    if np.any(at >= ranked.shape[0]) or np.any(
        ranked[np.minimum(at, ranked.shape[0] - 1)] != asked
    ):
        return None
    out: np.ndarray = order[at].astype(np.int64)
    return out
