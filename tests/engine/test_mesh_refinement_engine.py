"""Refinement regions meshed for real on the box duct: each keyword is accepted and makes cells.

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 \\
        python -m pytest -q tests/engine/test_mesh_refinement_engine.py

A misspelled keyword in either dictionary is read past without an error, so "it ran" proves
nothing. What is checked is the mesh: the number of cells whose centre is in the region, against
the volume over the cell size cubed.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytestmark = [pytest.mark.engine, pytest.mark.slow]

CENTRE = ["10 [mm]", "5 [mm]", "5 [mm]"]
BASE: dict[str, int] = {}


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Any:
    from stokes.api import Session
    from tests.engine.ducts import make_duct

    folder = tmp_path_factory.mktemp("refine")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("STOKES_AGENT_HOME", str(folder / "agent"))
        patch.setenv("STOKES_HOME", str(folder / "home"))
        session = Session()
        make_duct(session, folder / "duct.stokes", 0.020, 0.010)
        # Walls at the base size, so the region is the only refinement.
        session.execute(
            "mesh.configure",
            mesher="snappy",
            values={"base_size": "1 [mm]", "surface_size": "1 [mm]"},
        )
        yield session


def _cells(session: Any, mesher: str) -> int:
    session.execute("mesh.configure", mesher=mesher)
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    assert status["state"] == "done", status
    node = session.require_project().find(status["path"])
    assert node.params["quality"]["failed_checks"] == 0, node.params["quality"]
    return int(node.params["cells"])


@pytest.mark.parametrize("mesher", ["snappy", "cfmesh"])
@pytest.mark.parametrize(
    ("shape", "values", "volume_mm3"),
    [
        ("box", {"centre": CENTRE, "size": ["6 [mm]", "4 [mm]", "4 [mm]"]}, 96.0),
        ("sphere", {"centre": CENTRE, "radius": "3 [mm]"}, 113.1),
        (
            "cylinder",
            {"centre": CENTRE, "radius": "2 [mm]", "length": "8 [mm]", "axis": "x"},
            100.5,
        ),
        ("near", {"tag": "walls", "distance": "2 [mm]"}, 20.0 * (100.0 - 36.0)),
    ],
)
def test_each_shape_adds_the_cells_its_volume_holds(
    project: Any, mesher: str, shape: str, values: dict[str, Any], volume_mm3: float
) -> None:
    """Half the base size is eight cells where one was, so a volume V mm³ adds about 7 V cells;
    the meshers add a transition round it, and octree rounding moves the edge by half a cell."""
    if mesher not in BASE:
        BASE[mesher] = _cells(project, mesher)
    made = project.execute("mesh.refine_add", shape=shape, cell_size="0.5 [mm]", **values)
    try:
        added = _cells(project, mesher) - BASE[mesher]
    finally:
        project.execute("mesh.refine_remove", refinement=made["id"])
    print(f"{mesher} {shape}: base {BASE[mesher]}, added {added}, 7V = {7 * volume_mm3:.0f}")
    assert 0.6 * 7 * volume_mm3 < added < 4.0 * 7 * volume_mm3


def test_a_hollow_cylinder_and_a_line(project: Any) -> None:
    """A ring adds cells by its own volume, a line by the row of cells it goes through."""
    plain = _cells(project, "cfmesh")
    where = {"axis": "x", "centre": CENTRE, "length": "8 [mm]", "cell_size": "0.5 [mm]"}
    ring = 3.14159 * (4**2 - 2.5**2) * 8
    added = {}
    for name, radii in (
        ("solid", {"radius": "4 [mm]"}),
        ("ring", {"radius": "4 [mm]", "inner_radius": "2.5 [mm]"}),
        ("line", {"radius": 0}),
    ):
        made = project.execute("mesh.refine_add", shape="cylinder", **radii, **where)
        try:
            added[name] = _cells(project, "cfmesh") - plain
        finally:
            project.execute("mesh.refine_remove", refinement=made["id"])
    print(f"cylinders: {plain}, added {added}, 7V of the ring = {7 * ring:.0f}")
    assert 0.5 * 7 * ring < added["ring"] < added["solid"]
    assert 0 < added["line"] < 0.5 * added["ring"]


def test_the_shapes_stokesmesh_adds(project: Any) -> None:
    """A tapered box, the inside of another part and a slab, each against the volume it holds
    (ADR-0070). Skipped on an install without StokesMesh."""
    from stokes.geometry.store import GeometryStore

    if project.execute("mesh.advise")["missing"]:
        pytest.skip("this install has no StokesMesh")
    plain = _cells(project, "cfmesh")
    built = project.execute(
        "cad.build",
        features=[
            {
                "name": "zone",
                "type": "box",
                "params": {"width": "12 [mm]", "height": "12 [mm]", "depth": "6 [mm]"},
            }
        ],
    )
    zone = project.require_project().find(built["bodies"][0]["id"])
    assert zone is not None
    assert GeometryStore.of(project).wait(str(zone.id), timeout=120)
    box = [float(v) for v in zone.params["bbox"]]
    inside = 1e9
    for i, high in enumerate((0.020, 0.010, 0.010)):
        inside *= max(0.0, min(box[i + 3], high) - max(box[i], 0.0))
    taper = {
        "axis": "x",
        "centre": CENTRE,
        "length": "8 [mm]",
        "near_size": ["1 [mm]", "2 [mm]", "2 [mm]"],
        "far_size": ["1 [mm]", "6 [mm]", "6 [mm]"],
    }
    volumes = {"taper": 8.0 * (4 + 36 + 12) / 3.0, "body": inside}
    for shape, values in (("taper", taper), ("body", {"body": zone.id})):
        made = project.execute("mesh.refine_add", shape=shape, cell_size="0.5 [mm]", **values)
        try:
            added = _cells(project, "cfmesh") - plain
        finally:
            project.execute("mesh.refine_remove", refinement=made["id"])
        print(f"{shape}: added {added}, 7V = {7 * volumes[shape]:.0f}")
        assert 0.5 * 7 * volumes[shape] < added < 5.0 * 7 * volumes[shape], shape
    # Cells a quarter as thick over 1 mm either way of the middle: about 6 mm of extra rows
    made = project.execute(
        "mesh.refine_add",
        shape="slab",
        axis="x",
        centre=CENTRE,
        distance="1 [mm]",
        cell_size="0.25 [mm]",
    )
    try:
        thin = _cells(project, "cfmesh")
    finally:
        project.execute("mesh.refine_remove", refinement=made["id"])
    print(f"slab: {plain} -> {thin}")
    assert 1.2 * plain < thin < 2.2 * plain
    # A third as thick along x only, over the middle 8 mm of the 20: about 16 more rows than 20
    made = project.execute(
        "mesh.refine_add",
        shape="directional",
        axis="x",
        centre=CENTRE,
        size=["8 [mm]", "30 [mm]", "30 [mm]"],
        cell_size="0.33 [mm]",
    )
    try:
        one_way = _cells(project, "cfmesh")
    finally:
        project.execute("mesh.refine_remove", refinement=made["id"])
    print(f"directional: {plain} -> {one_way}")
    assert 1.4 * plain < one_way < 2.4 * plain


def test_cells_along_the_edges_of_an_opening(project: Any) -> None:
    """The four edges of the 10 x 10 mm inlet in 0.5 mm cells, 0.25 mm at the corners, and 1 mm
    away from them (ADR-0070). Skipped on an install without StokesMesh."""
    from stokes_agent.foamascii import read_mesh

    if project.execute("mesh.advise")["missing"]:
        pytest.skip("this install has no StokesMesh")
    # The corners of the rim are corners of the walls, which only marked edges tell the mesher
    project.execute("mesh.configure", values={"mark_edges": True})
    plain = _cells(project, "cfmesh")
    made = project.execute(
        "mesh.refine_add",
        shape="edges",
        tag="inlet",
        cell_size="0.5 [mm]",
        end_size="0.25 [mm]",
        distance="0.5 [mm]",
    )
    try:
        cells = _cells(project, "cfmesh")
        node = project.require_project().find(project.execute("mesh.status")["path"])
        jobs = Path(os.environ["STOKES_AGENT_HOME"]) / "jobs"
        mesh = read_mesh(jobs / str(node.params["job"]))
    finally:
        project.execute("mesh.refine_remove", refinement=made["id"])
        project.execute("mesh.configure", mesher="snappy", values={"mark_edges": False})
    print(f"edges: {plain} -> {cells} cells")
    assert 1.2 * plain < cells < 6.0 * plain
    # The points on one edge of the inlet, in order: the gaps between them are the cells
    inlet = mesh.patch("inlet")
    points = np.array(
        sorted({p for f in range(inlet.start, inlet.start + inlet.size) for p in mesh.faces[f]})
    )
    where = mesh.points[points]
    low = where.min(axis=0)
    flat = int(np.argmin(np.ptp(where, axis=0)))
    a, b = (i for i in range(3) if i != flat)
    along = np.sort(where[np.abs(where[:, b] - low[b]) < 1e-6][:, a]) - low[a]
    gaps = np.diff(along)
    print(f"edges: {(1e3 * gaps).round(3).tolist()} mm")
    assert gaps[0] < 0.3e-3 and 0.3e-3 < gaps[len(gaps) // 2] < 0.6e-3
    inside = np.linalg.norm(where - 0.5 * (low + where.max(axis=0)), axis=1).min()
    assert inside < 1.1e-3, "the middle of the inlet keeps its 1 mm cells"


def test_gmsh_refines_near_the_walls(project: Any) -> None:
    plain = _cells(project, "gmsh")
    made = project.execute(
        "mesh.refine_add", shape="near", tag="walls", distance="1 [mm]", cell_size="0.5 [mm]"
    )
    try:
        refined = _cells(project, "gmsh")
    finally:
        project.execute("mesh.refine_remove", refinement=made["id"])
    print(f"gmsh near: {plain} -> {refined}")
    assert refined > 2 * plain
