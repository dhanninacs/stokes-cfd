"""The last settings of ADR-0070, without an engine: what they write, what they refuse, and when a
mesh goes on from its preview."""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any

import pytest

from stokes.api import Session
from stokes.mesh.controls import finish_steps, surface_steps
from stokes.mesh.drivers import cfmesh
from stokes.mesh.edits import edit_nodes
from stokes.mesh.errors import MeshInvalid
from stokes.mesh.resume import going_on, start_digest
from stokes_agent.flags import ARGV_PATTERNS
from tests.test_mesh_controls import on, snap


def _allowed(argv: list[str]) -> bool:
    return any(re.fullmatch(p, " ".join(argv[1:])) for p in ARGV_PATTERNS[argv[0]])


def test_gaps_are_covered_in_one_place() -> None:
    where = {"wrap_centre": [0.01, 0.0025, 0.0], "wrap_size": [0.04, 0.005, 0.004]}
    controls = on(surface_step="wrap", wrap_gap=0.004, **where)
    argv = surface_steps(controls, snap(controls=controls, inside_point=(0, 0, 1)), "s", "m")[0]
    said = " ".join(argv["argv"])
    assert said.endswith("--box -0.01,0,-0.002 0.03,0.005,0.002")
    real = [w.replace("s", "constant/geometry/domain.stl") if w == "s" else w for w in argv["argv"]]
    assert _allowed(real), real
    assert "wrap_box" not in on(surface_step="wrap", wrap_centre=[1.0, 0.0, 0.0])
    for bad in ([0.1, 0.0, 0.1], [0.1, 0.1], [0.1, 0.1, float("nan")]):
        with pytest.raises(MeshInvalid, match="three"):
            on(surface_step="wrap", wrap_size=bad)


def test_the_place_is_kept_by_a_recipe_and_shown_among_the_settings() -> None:
    session = Session()
    session.execute("project.new", name="a")
    place = {"wrap_centre": ["1 [mm]", "2 [mm]", "3 [mm]"], "wrap_size": ["4 [mm]", 0.005, 0.006]}
    session.execute("mesh.configure", mesher="cfmesh", values={"surface_step": "wrap", **place})
    rows = session.execute("mesh.settings", about="wheel on the ground")["settings"]
    shown = next(r for r in rows if r["name"] == "wrap_size")
    assert shown["changed"] and shown["value"] == pytest.approx((0.004, 0.005, 0.006))

    other = Session()
    other.execute("project.new", name="b")
    recipe = session.execute("mesh.recipe")["recipe"]
    other.execute("mesh.apply_recipe", recipe=recipe)
    settings = other.require_project().get("/mesh/settings")
    assert settings.params["wrap_centre.z"].value == pytest.approx(0.003)
    # A project from before has no such parts: the ones that are typed count, the rest are 0
    del settings.params["wrap_centre.y"]
    assert other.execute("mesh.recipe")["recipe"]["settings"]["wrap_centre"][1] == 0.0
    # Taking another recipe puts it back to nothing
    other.execute("mesh.apply_recipe", recipe={**recipe, "settings": {}})
    assert settings.params["wrap_size.x"].value == 0.0


def test_a_recipe_opens_the_faces_it_marks() -> None:
    session = Session()
    session.execute("project.new", name="a")
    session.execute("mesh.edit_add", kind="mark", name="gate")
    session.execute("mesh.edit_add", kind="open")
    recipe = session.execute("mesh.recipe")["recipe"]
    assert recipe["edits"][1]["marked"] == "gate"
    other = Session()
    other.execute("project.new", name="b")
    assert other.execute("mesh.apply_recipe", recipe=recipe)["left_out"] == []
    mark, opened = edit_nodes(other.require_project())
    assert opened.params["marked"] == mark.id
    lone = {**recipe, "edits": recipe["edits"][1:]}
    assert "no 'gate'" in other.execute("mesh.apply_recipe", recipe=lone)["left_out"][0]


def test_bad_cells_are_joined_only_with_the_repair() -> None:
    assert "join_bad_cells" not in on(join_bad_cells=True)
    controls = on(improve_mesh=True, join_bad_cells=True)
    [step] = finish_steps(controls, snap(controls=controls))
    assert step["argv"][-1] == "--join" and _allowed(step["argv"])
    zoned = snap(controls=controls, inner_zones=("rotor",))
    with pytest.raises(MeshInvalid, match="Join cells that stay bad off"):
        finish_steps(controls, zoned)


def test_marked_faces_are_named_opened_and_kept() -> None:
    where = {"axis": "x", "centre": [0.0, 0.0, 0.0], "size": [1.0, 0.02, 0.02]}
    plane = {"kind": "mark", "name": "gate", "tag": "", **where}
    records = [
        plane,
        {"kind": "mark", "name": "way_in", "tag": "inlet"},
        {"kind": "open", "name": "gate", "wall": "walls"},
    ]
    controls = {"edits": records, "improve_mesh": True}
    steps = [s["argv"] for s in finish_steps(controls, snap(controls=controls))]
    # The plane is cut and opened before the cells are improved, a boundary named after it
    commands = [a[1] for a in steps]
    assert commands == ["cut-plane", "open-faces", "improve", "zone-from-patch"]
    assert steps[0][-2:] == ["--name", "gate"] and steps[1][-3:] == ["walls", "--type", "wall"]
    assert all(_allowed(a) for a in steps), steps
    for name, value in (("cell_finish", "tetrahedra"), ("join_bad_cells", True)):
        lost = {**controls, "edits": [plane], name: value}
        with pytest.raises(MeshInvalid, match="'gate' would be lost"):
            finish_steps(lost, snap(controls=lost))


def test_marks_are_made_through_the_api() -> None:
    session = Session()
    session.execute("project.new", name="p")
    with pytest.raises(MeshInvalid, match="mark the faces first"):
        session.execute("mesh.edit_add", kind="open")
    mark = session.execute("mesh.edit_add", kind="mark", name="gate")
    opened = session.execute("mesh.edit_add", kind="open")
    node = session.require_project().find(opened["id"])
    assert node is not None and node.params["marked"] == mark["id"]
    with pytest.raises(MeshInvalid, match="mark the faces first"):
        session.execute("mesh.edit_add", kind="open", marked="other")


def _preview(record: Any, stop: str, **given: Any) -> Any:  # Any: a snapshot, a result node
    params = {"state": "done", "host": "local", "job": "j_1", **given}
    return SimpleNamespace(
        params=params, meta={"preview": stop, "preview_start": start_digest(record, stop)}
    )


def test_a_mesh_goes_on_when_only_later_steps_changed() -> None:
    before = snap(controls=on(stop_after="sizes", curvature_angle=15.0))
    result = _preview(before, "sizes")
    now = snap(controls=on(curvature_angle=15.0, improve_mesh=True, outer_layers=2))
    assert going_on(now, result, "local") == {"job": "j_1", "paths": ["constant/polyMesh"]}
    later = snap(controls=on(stop_after="surface", curvature_angle=15.0))
    assert going_on(later, result, "local")["job"] == "j_1"

    for changed in (
        snap(controls=on(curvature_angle=20.0)),
        snap(controls=on(curvature_angle=15.0, surface_step="remesh")),
        snap(controls=on(curvature_angle=15.0), base_size=0.5),
    ):
        with pytest.raises(MeshInvalid, match="changed after the preview"):
            going_on(changed, result, "local")
    with pytest.raises(MeshInvalid, match="another host"):
        going_on(now, result, "wsl")
    with pytest.raises(MeshInvalid, match="later step"):
        going_on(before, result, "local")
    for absent in (
        None,
        _preview(
            before,
            "",
        ),
        _preview(before, "sizes", state="failed"),
    ):
        with pytest.raises(MeshInvalid, match="no finished preview"):
            going_on(now, absent, "local")
    for mesher in ("swept", "polyhex", "filled", "snappy"):
        with pytest.raises(MeshInvalid, match="goes on"):
            going_on(snap(mesher), result, "local")
    poly = snap("cfmesh_poly", controls=on(stop_after="sizes"))
    with pytest.raises(MeshInvalid, match="cell sizes"):
        going_on(snap("cfmesh_poly"), _preview(poly, "sizes"), "local")


def test_layers_count_as_later_except_after_their_own_step() -> None:
    plain, layered = snap(), snap(layer_counts={"walls": 3})
    assert start_digest(plain, "surface") == start_digest(layered, "surface")
    assert start_digest(plain, "layers") != start_digest(layered, "layers")


def test_the_dictionary_says_to_go_on() -> None:
    text = cfmesh.write(snap(go_on=True, controls=on(stop_after="layers")))["system/meshDict"]
    flow = text[text.index("workflowControls") :][:160]
    assert "restartFromLatestStep yes" in flow and "stopAfter" in flow
    assert "workflowControls" not in cfmesh.write(snap())["system/meshDict"]
