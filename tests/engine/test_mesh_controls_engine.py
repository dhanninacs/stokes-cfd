"""The finer mesh settings on real meshes of the Flanged pipe sample (ADR-0070).

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 \\
        python -m pytest -q tests/engine/test_mesh_controls_engine.py

It needs StokesMesh and its `stokesmesh` tool on the engine's PATH, and is skipped without them.
What each setting does to the cells is measured in StokesMesh's own tests; this proves that a
setting made in Stokes reaches the mesher, that the agent runs the steps, and that the mesh passes.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from stokes_agent.foamascii import read_mesh
from tests.engine.ducts import check_log

pytestmark = [pytest.mark.engine, pytest.mark.slow]

CASES: dict[str, tuple[str, dict[str, Any], list[str]]] = {
    "sizes": (
        "cfmesh",
        {"curvature_angle": 12, "gap_cells": 6, "smallest_size": "0.5 [mm]", "improve_mesh": True},
        ["checkTools", "cartesianMesh", "improveMesh", "numberCells"],
    ),
    "sizes from the exact shape": (
        "cfmesh",
        {"curvature_angle": 12, "curvature_source": "exact", "smallest_size": "0.5 [mm]"},
        ["checkTools", "cartesianMesh", "numberCells"],
    ),
    "layers": (
        "cfmesh",
        {
            "layers": 5,
            "layer_mode": "first_height",
            "first_layer_height": "0.05 [mm]",
            "layer_fit": "drop",
            "improve_mesh": True,
        },
        ["checkTools", "cartesianMesh", "improveMesh", "numberCells"],
    ),
    "tetrahedra with layers": (
        "cfmesh_tet",
        {"layers": 3, "layer_mode": "total", "total_layer_thickness": "0.8 [mm]"},
        ["checkTools", "tetMesh"],
    ),
    "sharp edges and a hexahedral core": (
        "cfmesh",
        {"mark_edges": True, "cell_finish": "hex_core", "core_rows": 2, "improve_mesh": True},
        ["checkTools", "markEdges", "cartesianMesh", "convertCells", "improveMesh"],
    ),
    "hexahedra only": (
        "cfmesh_poly",
        {"cell_finish": "all_hex", "improve_mesh": True},
        ["checkTools", "pMesh", "convertCells", "improveMesh"],
    ),
    "layers evened out within limits": (
        "cfmesh",
        {"layers": 3, "layer_smoothing": "limits", "layer_evenness": 0.05},
        ["checkTools", "cartesianMesh", "numberCells"],
    ),
    "touching places opened": (
        "cfmesh",
        {"open_touching": True, "improve_mesh": True},
        ["checkTools", "cartesianMesh", "improveMesh", "numberCells"],
    ),
    "wrapped first": (
        "cfmesh",
        {"surface_step": "wrap", "surface_step_size": "1 [mm]", "improve_mesh": True},
        ["checkTools", "wrapSurface", "cartesianMesh", "improveMesh", "numberCells"],
    ),
    "remeshed first": (
        "cfmesh_poly",
        {"surface_step": "remesh", "surface_step_size": "2 [mm]"},
        ["checkTools", "remeshSurface", "pMesh"],
    ),
    "standard shapes from snappyHexMesh": (
        "snappy",
        {"cell_finish": "standard_shapes", "improve_mesh": True},
        ["checkTools", "blockMesh", "surfaceFeatures", "snappyHexMesh", "convertCells"],
    ),
}


@pytest.mark.parametrize("name", list(CASES))
def test_the_setting_reaches_the_mesh(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))

    import stokes.app.demo  # noqa: F401 - registers the Flanged pipe sample
    from stokes.api import Session

    mesher, values, steps = CASES[name]
    session = Session()
    sample = session.execute("project.samples")["samples"][0]["id"]
    session.execute("project.sample_open", sample=sample)
    session.execute(
        "mesh.configure",
        mesher=mesher,
        values={"cores": 2, "layers": 0, "base_size": "8 [mm]", **values},
    )
    session.execute("mesh.generate", wait=True, force=True)

    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    log = session.execute("mesh.log", lines=60)
    assert status["state"] == "done", (status, log)
    node = session.require_project().find(status["path"])
    assert node is not None
    quality = node.params["quality"]
    assert node.params["ok"] is True, quality
    assert sorted(node.meta["patch_types"]) == ["inlet", "outlet", "walls"]

    job = tmp_path / "agent" / "jobs" / str(node.params["job"])
    for step in steps:
        assert (job / f"log.{step}").is_file(), f"{step} did not run"
    if "numberCells" in steps:  # as the mesher leaves them, neighbours are up to a mesh apart
        mesh = read_mesh(job)
        apart = int(abs(mesh.neighbour - mesh.owner[: mesh.neighbour.size]).max())
        assert apart < int(mesh.owner.max()) // 5
    kinds = quality["cell_types"]
    if name == "hexahedra only":
        assert {k for k, n in kinds.items() if n} == {"hex"}
    if name in ("standard shapes from snappyHexMesh", "sharp edges and a hexahedral core"):
        assert kinds.get("poly", 0) == 0
    if name == "tetrahedra with layers":
        assert kinds["prism"] > 0 and kinds["tet"] > 0


def test_a_duct_is_swept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A box of 20 x 10 x 60 mm, its two ends as openings, swept along with layers on the walls."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    session.execute("project.new", name="duct")
    built = session.execute(
        "cad.build",
        features=[
            {
                "name": "duct",
                "type": "box",
                "params": {"width": "20 [mm]", "height": "10 [mm]", "depth": "60 [mm]"},
            }
        ],
    )
    assert built
    part = next(n for n in session.require_project().nodes() if n.type == "part")
    values = {
        "domain_part": part.id,
        "cores": 2,
        "base_size": "1 [mm]",
        "accept_unassigned": True,
        "sweep_layers": 24,
        "sweep_ratio": 1.1,
    }
    session.execute("mesh.configure", mesher="swept", values=values)
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    assert status["state"] == "done", status
    node = session.require_project().find(status["path"])
    assert node is not None and node.params["ok"] is True, status
    kinds = {k: n for k, n in node.params["quality"]["cell_types"].items() if n}
    said = check_log(tmp_path / "agent/jobs" / str(node.params["job"]))
    volume = float(re.findall(r"Total volume = ([0-9.e-]+[0-9])", said)[0])
    assert volume == pytest.approx(20e-3 * 10e-3 * 60e-3, rel=1e-6), "its corners are cut off"
    assert set(kinds) == {"hex"} and kinds["hex"] % 24 == 0


def test_a_tiny_step_is_pinched_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two boxes side by side, one 0.05 mm higher, meshed in 1 mm cells and fitted by hand."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    session.execute("project.new", name="step")
    size = {"width": "10 [mm]", "depth": "10 [mm]"}
    beside = {"origin": ["10 [mm]", "0.025 [mm]", "0 [mm]"], "combine": "join"}
    built = session.execute(
        "cad.build",
        features=[
            {"name": "low", "type": "box", "params": {**size, "height": "10 [mm]"}},
            {"name": "high", "type": "box", "params": {**size, "height": "10.05 [mm]", **beside}},
        ],
    )
    values = {
        "domain_part": built["bodies"][-1]["id"],
        "base_size": "1 [mm]",
        "accept_unassigned": True,
        "surface_step": "pinch",
        "mark_edges": True,
        "fit_passes": 3,
        "fit_step": 0.4,
        "fit_move": 0.3,
        "fit_smoothing": 8,
    }
    session.execute("mesh.configure", mesher="cfmesh_tet", values=values)
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    assert status["state"] == "done", (status, session.execute("mesh.log", lines=40))
    node = session.require_project().find(status["path"])
    assert node is not None
    job = tmp_path / "agent/jobs" / str(node.params["job"])
    said = (job / "log.pinchSurface").read_text()
    print(said)
    # The second wording is that of FoamWin win.26 and later.
    none_left = ", 0 left" in said or "still: 0 edges, 0 narrow faces" in said
    assert none_left and "0 short edges and 0 narrow" not in said
    assert "Surface fitting: 3 passes, step 0.4, 8 rounds" in (job / "log.tetMesh").read_text()
    volume = re.findall(r"Total volume = ([0-9.e-]+[0-9])", check_log(job))
    assert float(volume[0]) == pytest.approx(2e-6, rel=6e-3)


def test_a_tilted_duct_is_cut_into_cubes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """20 x 10 x 40 mm, turned by 25 and 15 degrees: at a slant to the grid, and along its wall."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    session.execute("project.new", name="tilted")
    size = {"width": "20 [mm]", "height": "10 [mm]", "depth": "40 [mm]"}
    lean, turn = {"angle": "25 [deg]", "axis": "x"}, {"angle": "15 [deg]", "axis": "z"}
    session.execute(
        "cad.build",
        features=[
            {"name": "box", "type": "box", "params": size},
            {"name": "leaning", "type": "rotate", "on": "box", "params": lean},
            {"name": "duct", "type": "rotate", "on": "leaning", "params": turn},
        ],
    )
    part = [n for n in session.require_project().nodes() if n.type == "part"][-1]
    faces = session.execute("geometry.faces", part=str(part.id))["faces"]
    largest = max(faces, key=lambda f: f["area"])["id"]
    members = [{"part": str(part.id), "faces": [largest]}]
    session.execute("tag.create", name="floor", members=members)
    session.execute("boundary.assign", target="floor", kind="wall")
    floor = next(n for n in session.require_project().nodes() if n.type == "boundary")
    values = {"domain_part": part.id, "cores": 2, "base_size": "1 [mm]", "accept_unassigned": True}
    session.execute("mesh.configure", mesher="cfmesh", values={**values, "mark_edges": True})
    found = {}
    for way in ("free", "along"):
        session.execute("parameter.set", node=str(floor.id), name="align_cells", value=way)
        session.execute("mesh.generate", wait=True, force=True)
        status = session.execute("mesh.status")
        if "StokesMesh" in str(status):
            pytest.skip("this install has no StokesMesh")
        assert status["state"] == "done", status
        node = session.require_project().find(status["path"])
        assert node is not None
        said = check_log(tmp_path / "agent/jobs" / str(node.params["job"]))
        volume = float(re.findall(r"Total volume = ([0-9.e-]+[0-9])", said)[0])
        assert volume == pytest.approx(20e-3 * 10e-3 * 40e-3, rel=1e-3)
        found[way] = float(re.findall(r"non-orthogonality Max: \S+ average: ([0-9.]+)", said)[0])
    print(f"average non-orthogonality, degrees: {found}")
    # cfMesh smooths a box square to the grid to 1 to 4 degrees as well
    assert found["along"] < 0.5 * found["free"]


@pytest.mark.parametrize("shape", ["pipe sample", "duct", "bend"])
def test_the_advice_makes_a_mesh_that_needs_nothing_more(
    shape: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three calls, as an agent makes them: advise and apply, generate, and ask how it came out."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    import stokes.app.demo  # noqa: F401 - registers the Flanged pipe sample
    from stokes.api import Session

    session = Session()
    if shape == "pipe sample":
        sample = session.execute("project.samples")["samples"][0]["id"]
        session.execute("project.sample_open", sample=sample)
    else:
        session.execute("project.new", name="case")
        feature: dict[str, Any] = {
            "duct": {
                "type": "box",
                "params": {"width": "20 [mm]", "height": "10 [mm]", "depth": "80 [mm]"},
            },
            "bend": {
                "type": "pipe",
                "params": {
                    "path": [[0, 0, 0], ["80 [mm]", 0, 0], ["80 [mm]", "80 [mm]", 0]],
                    "diameter": "20 [mm]",
                    "bend_radius": "30 [mm]",
                },
            },
        }[shape]
        session.execute("cad.build", features=[{"name": "body", **feature}])
    advice = session.execute("mesh.advise", detail="coarse", apply=True)
    if advice["missing"]:
        pytest.skip("this install has no StokesMesh")
    assert advice["mesher"] == {"pipe sample": advice["mesher"], "duct": "structured"}.get(
        shape, "cfmesh"
    )
    session.execute("mesh.configure", values={"accept_unassigned": True, "cores": 2})
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    assert status["state"] == "done", (status, advice)
    quality = session.execute("mesh.quality")
    assert quality["next"] == [], (quality["next"], advice["because"])
    cells = int(quality["checkmesh"]["cells"])
    assert advice["cells"] / 5 < cells < advice["cells"] * 8, (advice["cells"], cells)


def test_a_mesh_is_written_for_other_programs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CGNS, SU2 and Fluent files of the pipe, through `mesh.export`; VTK reads the CGNS one."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    import stokes.app.demo  # noqa: F401 - registers the Flanged pipe sample
    from stokes.api import Session

    session = Session()
    sample = session.execute("project.samples")["samples"][0]["id"]
    session.execute("project.sample_open", sample=sample)
    if session.execute("mesh.advise", detail="coarse")["missing"]:
        pytest.skip("this install has no StokesMesh")
    session.execute("mesh.configure", mesher="cfmesh", values={"base_size": "10 [mm]", "layers": 0})
    session.execute("mesh.generate", wait=True, force=True)
    cells = int(session.execute("mesh.quality")["checkmesh"]["cells"])
    session.execute(
        "mesh.export",
        path="out",
        folder=str(tmp_path),
        formats=["cgns", "su2", "fluent"],
        wait=True,
    )
    out = tmp_path / "out"
    assert sorted(p.name for p in out.iterdir() if p.name.startswith("mesh.")) == [
        "mesh.cgns",
        "mesh.msh",
        "mesh.su2",
    ]
    su2 = (out / "mesh.su2").read_text()
    assert int(su2.split("NELEM=")[1].split()[0]) >= cells
    assert all(f"MARKER_TAG= {name}" in su2 for name in ("inlet", "outlet", "walls"))
    vtk = pytest.importorskip("vtkmodules.vtkIOCGNSReader")
    reader = vtk.vtkCGNSReader()
    reader.SetFileName(str(out / "mesh.cgns"))
    reader.UpdateInformation()
    reader.EnableAllBases()
    reader.Update()
    steps = reader.GetOutput().NewIterator()
    steps.InitTraversal()
    assert steps.GetCurrentDataObject().GetNumberOfCells() == cells


def test_each_wall_keeps_its_own_first_height(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A square duct with 0.1 mm cells on its floor and 0.3 mm on its roof, read off the mesh."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session
    from stokes_agent.foamascii import read_mesh

    session = Session()
    session.execute("project.new", name="walls")
    built = session.execute(
        "cad.build",
        features=[
            {
                "name": "duct",
                "type": "box",
                "params": {"width": "20 [mm]", "height": "20 [mm]", "depth": "40 [mm]"},
            }
        ],
    )
    part = built["bodies"][0]["id"]
    wanted = {"floor": (-1.0, 1e-4), "roof": (1.0, 3e-4)}
    for name, (side, height) in wanted.items():
        faces = session.execute("geometry.faces", part=part, where={"normal": [0, side, 0]})
        boundary = session.execute(
            "boundary.assign", target=faces["members"], kind="wall", name=name
        )
        session.execute(
            "parameter.set",
            node=boundary["boundary"]["id"],
            name="layer_first_height",
            value=f"{height} [m]",
        )
    session.execute(
        "mesh.configure",
        mesher="cfmesh",
        values={
            "domain_part": part,
            "base_size": "2 [mm]",
            "surface_size": "2 [mm]",
            "layers": 3,
            "cores": 2,
            "accept_unassigned": True,
        },
    )
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    assert status["state"] == "done", status
    node = session.require_project().find(status["path"])
    assert node is not None
    mesh = read_mesh(tmp_path / "agent" / "jobs" / str(node.params["job"]))
    of_cell: dict[int, set[int]] = {}
    for face, points in enumerate(mesh.faces):
        of_cell.setdefault(int(mesh.owner[face]), set()).update(points)
        if face < len(mesh.neighbour):
            of_cell.setdefault(int(mesh.neighbour[face]), set()).update(points)
    for name, (_side, height) in wanted.items():
        patch = mesh.patch(name)
        # Away from the side walls, where the wall cell is a flat slab: its extent along y
        found = []
        for face in range(patch.start, patch.start + patch.size):
            if abs(mesh.points[mesh.faces[face]][:, 0]).max() > 0.006:
                continue
            y = mesh.points[sorted(of_cell[int(mesh.owner[face])])][:, 1]
            found.append(float(y.max() - y.min()))
        print(f"{name}: {len(found)} cells, {min(found):.6f} to {max(found):.6f} m")
        assert found and min(found) > 0.9 * height and max(found) < 1.1 * height


def _pipe_in_a_block(session: Any) -> dict[str, str]:
    """Water through a 10 mm square duct in an aluminium block of 30 x 30 x 40 mm, as two bodies
    that share the duct's four walls: the parts' ids by region."""
    session.execute("project.new", name="cooled block")
    built = session.execute(
        "cad.build",
        features=[
            {
                "name": "block",
                "type": "box",
                "params": {"width": "30 [mm]", "height": "30 [mm]", "depth": "40 [mm]"},
            },
            {
                "name": "bore",
                "type": "box",
                "params": {
                    "width": "10 [mm]",
                    "height": "10 [mm]",
                    "depth": "40 [mm]",
                    "combine": "cut",
                },
            },
            {"name": "flow", "type": "fluid_volume"},
        ],
    )
    assert built["ok"], built
    water = built["bodies"][0]["id"]
    # The block before it was cut is still in the tree, out of the simulation
    parts = [n for n in session.require_project().nodes() if n.type == "part"]
    metal = next(str(n.id) for n in parts if n.params["simulate"] and str(n.id) != water)
    return {"water": water, "metal": metal}


def test_bodies_are_meshed_one_at_a_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The flow in fine hexahedra with layers, the block in coarse tetrahedra, coupled where they
    touch although their faces do not match."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session
    from stokes_agent.foamascii import read_mesh

    session = Session()
    parts = _pipe_in_a_block(session)
    for region, kind in (("water", "fluid"), ("metal", "solid")):
        session.execute("region.create", name=region, kind=kind, bodies=[parts[region]])
    warm = {"velocity": "0.1 [m/s]", "temperature": "300 [K]"}
    session.execute("boundary.assign", target="opening_1", kind="velocity_inlet", values=warm)
    session.execute(
        "boundary.assign",
        target="opening_2",
        kind="pressure_outlet",
        values={"pressure": "0 [Pa]", "backflow_temperature": "300 [K]"},
    )
    session.execute("parameter.set", node=parts["metal"], name="body_mesher", value="cfmesh_tet")
    session.execute(
        "mesh.configure",
        mesher="cfmesh",
        values={
            "domain_part": parts["water"],
            "base_size": "2 [mm]",
            "surface_size": "1 [mm]",
            "layers": 3,
            "cores": 2,
            "separate_bodies": True,
            "accept_unassigned": True,
        },
    )
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    log = session.execute("mesh.log", lines=60)
    assert status["state"] == "done", (status["error"], log)
    node = session.require_project().find(status["path"])
    assert node is not None
    assert "region_order" in node.meta, (node.meta, log)
    assert sorted(node.meta["region_order"]) == ["metal", "water"]
    assert node.meta["interfaces"] == [["metal", "water"]]
    job = tmp_path / "agent" / "jobs" / str(node.params["job"])
    assert (job / "log.meshBodies").is_file() and (job / "log.metal_tetMesh").is_file()
    water, metal = read_mesh(job, "water"), read_mesh(job, "metal")
    whole = read_mesh(job)
    assert whole.cells == water.cells + metal.cells
    assert water.patch("water_to_metal").type == metal.patch("metal_to_water").type == "mappedWall"
    print(f"cells: {water.cells} water, {metal.cells} metal")
    kinds = node.params["quality"]["cell_types"]
    assert kinds["hex"] > 0 and kinds["tet"] > 0
    assert kinds["prism"] == 0, "a solid gets no layers unless it asks for them"

    # A change to the block leaves the flow's mesh as it is
    session.execute("parameter.set", node=parts["metal"], name="body_mesher", value="cfmesh")
    session.execute("parameter.set", node=parts["metal"], name="body_base_size", value="4 [mm]")
    session.execute("mesh.generate", wait=True)
    node = session.require_project().find(session.execute("mesh.status")["path"])
    assert node is not None and node.params["state"] == "done", node
    again = tmp_path / "agent" / "jobs" / str(node.params["job"])
    assert again != job and (again / "log.reuse").is_file()
    assert (again / "log.start").is_file() and not (again / "log.start2").exists()
    assert (again / "log.cartesianMesh").is_file() and not (again / "log.tetMesh").exists()
    assert read_mesh(again, "water").cells == water.cells
    assert node.params["quality"]["cell_types"]["tet"] == 0
    said = {r: (again / f"system/{r}/meshDict").read_text() for r in ("water", "metal")}
    assert "0.004;" in said["metal"] and "0.004;" not in said["water"], "each its own base size"


@pytest.mark.parametrize(
    ("mesher", "setting", "block", "engine", "watts"),
    [
        ("cfmesh", "separate_bodies", "cfmesh_tet", "of14.fluid", 29.0),
        ("cfmesh", "shared_faces", "same", "of14.fluid", 30.0),
        ("cfmesh", "shared_faces", "same", "coupled.simple", 30.0),
        ("filled", "shared_faces", "same", "of14.fluid", 28.8),
        ("filled", "shared_faces", "same", "coupled.simple", 28.8),
    ],
)
def test_heat_crosses_the_wall_between_two_bodies(
    mesher: str,
    setting: str,
    block: str,
    engine: str,
    watts: float,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Oil at 0.1 m/s in a steel block with one side at 350 K, at the usual residual target: the
    heat has settled within 1 % of what a tight one gives (it was up to 11 % short, 2026-12-26).

    At this cell size the oil takes 28.4 W on snappyHexMesh's matching mesh, 28.9 W on two
    hexahedral meshes and 30.2 W on one with shared faces and layers. Refined, the last goes 31.3
    and 31.8 W: the answer is near 32 W, and all of these are coarse. Filled from a surface mesh it
    is 28.8 W here and 31.5 W with five layers (ADR-0072's addendum)."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    parts = _pipe_in_a_block(session)
    made = {}
    for name, kind, values in (
        (
            "oil",
            "fluid",
            {
                "density": "1000 [kg/m^3]",
                "viscosity": "0.05 [Pa*s]",
                "specific_heat": "2000 [J/(kg*K)]",
                "thermal_conductivity": "0.6 [W/(m*K)]",
            },
        ),
        (
            "steel",
            "solid",
            {
                "density": "8000 [kg/m^3]",
                "specific_heat": "500 [J/(kg*K)]",
                "thermal_conductivity": "16 [W/(m*K)]",
            },
        ),
    ):
        template = "liquid" if kind == "fluid" else "solid"
        material = session.execute("material.create", name=name, kind=kind, template=template)
        for key, value in values.items():
            path = f"{material['path']}/{key}"
            session.execute("parameter.set", node=path, name="value", value=value)
        made[name] = material["id"]
    for region, kind, material in (("water", "fluid", "oil"), ("metal", "solid", "steel")):
        session.execute(
            "region.create",
            name=region,
            kind=kind,
            bodies=[parts[region]],
            material=made[material],
        )
    session.execute(
        "boundary.assign",
        target="opening_1",
        kind="velocity_inlet",
        values={"velocity": "0.1 [m/s]", "temperature": "300 [K]"},
    )
    session.execute(
        "boundary.assign",
        target="opening_2",
        kind="pressure_outlet",
        values={"pressure": "0 [Pa]", "backflow_temperature": "300 [K]"},
    )
    side = session.execute("geometry.faces", part=parts["metal"], where={"at": "x_min"})
    session.execute(
        "boundary.assign",
        target=side["members"],
        kind="wall",
        name="hot",
        region="metal",
        values={"thermal": "temperature", "temperature": "350 [K]"},
    )
    session.execute("parameter.set", node=parts["metal"], name="body_mesher", value=block)
    session.execute(
        "mesh.configure",
        mesher=mesher,
        values={
            "domain_part": parts["water"],
            "base_size": "2 [mm]",
            "layers": 2,
            "cores": 2,
            setting: True,
            "accept_unassigned": True,
        },
    )
    session.execute("mesh.generate", wait=True, force=True)
    if "StokesMesh" in str(session.execute("mesh.status")):
        pytest.skip("this install has no StokesMesh")
    session.execute(
        "solve.configure",
        engine=engine,
        values={"energy": True, "iterations": 4000, "cores": 1 if engine[0] == "c" else 2},
    )
    run = session.execute("run.start", wait=True)["run"]
    stream = session.execute("results.streams", run=run)["streams"][0]
    print(f"heat {stream['heat']:.2f} W, pressure drop {stream['pressure_drop']:.1f} Pa")
    assert stream["mass_flow_out"] == pytest.approx(0.01, rel=1e-3)
    assert stream["heat"] == pytest.approx(watts, rel=0.01)


def test_two_domains_in_2d(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Oil between plates 10 mm apart, 100 mm long, under 4 mm of insulation held at 350 K, one cell
    through. Its pressure drop is 12 mu U L / H^2 = 12 Pa. The insulation carries nearly all of the
    temperature drop: with none in the oil, and with all a developed flow would have, the heat of
    this 5 mm slice is 0.125 and 0.121 W."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    session.execute("project.new", name="flat")
    slab = {"width": "100 [mm]", "depth": "5 [mm]"}
    built = session.execute(
        "cad.build",
        features=[
            {"name": "oil", "type": "box", "params": {**slab, "height": "10 [mm]"}},
            {
                "name": "cover",
                "type": "box",
                "params": {**slab, "height": "4 [mm]", "origin": ["0 [mm]", "7 [mm]", "0 [mm]"]},
            },
        ],
    )
    parts = {f["name"]: f["bodies"][0]["id"] for f in built["features"]}
    kinds = {"oil": ("fluid", "liquid"), "cover": ("solid", "solid")}
    values = {
        "oil": {
            "density": "1000 [kg/m^3]",
            "viscosity": "0.05 [Pa*s]",
            "specific_heat": "2000 [J/(kg*K)]",
            "thermal_conductivity": "0.6 [W/(m*K)]",
        },
        "cover": {
            "density": "100 [kg/m^3]",
            "specific_heat": "1000 [J/(kg*K)]",
            "thermal_conductivity": "0.02 [W/(m*K)]",
        },
    }
    for name, (kind, template) in kinds.items():
        material = session.execute("material.create", name=name, kind=kind, template=template)
        for key, value in values[name].items():
            path = f"{material['path']}/{key}"
            session.execute("parameter.set", node=path, name="value", value=value)
        session.execute(
            "region.create", name=name, kind=kind, bodies=[parts[name]], material=material["id"]
        )

    def assign(part: str, at: str, kind: str, name: str, **values: Any) -> None:
        face = session.execute("geometry.faces", part=parts[part], where={"at": at})["members"]
        session.execute(
            "boundary.assign", target=face, kind=kind, name=name, region=part, values=values
        )

    warm = "300 [K]"
    assign("oil", "x_min", "velocity_inlet", "inlet", velocity="0.02 [m/s]", temperature=warm)
    outlet = {"pressure": "0 [Pa]", "backflow_temperature": warm}
    assign("oil", "x_max", "pressure_outlet", "outlet", **outlet)
    assign("cover", "y_max", "wall", "hot", thermal="temperature", temperature="350 [K]")
    session.execute(
        "mesh.configure",
        mesher="swept",
        values={
            "domain_part": parts["oil"],
            "base_size": "1 [mm]",
            "surface_size": "1 [mm]",
            "separate_bodies": True,
            "two_d": "planar",
            "accept_unassigned": True,
        },
    )
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    assert status["state"] == "done", (status, session.execute("mesh.log", lines=60))
    node = session.require_project().find(status["path"])
    assert node is not None and node.meta["two_d"]["thickness"] == pytest.approx(5e-3)
    said = check_log(tmp_path / "agent/jobs" / str(node.params["job"]))
    assert "Mesh has 2 geometric (non-empty/wedge) directions" in said
    session.execute(
        "solve.configure",
        engine="of14.fluid",
        values={"energy": True, "iterations": 4000, "residual_target": 1e-8},
    )
    run = session.execute("run.start", wait=True)["run"]
    stream = session.execute("results.streams", run=run)["streams"][0]
    print(f"heat {stream['heat']:.4f} W, pressure drop {stream['pressure_drop']:.2f} Pa")
    assert stream["mass_flow_out"] == pytest.approx(0.001, rel=1e-3)
    assert stream["pressure_drop"] == pytest.approx(12.0, rel=0.05)
    assert 0.120 < stream["heat"] < 0.126


def _two_flows_in_a_block(session: Any) -> dict[str, str]:
    """Two 8 mm square channels through a steel block of 34 x 18 x 30 mm: the parts by region."""

    def bore(name: str, x: str) -> dict[str, Any]:
        size = {"width": "8 [mm]", "height": "8 [mm]", "depth": "30 [mm]"}
        params = {**size, "origin": [x, "0 [mm]", "0 [mm]"], "combine": "cut"}
        return {"name": name, "type": "box", "params": params}

    session.execute("project.new", name="exchanger")
    block = {"width": "34 [mm]", "height": "18 [mm]", "depth": "30 [mm]"}
    built = session.execute(
        "cad.build",
        features=[
            {"name": "block", "type": "box", "params": block},
            bore("first", "-8 [mm]"),
            bore("second", "8 [mm]"),
            {"name": "flows", "type": "fluid_volume", "params": {"all_volumes": True}},
        ],
    )
    assert built["ok"], built
    flows = [body["id"] for body in built["bodies"]]
    parts = [n for n in session.require_project().nodes() if n.type == "part"]
    steel = next(str(n.id) for n in parts if n.params["simulate"] and str(n.id) not in flows)
    return {"cooling_water": flows[0], "hot_oil": flows[1], "steel_block": steel}


@pytest.mark.parametrize("mesher", ["cfmesh", "cfmesh_tet", "cfmesh_poly", "filled"])
def test_named_domains_share_their_faces(
    mesher: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shared topology: two flows and the block between them, each under its own name. A shared
    wall has the same faces on both sides, the layers grow in the flows at the height asked for
    without moving it, and a Fluent mesh of it has the same domains.

    Hexahedra keep the openings exactly. Tetrahedra and polyhedra cut across some of their corners:
    up to 2 % of the opening at these 8 cells across, 0.25 % at 16 (2026-12-26)."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    import numpy as np
    from scipy.spatial import cKDTree

    from stokes.api import Session
    from stokes_agent.foamascii import read_mesh

    session = Session()
    parts = _two_flows_in_a_block(session)
    for region, part in parts.items():
        kind = "solid" if region == "steel_block" else "fluid"
        session.execute("region.create", name=region, kind=kind, bodies=[part])
    for number, kind in enumerate(("velocity_inlet", "pressure_outlet") * 2, start=1):
        values = {"velocity": "0.1 [m/s]"} if kind == "velocity_inlet" else {"pressure": "0 [Pa]"}
        session.execute("boundary.assign", target=f"opening_{number}", kind=kind, values=values)
    session.execute(
        "mesh.configure",
        mesher=mesher,
        values={
            "domain_part": parts["cooling_water"],
            "base_size": "2 [mm]",
            "layers": 2,
            "layer_mode": "first_height",
            "first_layer_height": "0.1 [mm]",
            "layer_fit": "squeeze" if mesher == "filled" else "drop",
            "cores": 4,
            "shared_faces": True,
            "accept_unassigned": True,
        },
    )
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    assert status["state"] == "done", (status, session.execute("mesh.log", lines=40))
    node = session.require_project().find(status["path"])
    assert node is not None and node.params["ok"] is True, node.params["quality"]
    job = tmp_path / "agent" / "jobs" / str(node.params["job"])

    held = {name: read_mesh(job, name) for name in parts}
    print("cells: " + ", ".join(f"{mesh.cells} {name}" for name, mesh in held.items()))

    def area(mesh: Any, name: str) -> float:
        patch = mesh.patch(name)
        total = 0.0
        for face in mesh.faces[patch.start : patch.start + patch.size]:
            p = mesh.points[face]
            c = p.mean(axis=0)
            around = np.cross(p - c, np.roll(p, -1, axis=0) - c).sum(axis=0)
            total += 0.5 * float(np.linalg.norm(around))
        return total

    def corners(mesh: Any, name: str) -> Any:
        patch = mesh.patch(name)
        used = {p for f in mesh.faces[patch.start : patch.start + patch.size] for p in f}
        return mesh.points[sorted(used)]

    near = {"cfmesh": 1e-6, "cfmesh_tet": 0.025, "cfmesh_poly": 0.005, "filled": 1e-6}[mesher]
    said = (job / ("log.splitMeshRegions" if mesher == "filled" else "log.couple")).read_text()
    for flow, openings in (("cooling_water", (1, 2)), ("hot_oil", (3, 4))):
        names = {p.name for p in held[flow].patches if p.size}
        ends = {f"opening_{k}" for k in openings}
        assert names == {*ends, f"{flow}_to_steel_block"}, "its own openings and its wall alone"
        for end in ends:
            assert area(held[flow], end) == pytest.approx(64e-6, rel=near)
        mine = held[flow].patch(f"{flow}_to_steel_block")
        theirs = held["steel_block"].patch(f"steel_block_to_{flow}")
        assert mine.size == theirs.size
        assert f"The faces of {flow}_to_steel_block match" in said
        a = corners(held[flow], mine.name)
        b = corners(held["steel_block"], theirs.name)
        assert a.shape == b.shape and cKDTree(b).query(a)[0].max() < 2e-8, "the same points"

    session.execute("mesh.export", path="out", folder=str(tmp_path), formats=["fluent"], wait=True)
    msh = (tmp_path / "out" / "mesh.msh").read_text()
    for zone in ("fluid cooling_water", "fluid hot_oil", "solid steel_block"):
        assert zone in msh
    assert "velocity-inlet opening_1" in msh and "pressure-outlet opening_4" in msh
    assert "wall steel_block-to-hot_oil" in msh or "wall hot_oil-to-steel_block" in msh

    # OpenFOAM's own reader of Fluent meshes shares no code with the writer
    from stokes_agent.engine_env import resolve_engine, resolve_utility

    env = resolve_engine()
    back = tmp_path / "back"
    (back / "system").mkdir(parents=True)
    (back / "system" / "controlDict").write_bytes((job / "system" / "controlDict").read_bytes())
    said = ""
    check = resolve_utility(env, "checkMesh")
    assert check is not None
    convert = Path(check).with_name(Path(check).name.replace("checkMesh", "fluent3DMeshToFoam"))
    for argv in ([str(convert), str(tmp_path / "out" / "mesh.msh")], [check]):
        done = subprocess.run(
            argv,
            cwd=back,
            env=dict(env.env),
            capture_output=True,
            text=True,
            check=False,
        )
        said = done.stdout
        assert done.returncode == 0, said[-600:]
    assert "Mesh OK." in said, said[-900:]
    assert int(re.findall(r"cells: +([0-9]+)", said)[0]) == sum(m.cells for m in held.values())
    volume = float(re.findall(r"Total volume = ([0-9.e-]+[0-9])", said)[0])
    assert volume == pytest.approx(34e-3 * 18e-3 * 30e-3, rel=2e-4)
