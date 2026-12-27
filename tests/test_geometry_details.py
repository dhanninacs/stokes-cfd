"""The small details of a body (ADR-0073): found by kind and size, and taken away.

The plate has one of everything, so each removal can be checked against the volume worked out by
hand, and removing them all gives back the plain 100 x 60 x 20 mm block.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("OCP")

from stokes.api import Session, journal
from stokes.errors import StokesError
from stokes.geometry import worker
from stokes.geometry.details import find
from stokes.geometry.operations.base import check_shape
from stokes.geometry.operations.detail_facts import body_of, details_of
from tests.operations_support import part_id, run_op

BLOCK = 100.0 * 60.0 * 20.0
MM, MM3 = 1e-3, 1e-9


@pytest.fixture(scope="module", autouse=True)
def warm() -> Iterator[None]:
    worker.prewarm(1)
    yield None
    worker.shutdown_pool()


def _edges(shape: Any, wanted: Any) -> list[Any]:  # Any: OCP shapes, a predicate on EdgeFacts
    from OCP.TopoDS import TopoDS

    from stokes.geometry.operations.faces import subshape_list
    from stokes.geometry.operations.pick_facts import edge_facts

    edges = subshape_list(shape, "edge")
    return [TopoDS.Edge(edges[e.id]) for e in edge_facts(shape) if wanted(e)]


def _cylinder(x: float, y: float, z: float, r: float, h: float) -> Any:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(0, 0, 1)), r, h).Shape()


@pytest.fixture(scope="module")
def plate() -> Any:
    """A through hole of 4 mm, a counterbored blind one of 10, a stud of 8, a pocket of 6 x 3, a
    hollow ball, two fillets of 1.5 and a chamfer of 1."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeSphere
    from OCP.gp import gp_Pnt

    body = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 100, 60, 20).Shape()
    for tool in (
        _cylinder(20, 20, -1, 2, 22),
        _cylinder(40, 20, 10, 3, 11),
        _cylinder(40, 20, 16, 5, 5),
        BRepPrimAPI_MakeBox(gp_Pnt(80, 40, 19), 6, 3, 2).Shape(),
        BRepPrimAPI_MakeSphere(gp_Pnt(50, 45, 10), 3).Shape(),
    ):
        body = BRepAlgoAPI_Cut(body, tool).Shape()
    body = BRepAlgoAPI_Fuse(body, _cylinder(70, 20, 20, 4, 3)).Shape()
    rounds = BRepFilletAPI_MakeFillet(body)
    for edge in _edges(body, lambda e: e.high[0] < 1e-6 and abs(e.direction[2]) > 0.5):
        rounds.Add(1.5, edge)
    slants = BRepFilletAPI_MakeChamfer(rounds.Shape())
    for edge in _edges(
        rounds.Shape(), lambda e: e.low[0] > 0.0999 and e.low[2] > 0.0199 and e.length > 0.05
    ):
        slants.Add(1.0, edge)
    return slants.Shape()


GONE = {  # what each kind's removal does to the volume, mm³
    "holes": math.pi * (4 * 20 + 9 * 6 + 25 * 4),
    "pockets": 6 * 3 * 1.0,
    "bosses": -math.pi * 16 * 3,
    "fillets": 2 * (1 - math.pi / 4) * 1.5**2 * 20,
    "chamfers": 0.5 * 60,
    "voids": 4 / 3 * math.pi * 27,
}


def _volume(shape: Any) -> float:
    return float(check_shape(shape)["volume"]) / MM3


def test_every_kind_is_found_with_its_size(plate: Any) -> None:
    kinds: dict[str, list[Any]] = {}
    for detail in find(body_of(plate)):
        kinds.setdefault(detail.kind, []).append(detail)
    sizes = {k: [round(d.size / MM, 3) for d in v] for k, v in kinds.items()}
    assert sizes["holes"] == [4.0, 10.0]
    assert [d.note for d in kinds["holes"]] == ["through", "blind"]
    assert len(kinds["holes"][1].faces) == 4  # two walls, the step and the floor
    assert sizes["pockets"] == [6.0] and sizes["bosses"] == [8.0]
    assert sizes["fillets"] == [1.5, 1.5] and sizes["chamfers"] == [1.414]
    assert sizes["narrow_faces"] == [1.414]
    assert kinds["pockets"][0].at == pytest.approx((0.083, 0.0415, 0.0195))
    assert len(kinds["voids"]) == 1
    assert sizes["short_edges"][0] == 1.0
    assert not {"spikes", "knife_edges", "cracks", "small_bodies"} & set(kinds)


@pytest.mark.parametrize("kind", list(GONE))
def test_a_kind_is_taken_away_and_nothing_else(plate: Any, kind: str) -> None:
    result = run_op("clean_up", [plate], {kind: 20 * MM})
    shape = result.outputs[0].shape
    assert result.report["left_count"] == 0 and check_shape(shape)["valid"]
    assert _volume(shape) - _volume(plate) == pytest.approx(GONE[kind], rel=2e-3)
    assert set(result.report["removed"]) == {kind}


def test_everything_away_leaves_the_plain_block(plate: Any) -> None:
    result = run_op("clean_up", [plate], dict.fromkeys(GONE, 20 * MM))
    assert result.report["faces_after"] == 6
    assert _volume(result.outputs[0].shape) == pytest.approx(BLOCK, rel=1e-9)


def test_sizes_and_kept_faces_decide_what_goes(plate: Any) -> None:
    small = run_op("clean_up", [plate], {"holes": 5 * MM})
    assert small.report["removed"] == {"holes": 1}
    wall = next(d for d in find(body_of(plate)) if d.kind == "holes").faces[0]
    keep = [{"part": part_id(0), "faces": [wall]}]
    held = run_op("clean_up", [plate], {"holes": 20 * MM, "keep": keep})
    assert held.report["removed"] == {"holes": 1}
    assert _volume(held.outputs[0].shape) - _volume(plate) == pytest.approx(
        math.pi * (9 * 6 + 25 * 4), rel=1e-6
    )
    rule = run_op("clean_up", [plate], {"holes": 20 * MM, "keep_where": [{"surface": "cylinder"}]})
    assert rule.report["removed"] == {} and "as it was" in rule.warnings[0]


def test_sharp_places_are_told() -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeWedge

    wedge = BRepPrimAPI_MakeWedge(50.0, 5.0, 20.0, 0.0).Shape()  # 5 high over 50: 5.7 degrees
    found = {d.kind: d for d in find(body_of(wedge)) if d.kind in ("knife_edges", "spikes")}
    angle = math.degrees(math.atan(5.0 / 50.0))
    assert found["knife_edges"].size == pytest.approx(angle, abs=1e-6)
    assert found["spikes"].size == pytest.approx(angle, abs=1e-6)


def test_a_pipe_bend_is_no_fillet_and_its_bore_no_small_hole() -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeTorus

    ring = BRepPrimAPI_MakeTorus(30.0, 5.0, math.pi / 2).Shape()
    assert not [d for d in find(body_of(ring)) if d.kind in ("fillets", "holes", "chamfers")]


def test_a_tag_finds_a_round_face_by_what_it_is() -> None:
    """The display mesh is what a tag's rule reads: the exact radius comes out of its corners."""
    from stokes.geometry.mesh_facts import mesh_facts
    from stokes.geometry.store import GeometryStore

    session = Session()
    body = _drilled(session)
    mesh = GeometryStore.of(session).mesh(body)
    assert mesh is not None
    radii = sorted(round((f.radius or 0) / MM, 4) for f in mesh_facts(mesh) if f.surface != "plane")
    assert radii == [1.5, 2.0, 2.0, 2.0, 2.0]
    ball = session.execute(
        "cad.build", features=[{"name": "ball", "type": "sphere", "params": {"radius": "7 [mm]"}}]
    )
    found = mesh_facts(GeometryStore.of(session).mesh(ball["bodies"][0]["id"]))  # type: ignore[arg-type]
    assert {(f.surface, round(f.radius or 0, 6)) for f in found} == {("sphere", 0.007)}


def test_what_cannot_be_read_is_said(monkeypatch: pytest.MonkeyPatch, plate: Any) -> None:
    monkeypatch.setattr("stokes.geometry.operations.detail_facts.MOST_FACES", 3)
    assert "details are searched up to 3" in details_of(plate)["skipped"]


# ---------------------------------------------------------------- through a session
def _drilled(session: Session) -> str:
    session.execute("project.new", name="p")
    built = session.execute(
        "cad.build",
        features=[
            {
                "name": "plate",
                "type": "box",
                "params": {"width": "100 [mm]", "height": "60 [mm]", "depth": "20 [mm]"},
            },
            {
                "name": "bore",
                "type": "hole",
                "params": {"where": {"at": "z_max"}, "diameter": "3 [mm]"},
            },
            {
                "name": "rounds",
                "type": "fillet",
                "params": {"where": {"along": [0, 0, 1]}, "size": "2 [mm]"},
            },
        ],
        tags={"feed": {"surface": "cylinder", "radius": "1.5 [mm]"}, "walls": "rest"},
    )
    return str(built["bodies"][0]["id"])


def test_an_agent_reads_and_removes_them(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    session = Session(journal_path=path)
    body = _drilled(session)
    said = session.execute("geometry.details", part=body, wait=True)
    assert said["kinds"]["holes"]["count"] == 1 and said["kinds"]["fillets"]["within"] == 4
    assert said["suggested_size"] == pytest.approx(0.005)  # the mesh's own cell size
    assert said["do"]["params"]["params"] == {"holes": "0.005 [m]", "fillets": "0.005 [m]"}

    # With an inlet in the hole it is left out, and what else is there still goes
    session.execute("boundary.assign", target="feed", kind="velocity_inlet")
    said = session.execute("geometry.details", part=body, limits={"holes": "4 [mm]", "fillets": 1})
    (hole,) = said["kinds"]["holes"]["list"]
    assert hole["boundary"] == "feed" and said["kinds"]["holes"]["within"] == 0
    do = said["do"]
    assert do["params"]["params"]["keep"] == [{"part": body, "faces": hole["faces"]}]
    made = session.execute(do["command"], **do["params"], wait=True)
    assert made["status"] == "ok" and made["report"]["removed"] == {"fillets": 4}
    replayed = Session()
    journal.replay(replayed, journal.Journal.read(path))


def test_a_recipe_cleans_as_a_step(tmp_path: Path) -> None:
    session = Session()
    session.execute("project.new", name="p")
    built = session.execute(
        "cad.build",
        features=[
            {
                "name": "plate",
                "type": "box",
                "params": {"width": "50 [mm]", "height": "50 [mm]", "depth": "10 [mm]"},
            },
            {
                "name": "bore",
                "type": "hole",
                "params": {"where": {"at": "z_max"}, "diameter": "3 [mm]"},
            },
            {"name": "clean", "type": "clean_up", "params": {"holes": "5 [mm]"}},
        ],
    )
    assert built["ok"], built
    body = session.require_project().get(built["bodies"][0]["id"])
    assert body.params["faces"] == 6


def test_wrong_questions_are_refused(tmp_path: Path) -> None:
    session = Session()
    body = _drilled(session)
    for values, why in (
        ({"limits": {"knife_edges": 1}}, "no size can be given for 'knife_edges'"),
        ({"limits": {"holes": -1}}, "negative"),
        ({"most": 0}, "1 to 200"),
    ):
        with pytest.raises(StokesError, match=why):
            session.execute("geometry.details", part=body, wait=True, **values)
