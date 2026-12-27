"""The fluid inside solid bodies, from their openings (ADR-0065), against volumes in closed form."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("OCP", reason="needs the cad extra (OCP)")

from stokes.api import Session

MM = 1e-3
TUBE = {"path": [[0, 0, 0], [0, 0, "80 [mm]"]], "diameter": "20 [mm]", "wall": "2 [mm]"}


@pytest.fixture
def session(tmp_path: Path) -> Session:
    made = Session()
    made.execute("project.new", path=str(tmp_path / "p.stokes"), name="p")
    return made


def _build(session: Session, *features: dict[str, Any], **more: Any) -> dict[str, Any]:
    return dict(session.execute("cad.build", features=list(features), **more))


def _tags(session: Session) -> dict[str, Any]:
    return {a["tag"].rpartition("/")[2]: a for a in session.execute("tag.anchor")["anchors"]}


def test_the_inside_of_a_tube_needs_no_pick(session: Session) -> None:
    out = _build(
        session,
        {"name": "tube", "type": "pipe", "params": TUBE},
        {"name": "water", "type": "fluid_volume"},
    )
    assert out["ok"], out
    fluid = out["features"][1]["bodies"][0]
    assert fluid["path"].endswith("pipe_fluid")
    assert fluid["volume"] == pytest.approx(math.pi * 64 * 80 * MM**3, rel=3e-3)
    tags = _tags(session)
    ends = sorted(tags[name]["position"][2] for name in ("opening_1", "opening_2"))
    assert ends == pytest.approx([0.0, 0.08], abs=1e-6)
    assert "walls" in tags


def test_a_flange_gives_its_bore_and_not_its_bolt_holes(session: Session) -> None:
    disc = {"radius": "40 [mm]", "depth": "10 [mm]"}
    bolt = {"where": {"at": "z_max"}, "diameter": "6 [mm]", "offset": ["30 [mm]", 0, 0]}
    out = _build(
        session,
        {"name": "disc", "type": "cylinder", "params": disc},
        {
            "name": "bore",
            "type": "hole",
            "params": {"where": {"at": "z_max"}, "diameter": "30 [mm]"},
        },
        {"name": "bolt", "type": "hole", "params": bolt},
        {"name": "gas", "type": "fluid_volume"},
    )
    assert out["ok"], out
    (fluid,) = out["features"][3]["bodies"]
    assert fluid["volume"] == pytest.approx(math.pi * 225 * 10 * MM**3, rel=3e-3)


def test_openings_by_rule_and_a_flow_split(session: Session) -> None:
    """A block with a tee drilled in it: three openings, each a tag, and the space where the two
    bores cross counted once."""
    out = _build(
        session,
        {
            "name": "block",
            "type": "box",
            "params": {"width": "60 [mm]", "height": "60 [mm]", "depth": "40 [mm]"},
        },
        {
            "name": "run",
            "type": "hole",
            "params": {"where": {"at": "x_max"}, "diameter": "10 [mm]"},
        },
        {
            "name": "branch",
            "type": "hole",
            "params": {
                "where": {"at": "y_max"},
                "diameter": "10 [mm]",
                "through": False,
                "depth": "30 [mm]",
            },
        },
        {
            "name": "fluid",
            "type": "fluid_volume",
            "params": {"where": [{"at": "x_min"}, {"at": "x_max"}, {"at": "y_max"}]},
        },
    )
    assert out["ok"], out
    fluid = out["features"][3]["bodies"][0]
    # Equal bores that meet at the axis: the branch adds its length less 4 r^3 * 2/3.
    volume = math.pi * 25 * (60 + 30) - 8 / 3 * 125
    assert fluid["volume"] == pytest.approx(volume * MM**3, rel=5e-3)
    assert {"opening_1", "opening_2", "opening_3", "walls"} <= set(_tags(session))


def test_two_flows_through_one_part_have_openings_of_their_own(session: Session) -> None:
    def bore(name: str, x: str) -> dict[str, Any]:
        size = {"width": "8 [mm]", "height": "8 [mm]", "depth": "30 [mm]"}
        return {
            "name": name,
            "type": "box",
            "params": {**size, "origin": [x, 0, 0], "combine": "cut"},
        }

    block = {"width": "34 [mm]", "height": "18 [mm]", "depth": "30 [mm]"}
    out = _build(
        session,
        {"name": "block", "type": "box", "params": block},
        bore("first", "-8 [mm]"),
        bore("second", "8 [mm]"),
        {"name": "flows", "type": "fluid_volume", "params": {"all_volumes": True}},
    )
    assert out["ok"], out
    assert [b["volume"] for b in out["bodies"]] == pytest.approx([1920 * MM**3] * 2, rel=1e-4)
    tags = _tags(session)
    assert {f"opening_{k}" for k in range(1, 5)} | {"walls", "walls_2"} <= set(tags)
    sides = [round(tags[f"opening_{k}"]["position"][0] / MM) for k in range(1, 5)]
    assert sides[0] == sides[1]
    assert sides[2] == sides[3] == -sides[0], "the third and the fourth are the other flow's"


def test_the_fluid_follows_the_solid(session: Session) -> None:
    _build(
        session,
        {"name": "tube", "type": "pipe", "params": {**TUBE, "diameter": "D"}},
        {"name": "water", "type": "fluid_volume"},
        parameters={"D": "20 [mm]"},
    )
    out = session.execute("cad.update", parameters={"D": "30 [mm]"})
    assert out["ok"], out
    fluid = next(b for b in out["bodies"] if b["path"].endswith("_fluid"))
    assert fluid["volume"] == pytest.approx(math.pi * 169 * 80 * MM**3, rel=3e-3)
    assert _tags(session)["opening_1"]["area"] == pytest.approx(math.pi * 169 * MM**2, rel=5e-3)


def test_a_body_with_no_opening_says_what_to_pick(session: Session) -> None:
    out = _build(session, {"name": "b", "type": "box"}, {"name": "f", "type": "fluid_volume"})
    assert not out["ok"] and "no opening was found" in out["error"]
    out = _build(
        session,
        {
            "name": "cup",
            "type": "hole",
            "on": "b",
            "params": {"where": {"at": "z_max"}, "through": False, "depth": "5 [mm]"},
        },
        {"name": "f", "type": "fluid_volume", "params": {"where": {"at": "x_max"}}},
    )
    assert "no hole in them" in out["error"]


def test_a_fillet_is_taken_away_by_rule(session: Session) -> None:
    out = _build(
        session,
        {"name": "b", "type": "box"},
        {"name": "r", "type": "fillet", "params": {"where": {"along": [0, 0, 1]}}},
        {"name": "sharp", "type": "remove_faces", "params": {"where": {"surface": "cylinder"}}},
    )
    assert out["ok"], out
    assert out["bodies"][0]["volume"] == pytest.approx(1000 * MM**3, rel=1e-6)
    assert out["bodies"][0]["faces"] == 6


def _parts(session: Session) -> dict[str, dict[str, Any]]:
    group = session.require_project().get(session.execute("node.get", node="/geometry/parts")["id"])
    return {n.name: session.execute("node.get", node=n.id) for n in group.children}


def test_the_volume_found_becomes_the_fluid(session: Session) -> None:
    """The block was the fluid only because it was the one body there was."""
    _build(
        session,
        {"name": "block", "type": "box", "params": {"width": 0.06, "height": 0.06, "depth": 0.08}},
        {
            "name": "bore",
            "type": "hole",
            "params": {"where": {"at": "z_max"}, "diameter": "20 [mm]"},
        },
    )
    parts = _parts(session)
    metal = parts["box_2"]["id"]
    session.execute("mesh.configure", values={"domain": "part"})
    session.execute("mesh.body_role", part=metal, role="fluid")
    session.execute("operation.create", type="flow_volume", inputs=[metal], wait=True)
    parts = _parts(session)
    fluid = parts["box_2_fluid"]
    settings = session.execute("node.get", node="/mesh/settings")["params"]
    assert settings["domain_part"] == fluid["id"]
    assert fluid["params"]["simulate"] is True
    assert parts["box_2"]["params"]["simulate"] is False


@pytest.mark.parametrize("how", ["undo", "delete"])
def test_taking_the_volume_away_gives_the_fluid_back(session: Session, how: str) -> None:
    tube = _build(session, {"name": "tube", "type": "pipe", "params": TUBE})
    metal = tube["features"][0]["bodies"][0]["path"]
    session.execute("mesh.configure", values={"domain": "part"})
    session.execute("mesh.body_role", part=metal, role="fluid")
    made = session.execute("operation.create", type="flow_volume", inputs=[metal], wait=True)
    assert made["status"] == "ok"
    if how == "undo":
        session.execute("history.undo")
    else:
        session.execute("operation.delete", op=made["id"])
    settings = session.execute("node.get", node="/mesh/settings")["params"]
    parts = _parts(session)
    assert list(parts) == ["pipe"]
    assert settings["domain_part"] == parts["pipe"]["id"]
    assert parts["pipe"]["params"]["simulate"] is True
    if how == "delete":  # and the deletion is undone whole
        session.execute("history.undo")
        settings = session.execute("node.get", node="/mesh/settings")["params"]
        assert settings["domain_part"] == made["outputs"][0]


def _build_block(session: Session) -> str:
    size = {"width": 0.06, "height": 0.04, "depth": 0.034}
    _build(session, {"name": "block", "type": "box", "params": size})
    return str(_parts(session)["box"]["id"])


def test_a_failed_feature_gives_its_body_back(session: Session) -> None:
    block = _build_block(session)
    made = session.execute(
        "operation.create",
        type="edge_blend",
        inputs=[block],
        params={"where": {"at": "z_max"}, "size": 0.5},
        wait=True,
    )
    assert made["status"] == "failed"
    shown = _parts(session)["box"]["params"]
    assert shown["visible"] is True and shown["simulate"] is True
    session.execute("parameter.set", node=made["id"], name="size", value=0.002)
    session.execute("operation.run", op=made["id"], wait=True)
    parts = _parts(session)
    assert "box_2" in parts
    assert parts["box"]["params"]["visible"] is False


def test_a_patch_is_marked_on_a_face_picked_in_single_precision(session: Session) -> None:
    """The display mesh said 34.0000018 mm for a face at 34 mm."""
    block = _build_block(session)
    made = session.execute(
        "operation.create",
        type="solid_sketch",
        inputs=[block],
        params={
            "combine": "imprint",
            "profile": "circle",
            "radius": 0.01,
            "origin": [0.0, 0.0, 0.03400000184774399],
        },
        wait=True,
    )
    assert made["status"] == "ok", made["error"]
    (face,) = made["report"]["marked"][0]
    listed = session.execute("geometry.faces", part=made["outputs"][0], offset=face, limit=1)
    assert listed["faces"][0]["area"] == pytest.approx(math.pi * 1e-4, rel=0.01)
