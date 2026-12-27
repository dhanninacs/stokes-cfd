"""A mesh from a Fluent file, from the import to the case a host gets (`mesh.use_zones`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from stokes.api import Session
from stokes.errors import StokesError
from stokes.mesh import fluent_file
from stokes.mesh.drivers import driver_for
from stokes.mesh.model import SETTINGS_PATH
from stokes.mesh.snapshot import snapshot_for
from stokes_agent import fluent_mesh
from tests.fluent_block import write_block

pytest.importorskip("OCP")

SIZE = (0.04, 0.01, 0.01)


def _imported(tmp_path: Path, **block: Any) -> tuple[Session, dict[str, Any]]:  # Any: options, JSON
    source = tmp_path / "block.msh"
    write_block(source, (4, 2, 4), SIZE, **block)
    session = Session()
    session.execute("project.new", name="t", path=str(tmp_path / "t.stokes"))
    return session, session.execute("geometry.import", path=str(source), wait=True)


def _case(session: Session, folder: Path) -> tuple[Any, list[str]]:  # Any: the record
    snap = snapshot_for(session, session.require_project().get(SETTINGS_PATH))
    driver = driver_for(snap.mesher)
    for path, text in driver.write(snap).items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(text)
    return snap, [step["name"] for step in driver.steps(snap)]


def test_one_flow_brings_its_boundaries(tmp_path: Path) -> None:
    session, part = _imported(tmp_path)
    assert part["params"]["faces"] == 3
    assert part["params"]["bbox"] == pytest.approx([0, 0, 0, *SIZE])
    made = session.execute("mesh.use_zones", node=part["id"])
    assert [(r["name"], r["kind"]) for r in made["regions"]] == [("water", "fluid")]
    assert {b["name"]: b["kind"] for b in made["boundaries"]} == {
        "inlet": "velocity_inlet",
        "outlet": "pressure_outlet",
        "sides": "wall",
    }
    assert (made["cells"], made["undecided"]) == (32, [])
    snap, steps = _case(session, tmp_path / "case")
    assert steps == ["checkMesh"]
    mesh = fluent_mesh.read(tmp_path / "case")
    assert mesh.cells == driver_for("file").cell_count(snap) == 32
    assert {(p.name, p.type, p.size) for p in mesh.patches} == {
        ("inlet", "patch", 8),
        ("outlet", "patch", 8),
        ("sides", "wall", 48),
    }


@pytest.mark.parametrize("shadow", [False, True])
def test_two_domains_share_their_wall(tmp_path: Path, shadow: bool) -> None:
    session, group = _imported(tmp_path, solid_from=2, shadow=shadow)
    made = session.execute("mesh.use_zones", node=group["id"])
    assert [(r["name"], r["kind"]) for r in made["regions"]] == [
        ("water", "fluid"),
        ("steel_plate", "solid"),
    ]
    assert "contact" not in {b["name"] for b in made["boundaries"]}
    left = session.execute("boundary.uncovered")
    assert left["faces"] == 0
    assert [part["shared"][0]["with"] for part in left["parts"]] == ["steel_plate", "water"]
    snap, steps = _case(session, tmp_path / "case")
    assert steps == ["checkMesh", "splitMeshRegions"]
    assert snap.interfaces == (("steel_plate", "water"),)
    assert snap.default_region == "steel_plate"
    assert snap.region_patches["water"] == ("inlet", "outlet", "sides")
    mesh = fluent_mesh.read(tmp_path / "case")
    assert {name: cells.size for name, cells in mesh.zones.items()} == {"water": 16}
    # Eight faces of the wall, each one face again however the file kept them
    assert mesh.neighbour.size == 3 * 2 * 4 + 4 * 1 * 4 + 4 * 2 * 3


def test_the_boundaries_can_be_changed_after_the_import(tmp_path: Path) -> None:
    """The patches follow the project's boundaries, not the file's words."""
    session, part = _imported(tmp_path)
    made = session.execute("mesh.use_zones", node=part["id"])
    inlet = next(b["id"] for b in made["boundaries"] if b["name"] == "inlet")
    before = snapshot_for(session, session.require_project().get(SETTINGS_PATH))
    session.execute("boundary.set", boundary=inlet, kind="symmetry")
    after = snapshot_for(session, session.require_project().get(SETTINGS_PATH))
    types = driver_for("file").patch_types
    assert (types(before)["inlet"], types(after)["inlet"]) == ("patch", "symmetry")


def test_it_is_one_step_to_undo(tmp_path: Path) -> None:
    session, part = _imported(tmp_path)
    before = session.execute("node.tree")
    session.execute("mesh.use_zones", node=part["id"])
    session.execute("history.undo")
    assert session.execute("node.tree") == before


def test_a_body_without_a_region_is_named(tmp_path: Path) -> None:
    session, group = _imported(tmp_path, solid_from=2)
    made = session.execute("mesh.use_zones", node=group["id"])
    session.execute("region.delete", region=made["regions"][1]["id"])
    with pytest.raises(StokesError, match="steel_plate has none"):
        snapshot_for(session, session.require_project().get(SETTINGS_PATH))


def test_a_part_from_cad_has_no_mesh_to_use(tmp_path: Path) -> None:
    session = Session()
    session.execute("project.new", name="t", path=str(tmp_path / "t.stokes"))
    drawn = session.require_project().add("/geometry", "part", "drawn")
    with pytest.raises(StokesError, match="did not come from a mesh file"):
        session.execute("mesh.use_zones", node=drawn.id)
    session.execute("mesh.configure", mesher="file", values={"domain_part": drawn.id})
    with pytest.raises(StokesError, match="the mesh a file brought"):
        snapshot_for(session, session.require_project().get(SETTINGS_PATH))


def test_flows_that_open_into_each_other_are_one(tmp_path: Path) -> None:
    source = tmp_path / "two.msh"
    write_block(source, (4, 2, 2), SIZE, second_fluid=2)
    ready = fluent_file.bodies(fluent_file.read(source))
    assert [(b.name, b.cells.size) for b in ready.bodies] == [("water", 16)]
    assert "wake" in ready.notes[0]


def test_a_plate_inside_a_flow_is_a_wall_on_both_sides(tmp_path: Path) -> None:
    source = tmp_path / "plate.msh"
    write_block(source, (4, 2, 4), SIZE, solid_from=2)
    # The same mesh with one domain: its wall now has the flow on both sides
    text = source.read_text().replace("(12 (2 1 10 1 4))\n(12 (4 11 20 1 4))", "(12 (2 1 20 1 4))")
    source.write_text(text)
    ready = fluent_file.bodies(fluent_file.read(source))
    faces = {f.name: f.faces.size for f in ready.bodies[0].faces}
    assert faces["contact"] == 16
    points, triangles, ids = fluent_file.surface(ready, ready.bodies[0])
    a, b, c = (points[triangles[:, k]] for k in range(3))
    volume = np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6
    assert volume == pytest.approx(np.prod(SIZE))
    assert ids.size == triangles.shape[0]
