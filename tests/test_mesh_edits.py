"""Changes to the finished mesh (ADR-0070): the commands, the steps they become and what is refused.
The meshes themselves are in `tests/engine/test_mesh_edits_engine.py`."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session, journal
from stokes.errors import StokesError
from stokes.mesh.drivers import driver_for
from stokes.mesh.edits import edit_steps
from stokes.mesh.periodic import paired_types, periodic_pairs
from stokes.mesh.snapshot import snapshot_for
from stokes_agent.flags import ARGV_PATTERNS


@pytest.fixture
def duct(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    """The sample box duct (500 x 20 x 20 mm) for cfMesh."""
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    monkeypatch.syspath_prepend(str(Path(__file__).parent.parent))
    from tools.e2e_support import duct_project

    session = Session()
    duct_project(session, tmp_path / "duct.stokes")
    session.execute("mesh.configure", mesher="cfmesh", values={"base_size": "2 [mm]"})
    return session


def _snap(session: Session) -> Any:
    settings = session.require_project().find("/mesh/settings")
    assert settings is not None
    return snapshot_for(session, settings)


def _lines(session: Session) -> list[str]:
    """The tool's steps, each held to the agent's own patterns."""
    from stokes.mesh.controls import with_finish

    snap = _snap(session)
    steps = with_finish(driver_for(snap.mesher).steps(snap), snap)
    lines = [" ".join(s["argv"][1:]) for s in steps if s["argv"] and s["argv"][0] == "stokesmesh"]
    for line in lines:
        assert any(re.fullmatch(p, line) for p in ARGV_PATTERNS["stokesmesh"]), line
    assert steps[-1]["name"] == "checkMesh"
    return lines


def test_a_bare_change_is_placed_on_the_part(duct: Session) -> None:
    assert _snap(duct).controls == {}
    for kind in ("plate", "repeat", "mirror"):
        duct.execute("mesh.edit_add", kind=kind)
    duct.execute("mesh.edit_add", kind="extrude", tag="outlet", length="50 [mm]", layers=5)
    said, plate, repeat, mirror, extrude = _lines(duct)
    assert said == "--version"
    # Across the longest side, in the middle of the duct, half as large
    assert plate.startswith("cut-plane . --point 0.25,")
    assert "--normal 1,0,0" in plate and plate.endswith("--wall walls")
    assert repeat == "repeat . --count 2 --by 0.5,0,0"
    assert mirror.startswith("reflect . --normal 1,0,0 --about 0,")
    assert extrude == "extrude . --patch outlet --thickness 0.05 --layers 5 --ratio 1"
    listed = duct.execute("mesh.edit_list")["edits"]
    assert [e["kind"] for e in listed] == ["plate", "repeat", "mirror", "extrude"]
    assert listed[3]["uses"] == ["tag", "length", "layers", "growth"]


def test_plates_come_before_the_mesh_is_improved_and_copies_after(duct: Session) -> None:
    duct.execute("mesh.edit_add", kind="repeat", count=3, angle="45 [deg]", axis="z")
    duct.execute("mesh.edit_add", kind="plate")
    duct.execute("mesh.configure", values={"improve_mesh": True})
    words = [line.split()[0] for line in _lines(duct)]
    assert words == ["--version", "cut-plane", "improve", "repeat"]
    assert "--turn 0,0,1 45 --about" in _lines(duct)[3]


def test_what_cannot_be_made_is_refused_by_name(duct: Session) -> None:
    with pytest.raises(StokesError, match="a plate has no count"):
        duct.execute("mesh.edit_add", kind="plate", count=3)
    with pytest.raises(StokesError, match="kind is one of"):
        duct.execute("mesh.edit_add", kind="melt")
    with pytest.raises(StokesError, match="boundary to carry outwards"):
        duct.execute("mesh.edit_add", kind="extrude")
    made = duct.execute("mesh.edit_add", kind="plate", tag="inlet")
    with pytest.raises(StokesError, match="'inlet', which is not a wall"):
        _snap(duct)
    duct.execute("mesh.edit_remove", edit=made["name"])
    assert _snap(duct).controls == {}
    with pytest.raises(StokesError, match="no change to the mesh"):
        duct.execute("mesh.edit_remove", edit="plate")


def test_a_boundary_is_moved_and_its_faces_reassigned(duct: Session) -> None:
    duct.execute("mesh.edit_add", kind="reassign", tag="walls", into="outlet")
    duct.execute("mesh.edit_add", kind="shift", tag="outlet", step=["5 [mm]", 0, 0], scale=1.2)
    duct.execute("mesh.edit_add", kind="shift", tag="inlet", angle="-3 [deg]", axis="y")
    duct.execute("mesh.configure", values={"improve_mesh": True})
    _version, grown, turned, improve, given = _lines(duct)
    # The cells beside a moved boundary are improved with the rest
    assert improve.startswith("improve")
    # Larger about its own middle, so that it stays in its plane
    assert grown == "morph . --patch outlet --by 0.005,0,0 --scale 1.2 --about 0.5,0.01,0.01"
    assert turned.startswith("morph . --patch inlet --turn 0,1,0 -3 --about ")
    # Placed on the far half of the duct
    assert given.startswith("split-patch . --patch walls --box 0.2475,")
    assert given.endswith("--name outlet")

    for values, why in (
        ({"kind": "shift", "step": [0, 0, 0]}, "name the boundary to shift"),
        ({"kind": "shift", "tag": "inlet"}, "say how it moves"),
        ({"kind": "reassign", "tag": "walls"}, "pass into"),
        ({"kind": "reassign", "tag": "walls", "into": "inlet", "size": [1, 1, 1]}, "both the"),
    ):
        with pytest.raises(StokesError, match=why):
            duct.execute("mesh.edit_add", **values)
    still = duct.execute("mesh.edit_add", kind="shift", tag="inlet", step=[0, 0, 0])
    with pytest.raises(StokesError, match="moves nothing"):
        _snap(duct)
    duct.execute("mesh.edit_remove", edit=still["id"])
    duct.execute("mesh.edit_add", kind="reassign", tag="walls", into="walls")
    with pytest.raises(StokesError, match="needs two boundaries"):
        _snap(duct)


def test_repairs_by_hand_are_made_at_a_place(duct: Session) -> None:
    place = ["12 [mm]", "-4 [mm]", 0]
    duct.execute("mesh.edit_add", kind="join", centre=place)
    duct.execute("mesh.edit_add", kind="collapse", centre=place)
    duct.execute("mesh.edit_add", kind="nudge", centre=place, step=[0, "-0.1 [mm]", 0])
    duct.execute("mesh.configure", values={"improve_mesh": True})
    # After the mesh is improved: they are for what was left then
    assert [line.split()[0] for line in _lines(duct)][1:] == [
        "improve", "merge-cells", "merge-points", "move-point",
    ]  # fmt: skip
    assert _lines(duct)[-1] == "move-point . --near 0.012,-0.004,0 --by 0,-0.0001,0"
    for kind in ("join", "collapse", "nudge"):
        with pytest.raises(StokesError, match="pass its centre"):
            duct.execute("mesh.edit_add", kind=kind)
    with pytest.raises(StokesError, match="pass its step"):
        duct.execute("mesh.edit_add", kind="nudge", centre=place)


def test_every_cell_is_split(duct: Session) -> None:
    from stokes.mesh.estimate import estimate

    before = estimate(_snap(duct))
    made = duct.execute("mesh.edit_add", kind="split")
    assert made["uses"] == ["count"]
    duct.execute("mesh.configure", values={"improve_mesh": True})
    assert [line.split()[0] for line in _lines(duct)][1:] == ["improve", "multiply"]
    assert _lines(duct)[-1] == "multiply . --levels 1 --ascii"
    after = estimate(_snap(duct))
    assert after["high"] == pytest.approx(8 * before["high"], abs=8)
    assert "times 8 for the splits" in after["method"]
    twice = duct.execute("mesh.edit_add", kind="split", count=2)
    assert estimate(_snap(duct))["high"] == pytest.approx(512 * before["high"], abs=512)
    duct.execute("parameter.set", node=twice["id"], name="count", value=4)
    with pytest.raises(StokesError, match="1 to 3 times over"):
        _snap(duct)


def test_a_host_that_cannot_split_says_what_it_takes(duct: Session) -> None:
    from stokes.mesh.service import MeshService

    duct.execute("mesh.edit_add", kind="split")
    host = {"default_install_id": "a", "installs": [{"id": "a", "mesh_split": False}]}
    service = MeshService.of(duct)
    with pytest.raises(StokesError, match=r"win\.25 or later"):
        service._case_for(_snap(duct), "of14", host)
    host["installs"][0]["mesh_split"] = True  # type: ignore[index]
    assert service._case_for(_snap(duct), "of14", host)


def test_an_older_host_says_it_cannot_choose_the_filler(duct: Session) -> None:
    from stokes.mesh.service import MeshService

    duct.execute("mesh.configure", mesher="filled", values={"filler": "own"})
    host = {"default_install_id": "a", "installs": [{"id": "a", "mesh_fill": True}]}
    service = MeshService.of(duct)
    with pytest.raises(StokesError, match=r"win\.30 or later"):
        service._case_for(_snap(duct), "of14", host)
    host["installs"][0]["mesh_filler"] = True  # type: ignore[index]
    steps = service._case_for(_snap(duct), "of14", host)[2]
    fill = next(s["argv"] for s in steps if s["name"] == "fillVolume")
    assert fill[-2:] == ["--filler", "own"]


def test_an_older_host_says_it_cannot_fill_finer_in_one_place(duct: Session) -> None:
    from stokes.mesh.service import MeshService

    duct.execute("mesh.configure", mesher="filled")
    duct.execute("mesh.refine_add", shape="box")
    duct.execute("mesh.refine_add", shape="near", tag="walls", distance="1 [mm]")
    host = {"default_install_id": "a", "installs": [{"id": "a", "mesh_fill": True}]}
    service = MeshService.of(duct)
    with pytest.raises(StokesError, match=r"win\.26 or later"):
        service._case_for(_snap(duct), "of14", host)
    host["installs"][0]["mesh_finer"] = True  # type: ignore[index]
    steps = service._case_for(_snap(duct), "of14", host)[2]
    fill = next(s["argv"] for s in steps if s["name"] == "fillVolume")
    assert fill.count("--finer") == 2
    duct.execute("mesh.refine_add", shape="slab", axis="x", distance="1 [mm]")
    with pytest.raises(StokesError, match="surface mesh cannot make thin cells at a plane"):
        _snap(duct)


def test_a_recipe_names_both_boundaries_of_a_reassignment(duct: Session) -> None:
    from stokes.mesh.recipe import recipe_of

    duct.execute("mesh.edit_add", kind="reassign", tag="walls", into="outlet")
    row = recipe_of(duct.require_project())["edits"][0]
    assert (row["tag"], row["into"]) == ("walls", "outlet")


def test_a_change_is_one_undo_step(duct: Session) -> None:
    duct.execute("mesh.edit_add", kind="mirror", axis="y")
    assert _snap(duct).controls["edits"][0]["axis"] == "y"
    duct.execute("history.undo")
    assert _snap(duct).controls == {}
    duct.execute("history.redo")
    assert len(_snap(duct).controls["edits"]) == 1


def test_a_replayed_journal_makes_the_same_changes(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    first = Session(journal_path=path)
    first.execute("project.new", name="p")
    first.execute("mesh.edit_add", kind="repeat", count=4, step=["1 [m]", 0, 0])
    first.execute("mesh.edit_add", kind="plate", name="splitter")
    second = Session()
    journal.replay(second, journal.Journal.read(path))
    assert second.execute("mesh.edit_list") == first.execute("mesh.edit_list")


def test_every_step_is_one_the_agent_allows() -> None:
    records = [
        {"kind": "repeat", "count": 8, "step": [0.0, 0.0, -0.1], "degrees": -12.5, "axis": "y",
         "centre": [1.0, 0.0, -2.0]},
        {"kind": "plate", "axis": "z", "centre": [0.0, 0.0, 0.0], "size": [1.0, 2.0, 0.0],
         "wall": "walls"},
    ]  # fmt: skip
    for step in edit_steps(records):
        line = " ".join(step["argv"][1:])
        assert any(re.fullmatch(p, line) for p in ARGV_PATTERNS["stokesmesh"]), line
    for bad in ("cut-plane . --point 0,0,0 --normal 0,0,1 --box 0,0,0 1,1,1 --wall ../x",
                "couple ../other --regions a,b", "pair-sides . --patches a,b -o ..",
                "extrude . --patch a --thickness 1e9 --layers 5 --ratio 1",
                "morph . --patch a --by 0,0,0 --hold ../b", "merge-cells 1,2",
                "split-patch . --patch a --box 0,0,0 1,1,1 --name ../b"):  # fmt: skip
        assert not any(re.fullmatch(p, bad) for p in ARGV_PATTERNS["stokesmesh"]), bad


def test_periodic_sides_need_each_other(duct: Session) -> None:
    project = duct.require_project()
    names = ("inlet", "outlet")
    nodes = {
        name: duct.execute("boundary.assign", target=name, kind="cyclic")["boundary"]["id"]
        for name in names
    }
    with pytest.raises(StokesError, match="needs a partner"):
        _snap(duct)
    duct.execute("parameter.set", node=nodes["inlet"], name="partner", value=nodes["outlet"])
    duct.execute("parameter.set", node=nodes["outlet"], name="partner", value=nodes["inlet"])
    assert periodic_pairs(project, {"inlet", "outlet", "walls"}) == [["inlet", "outlet"]]
    assert _lines(duct)[-1] == "pair-sides . --patches inlet,outlet"
    types = {"inlet": "patch", "outlet": "patch", "walls": "wall"}
    paired = paired_types(types, _snap(duct).controls)
    assert paired == {"inlet": "cyclic", "outlet": "cyclic", "walls": "wall"}


# ----------------------------------------------------------------- the order, and the whole set-up


def test_a_change_is_moved_in_the_list_and_back(duct: Session) -> None:
    for kind in ("plate", "repeat", "mirror"):
        duct.execute("mesh.edit_add", kind=kind)
    plate = duct.execute("mesh.edit_list")["edits"][0]["id"]

    def order() -> list[str]:
        return [e["kind"] for e in duct.execute("mesh.edit_list")["edits"]]

    duct.execute("mesh.edit_move", edit="plate", place=3)
    assert order() == ["repeat", "mirror", "plate"]
    assert duct.execute("mesh.edit_list")["edits"][2]["id"] == plate
    duct.execute("mesh.edit_move", edit="mirror", place=1)
    assert order() == ["mirror", "repeat", "plate"]
    duct.execute("history.undo")
    duct.execute("history.undo")
    assert order() == ["plate", "repeat", "mirror"]
    with pytest.raises(StokesError, match="place is 1 to 3"):
        duct.execute("mesh.edit_move", edit="plate", place=4)


def test_a_mesh_set_up_is_kept_and_used_on_another_model(
    duct: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.e2e_support import duct_project

    values = {"layers": 4, "mark_edges": True, "gap_cells": 3, "cores": 2}
    duct.execute("mesh.configure", values=values)
    duct.execute("mesh.refine_add", shape="near", tag="inlet", cell_size="0.5 [mm]")
    duct.execute("mesh.refine_add", shape="box", centre=[0.1, 0, 0], size=[0.05, 0.01, 0.01])
    duct.execute("mesh.edit_add", kind="extrude", tag="outlet", length="50 [mm]", layers=5)
    duct.execute("mesh.edit_add", kind="repeat", count=3)
    wall = next(
        n for n in duct.require_project().nodes() if n.type == "boundary" and n.name == "walls"
    )
    duct.execute("parameter.set", node=wall.id, name="thin_places", value="keep")
    reply = duct.execute("mesh.recipe", save="fine_duct")
    recipe = reply["recipe"]
    assert reply["saved"] == ["fine_duct"]
    assert recipe["mesher"] == "cfmesh" and recipe["boundaries"] == {
        "walls": {"thin_places": "keep"}
    }
    assert recipe["settings"]["gap_cells"] == 3 and "cores" not in recipe["settings"]
    assert [r["shape"] for r in recipe["refinements"]] == ["near", "box"]
    assert recipe["refinements"][0]["tag"] == "inlet" and "tag" not in recipe["refinements"][1]
    assert [e["kind"] for e in recipe["edits"]] == ["extrude", "repeat"]
    with pytest.raises(StokesError, match="already a mesh recipe"):
        duct.execute("mesh.recipe", save="fine_duct")
    before = _lines(duct)

    other = Session()
    duct_project(other, tmp_path / "other.stokes")
    other.execute("mesh.configure", mesher="cfmesh", values={"open_touching": True})
    other.execute("mesh.edit_add", kind="plate")
    assert other.execute("mesh.apply_recipe", recipe="fine_duct") == {"left_out": []}
    assert other.execute("mesh.recipe")["recipe"] == recipe, "and nothing of its own is left"
    assert _lines(other) == before
    other.execute("history.undo")
    assert [e["kind"] for e in other.execute("mesh.edit_list")["edits"]] == ["plate"]

    recipe["boundaries"]["lid"] = {"layers": 2}
    recipe["edits"][0]["tag"] = "chimney"
    left = other.execute("mesh.apply_recipe", recipe=recipe)["left_out"]
    assert left == ["no boundary 'lid'", "extrude: there is no 'chimney'"]


def test_a_recipe_that_is_none_is_refused_and_changes_nothing(duct: Session) -> None:
    before = duct.execute("mesh.recipe")["recipe"]
    for bad, why in (
        ("nothing", "no mesh recipe 'nothing'"),
        ("../../secret", "letters, digits"),
        ({"settings": []}, "'settings' is not"),
        ({"edits": ["plate"]}, "'edits' is not"),
        ({"run": "rm"}, "has no run"),
        ({"mesher": "cfmesh", "settings": {"layers": 4, "gap_cells": 9999}}, "gaps"),
    ):
        with pytest.raises(StokesError, match=why):
            duct.execute("mesh.apply_recipe", recipe=bad)
        assert duct.execute("mesh.recipe")["recipe"] == before
