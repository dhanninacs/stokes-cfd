"""Set-up templates: where the faces are, the plan, the plan applied as one step, the user's own."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.errors import StokesError
from stokes.geometry import placement
from stokes.geometry.placement import Body, Face

UP = (0.0, 0.0, 1.0)
WAYS = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}


def _end(ident: int, end: str, at: Any, area: float, width: float = 0.01) -> Face:
    axis, side = end.split("_")
    sign = 1.0 if side == "max" else -1.0
    x, y, z = (sign * v for v in WAYS[axis])
    return Face(ident, tuple(at), (x, y, z), area, width, True, end)


def _box(x: float, y: float, z: float, extra: tuple[Face, ...] = ()) -> Body:
    return Body(
        (
            _end(0, "x_min", (0, y / 2, z / 2), y * z),
            _end(1, "x_max", (x, y / 2, z / 2), y * z),
            _end(2, "y_min", (x / 2, 0, z / 2), x * z),
            _end(3, "y_max", (x / 2, y, z / 2), x * z),
            _end(4, "z_min", (x / 2, y / 2, 0), x * y),
            _end(5, "z_max", (x / 2, y / 2, z), x * y),
            *extra,
        ),
        (x, y, z),
    )


def _ids(rule: str, body: Body, up: Any = UP) -> list[int]:
    return [f.id for f in placement.find(rule, body, up).faces]


def test_a_box_duct_opens_at_the_ends_of_its_longest_direction() -> None:
    duct = _box(0.02, 0.5, 0.02)
    assert (_ids("inlet", duct), _ids("outlets", duct)) == ([2], [3])
    assert "low-y end" in placement.find("inlet", duct, UP).why


def test_a_curved_body_opens_at_its_flat_ends_the_largest_first() -> None:
    wall = Face(9, (0, 0, 0), (0, 0, 0), 1.0, 0.1, False, "")
    ends = (
        _end(1, "x_min", (0, 0, 0), 1e-4),
        _end(2, "x_max", (1, 0.2, 0), 1e-4),
        _end(3, "y_max", (0.5, 1, 0), 3e-4),
    )
    manifold = Body((wall, *ends), (1.0, 1.0, 0.1))
    assert (_ids("inlet", manifold), _ids("outlets", manifold)) == ([3], [1, 2])


def test_a_rooms_openings_are_the_small_faces_in_its_walls() -> None:
    vents = (_end(6, "x_min", (0, 2, 2.5), 0.1), _end(7, "x_max", (5, 2, 0.2), 0.2))
    room = _box(5, 4, 3, vents)
    assert (_ids("supply", room), _ids("return", room)) == ([6], [7])
    empty = placement.find("supply", _box(5, 4, 3), UP)
    assert empty.faces == () and "pick the faces" in empty.why


def test_sides_and_base_follow_gravity() -> None:
    cavity = _box(0.1, 0.05, 0.1)
    assert (_ids("side", cavity), _ids("far_side", cavity)) == ([2], [3])
    assert _ids("base", cavity) == [4]
    assert _ids("base", cavity, (1.0, 0.0, 0.0)) == [0]


# ---------------------------------------------------------------- on a project


@pytest.fixture
def box(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    session = Session()
    session.execute("project.new", name="box", path=str(tmp_path / "box.stokes"))
    session.execute(
        "operation.create",
        type="primitive",
        params={"shape": "box", "size": [0.1, 0.02, 0.02], "position": [0, 0, 0]},
        wait=True,
    )
    return session


def _fill(plan: dict[str, Any], given: dict[str, Any]) -> dict[str, Any]:
    """Type the values a person would: by boundary and value name."""
    for entry in plan["boundaries"]:
        for value in entry["values"]:
            key = f"{entry['role']}.{value['name']}"
            if key in given:
                value["value"] = given[key]
    return plan


def _state(session: Session) -> Any:
    return session.require_project().to_json()["root"]


def test_a_pipe_plan_says_why_asks_for_the_speed_and_applies_as_one_step(
    box: Session, tmp_path: Path
) -> None:
    before = _state(box)
    plan = box.execute("template.preview", template="pipe")
    assert _state(box) == before, "a preview changes nothing"
    assert plan["missing"] == ["Give inlet its velocity"]
    by = {b["role"]: b for b in plan["boundaries"]}
    assert by["inlet"]["count"] == 1 and "low-x end" in by["inlet"]["why"]
    assert all(s["why"] for s in plan["settings"])
    mesh = {m["name"]: m["value"] for m in plan["mesh"]}
    assert mesh == {"mesher": "blockmesh", "base_size": pytest.approx(0.002)}
    with pytest.raises(StokesError) as left:
        box.execute("template.apply", plan=plan)
    assert left.value.code == "template.incomplete" and _state(box) == before

    _fill(plan, {"inlet.velocity": "0.5 [m/s]"})
    plan["settings"] = [
        {**s, "value": "kOmegaSST"} if s["name"] == "turbulence" else s for s in plan["settings"]
    ]
    done = box.execute("template.apply", plan=plan)
    project = box.require_project()
    assert project.get(done["boundaries"]["inlet"]).params["velocity"].value == 0.5
    assert project.get("/solver/settings").params["turbulence"] == "kOmegaSST", "as edited"
    assert done["monitors"] == ["inlet_pressure", "outlet_flow"]
    assert box.execute("setup.check")["state"] == "ready"
    assert box.undo.undo_text == "Set up: Pipe or manifold flow"
    after = _state(box)

    box.execute("history.undo")
    assert not [n for n in project.nodes() if n.type in ("boundary", "region", "monitor")]
    box.execute("history.redo")
    assert [n.path for n in project.nodes() if n.type == "boundary"] == [
        "/regions/fluid/boundaries/inlet",
        "/regions/fluid/boundaries/outlet",
    ]
    del after

    # Applied over itself, the new boundaries take the faces and the case is still whole.
    again = _fill(box.execute("template.preview", template="pipe"), {"inlet.velocity": 1.0})
    assert again["materials"][0]["material"] is not None, "the body keeps its material"
    box.execute("template.apply", plan=again)
    assert box.execute("setup.check")["state"] == "ready"


def test_a_refusal_half_way_leaves_nothing_behind(box: Session) -> None:
    before = _state(box)
    plan = _fill(box.execute("template.preview", template="pipe"), {"inlet.velocity": 1.0})
    plan["mesh"] = [{"name": "base_size", "value": -1.0}]
    with pytest.raises(StokesError):
        box.execute("template.apply", plan=plan)
    left = {n.type for n in box.require_project().nodes()}
    assert not left & {"boundary", "region", "monitor"}
    assert box.require_project().get("/solver/settings").to_json() == next(
        c for g in before["children"] if g["name"] == "solver" for c in g["children"]
    )
    assert box.undo.undo_text is not None and "Set up" not in box.undo.undo_text
    with pytest.raises(StokesError, match="not a plan"):
        box.execute("template.apply", plan={"bodies": {}, "boundaries": [1]})


def test_natural_convection_is_a_closed_case_the_check_accepts(box: Session) -> None:
    plan = box.execute("template.preview", template="natural_convection")
    assert plan["missing"] == [
        "Give hot_wall its temperature",
        "Give cold_wall its temperature",
    ]
    values = {"hot_wall.temperature": "310 [K]", "cold_wall.temperature": "300 [K]"}
    box.execute("template.apply", plan=_fill(plan, values))
    params = box.require_project().get("/solver/settings").params
    assert (params["density_model"], params["energy"]) == ("Boussinesq", True)
    assert box.execute("setup.check")["state"] == "ready", "warmth and gravity drive it"
    box.execute("solve.configure", values={"gravity": [0, 0, 0]})
    codes = [f["code"] for f in box.execute("setup.check")["findings"]]
    assert "setup.no_inlet" in codes, "nothing drives it without gravity"


def test_a_room_without_openings_and_cooling_without_a_solid_say_so(box: Session) -> None:
    room = box.execute("template.preview", template="room")
    assert "Pick the faces of supply" in room["missing"]
    assert "Give return_air its backflow temperature" in room["missing"]
    cooling = box.execute("template.preview", template="cooling")
    assert "Choose the solid body" in cooling["missing"]


def test_conjugate_cooling_sets_up_both_bodies(box: Session) -> None:
    box.execute(
        "operation.create",
        type="primitive",
        params={"shape": "box", "size": [0.1, 0.02, 0.01], "position": [0, 0, -0.01]},
        wait=True,
    )
    parts = [n.id for n in box.require_project().nodes() if n.type == "part"]
    plan = box.execute("template.preview", template="cooling", fluid=parts[0], solid=parts[1])
    base = next(b for b in plan["boundaries"] if b["role"] == "heated_face")
    assert base["faces"][0]["part"] == parts[1] and "underside" in base["why"]
    values = {
        "coolant_in.velocity": 0.1,
        "coolant_in.temperature": 293.0,
        "coolant_out.backflow_temperature": 293.0,
        "heated_face.heat_flux": 1e4,
    }
    box.execute("template.apply", plan=_fill(plan, values))
    regions = {n.params["kind"]: n for n in box.require_project().nodes() if n.type == "region"}
    assert set(regions) == {"fluid", "solid"}
    assert box.execute("setup.check")["state"] == "ready"

    # The heated face is the solid's outer wall, and the case says so.
    from stokes.compile.of14.multi_region import _solid_files
    from stokes.compile.snapshot import RegionCase
    from stokes.run.errors import SolveInvalid
    from stokes.run.solid_walls import solid_walls

    project = box.require_project()
    heated = project.get("/regions/solid/boundaries/heated_face")
    types = {"heated_face": "wall", "coolant_in": "patch"}
    (wall,) = solid_walls(project, parts[1], types)
    assert (wall.name, wall.thermal, wall.heat_flux) == ("heated_face", "heatFlux", 1e4)
    region = RegionCase("solid", "solid", patches=tuple(types), walls=(wall,))
    text = " ".join(_solid_files(region, {}, 1e-5)["0/solid/T"].split())
    assert "heated_face { type externalTemperature; q constant 10000.0;" in text
    assert "coolant_in { type zeroGradient; }" in text
    project.set_param(heated.id, "kind", "velocity_inlet")
    with pytest.raises(SolveInvalid, match="on a solid"):
        solid_walls(project, parts[1], types)


def test_the_users_own_template_fits_another_body(box: Session, tmp_path: Path) -> None:
    plan = _fill(box.execute("template.preview", template="pipe"), {"inlet.velocity": 0.7})
    box.execute("template.apply", plan=plan)
    made = box.execute("template.save", name="my_duct", label="My duct")["template"]
    with pytest.raises(StokesError) as taken:
        box.execute("template.save", name="my_duct")
    assert taken.value.code == "template.name_taken"
    with pytest.raises(StokesError):
        box.execute("template.save", name="../x")

    second = Session()
    second.execute("project.new", name="other", path=str(tmp_path / "other.stokes"))
    second.execute(
        "operation.create",
        type="primitive",
        params={"shape": "box", "size": [0.3, 0.05, 0.04], "position": [1, 1, 1]},
        wait=True,
    )
    own = next(t for t in second.execute("template.list")["templates"] if t["own"])
    assert (own["id"], own["label"]) == (made, "My duct")
    found = second.execute("template.preview", template=made)
    assert found["missing"] == [], "the saved values are shown, and can be changed"
    inlet = next(b for b in found["boundaries"] if b["role"] == "inlet")
    assert "low-x end" in inlet["why"]
    assert {v["name"]: v["value"] for v in inlet["values"]}["velocity"] == 0.7
    size = next(m for m in found["mesh"] if m["name"] == "base_size")
    assert size["value"] == pytest.approx(0.004), "a tenth of the smallest extent, as before"
    second.execute("template.apply", plan=found)
    assert second.execute("setup.check")["state"] == "ready"
    assert len(second.execute("monitor.list")["monitors"]) == 2
    second.execute("template.remove", template=made)
    assert not any(t["own"] for t in second.execute("template.list")["templates"])
    with pytest.raises(StokesError, match="only a template of your own"):
        second.execute("template.remove", template="pipe")


def test_a_journal_makes_the_same_nodes(box: Session, tmp_path: Path) -> None:
    plan = _fill(box.execute("template.preview", template="pipe"), {"inlet.velocity": 1.0})
    made = box.execute("template.apply", plan=plan)
    record = box.journal.records[-1]
    box.execute("history.undo")
    again = box.execute(record["command"], **record["params"])
    assert again == made
