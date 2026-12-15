"""Refinement regions meshed for real on the box duct: each keyword is accepted and makes cells.

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 \\
        python -m pytest -q tests/engine/test_mesh_refinement_engine.py

A misspelled keyword in either dictionary is read past without an error, so "it ran" proves
nothing. What is checked is the mesh: the number of cells whose centre is in the region, against
the volume over the cell size cubed.
"""

from __future__ import annotations

from typing import Any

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
