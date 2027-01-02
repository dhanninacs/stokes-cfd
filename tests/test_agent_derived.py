"""The derived quantities the agent computes (`stokes_agent.derived`): vorticity and the Q-criterion
from the velocity gradient, the wall shear stress and y+ at a wall, and the viscosity read from a
case. Checked against flows whose answers are known by hand, then on a real one-hex case through
VTK (skipped without VTK)."""

from __future__ import annotations

import dataclasses
import time
from pathlib import Path

import numpy as np
import pytest

from stokes_agent import derived
from tests.test_post_integrals import plate


def gradient(rows: list[list[float]], n: int = 1) -> np.ndarray:
    return np.tile(np.asarray(rows, dtype=np.float64), (n, 1, 1))


def test_solid_body_rotation_is_all_vorticity_and_positive_q() -> None:
    """u = (-w y, w x, 0): curl (0, 0, 2w), no strain, so Q = w^2."""
    w = 3.0
    curl, q = derived.vorticity_and_q(gradient([[0, -w, 0], [w, 0, 0], [0, 0, 0]]))
    assert curl[0] == pytest.approx([0.0, 0.0, 2 * w])
    assert q[0] == pytest.approx(w * w)


def test_simple_shear_has_vorticity_and_zero_q() -> None:
    """u = (a y, 0, 0): curl (0, 0, -a), rotation and strain balance, Q = 0."""
    curl, q = derived.vorticity_and_q(gradient([[0, 2.0, 0], [0, 0, 0], [0, 0, 0]]))
    assert curl[0] == pytest.approx([0.0, 0.0, -2.0])
    assert q[0] == pytest.approx(0.0)


def test_pure_strain_has_negative_q() -> None:
    curl, q = derived.vorticity_and_q(gradient([[1, 0, 0], [0, -1, 0], [0, 0, 0]]))
    assert curl[0] == pytest.approx([0.0, 0.0, 0.0])
    assert q[0] < 0


def test_the_wall_shear_of_a_linear_profile_and_its_y_plus() -> None:
    """Fluid above a wall at z = 0, u = (a z, 0, 0): tau/rho = nu a along x; the cell centres sit at
    z = h/2, so y+ = sqrt(nu a) (h/2) / nu. The wall's triangles face out of the fluid (-z)."""
    nu, a, h = 1.5e-5, 40.0, 0.002
    wall = plate(4, flip=True)
    n = wall.positions.shape[0]
    # One cell on every triangle
    corners = wall.triangles.astype(np.int64)
    middles = wall.positions[corners].mean(axis=1) + np.array([0.0, 0.0, h / 2])
    cells = derived.WallCells(corners.ravel(), np.repeat(np.arange(len(corners)), 3), middles)
    out = derived.wall_fields(
        wall.positions,
        wall.triangles,
        gradient([[0, 0, a], [0, 0, 0], [0, 0, 0]], n),
        nu,
        None,
        cells,
    )
    assert out["wallShearStress_mag"] == pytest.approx(np.full(n, nu * a), rel=1e-5)
    assert out["wallShearStress"][:, 0] == pytest.approx(np.full(n, nu * a), rel=1e-5)
    assert out["yPlus"] == pytest.approx(np.full(n, np.sqrt(nu * a) * (h / 2) / nu), rel=1e-4)
    # A wall function's nut adds to the stress; a density turns it into Pa.
    turbulent = derived.wall_fields(
        wall.positions,
        wall.triangles,
        gradient([[0, 0, a], [0, 0, 0], [0, 0, 0]], n),
        nu,
        np.full(n, nu),
        cells,
        density=2.0,
    )
    assert turbulent["wallShearStress_mag"] == pytest.approx(np.full(n, 2 * 2 * nu * a), rel=1e-5)


def test_points_are_matched_to_the_mesh_or_refused() -> None:
    volume = np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0]])
    assert derived.match_points(volume, np.array([[0.0, 1, 0], [0, 0, 0]]), 1e-9).tolist() == [2, 0]
    assert derived.match_points(volume, np.array([[0.5, 0.5, 0]]), 1e-9) is None


@pytest.mark.parametrize(
    ("text", "nu", "rho"),
    [
        ("viscosityModel  constant;\nnu              [0 2 -1 0 0 0 0] 1.5e-05;\n", 1.5e-5, None),
        ("nu 1e-06; // water\n", 1e-6, None),
        ("mixture { transport { mu 1.8e-05; } equationOfState { rho 1.2; } }", 1.8e-5 / 1.2, 1.2),
        ("mixture { transport { mu 1.8e-05; } }", None, None),
    ],
)
def test_the_viscosity_is_read_from_the_case(
    tmp_path: Path, text: str, nu: float | None, rho: float | None
) -> None:
    (tmp_path / "constant").mkdir()
    (tmp_path / "constant" / "physicalProperties").write_text(text)
    got_nu, got_rho = derived.read_viscosity(tmp_path)
    assert got_nu == (pytest.approx(nu) if nu is not None else None)
    assert got_rho == (pytest.approx(rho) if rho is not None else None)
    assert derived.read_viscosity(tmp_path / "missing") == (None, None)


def test_the_density_of_a_warmth_driven_fluid_is_read(tmp_path: Path) -> None:
    (tmp_path / "constant").mkdir()
    (tmp_path / "constant" / "physicalProperties").write_text(
        "mixture { equationOfState { rho0 2.0; T0 300; beta 1e-3; } transport { mu 4e-3; Pr 1; } }",
        encoding="utf-8",
    )
    assert derived.read_viscosity(tmp_path) == (pytest.approx(2e-3), 2.0)


def test_a_case_gets_derived_fields_through_vtk(tmp_path: Path) -> None:
    """The one-hex case: U is uniform, so vorticity and the wall shear are zero, and every patch
    carries vorticity and Q while only the wall carries the stress and y+."""
    pytest.importorskip("vtkmodules")
    from stokes_agent.extract import extract_fields, unpack_fields
    from tests.test_agent_fields import surfaces_header_for, write_case

    case = tmp_path / "hex"
    write_case(case)
    (case / "constant" / "physicalProperties").write_text("nu [0 2 -1 0 0 0 0] 1e-05;\n")
    data, header = extract_fields(case, surfaces_header_for(case), None)
    by_name = {p["name"]: p for p in header["patches"]}
    assert {"vorticity", "vorticity_mag", "Q", "wallShearStress_mag", "yPlus"} <= set(
        by_name["a"]["fields"]
    )
    assert "yPlus" not in by_name["b"]["fields"]
    _, arrays = unpack_fields(data)
    assert np.allclose(arrays["a"]["vorticity_mag"], 0.0, atol=1e-6)
    assert np.allclose(arrays["a"]["wallShearStress_mag"], 0.0, atol=1e-9)
    assert header["units"]["Q"] == "1/s2" and header["units"]["yPlus"] == "1"


def test_heat_flows_into_the_fluid_from_a_hotter_wall() -> None:
    """Fluid above a wall at z = 0 with T falling away from it (dT/dz = -g): q = k g into the fluid,
    plus c * alphat where the run has a turbulent diffusivity."""
    wall = plate(3, flip=True)
    n = wall.positions.shape[0]
    grad_t = np.tile([0.0, 0.0, -50.0], (n, 1))
    q = derived.wall_heat_flux(wall.positions, wall.triangles, grad_t, 0.6, 4180.0, None)
    assert q == pytest.approx(np.full(n, 0.6 * 50.0), rel=1e-5)
    turbulent = derived.wall_heat_flux(
        wall.positions, wall.triangles, grad_t, 0.6, 4180.0, np.full(n, 1e-4)
    )
    assert turbulent == pytest.approx(np.full(n, (0.6 + 4180.0 * 1e-4) * 50.0), rel=1e-5)


def test_the_conductivity_is_c_mu_over_pr(tmp_path: Path) -> None:
    (tmp_path / "constant").mkdir()
    props = tmp_path / "constant" / "physicalProperties"
    props.write_text("mixture { thermodynamics { Cv 4180; } transport { mu 0.001; Pr 7; } }")
    k, c = derived.read_conductivity(tmp_path)
    assert k == pytest.approx(4180 * 0.001 / 7) and c == pytest.approx(4180)
    props.write_text("mixture { thermodynamics { Cp 1005; } transport { mu 1.8e-5; } }")
    assert derived.read_conductivity(tmp_path) == (None, pytest.approx(1005))
    props.write_text("nu 1e-5;")
    assert derived.read_conductivity(tmp_path) == (None, None)


def nearest_by_hand(cloud: np.ndarray, queries: np.ndarray) -> np.ndarray:
    """The smallest distance from each query to the cloud, every pair compared."""
    return np.array([np.sqrt(((cloud - q) ** 2).sum(axis=1).min()) for q in queries])


def test_nearest_points_is_exact_with_strays_far_outside() -> None:
    """A degenerate cell's centre can lie a kilometre from its mesh: still the exact answer, for a
    query in the mesh and for one whose nearest point is a stray."""
    pytest.importorskip("vtkmodules")
    rng = np.random.default_rng(3)
    cloud = rng.uniform(-1.0, 1.0, (5000, 3))
    strays = np.array([[-435.0, -1014.0, -1555.0], [71.0, 32.0, 56.0], [6.0, 0.0, 0.0]])
    cloud[[7, 1900, 4999]] = strays
    queries = np.concatenate([rng.uniform(-1.2, 1.2, (100, 3)), strays * 0.9, strays])
    found = derived.nearest_points(cloud, queries)
    distance = np.linalg.norm(cloud[found] - queries, axis=1)
    assert distance == pytest.approx(nearest_by_hand(cloud, queries), abs=1e-12)
    assert found[-3:].tolist() == [7, 1900, 4999]


@pytest.mark.parametrize("count", [1, 2, 3, 60])
def test_nearest_points_on_small_flat_and_repeated_clouds(count: int) -> None:
    pytest.importorskip("vtkmodules")
    rng = np.random.default_rng(count)
    flat = rng.uniform(0.0, 1.0, (count, 3))
    flat[:, 2] = 0.0
    queries = rng.uniform(-1.0, 2.0, (20, 3))
    for cloud in (flat, np.repeat(flat[:1], count, axis=0)):
        found = derived.nearest_points(cloud, queries)
        distance = np.linalg.norm(cloud[found] - queries, axis=1)
        assert distance == pytest.approx(nearest_by_hand(cloud, queries), abs=1e-12)


def test_nearest_points_never_answers_a_point_that_is_not_finite() -> None:
    pytest.importorskip("vtkmodules")
    cloud = np.array([[np.nan, 0.0, 0.0], [0.0, 0.0, 0.0], [1.0, 0.0, 0.0]])
    queries = np.array([[0.1, 0.0, 0.0], [0.8, 0.0, 0.0]])
    assert derived.nearest_points(cloud, queries).tolist() == [1, 2]


def test_a_few_stray_centres_do_not_slow_the_search() -> None:
    """The strays stretched the locator's equal bins until the whole mesh shared one, and a run's
    read-back passed its time limit. A generous limit: about 0.2 s when right, half a minute when
    every query walks the whole cloud."""
    pytest.importorskip("vtkmodules")
    rng = np.random.default_rng(5)
    cloud = rng.uniform(-1.0, 1.0, (200_000, 3))
    cloud[:5] = rng.uniform(-2000.0, 2000.0, (5, 3))
    queries = rng.uniform(-1.0, 1.0, (20_000, 3))
    started = time.perf_counter()
    derived.nearest_points(cloud, queries)
    assert time.perf_counter() - started < 8.0


def test_y_plus_is_that_of_the_cells_on_the_wall() -> None:
    """Six thin layers in a pipe, under cells 2 mm wide: the centre nearest to a wall point is
    several layers up, and the wall itself bulges by more than the first layer's height."""
    pytest.importorskip("vtkmodules")
    from vtkmodules.util.numpy_support import numpy_to_vtk
    from vtkmodules.vtkCommonCore import vtkPoints
    from vtkmodules.vtkCommonDataModel import VTK_HEXAHEDRON, vtkUnstructuredGrid

    first, radius = 1e-5, 0.01
    heights = np.concatenate([[0.0], np.cumsum(first * 1.3 ** np.arange(6))])
    n, m = 5, heights.size
    grid = [
        ((radius - z) * np.cos(0.2 * i), (radius - z) * np.sin(0.2 * i), 0.002 * j)
        for z in heights
        for j in range(n)
        for i in range(n)
    ]
    points = vtkPoints()
    points.SetData(numpy_to_vtk(np.array(grid, dtype=np.float64), deep=True))
    mesh = vtkUnstructuredGrid()
    mesh.SetPoints(points)
    for k in range(m - 1):
        for j in range(n - 1):
            for i in range(n - 1):
                low = [k * n * n + (j + b) * n + i + a for a, b in ((0, 0), (1, 0), (1, 1), (0, 1))]
                mesh.InsertNextCell(VTK_HEXAHEDRON, 8, [*low, *(p + n * n for p in low)])
    wall = np.array(grid[: n * n])
    inward = -wall * [1, 1, 0] / radius
    speed = numpy_to_vtk(np.tile([0.0, 0.0, 2.0], (mesh.GetNumberOfCells(), 1)), deep=True)
    speed.SetName("U")
    mesh.GetCellData().AddArray(speed)
    standing = derived.cells_on_wall(mesh, np.arange(n * n))
    assert standing.middles.shape[0] == (n - 1) ** 2, "the cells of the first layer and no others"
    assert np.bincount(standing.rows).max() == 4, "four of them at an inner point"
    height, slope = derived.wall_distance(wall, inward, standing)
    assert height == pytest.approx(np.full(n * n, first / 2), rel=0.01)
    assert slope is not None
    assert slope[:, 2] == pytest.approx(np.full(n * n, 2.0 / (first / 2)), rel=0.01)
    # The same for heat: 2 K over half a layer, whatever the gradient smoothed over the points says.
    assert standing.temperature is None
    warm = dataclasses.replace(standing, temperature=np.full((n - 1) ** 2, 302.0))
    faces = [
        (a, b, c)
        for j in range(n - 1)
        for i in range(n - 1)
        for p in (j * n + i,)
        for a, b, c in ((p, p + 1, p + n + 1), (p, p + n + 1, p + n))
    ]
    wrong = np.zeros((n * n, 3))
    flux = derived.wall_heat_flux(
        wall, np.array(faces), wrong, 0.6, 4180.0, None, warm, np.full(n * n, 300.0)
    )
    assert np.abs(flux) == pytest.approx(np.full(n * n, 0.6 * 2.0 / (first / 2)), rel=0.02)
    smooth = derived.wall_heat_flux(wall, np.array(faces), wrong, 0.6, 4180.0, None)
    assert smooth == pytest.approx(np.zeros(n * n), abs=1e-6)
    # A wall that moves with the fluid feels nothing of it.
    same = np.tile([0.0, 0.0, 2.0], (n * n, 1))
    _height, still = derived.wall_distance(wall, inward, standing, same)
    assert still == pytest.approx(np.zeros((n * n, 3)), abs=1e-6)
