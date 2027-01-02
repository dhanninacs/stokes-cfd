"""Refinement regions: the commands, the records the snapshot carries and the dictionaries."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session, journal
from stokes.errors import StokesError
from stokes.mesh.estimate import estimate
from stokes.mesh.refinements import bounds_of, volume_in
from stokes.mesh.snapshot import snapshot_for
from stokes_agent.geo_lint import lint_geo
from stokes_agent.lint import lint_text


@pytest.fixture
def duct(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Session, dict[str, str]]:
    """The sample box duct (500 x 20 x 20 mm), meshed by snappyHexMesh at 2 mm."""
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    monkeypatch.syspath_prepend(str(Path(__file__).parent.parent))
    from tools.e2e_support import duct_project

    session = Session()
    made = duct_project(session, tmp_path / "duct.stokes")
    session.execute("mesh.configure", mesher="snappy", values={"base_size": "2 [mm]"})
    return session, made


def _snap(session: Session) -> Any:
    settings = session.require_project().find("/mesh/settings")
    assert settings is not None
    return snapshot_for(session, settings)


def _files(session: Session) -> dict[str, str]:
    from stokes.mesh.drivers import driver_for

    snap = _snap(session)
    files: dict[str, str] = driver_for(snap.mesher).write(snap)
    return files


def _squashed(text: str) -> str:
    return " ".join(text.split())


def test_a_bare_add_is_placed_on_the_part_and_refines(duct: tuple[Session, Any]) -> None:
    session, _ = duct
    for shape in ("box", "sphere", "cylinder"):
        made = session.execute("mesh.refine_add", shape=shape)
        assert made["cell_size"] == pytest.approx(0.001), "half the base size"
        assert made["level"] == 1
    snap = _snap(session)
    assert len(snap.refinement_regions) == 3
    for record in snap.refinement_regions:
        box = bounds_of(record)
        domain = snap.domain_bbox
        assert all(domain[i] < box[i] < box[i + 3] < domain[i + 3] for i in range(3)), record
    codes = {f["code"] for f in session.execute("mesh.precheck")["findings"]}
    assert not codes & {"mesh.refinement_idle", "mesh.refinement_outside"}


def test_a_volume_lands_on_the_picked_faces(duct: tuple[Session, dict[str, str]]) -> None:
    from stokes.geometry.selection import load_members

    session, made = duct
    tag = session.require_project().get(made["inlet"])
    faces = [int(i) for m in load_members(str(tag.params["members"])) for i in m.ids(None)]
    placed = session.execute(
        "mesh.refine_add", shape="sphere", at=[{"part": made["part"], "faces": faces}]
    )
    assert placed["centre"] == pytest.approx((0.0, 0.01, 0.01)), "the middle of the 20 mm inlet"
    with pytest.raises(StokesError, match="not on the part"):
        session.execute("mesh.refine_add", shape="box", at=[{"part": made["part"], "faces": [99]}])


def test_the_snappy_dictionary_has_each_shape_and_passes_the_lint(
    duct: tuple[Session, dict[str, str]],
) -> None:
    session, made = duct
    centre = ["10 [mm]", "5 [mm]", "5 [mm]"]
    session.execute(
        "mesh.refine_add",
        shape="box",
        centre=centre,
        size=["4 [mm]", "6 [mm]", "8 [mm]"],
        cell_size="0.5 [mm]",
    )
    session.execute("mesh.refine_add", shape="sphere", centre=centre, radius="2 [mm]")
    session.execute(
        "mesh.refine_add", shape="cylinder", centre=centre, radius="1 [mm]", length="6 [mm]"
    )
    session.execute("mesh.refine_add", shape="near", tag=made["walls"], distance="1 [mm]")
    session.execute(
        "mesh.refine_add", shape="near", tag="walls", distance="0.4 [mm]", cell_size="0.5 [mm]"
    )
    files = _files(session)
    text = _squashed(files["system/snappyHexMeshDict"])
    assert "refine_1 { type box; min (0.008 0.002 0.001); max (0.012 0.008 0.009); }" in text
    assert "refine_2 { type sphere; centre (0.01 0.005 0.005); radius 0.002; }" in text
    assert "type cylinder; point1 (0.007 0.005 0.005); point2 (0.013 0.005 0.005);" in text
    # `inside` takes one `level`, `distance` a `levels` list in increasing distance (the installed
    # annotated dictionary).
    assert "refine_1 { mode inside; level 2; }" in text
    assert "walls { mode distance; levels ((0.0004 2) (0.001 1)); }" in text
    for rel, body in files.items():
        assert not lint_text(rel, body), rel


def test_a_farther_finer_band_swallows_a_nearer_coarser_one(
    duct: tuple[Session, dict[str, str]],
) -> None:
    session, _ = duct
    session.execute("mesh.refine_add", shape="near", tag="walls", distance="1 [mm]")
    session.execute(
        "mesh.refine_add", shape="near", tag="walls", distance="3 [mm]", cell_size="0.5 [mm]"
    )
    text = _squashed(_files(session)["system/snappyHexMeshDict"])
    assert "levels ((0.003 2));" in text


def test_the_cfmesh_dictionary_has_each_shape_and_passes_the_lint(
    duct: tuple[Session, dict[str, str]],
) -> None:
    session, _ = duct
    session.execute("mesh.configure", mesher="cfmesh")
    session.execute("mesh.refine_add", shape="box", size=["4 [mm]", "6 [mm]", "8 [mm]"])
    session.execute("mesh.refine_add", shape="sphere", radius="2 [mm]")
    session.execute("mesh.refine_add", shape="cylinder", radius="1 [mm]", length="6 [mm]")
    session.execute("mesh.refine_add", shape="near", tag="walls", distance="1.5 [mm]")
    files = _files(session)
    text = _squashed(files["system/meshDict"])
    assert "lengthX 0.004; lengthY 0.006; lengthZ 0.008; cellSize 0.001001;" in text
    assert "type sphere;" in text and "type cone;" in text
    assert "walls { cellSize 0.001; refinementThickness 0.0015; }" in text
    for rel, body in files.items():
        assert not lint_text(rel, body), rel
    # One entry per patch is all cfMesh has: a second region on it is refused by name.
    session.execute("mesh.refine_add", shape="near", tag="walls", distance="3 [mm]")
    with pytest.raises(StokesError, match="one refinement near 'walls'"):
        _files(session)


def test_a_cylinder_is_hollow_or_a_line(duct: tuple[Session, dict[str, str]]) -> None:
    session, _ = duct
    session.execute("mesh.configure", mesher="cfmesh")
    where = {"axis": "x", "centre": ["10 [mm]", "5 [mm]", "5 [mm]"], "length": "8 [mm]"}
    ring = session.execute(
        "mesh.refine_add", shape="cylinder", radius="4 [mm]", inner_radius="3 [mm]", **where
    )
    session.execute("mesh.refine_add", shape="cylinder", radius=0, **where)
    counted = [r["cells"] for r in estimate(_snap(session))["regions"]]
    assert counted[0] > 0 and counted[1] == 0
    text = _squashed(_files(session)["system/meshDict"])
    assert "type hollowCone; p0 (0.006 0.005 0.005); p1 (0.014 0.005 0.005);" in text
    assert "radius0_Outer 0.004; radius1_Outer 0.004;" in text
    assert "radius0_Inner 0.003; radius1_Inner 0.003;" in text
    assert "type line; p0 (0.006 0.005 0.005); p1 (0.014 0.005 0.005);" in text
    listed = session.execute("mesh.refine_list")["refinements"]
    assert listed[0]["inner"] == pytest.approx(0.003) and "inner_radius" in listed[0]["uses"]

    session.execute("mesh.configure", mesher="snappy")
    with pytest.raises(StokesError, match="a hollow cylinder"):
        _files(session)
    session.execute("mesh.refine_remove", refinement=ring["id"])
    with pytest.raises(StokesError, match="along a line"):
        _files(session)
    session.execute(
        "mesh.refine_add", shape="cylinder", radius="1 [mm]", inner_radius="2 [mm]", **where
    )
    with pytest.raises(StokesError, match="inner radius below its radius"):
        _snap(session)


def test_the_shapes_stokesmesh_adds(duct: tuple[Session, dict[str, str]]) -> None:
    """A tapered box, the inside of another part and a slab (ADR-0070)."""
    from stokes.geometry.store import GeometryStore

    session, _ = duct
    session.execute("mesh.configure", mesher="cfmesh")
    session.execute(
        "mesh.refine_add",
        shape="taper",
        axis="z",
        near_size=["2 [mm]", "4 [mm]", "1 [mm]"],
        far_size=["8 [mm]", "6 [mm]", "1 [mm]"],
        length="40 [mm]",
    )
    made = session.execute(
        "cad.build",
        features=[
            {
                "name": "zone",
                "type": "box",
                "params": {"width": "4 [mm]", "height": "4 [mm]", "depth": "9 [mm]"},
            }
        ],
    )
    zone = session.require_project().find(made["bodies"][0]["id"])
    assert zone is not None
    assert GeometryStore.of(session).wait(str(zone.id), timeout=120)
    session.execute("mesh.refine_add", shape="body", body=zone.name)
    session.execute("mesh.refine_add", shape="slab", axis="y", distance="1 [mm]")
    box = {"centre": ["10 [mm]", "5 [mm]", "5 [mm]"], "size": ["4 [mm]", "6 [mm]", "8 [mm]"]}
    session.execute("mesh.refine_add", shape="directional", axis="x", **box)
    record = _snap(session)
    assert record.controls == {"refined_shapes": True}
    # The count leaves out what has no volume of its own, and still counts the tapered box
    counted = {r["refinement"]: r["cells"] for r in estimate(record)["regions"]}
    assert [c > 0 for c in counted.values()] == [True, False, False, False]
    files = _files(session)
    text = _squashed(files["system/meshDict"])
    assert "type taperedBox;" in text
    assert "side (1 0 0); size0 (0.002 0.004); size1 (0.008 0.006);" in text
    assert "refineInside yes;" in text and "refine_2.stl" in text
    assert files["constant/geometry/refine_2.stl"].count("facet normal") >= 12
    assert "type gradedPlane;" in text and "normal (0 1 0); scalingFactor 0.5;" in text
    assert "type box; centre (0.01 0.005 0.005); lengthX 0.004; scaleX 0.5;" in text
    assert "lengthY 0.006; scaleY 1; lengthZ 0.008; scaleZ 1;" in text
    for rel, body in files.items():
        assert not lint_text(rel, body), rel

    # snappyHexMesh refines inside a part, and has no word for the other two.
    session.execute("mesh.configure", mesher="snappy")
    with pytest.raises(StokesError, match="tapered box"):
        _files(session)
    for region in session.execute("mesh.refine_list")["refinements"]:
        if region["shape"] != "body":
            session.execute("mesh.refine_remove", refinement=region["id"])
    text = _squashed(_files(session)["system/snappyHexMeshDict"])
    assert "type triSurface;" in text and "mode inside; level 1;" in text


def test_cells_along_edges_and_from_a_run(duct: tuple[Session, dict[str, str]]) -> None:
    session, _ = duct
    session.execute("mesh.configure", mesher="cfmesh")
    session.execute("mesh.refine_add", shape="edges", tag="inlet", end_size="0.25 [mm]")
    files = _files(session)
    text = _squashed(files["system/meshDict"])
    assert 'minCellSize 0.00025; sizesFrom "constant/geometry/sizes.txt";' in text
    rows = files["constant/geometry/sizes.txt"].splitlines()
    assert int(rows[0]) == len(rows) - 3 > 100
    assert estimate(_snap(session))["regions"][0]["cells"] == 0

    with pytest.raises(StokesError, match="no finished run to follow"):
        session.execute("mesh.adapt")
    with pytest.raises(StokesError, match="name the finished run"):
        session.execute("mesh.refine_add", shape="solution")
    session.execute("mesh.refine_add", shape="solution", run="r_1", field="T")
    with pytest.raises(StokesError, match="there is no run 'r_1'"):
        _snap(session)
    session.execute("mesh.configure", mesher="snappy")
    with pytest.raises(StokesError, match="snappyHexMesh cannot make cells"):
        _files(session)


def test_a_tapered_boxs_volume_is_the_hand_calculated_one() -> None:
    record = {
        "shape": "taper",
        "point1": (0.0, 0.0, 0.0),
        "point2": (0.0, 0.0, 3.0),
        "axis": "z",
        "size1": (1.0, 1.0),
        "size2": (2.0, 2.0),
    }
    # The frustum of a pyramid: h/3 (A + B + sqrt(AB))
    assert volume_in(record, (-9.0, -9.0, -9.0, 9.0, 9.0, 9.0)) == pytest.approx(7.0)
    assert bounds_of(record) == (-1.0, -1.0, 0.0, 1.0, 1.0, 3.0)


def test_gmsh_takes_near_and_refuses_volumes_and_blockmesh_refuses_both(
    duct: tuple[Session, dict[str, str]],
) -> None:
    session, _ = duct
    near = session.execute("mesh.refine_add", shape="near", tag="walls", distance="1 [mm]")
    session.execute("mesh.configure", mesher="gmsh")
    files = _files(session)
    assert "DistMin = 0.001;" in files["system/domain.geo"]
    assert not lint_geo(files["system/domain.geo"])
    session.execute("mesh.refine_add", shape="sphere", name="ball")
    with pytest.raises(StokesError, match="Gmsh cannot refine inside a volume \\('ball'\\)") as e:
        _files(session)
    assert e.value.details["code"] == "mesh.refinement_unsupported"
    session.execute("mesh.configure", mesher="blockmesh")
    with pytest.raises(StokesError, match="blockMesh cannot"):
        _files(session)
    blocked = session.execute("mesh.precheck")["findings"]
    assert any(f["code"] == "mesh.refinement_unsupported" for f in blocked)
    session.execute("mesh.refine_remove", refinement="ball")
    session.execute("mesh.refine_remove", refinement=near["id"])
    _files(session)


def test_no_region_leaves_the_dictionary_and_the_basis_alone(duct: tuple[Session, Any]) -> None:
    from stokes.mesh.basis import changed_tasks, mesh_basis_parts

    session, _ = duct
    before, parts = _files(session), mesh_basis_parts(_snap(session), "d", "e")
    made = session.execute("mesh.refine_add", shape="box")
    with_region = mesh_basis_parts(_snap(session), "d", "e")
    assert changed_tasks(parts, with_region) == ["sizing"]
    session.execute("node.rename", node=made["id"], name="wake")
    assert mesh_basis_parts(_snap(session), "d", "e") == with_region, "a name is not the mesh"
    session.execute("mesh.refine_remove", refinement="wake")
    assert _files(session) == before
    assert mesh_basis_parts(_snap(session), "d", "e") == parts


def test_the_estimate_counts_the_region(duct: tuple[Session, Any]) -> None:
    """A 4 x 6 x 8 mm box at 0.5 mm instead of 2 mm: 1536 cells where 24 were."""
    session, _ = duct
    plain = estimate(_snap(session))
    session.execute(
        "mesh.refine_add",
        shape="box",
        size=["4 [mm]", "6 [mm]", "8 [mm]"],
        cell_size="0.5 [mm]",
    )
    found = estimate(_snap(session))
    assert found["regions"][0]["cells"] == 1512
    middle = (found["low"] + found["high"] - plain["low"] - plain["high"]) / 2
    assert middle == pytest.approx(1512, abs=2)


def test_volumes_are_the_hand_calculated_ones() -> None:
    domain = (0.0, 0.0, 0.0, 1.0, 1.0, 1.0)
    ball = {"shape": "sphere", "centre": (0.5, 0.5, 0.5), "radius": 0.25}
    assert volume_in(ball, domain) == pytest.approx(4 / 3 * math.pi * 0.25**3)
    half = {"shape": "box", "min": (0.5, 0.0, 0.0), "max": (1.5, 1.0, 1.0)}
    assert volume_in(half, domain) == pytest.approx(0.5)
    rod = {
        "shape": "cylinder",
        "point1": (0.0, 0.5, 0.5),
        "point2": (1.0, 0.5, 0.5),
        "radius": 0.1,
    }
    assert volume_in(rod, domain) == pytest.approx(math.pi * 0.01)
    assert bounds_of(rod) == pytest.approx((0.0, 0.4, 0.4, 1.0, 0.6, 0.6))


def test_a_wake_goes_round_the_body_and_widens_behind_it() -> None:
    """A 2 x 1 x 1 m body at the origin, the flow along +x: its width is 1 m, and five of them are
    four pieces of 1.25 m, each half a margin and a tenth of its distance wider."""
    import numpy as np

    from stokes.mesh.wakes import pieces

    corners = np.array([[x, y, z] for x in (0, 2) for y in (0, 1) for z in (0, 1)], dtype=float)
    record = {
        "node": "n",
        "name": "refine_1",
        "size": 0.1,
        "end_size": 0.2,
        "direction": (3.0, 0.0, 0.0),
        "lengths": 5.0,
        "spread": 0.1,
    }
    made = pieces(record, corners)
    assert [p["shape"] for p in made] == ["box"] * 5
    assert made[0]["min"] == pytest.approx((-0.25, -0.25, -0.25))
    assert made[0]["max"] == pytest.approx((2.0, 1.25, 1.25))
    assert made[1]["min"] == pytest.approx((2.0, -0.375, -0.375))
    assert made[4]["max"] == pytest.approx((7.0, 1.75, 1.75))
    assert [round(p["size"], 4) for p in made] == [0.1, 0.1, 0.126, 0.1587, 0.2]
    # In a part 1 m high, z from 0 to 1, that height is not a width: the 1 m across y is one still,
    # and a body 3 m across y is then 3 m wide
    room = np.array([[x, y, z] for x in (-9, 9) for y in (-9, 9) for z in (0, 1)], dtype=float)
    wide = pieces(record, corners * [1.0, 3.0, 1.0], room)
    assert wide[4]["max"][0] == pytest.approx(2.0 + 5.0 * 3.0)
    assert pieces(record, corners * [1.0, 3.0, 1.0])[4]["max"][0] == pytest.approx(7.0)
    upstream = pieces({**record, "direction": (-1.0, 0.0, 0.0)}, corners)
    assert upstream[4]["min"][0] == pytest.approx(-5.0) and upstream[0]["max"][0] == 2.25
    slanted = pieces({**record, "direction": (1.0, 1.0, 0.0)}, corners)
    assert {p["shape"] for p in slanted} == {"cylinder"}
    way = np.subtract(slanted[2]["point2"], slanted[2]["point1"])
    assert way[0] == pytest.approx(way[1]) and way[2] == pytest.approx(0.0)
    reach = bounds_of(slanted[0])
    assert all(reach[i] <= 0.0 and reach[i + 3] >= corners[:, i].max() for i in range(3))


def test_a_wake_follows_the_inlet_and_the_body(duct: tuple[Session, dict[str, str]]) -> None:
    """The duct's walls stand for a body: the flow is the inlet's, and every mesher of volumes
    writes the boxes, none of them past the outlet."""
    from stokes.mesh.wakes import flow_direction

    session, made = duct
    inlet = next(
        n
        for n in session.require_project().nodes()
        if n.type == "boundary" and n.params.get("tag") == made["inlet"]
    )
    assert inlet.params["kind"] == "velocity_inlet"
    for values, way in (
        ({"direction": "components", "velocity_x": "3 [m/s]", "velocity_y": "4 [m/s]"}, (0.6, 0.8)),
        ({"direction": "vector", "direction_vector": [1, 0, 0]}, (1.0, 0.0)),
        ({"direction": "normal"}, (1.0, 0.0)),
    ):
        session.execute("boundary.set", boundary=inlet.id, values=values)
        assert flow_direction(session, made["walls"]) == pytest.approx((*way, 0.0))
    assert flow_direction(session, made["inlet"]) is None, "the body itself is not asked"
    with pytest.raises(StokesError, match="pass its boundary"):
        session.execute("mesh.refine_add", shape="wake")
    wake = session.execute("mesh.refine_add", shape="wake", tag=made["walls"], cell_size="1 [mm]")
    assert wake["direction"] == pytest.approx((1.0, 0.0, 0.0)) and wake["tag_name"] == "walls"
    assert len(wake["pieces"]) == 5 and wake["lengths"] == 5.0
    regions = _snap(session).refinement_regions
    assert [r["shape"] for r in regions] == ["box"], "behind the walls is outside the mesh"
    session.execute("mesh.refine_set", refinement=wake["id"], direction=[-1, 0, 0], lengths=2)
    assert len(session.execute("mesh.refine_list")["refinements"][0]["pieces"]) == 3
    assert "refine_1_1" in _files(session)["system/snappyHexMeshDict"]
    for mesher, file in (("cfmesh", "system/meshDict"),):
        session.execute("mesh.configure", mesher=mesher)
        assert "refine_1_1" in _files(session)[file]
    for bad in ([0, 0, 0], [1, 0], ["x", 0, 0]):
        with pytest.raises(StokesError, match="three numbers"):
            session.execute("mesh.refine_set", refinement=wake["id"], direction=bad)
    codes = {f["code"] for f in session.execute("mesh.precheck")["findings"]}
    assert "mesh.refinement_outside" not in codes


def test_idle_and_outside_regions_are_said(duct: tuple[Session, Any]) -> None:
    session, _ = duct
    session.execute("mesh.refine_add", shape="box", name="coarse", cell_size="3 [mm]")
    session.execute("mesh.refine_add", shape="box", name="away", centre=["1 [m]", "1 [m]", "1 [m]"])
    found = {f["code"]: f["message"] for f in session.execute("mesh.precheck")["findings"]}
    assert "coarse" in found["mesh.refinement_idle"]
    assert "away" in found["mesh.refinement_outside"]


def test_edits_are_single_undo_steps(duct: tuple[Session, dict[str, str]]) -> None:
    session, _ = duct
    made = session.execute("mesh.refine_add", shape="sphere", name="jet")
    session.execute("mesh.refine_set", refinement="jet", radius="3 [mm]")
    listed = session.execute("mesh.refine_list")["refinements"]
    assert [(r["name"], r["radius"]) for r in listed] == [("jet", 0.003)]
    session.execute("history.undo")
    assert session.execute("mesh.refine_list")["refinements"][0]["radius"] != 0.003
    session.execute("history.undo")
    assert session.execute("mesh.refine_list")["refinements"] == []
    session.execute("history.redo")
    assert session.execute("mesh.refine_list")["refinements"][0]["id"] == made["id"]


def test_refusals_leave_the_tree_alone(duct: tuple[Session, Any]) -> None:
    session, _ = duct
    made = session.execute("mesh.refine_add", shape="box")
    before = session.require_project().to_json()
    for call in (
        {"shape": "cone"},
        {"shape": "near"},
        {"shape": "near", "tag": "nobody"},
        {"shape": "sphere", "radius": "-1 [mm]"},
        {"shape": "box", "size": ["1 [mm]", "0 [mm]", "1 [mm]"]},
        {"shape": "box", "cell_size": 0},
        {"shape": "box", "name": "box"},
    ):
        with pytest.raises(StokesError):
            session.execute("mesh.refine_add", **call)
    with pytest.raises(StokesError, match="has no radius"):
        session.execute("mesh.refine_set", refinement=made["id"], radius="1 [mm]")
    assert session.require_project().to_json() == before


def test_a_replayed_journal_makes_the_same_regions(tmp_path: Path) -> None:
    path = tmp_path / "j.jsonl"
    first = Session(journal_path=path)
    first.execute("project.new", name="a")
    first.execute(
        "mesh.refine_add",
        shape="box",
        centre=["1 [mm]", "2 [mm]", "3 [mm]"],
        size=["4 [mm]", "5 [mm]", "6 [mm]"],
    )
    second = Session()
    second.execute("project.new", name="a")
    journal.replay(second, journal.Journal.read(path))
    assert (
        second.execute("mesh.refine_list")["refinements"]
        == first.execute("mesh.refine_list")["refinements"]
    )
