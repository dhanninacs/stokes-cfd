"""Changes to the finished mesh, made for real and measured on it (ADR-0070): a 20 x 10 x 60 mm duct
in 2 mm hexahedra. Needs StokesMesh on the host."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytestmark = pytest.mark.engine
MM2, MM3 = 1e-6, 1e-9
WALLS = 2 * (20 + 10) * 60 * MM2


def _duct(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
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
        tags={"inlet": {"at": "z_min"}, "outlet": {"at": "z_max"}, "walls": "rest"},
    )
    assert built["ok"], built
    for tag, kind in (
        ("inlet", "velocity_inlet"),
        ("outlet", "pressure_outlet"),
        ("walls", "wall"),
    ):
        session.execute("boundary.assign", target=tag, kind=kind)
    session.execute(
        "mesh.configure",
        mesher="cfmesh",
        values={
            "domain_part": built["bodies"][0]["id"],
            "base_size": "2 [mm]",
            "surface_size": "2 [mm]",
            "cores": 2,
            "mark_edges": True,
        },
    )
    return session


def _mesh(session: Any, tmp_path: Path) -> tuple[int, float, dict[str, float]]:
    """Cells, volume and each patch's area."""
    from stokes_agent.foamascii import read_mesh

    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    assert status["state"] == "done", (status, session.execute("mesh.log", lines=40))
    node = session.require_project().find(status["path"])
    assert node.params["ok"] is True, node.params["quality"]
    mesh = read_mesh(tmp_path / "agent" / "jobs" / str(node.params["job"]))
    areas = {}
    for patch in mesh.patches:
        total = 0.0
        for face in range(patch.start, patch.start + patch.size):
            p = mesh.points[mesh.faces[face]]
            total += 0.5 * np.linalg.norm(np.cross(p - p[0], np.roll(p, -1, 0) - p[0]).sum(0))
        areas[patch.name] = float(total)
    return mesh.cells, float(node.params["quality"]["total_volume"]), areas


def test_a_plate_lies_where_it_was_drawn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """10 x 30 mm across the whole height, 0.7 mm off the middle: on no plane of the mesh."""
    session = _duct(tmp_path, monkeypatch)
    before, volume, plain = _mesh(session, tmp_path)
    assert plain["walls"] == pytest.approx(WALLS, rel=1e-6)
    session.execute(
        "mesh.edit_add",
        kind="plate",
        axis="x",
        centre=["0.7 [mm]", "0 [mm]", "30 [mm]"],
        size=["1 [mm]", "20 [mm]", "30 [mm]"],
        tag="walls",
    )
    after, same, areas = _mesh(session, tmp_path)
    print(f"plate: {before} -> {after} cells")
    assert after > before and same == pytest.approx(volume, rel=1e-6)
    # Both sides of a plate 10 mm high; its ends fall on the nearest rows of cells
    assert areas["walls"] - plain["walls"] == pytest.approx(2 * 10 * 30 * MM2, rel=0.08)


def test_the_mesh_is_extended_repeated_and_mirrored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _duct(tmp_path, monkeypatch)
    before, volume, _ = _mesh(session, tmp_path)
    assert volume == pytest.approx(20 * 10 * 60 * MM3, rel=1e-5)

    session.execute(
        "mesh.edit_add", kind="extrude", tag="inlet", length="20 [mm]", layers=8, growth=1.1
    )
    cells, longer, areas = _mesh(session, tmp_path)
    assert longer == pytest.approx(20 * 10 * 80 * MM3, rel=1e-5)
    assert areas["inlet"] == pytest.approx(200 * MM2, rel=1e-6)
    assert areas["walls"] == pytest.approx(WALLS * 80 / 60, rel=1e-5)

    side = ["20 [mm]", "0 [mm]", "0 [mm]"]
    session.execute("mesh.edit_add", kind="repeat", count=3, step=side)
    tripled, wide, areas = _mesh(session, tmp_path)
    assert tripled == 3 * cells and wide == pytest.approx(3 * longer, rel=1e-6)
    # Three ducts side by side, open to each other: one of 60 x 10 mm
    assert areas["walls"] == pytest.approx(2 * (60 + 10) * 80 * MM2, rel=1e-5)

    for edit in session.execute("mesh.edit_list")["edits"]:
        session.execute("mesh.edit_remove", edit=edit["id"])
    session.execute("mesh.edit_add", kind="mirror", axis="z")
    doubled, twice, areas = _mesh(session, tmp_path)
    print(f"mirror: {before} -> {doubled} cells, inlet {areas.get('inlet', 0.0):.2e}")
    assert doubled == 2 * before and twice == pytest.approx(2 * volume, rel=1e-6)
    assert areas["outlet"] == pytest.approx(2 * 200 * MM2, rel=1e-6), "an outlet at each end"
    assert areas.get("inlet", 0.0) == 0.0, "the plane is inside the mesh now"


def test_every_cell_is_split(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Twice over: 64 cells of each, in the same duct with the same boundaries."""
    session = _duct(tmp_path, monkeypatch)
    before, volume, plain = _mesh(session, tmp_path)
    session.execute("mesh.edit_add", kind="split", count=2)
    cells, same, areas = _mesh(session, tmp_path)
    print(f"split: {before} -> {cells} cells")
    assert cells == 64 * before and same == pytest.approx(volume, rel=1e-9)
    assert areas == pytest.approx(plain, rel=1e-9)


def test_a_boundary_moves_and_gives_faces_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The outlet moved 6 mm out: the same cells, a duct 66 mm long. Then the far half of the walls
    given to the outlet, and one cell in the middle joined to its neighbour."""
    session = _duct(tmp_path, monkeypatch)
    before, volume, plain = _mesh(session, tmp_path)
    session.execute("mesh.edit_add", kind="shift", tag="outlet", step=[0, 0, "6 [mm]"])
    after, longer, areas = _mesh(session, tmp_path)
    assert after == before and longer == pytest.approx(volume * 66 / 60, rel=1e-5)
    assert areas["outlet"] == pytest.approx(200 * MM2, rel=1e-6)
    assert areas["walls"] == pytest.approx(WALLS * 66 / 60, rel=1e-5)
    assert not [w for w in session.execute("mesh.status")["warnings"] if "of the part" in w]

    session.execute("mesh.edit_remove", edit="shift")
    session.execute("mesh.edit_add", kind="reassign", tag="walls", into="outlet")
    session.execute("mesh.edit_add", kind="join", centre=["1 [mm]", "1 [mm]", "15 [mm]"])
    after, same, areas = _mesh(session, tmp_path)
    assert after == before - 1 and same == pytest.approx(volume, rel=1e-6)
    assert areas["walls"] == pytest.approx(0.5 * plain["walls"], rel=1e-5)
    assert areas["outlet"] == pytest.approx(200 * MM2 + 0.5 * WALLS, rel=1e-5)


def test_a_repair_that_would_break_the_mesh_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _duct(tmp_path, monkeypatch)
    place = ["0 [mm]", "1 [mm]", "30 [mm]"]
    session.execute("mesh.edit_add", kind="nudge", centre=place, step=["9 [mm]", 0, 0])
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    assert status["state"] == "failed" and "the wrong way" in status["error"], status


def test_flow_between_periodic_sides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The duct's two narrow sides made periodic: a plane channel, whose creeping flow loses
    12 mu U L / h2 = 72 Pa over its length and a little more at the entrance. With walls there
    instead the duct would lose 105 Pa."""
    session = _duct(tmp_path, monkeypatch)
    part = session.require_project().find("/mesh/settings").params["domain_part"]
    session.execute("tag.delete", tag="walls", force=True)
    made = {}
    for name, end, kind in (
        ("left", "x_min", "cyclic"),
        ("right", "x_max", "cyclic"),
        ("floor", "y_min", "wall"),
        ("roof", "y_max", "wall"),
    ):
        faces = session.execute("geometry.faces", part=part, where={"at": end})["members"]
        made[name] = session.execute("boundary.assign", target=faces, kind=kind, name=name)
    sides = [made[name]["boundary"]["id"] for name in ("left", "right")]
    for own, other in (sides, sides[::-1]):
        session.execute("parameter.set", node=own, name="partner", value=other)
    session.execute(
        "boundary.assign", target="inlet", kind="velocity_inlet", values={"velocity": "0.01 [m/s]"}
    )
    material = session.execute("material.create", name="syrup", kind="fluid", template="liquid")
    for key, value in (("density", "1000 [kg/m^3]"), ("viscosity", "1 [Pa*s]")):
        path = f"{material['path']}/{key}"
        session.execute("parameter.set", node=path, name="value", value=value)
    session.execute("region.assign", target=part, material=material["id"], name="fluid")
    session.execute("mesh.configure", values={"base_size": "1 [mm]", "surface_size": "1 [mm]"})
    _mesh(session, tmp_path)
    session.execute(
        "solve.configure",
        engine="of14.incompressibleFluid",
        values={"iterations": 2000, "cores": 2, "residual_target": 1e-6},
    )
    run = session.execute("run.start", wait=True)["run"]
    stream = session.execute("results.streams", run=run)["streams"][0]
    print(f"heat none, pressure drop {stream['pressure_drop']:.1f} Pa")
    assert 72.0 < stream["pressure_drop"] < 80.0


def test_a_preview_shows_the_sizes_and_a_lost_edge_stops_the_mesh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _duct(tmp_path, monkeypatch)
    session.execute("mesh.configure", values={"stop_after": "sizes"})
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    assert status["state"] == "done", status
    node = session.require_project().find(status["path"])
    assert node.meta["preview"] == "sizes"
    job = tmp_path / "agent" / "jobs" / str(node.params["job"])
    assert "Stopping after step templateGeneration" in (job / "log.cartesianMesh").read_text()

    # Without its edges marked, 2 mm cells round the duct's long edges off
    values = {"stop_after": "finished", "strict_features": True, "mark_edges": False}
    session.execute("mesh.configure", values=values)
    session.execute("mesh.generate", wait=True, force=True)
    node = session.require_project().find("/mesh/results").children[0]
    assert node.params["state"] == "failed"
    assert "sharp edges" in str(node.params["error"]), node.params["error"]
    session.execute("mesh.configure", values={"mark_edges": True})
    _mesh(session, tmp_path)


def _syrup(session: Any) -> None:
    """A liquid thick enough for creeping flow, at 10 mm/s."""
    part = session.require_project().find("/mesh/settings").params["domain_part"]
    material = session.execute("material.create", name="syrup", kind="fluid", template="liquid")
    for key, value in (("density", "1000 [kg/m^3]"), ("viscosity", "1 [Pa*s]")):
        path = f"{material['path']}/{key}"
        session.execute("parameter.set", node=path, name="value", value=value)
    session.execute("region.assign", target=part, material=material["id"], name="fluid")
    session.execute(
        "boundary.assign", target="inlet", kind="velocity_inlet", values={"velocity": "0.01 [m/s]"}
    )
    session.execute(
        "solve.configure",
        engine="of14.incompressibleFluid",
        values={"iterations": 2000, "cores": 2, "residual_target": 1e-6},
    )


def test_the_mesh_follows_a_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Three rounds from a mesh five cells high. An even mesh of 0.5 mm, 96,000 cells, gives
    115.6 Pa and one of 1 mm, 12,000 cells, 109.4 (2026-12-26)."""
    session = _duct(tmp_path, monkeypatch)
    _syrup(session)
    drops, cells = [], []
    for _round in range(3):
        cells.append(_mesh(session, tmp_path)[0])
        run = session.execute("run.start", wait=True)["run"]
        stream = session.execute("results.streams", run=run)["streams"][0]
        drops.append(stream["pressure_drop"])
        said = session.execute("mesh.adapt", field="U", share=0.6)
        assert said["run"] == run and said["next"][0]["command"] == "mesh.generate"
    print(f"heat none, cells {cells}, pressure drops {[round(d, 1) for d in drops]} Pa")
    assert cells[1] < 12000 and drops[1] == pytest.approx(109.4, abs=2.0)
    assert cells[2] < 80000 and drops[2] == pytest.approx(115.6, abs=2.0)
    assert len(session.execute("mesh.refine_list")["refinements"]) == 1, "the one node is reused"
