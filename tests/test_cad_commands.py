"""cad.build, cad.recipe and cad.update (ADR-0065): a parametric solid in one call, read back,
changed and tagged."""

from __future__ import annotations

import json
import math
import threading
import time
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("OCP", reason="needs the cad extra (OCP)")

from stokes.api import Session, replay
from stokes.errors import StokesError, ValidationError

MM = 1e-3
FLANGE: dict[str, Any] = {
    "parameters": {"D": "50 [mm]", "bore": "D / 2", "bolts": 6},
    "features": [
        {"name": "disc", "type": "cylinder", "params": {"radius": "D", "depth": "10 [mm]"}},
        {
            "name": "hub",
            "type": "cylinder",
            "params": {"combine": "join", "radius": "D * 0.4", "depth": "30 [mm]"},
        },
        {
            "name": "drill",
            "type": "hole",
            "params": {"where": {"at": "z_max"}, "diameter": "bore"},
        },
        {
            "name": "rim",
            "type": "chamfer",
            "params": {"where": {"at": "z_min", "longest": 1}, "size": "1 [mm]"},
        },
    ],
}


@pytest.fixture
def session(tmp_path: Path) -> Session:
    made = Session()
    made.execute("project.new", path=str(tmp_path / "p.stokes"), name="p")
    return made


def _flange(d: float) -> float:
    """The flange's volume in m3 for a disc radius of ``d`` mm."""
    chamfer = math.pi * (d - 1 / 3)  # a 1 mm triangle turned about the axis (Pappus)
    solid = d * d * 10 + (0.4 * d) ** 2 * 20 - (d / 4) ** 2 * 30
    return (math.pi * solid - chamfer) * MM**3


def test_a_part_in_one_call(session: Session) -> None:
    out = session.execute("cad.build", **FLANGE, tags={"face": {"at": "z_max"}, "walls": "rest"})
    assert out["ok"], out
    assert [f["name"] for f in out["features"]] == ["disc", "hub", "drill", "rim"]
    (body,) = out["bodies"]
    assert body["volume"] == pytest.approx(_flange(50), rel=3e-3)
    assert body["box"]["max"][2] == pytest.approx(30 * MM)
    assert out["features"][3]["picked"]["edges"]
    assert out["parameters"]["bore"]["value"] == pytest.approx(25 * MM)
    assert out["tags"]["face"] == 1
    assert sum(out["tags"].values()) == body["faces"]


def test_an_update_rebuilds_and_keeps_the_tags(session: Session) -> None:
    session.execute("cad.build", **FLANGE, tags={"face": {"at": "z_max"}, "walls": "rest"})
    out = session.execute("cad.update", parameters={"D": "80 [mm]"}, wait=True)
    assert out["ok"], out
    assert out["bodies"][0]["volume"] == pytest.approx(_flange(80), rel=3e-3)
    assert out["tags"]["face"] == 1
    listed = session.execute("tag.list")
    tags = listed["tags"] if isinstance(listed, dict) else listed
    assert not any(t.get("stale") for t in tags)
    # One undo step gives the old size and the old tags back.
    session.execute("history.undo")
    session.settle()
    value = session.require_project().get("/physics/parameters/D").params["value"]
    assert value.value == pytest.approx(50 * MM)
    assert session.execute("geometry.measure", part=out["bodies"][0]["id"])[
        "volume"
    ] == pytest.approx(_flange(50), rel=3e-3)
    again = session.execute("cad.update", features={"rim": {"size": "2 [mm]"}})
    assert again["ok"], again


def test_the_recipe_builds_the_same_part_again(session: Session, tmp_path: Path) -> None:
    first = session.execute("cad.build", **FLANGE)
    recipe = json.loads(json.dumps(session.execute("cad.recipe")))
    assert recipe["left_out"] == []
    assert [f["type"] for f in recipe["features"]] == ["cylinder", "cylinder", "hole", "chamfer"]
    assert recipe["features"][1]["on"] == ["disc"]
    assert recipe["features"][0]["params"]["radius"] == "D"
    other = Session()
    other.execute("project.new", path=str(tmp_path / "q.stokes"), name="q")
    second = other.execute(
        "cad.build", parameters=recipe["parameters"], features=recipe["features"]
    )
    assert second["bodies"][0]["volume"] == pytest.approx(first["bodies"][0]["volume"])


def test_a_drawn_profile_follows_the_parameters(session: Session) -> None:
    """An L-section by its corners, expressions and all: they become the sketch's dimensions."""
    out = session.execute(
        "cad.build",
        parameters={"W": "40 [mm]", "t": "10 [mm]"},
        features=[
            {
                "name": "angle",
                "type": "extrude",
                "params": {
                    "points": [[0, 0], ["W", 0], ["W", "t"], ["t", "t"], ["t", "W"], [0, "W"]],
                    "depth": "100 [mm]",
                },
            }
        ],
    )
    assert out["ok"], out
    assert out["bodies"][0]["volume"] == pytest.approx((40 * 10 + 30 * 10) * 100 * MM**3)
    out = session.execute("cad.update", parameters={"W": "60 [mm]"})
    assert out["bodies"][0]["volume"] == pytest.approx((60 * 10 + 50 * 10) * 100 * MM**3)


def test_a_feature_that_fails_is_named_and_the_rest_is_kept(session: Session) -> None:
    features = [
        {"name": "box", "type": "box", "params": {"width": "20 [mm]"}},
        {"name": "round", "type": "fillet", "params": {"where": {"all": True}, "size": "50 [mm]"}},
        {"name": "hollow", "type": "shell", "params": {"thickness": "1 [mm]"}},
    ]
    out = session.execute("cad.build", features=features)
    assert not out["ok"]
    assert out["failed"] == "round"
    assert "does not fit" in out["error"]
    assert out["not_built"] == ["round", "hollow"]
    assert len(out["bodies"]) == 1
    features[1]["params"]["size"] = "1 [mm]"  # type: ignore[index]
    rest = session.execute("cad.build", features=[{**features[1], "on": "box"}, features[2]])
    assert rest["ok"], rest


@pytest.mark.parametrize(
    ("feature", "says"),
    [
        ({"type": "box"}, "needs a name"),
        ({"name": "a", "type": "cube"}, "it can be box, cylinder"),
        ({"name": "a", "type": "box", "params": {"size": 1}}, "no parameter 'size'"),
        ({"name": "a", "type": "fillet"}, "needs `on`"),
        ({"name": "a", "type": "pipe", "on": "b"}, "stands alone"),
        ({"name": "a", "type": "box", "on": "b"}, "combine: join or cut"),
        ({"name": "a", "type": "hole", "on": "ghost"}, "neither a feature nor a part"),
        ({"name": "a", "type": "extrude", "params": {"points": [[0, 0]]}}, "three or more"),
        ({"name": "a", "type": "box", "colour": "red"}, "no 'colour'"),
    ],
)
def test_a_wrong_recipe_is_refused_before_anything_is_made(
    session: Session, feature: dict[str, Any], says: str
) -> None:
    before = session.undo.top
    with pytest.raises(ValidationError, match=says):
        session.execute("cad.build", features=[feature])
    assert session.undo.top == before


def test_the_feature_types_are_described(session: Session) -> None:
    types = {f["type"] for f in session.execute("cad.features")["features"]}
    assert {"box", "hole", "fillet", "fluid_volume", "to_solid", "lattice"} <= types
    hole = session.execute("cad.features", type="hole")
    assert {"where", "diameter", "offset"} <= {p["name"] for p in hole["params"]}
    with pytest.raises(StokesError, match="unknown feature type"):
        session.execute("cad.features", type="cube")


def test_every_shape_that_needs_no_other_builds_as_it_comes(session: Session) -> None:
    alone = ["box", "cylinder", "prism", "sphere", "ring", "wing"]
    alone += ["extrude", "revolve", "pipe", "coil"]
    built = session.execute("cad.build", features=[{"name": f"a_{t}", "type": t} for t in alone])
    assert built["ok"], built
    assert all(body["volume"] > 0 for f in built["features"] for body in f["bodies"])


def test_a_build_is_one_journal_record(session: Session) -> None:
    session.execute("cad.build", **FLANGE)
    records = [r["command"] for r in session.journal.records]
    assert records[-1] == "cad.build", "waited for, it is one record and not its steps"
    assert "operation.create" not in records


def test_a_journal_goes_on_from_the_same_bodies(session: Session) -> None:
    """What follows a build names its bodies and tags by id, so a replay has to make those ids."""
    built = session.execute("cad.build", **FLANGE, tags={"face": {"at": "z_max"}})
    body = built["bodies"][0]["id"]
    session.execute("parameter.set", node=body, name="opacity", value=0.5)
    records = session.journal.records
    start = next(i for i, r in enumerate(records) if r["command"] == "cad.build")
    again = Session()
    again.execute("project.new", name="again")
    replay(again, records[start:])
    assert again.require_project().get(body).params["opacity"] == 0.5
    for path in ("/geometry/operations", "/geometry/tags"):
        ids = [
            {n.name: n.id for n in s.require_project().get(path).children} for s in (session, again)
        ]
        assert ids[0] == ids[1] and ids[0]


def test_in_the_server_it_reports_with_an_event(session: Session) -> None:
    """The app's server may not wait: the steps run where commands run, and an event ends it."""
    import asyncio

    from stokes.geometry.store import GeometryStore

    async def go() -> tuple[dict[str, Any], dict[str, Any]]:
        GeometryStore.of(session).bind(
            asyncio.get_running_loop().call_soon_threadsafe, threading.get_ident()
        )
        done: dict[str, Any] = {}
        session.events.subscribe("cad.done", lambda _, data: done.update(data))
        with pytest.raises(ValidationError, match="would block the server"):
            session.execute("cad.build", **FLANGE, wait=True)
        started = session.execute("cad.build", **FLANGE)
        end = time.monotonic() + 60
        while not done and time.monotonic() < end:
            await asyncio.sleep(0.05)
        return started, done

    started, done = asyncio.run(go())
    assert started["started"] is True
    assert done["result"]["bodies"][0]["volume"] == pytest.approx(_flange(50), rel=3e-3)


def test_tags_follow_a_dimension_changed_by_hand(session: Session) -> None:
    """Typing a new size on a feature's own page is ``parameter.set`` and nothing else: the
    boundaries must still hold the faces they held, one undo step in all."""
    out = session.execute("cad.build", **FLANGE, tags={"face": {"at": "z_max"}, "walls": "rest"})
    top = session.undo.top
    session.execute("parameter.set", node="/geometry/operations/hub", name="depth", value="45 [mm]")
    session.settle()
    assert session.undo.steps_since(top) == 1
    anchors = {a["tag"]: a for a in session.execute("tag.anchor")["anchors"]}
    assert anchors["/geometry/tags/face"]["position"][2] == pytest.approx(45 * MM)
    listed = session.execute("tag.list")
    tags = listed["tags"] if isinstance(listed, dict) else listed
    assert not any(t.get("stale") for t in tags), out["bodies"]


def test_a_tag_whose_face_is_gone_is_left_for_the_user(session: Session) -> None:
    """Cutting the pocket away takes its floor with it: the tag must not land on another face."""
    built = session.execute(
        "cad.build",
        features=[
            {"name": "block", "type": "box", "params": {"width": "40 [mm]", "height": "40 [mm]"}},
            {
                "name": "pocket",
                "type": "hole",
                "params": {"where": {"at": "z_max"}, "through": False, "depth": "4 [mm]"},
            },
        ],
        tags={"floor": {"near": [0, 0, "6 [mm]"]}},
    )
    assert built["ok"], built
    out = session.execute("cad.update", features={"pocket": {"through": True}})
    assert not out["ok"]
    assert "floor" in out["error"]


@pytest.mark.parametrize("how", ["cad.update", "parameter.set"])
def test_a_size_changed_right_after_reopening_rebuilds_the_part(tmp_path: Path, how: str) -> None:
    """The first command of a script on a saved project was heard by nobody: `cad.update` said ok,
    and the flow was solved through the old bore."""
    from stokes.geometry.opstore import OperationStore

    first = Session()
    first.execute("project.new", path=str(tmp_path / "p.stokes"), name="p")
    disc = {"name": "disc", "type": "cylinder", "params": {"radius": "D / 2", "depth": "10 [mm]"}}
    made = first.execute("cad.build", parameters={"D": "10 [mm]"}, features=[disc])
    small = made["features"][0]["bodies"][0]["volume"]
    first.execute("project.save")

    again = Session()
    again.execute("project.open", path=str(tmp_path / "p.stokes"))
    if how == "cad.update":
        assert again.execute("cad.update", parameters={"D": "20 [mm]"})["ok"]
    else:
        path = "/physics/parameters/D"
        again.execute("parameter.set", node=path, name="value", value="20 [mm]")
        OperationStore.of(again).wait()
    node = again.require_project().get("/geometry/operations/disc")
    (shape,) = node.meta["run"]["report"]["outputs"]
    assert shape["volume"] == pytest.approx(4 * small, rel=0.01)
