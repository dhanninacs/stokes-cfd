"""Faces and edges picked by rule (ADR-0065): the grammar, and features that follow the model when
its dimensions change."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("OCP", reason="needs the cad extra (OCP)")

from stokes.api import Session
from stokes.errors import ValidationError
from stokes.geometry.pick_rules import pick_edges, pick_faces, validate_rule

MM = 1e-3


def _plate() -> Any:
    """100 x 60 x 10 mm with a 20 mm hole through it, centred at the origin."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    box = BRepPrimAPI_MakeBox(gp_Pnt(-50, -30, 0), gp_Pnt(50, 30, 10)).Shape()
    drill = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, -1), gp_Dir(0, 0, 1)), 10.0, 12.0)
    return BRepAlgoAPI_Cut(box, drill.Shape()).Shape()


def _faces(rule: Any) -> list[Any]:
    from stokes.geometry.operations.pick_facts import face_facts

    facts = face_facts(_plate())
    ids = pick_faces(validate_rule(rule, "faces"), facts)
    return [f for f in facts if f.id in ids]


def _edges(rule: Any) -> list[Any]:
    from stokes.geometry.operations.pick_facts import edge_facts, face_facts

    shape = _plate()
    facts = edge_facts(shape)
    ids = pick_edges(validate_rule(rule, "edges"), facts, face_facts(shape))
    return [e for e in facts if e.id in ids]


def test_faces_by_what_they_are() -> None:
    (top,) = _faces({"at": "z_max"})
    assert top.normal == pytest.approx((0, 0, 1))
    assert top.area == pytest.approx((100 * 60 - math.pi * 100) * MM**2)
    (bore,) = _faces({"surface": "cylinder"})
    assert bore.radius == pytest.approx(10 * MM)
    assert _faces({"radius": "10 [mm]"}) == [bore]
    assert len(_faces({"largest": 2})) == 2
    assert len(_faces([{"at": "x_min"}, {"at": "x_max"}])) == 2
    assert _faces({"near": ["50 [mm]", 0, "5 [mm]"]}) == _faces({"normal": [1, 0, 0]})
    assert len(_faces({"all": True})) == 7


def test_edges_by_what_they_are() -> None:
    rims = _edges({"curve": "circle"})
    assert len(rims) == 2
    assert all(e.radius == pytest.approx(10 * MM) for e in rims)
    (rim,) = _edges({"at": "z_max", "curve": "circle"})
    assert rim.centre[2] == pytest.approx(10 * MM)
    assert len(_edges({"along": [0, 0, 1]})) == 4
    assert len(_edges({"on": {"at": "z_max"}})) == 5
    (corner,) = _edges({"between": [{"at": "x_max"}, {"at": "y_max"}]})
    assert corner.length == pytest.approx(10 * MM)
    assert len(_edges({"length_min": "70 [mm]"})) == 4
    assert len(_edges({"longest": 1})) == 1


@pytest.mark.parametrize(
    ("rule", "kind", "says"),
    [
        ({"colour": "red"}, "faces", "unknown test 'colour'"),
        ({"curve": "circle"}, "faces", "unknown test 'curve'"),
        ({"at": "top"}, "faces", "at must be one of"),
        ({"normal": [0, 0, 0]}, "faces", "must not be zero"),
        ({"largest": 0}, "faces", "1 or more"),
        ({"angle_deg": 3}, "faces", "needs a test beside"),
        ({"between": [{"at": "z_max"}]}, "edges", "two face rules"),
        ("top", "edges", "object of tests"),
    ],
)
def test_a_wrong_rule_is_refused_in_words(rule: Any, kind: str, says: str) -> None:
    with pytest.raises(ValidationError, match=says):
        validate_rule(rule, kind)


def _session(tmp_path: Path) -> Session:
    session = Session()
    session.execute("project.new", path=str(tmp_path / "p.stokes"), name="p")
    return session


def _make(session: Session, type_: str, inputs: list[str], **params: Any) -> dict[str, Any]:
    made = session.execute("operation.create", type=type_, inputs=inputs, params=params, wait=True)
    assert made["status"] == "ok", made["error"]
    return dict(made)


def _volume(session: Session, part: str) -> float:
    return float(session.execute("geometry.measure", part=part)["volume"])


def test_a_model_follows_its_parameters(tmp_path: Path) -> None:
    """The whole chain from one parameter: the plate, the hole at its middle and the rounded rim,
    each found again by rule after the plate changed."""
    session = _session(tmp_path)
    session.execute("parameter.define", name="W", value="100 [mm]", dimension="length")
    plate = _make(
        session, "solid_sketch", [], profile="rectangle", width="W", height="W / 2", depth="10 [mm]"
    )["outputs"][0]
    drilled = _make(session, "hole", [plate], where={"at": "z_max"}, diameter="W / 5")
    rim = {"at": "z_max", "curve": "circle"}
    round_ = _make(session, "edge_blend", drilled["outputs"], where=rim, size="1 [mm]")
    body = round_["outputs"][0]
    assert round_["report"]["picked"]["edges"]

    def expected(w: float) -> float:
        """The plate less the hole less the ring a 1 mm quarter-round takes off its rim."""
        r = w / 10
        ring = 2 * math.pi * ((1 - math.pi / 4) * r + (5 / 6 - math.pi / 4))
        return (w * w / 2 * 10 - math.pi * r * r * 10 - ring) * MM**3

    assert _volume(session, body) == pytest.approx(expected(100), rel=2e-3)
    session.execute("parameter.assign", values={"W": "160 [mm]"})
    session.settle()
    assert _volume(session, body) == pytest.approx(expected(160), rel=2e-3)


def test_a_pipe_follows_a_parameter(tmp_path: Path) -> None:
    session = _session(tmp_path)
    session.execute("parameter.define", name="run", value="80 [mm]", dimension="length")
    pipe = _make(
        session,
        "pipe",
        [],
        dimensions={"L": "run"},
        path=[[0, 0, 0], [0, 0, "L"], ["L / 2", 0, "L"]],
        diameter="10 [mm]",
    )["outputs"][0]
    first = _volume(session, pipe)
    session.execute("parameter.assign", values={"run": "160 [mm]"})
    session.settle()
    assert _volume(session, pipe) == pytest.approx(2 * first, rel=0.02)


def test_a_rule_that_picks_nothing_says_so(tmp_path: Path) -> None:
    session = _session(tmp_path)
    box = _make(session, "solid_sketch", [])["outputs"][0]
    made = session.execute(
        "operation.create",
        type="edge_blend",
        inputs=[box],
        params={"where": {"curve": "circle"}},
        wait=True,
    )
    assert made["status"] == "failed"
    assert "no edges with curve circle: the body has 12 edges" in made["error"]
