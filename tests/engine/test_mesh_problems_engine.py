"""What Stokes says of a real mesh: the layers it has, where it is bad, and a place mended.

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 \\
        python -m pytest -q -s tests/engine/test_mesh_problems_engine.py

It needs a StokesMesh that says how many layers a wall has, and is skipped without one.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.engine.test_mesh_filled_engine import oil_through_a_pipe, session

pytestmark = [pytest.mark.engine, pytest.mark.slow]
__all__ = ["session"]

LAYERS = {
    "layers": 4,
    "layer_mode": "first_height",
    "first_layer_height": "0.1 [mm]",
    "base_size": "1.2 [mm]",
}


def meshed(session: Any, mesher: str, **values: Any) -> dict[str, Any]:
    """The mesh made anew: `mesh.quality`'s reply."""
    session.execute("mesh.configure", mesher=mesher, values={"cores": 4, **values})
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    assert status["state"] == "done", (status, session.execute("mesh.log", lines=40))
    node = session.require_project().find(status["path"])
    if "problems" not in node.meta:
        pytest.skip("this install's StokesMesh does not say what is wrong with a mesh")
    return dict(session.execute("mesh.quality"))


@pytest.mark.parametrize(
    ("mesher", "extra"),
    [
        ("cfmesh", {}),
        ("cfmesh_tet", {}),
        ("cfmesh_poly", {}),
        ("filled", {"volume_fill": "poly_hexcore", "surface_size": "0.8 [mm]"}),
        ("filled", {"volume_fill": "tetrahedra", "surface_size": "0.8 [mm]"}),
    ],
)
def test_the_layers_are_as_asked(session: Any, mesher: str, extra: dict[str, Any]) -> None:
    part = oil_through_a_pipe(session, "30 [mm]")
    said = meshed(session, mesher, domain_part=part, **LAYERS, **extra)
    rows = {row["patch"]: row for row in said["layers"]}
    print(mesher, extra.get("volume_fill", ""), rows, said["problems"])
    assert set(rows) == {"wall"}, "the openings have none"
    wall = rows["wall"]
    # The first cell over the layers of a polyhedral fill can be as flat as one of them
    more = (4, 5) if extra.get("volume_fill") == "poly_hexcore" else (4,)
    assert wall["asked"] == 4 and wall["layers_mean"] in more
    assert wall["coverage_percent"] > 95
    assert wall["first_asked"] == pytest.approx(1e-4)
    warnings = session.require_project().find(said["result"]).meta["warnings"]
    warned = any("not the 0.1 mm asked" in w for w in warnings)
    if mesher == "filled":
        assert wall["first"] == pytest.approx(1e-4, rel=0.02)
    # The grid meshers cut the layers from one row of cells, which is not always high enough
    assert warned is (abs(wall["first"] / 1e-4 - 1) > 0.25), (wall["first"], warnings)


def test_a_wall_without_layers_has_none(session: Any) -> None:
    part = oil_through_a_pipe(session, "30 [mm]")
    for mesher in ("cfmesh", "cfmesh_poly"):
        said = meshed(session, mesher, domain_part=part, layers=0, base_size="1.2 [mm]")
        assert said["layers"] == [], mesher


def test_a_place_is_mended_and_the_mesh_stays_whole(session: Any) -> None:
    part = oil_through_a_pipe(session, "30 [mm]")
    before = meshed(session, "cfmesh", domain_part=part, layers=0, base_size="1.2 [mm]")
    session.execute("mesh.edit_add", kind="mend", centre=["1 [mm]", "0 [mm]", "15 [mm]"])
    after = meshed(session, "cfmesh")
    kinds = after["checkmesh"]["cell_types"]
    # The pocket is filled with pyramids and tetrahedra on the faces round it
    assert not before["checkmesh"]["cell_types"]["pyramid"] and kinds["pyramid"] > 20, kinds
    assert after["checkmesh"]["mesh_ok"], after["checkmesh"]
    volume = [reply["checkmesh"]["total_volume"] for reply in (before, after)]
    assert volume[1] == pytest.approx(volume[0], rel=1e-6)


def box_with_a_hole(path: Path) -> None:
    """40 x 20 x 20 mm, with a hole of 3 x 3 mm in its lid."""
    x, y, z = 40.0, 20.0, 20.0
    sides = [
        ((0, 0, 0), (0, y, 0), (x, y, 0), (x, 0, 0)),
        ((0, 0, 0), (x, 0, 0), (x, 0, z), (0, 0, z)),
        ((0, y, 0), (0, y, z), (x, y, z), (x, y, 0)),
        ((0, 0, 0), (0, 0, z), (0, y, z), (0, y, 0)),
        ((x, 0, 0), (x, y, 0), (x, y, z), (x, 0, z)),
    ]
    for a, b, c, d in ((0, 0, 18, y), (21, 0, x, y), (18, 0, 21, 8), (18, 11, 21, y)):
        sides.append(((a, b, z), (c, b, z), (c, d, z), (a, d, z)))
    lines = ["solid box"]
    for a4, b4, c4, d4 in sides:
        for corners in ((a4, b4, c4), (a4, c4, d4)):
            lines += ["facet normal 0 0 0", "outer loop"]
            lines += ["vertex {:g} {:g} {:g}".format(*p) for p in corners]
            lines += ["endloop", "endfacet"]
    path.write_text("\n".join([*lines, "endsolid box", ""]))


def test_a_hole_is_filled_where_it_is(session: Any, tmp_path: Path) -> None:
    """Cleaning puts triangles in the hole and nothing else moves: the box is 16 ml exactly. An
    opening wider than the size given stays, and then there is nothing to mesh."""
    from stokes.geometry.store import GeometryStore

    box_with_a_hole(tmp_path / "box.stl")
    session.execute("project.new", name="hole")
    part = session.execute("geometry.import", path=str(tmp_path / "box.stl"))["id"]
    assert GeometryStore.of(session).wait(60.0)
    values = {"domain_part": part, "base_size": "2 [mm]", "surface_step": "clean"}
    values |= {"clean_holes": "5 [mm]", "accept_unassigned": True, "mark_edges": True}
    session.execute("mesh.configure", mesher="cfmesh", values=values)
    found = meshed(session, "cfmesh")
    assert found["checkmesh"]["total_volume"] == pytest.approx(1.6e-5, rel=1e-3)


def test_the_first_layer_is_as_high_as_asked(session: Any) -> None:
    """0.1 mm in a pipe of 10 mm: the grid meshers squeeze it unless told to make room."""
    part, heights = oil_through_a_pipe(session, "30 [mm]"), {}
    for fit in ("squeeze", "exact"):
        found = meshed(session, "cfmesh_tet", domain_part=part, **LAYERS, layer_fit=fit)
        row = next(r for r in session.execute("mesh.quality")["layers"] if r["patch"] == "wall")
        heights[fit] = 1000.0 * float(row["first"])
    print(f"first layer asked 0.1 mm: {heights}, {found['checkmesh']['cells']} cells")
    assert heights["exact"] == pytest.approx(0.1, rel=0.1)
    assert heights["squeeze"] < 0.8 * heights["exact"]


def test_a_hole_is_found_and_wrapped_over(session: Any, tmp_path: Path) -> None:
    from stokes.geometry.store import GeometryStore

    box_with_a_hole(tmp_path / "box.stl")
    session.execute("project.new", name="hole")
    part = session.execute("geometry.import", path=str(tmp_path / "box.stl"))["id"]
    assert GeometryStore.of(session).wait(60.0)
    values = {
        "domain_part": part,
        "base_size": "2 [mm]",
        "surface_step": "wrap",
        "surface_step_size": "1 [mm]",
        "accept_unassigned": True,
    }
    session.execute("mesh.configure", mesher="cfmesh", values={**values, "wrap_gap": "1 [mm]"})
    session.execute("mesh.generate", wait=True, force=True)
    said = str(session.execute("mesh.status"))
    if "opening" not in said and "no " in said and "stokesmesh" in said.lower():
        pytest.skip("this install's StokesMesh does not say where a surface is open")
    assert "an opening 2.69 mm wide at (19.68, 9.589, 19.73) mm" in said, said
    assert "raise wrap_gap" in said

    # Covered in one place only: the wrong one, then round the hole
    size = ["8 [mm]", "20 [mm]", "8 [mm]"]
    away = {
        "wrap_gap": "5 [mm]",
        "wrap_centre": ["5 [mm]", "10 [mm]", "20 [mm]"],
        "wrap_size": size,
    }
    session.execute("mesh.configure", values=away)
    session.execute("mesh.generate", wait=True, force=True)
    assert session.execute("mesh.status")["state"] != "done"
    here = meshed(session, "cfmesh", wrap_centre=["19.5 [mm]", "10 [mm]", "20 [mm]"])
    assert here["checkmesh"]["total_volume"] == pytest.approx(1.6e-5, rel=0.06)

    found = meshed(session, "cfmesh", wrap_size=[0, 0, 0])
    warnings = session.require_project().find(found["result"]).meta["warnings"]
    assert any("wrapping covered it" in w for w in warnings), warnings
    # Wrapping in steps of 1 mm takes about 0.2 mm off each side of the 16 ml
    assert found["checkmesh"]["total_volume"] == pytest.approx(1.6e-5, rel=0.06)
