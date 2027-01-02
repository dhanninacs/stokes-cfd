"""The volume filled from a surface mesh (ADR-0072): the steps, their arguments, what is refused,
and what the agent and the host say. The real meshes are in
`tests/engine/test_mesh_filled_engine.py`.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.mesh.basis import mesh_basis
from stokes.mesh.catalogue import MESHERS as CATALOGUE
from stokes.mesh.catalogue import mesher_needs
from stokes.mesh.controls import controls_of, refuse_unsupported, with_check, with_finish
from stokes.mesh.drivers import driver_for, filled
from stokes.mesh.errors import MeshInvalid
from stokes.mesh.model import SURFACE_MESHERS
from stokes.mesh.service import _refuse_old_tool, _surface_notes
from stokes_agent.engine_env import UTILITIES, _commands_of
from stokes_agent.flags import ARGV_PATTERNS
from stokes_agent.parsers import PARSERS
from tests.test_mesh_cfmesh import snap as cfmesh_snap


def on(**values: Any) -> dict[str, Any]:
    return controls_of({"mesher": "filled", "base_size": 0.005, **values})


def snap(**over: Any) -> Any:
    return cfmesh_snap("filled", **{"controls": on(), **over})


def pinned(argv: list[str]) -> bool:
    """Whether the agent would run it."""
    line = " ".join(argv[1:])
    return any(re.fullmatch(pattern, line) for pattern in ARGV_PATTERNS[argv[0]])


def argv(record: Any, step: str) -> list[str]:
    found = next(s["argv"] for s in with_finish(filled.steps(record), record) if s["name"] == step)
    assert pinned(found), found
    return list(found)


def names(record: Any) -> list[str]:
    return [s["name"] for s in with_finish(filled.steps(record), record)]


def test_it_is_offered_with_what_it_makes_and_needs() -> None:
    spec = {s.id: s.to_json() for s in CATALOGUE}["filled"]
    assert spec["built"] and spec["layers"] and spec["parallel"] == "threads"
    assert spec["output_structures"] == [
        "poly-hexcore",
        "polyhedral",
        "hexcore",
        "tetrahedral",
        "hex-dominant",
    ]
    assert spec["needs"] == ["stokesmesh", "gmsh"] == list(mesher_needs("filled"))
    assert set(mesher_needs("filled")) <= set(UTILITIES)
    assert driver_for("filled") is filled and "filled" in SURFACE_MESHERS


def test_what_makes_the_tetrahedra_is_named_only_when_it_is_chosen() -> None:
    assert "--filler" not in argv(snap(), "fillVolume")
    for way in ("gmsh", "own"):
        assert argv(snap(controls=on(filler=way)), "fillVolume")[-2:] == ["--filler", way]
    layered = snap(controls=on(filler="own", volume_fill="tetrahedra"))
    assert argv(layered, "fillVolume")[-1] == "own"


def test_the_surface_mesh_comes_first_with_each_boundarys_own_size() -> None:
    record = snap()
    assert set(filled.write(record)) == {"system/controlDict", filled.SURFACE_FILE}
    assert names(record) == [
        "checkTools",
        "remeshSurface",
        "checkSurface",
        "fillVolume",
        "checkMesh",
    ]
    text = " ".join(argv(record, "remeshSurface"))
    assert text.endswith(
        "surface-remesh constant/geometry/domain.stl -o constant/geometry/filled.stl "
        "--length 0.005 --angle 30 --growth 0.3 --on walls 0.0025"
    )
    argv(record, "checkSurface")
    curved = on(curvature_angle=15.0, smallest_size=0.001)
    assert "--bend 15 --shortest 0.001" in " ".join(argv(snap(controls=curved), "remeshSurface"))


def test_openings_beside_layers_are_as_fine_as_the_walls() -> None:
    text = " ".join(argv(snap(layer_counts={"walls": 3}), "remeshSurface"))
    assert "--length 0.0025 " in text and "--on" not in text


def test_an_opening_away_from_the_layers_keeps_its_own_size() -> None:
    """A tunnel's ends beside a small ball: 524,000 needless triangles (2027-01-01)."""
    record = snap(layer_counts={"walls": 3})
    text = record.stl_files[filled.SURFACE_FILE]
    i = text.index("solid walls")
    apart = text[:i] + text[i:].replace("vertex 0", "vertex 5").replace("vertex 1", "vertex 6")
    far = snap(layer_counts={"walls": 3}, stl_files={filled.SURFACE_FILE: apart})
    assert " ".join(argv(far, "remeshSurface")).endswith(
        "--length 0.005 --angle 30 --growth 0.3 --on walls 0.0025"
    )


@pytest.mark.parametrize(
    ("fill", "word"),
    [
        ("poly_hexcore", "poly-hexcore"),
        ("polyhedra", "polyhedra"),
        ("hexcore", "hexcore"),
        ("tetrahedra", "tetrahedra"),
    ],
)
def test_the_volume_is_filled_with_what_was_asked_for(fill: str, word: str) -> None:
    record = snap(controls=on(volume_fill=fill, fill_growth=0.5, core_rows=4), cores=6)
    text = " ".join(argv(record, "fillVolume"))
    assert f"--with {word} " in text and "--walls walls " in text and "--cores 6 " in text
    assert "--largest 0.005 --growth 0.5 " in text
    assert ("--rows 4 " in text) == ("hexcore" in fill)
    assert "--layers" not in text
    # A little inside the limits the finished mesh is judged by
    assert text.endswith("--non-orthogonality 61.75 --skewness 3.6")


def test_layers_have_the_first_height_that_was_asked_for() -> None:
    def layered(mode: str, controls: dict[str, Any] | None = None, **settings: Any) -> str:
        given = {"mode": mode, "expansion_ratio": 1.2, **settings}
        made = snap(
            layer_counts={"walls": 3},
            layer_settings=given,
            controls=controls or on(layer_mode=mode),
        )
        return " ".join(argv(made, "fillVolume"))

    assert "--layers 3 --first 0.0001 --ratio 1.2 --l" in layered(
        "first_height", first_layer_height=1e-4
    )
    total = on(layer_mode="total", total_layer_thickness=0.00364)
    assert "--first 0.001 --ratio 1.2 --l" in layered("total", total)
    both = on(layer_mode="first_and_total", total_layer_thickness=0.001)
    assert "--first 0.0001 --ratio 1.2 --thickness 0.001 --l" in layered(
        "first_and_total", both, first_layer_height=1e-4
    )
    aspect = on(layer_mode="aspect_ratio", layer_aspect_ratio=25.0)
    assert "--first 0.0001 --ratio 1.2 --l" in layered("aspect_ratio", aspect)
    # The last layer is a share of the triangles beside it: 0.36 x 2.5 mm, divided by 1.2 twice
    assert "--first 0.000625 --ratio 1.2 --l" in layered("final_ratio", final_ratio=0.36)


def test_walls_may_go_without_layers_but_not_have_different_counts() -> None:
    record = snap(layer_counts={"walls": 3, "lid": 0})
    lid = dataclasses.replace(record.surfaces[-1], name="lid", file="lid.stl", region="lid")
    record = dataclasses.replace(record, surfaces=(*record.surfaces, lid))
    text = " ".join(argv(record, "fillVolume"))
    assert "--walls walls,lid " in text and "--bare lid " in text
    uneven = dataclasses.replace(record, layer_counts={"walls": 3, "lid": 5})
    with pytest.raises(MeshInvalid, match="same number of layers"):
        filled.write(uneven)


def test_a_symmetry_plane_and_a_covered_opening_keep_their_types() -> None:
    record = snap(controls=on(surface_step="wrap", wrap_gap=0.001))
    inlet = dataclasses.replace(record.surfaces[0], patch_type="symmetry")
    record = dataclasses.replace(record, surfaces=(inlet, *record.surfaces[1:]))
    assert names(record)[1:3] == ["wrapSurface", "remeshSurface"]
    text = " ".join(argv(record, "fillVolume"))
    assert "--symmetry inlet " in text and "--cover unassigned " in text
    assert filled.patch_types(record)["inlet"] == "symmetry"


def test_the_preview_is_the_surface_mesh() -> None:
    record = snap(controls=on(stop_after="surface"))
    assert argv(record, "fillVolume")[-1] == "--only-surface"
    for stop in ("sizes", "layers"):
        with pytest.raises(MeshInvalid, match="a preview other than the surface mesh"):
            refuse_unsupported("filled", on(stop_after=stop))


@pytest.mark.parametrize(
    ("values", "word"),
    [
        ({"gap_cells": 3}, "cells across gaps"),
        ({"cell_finish": "all_hex"}, "Fill with has them"),
        ({"mark_edges": True, "shortest_edge": 0.001}, "short sharp edges"),
        ({"layer_fit": "drop"}, "dropping layers"),
        ({"curvature_angle": 15.0, "curvature_source": "exact"}, "exact shape"),
    ],
)
def test_what_it_cannot_honour_is_named(values: dict[str, Any], word: str) -> None:
    with pytest.raises(MeshInvalid, match=word):
        refuse_unsupported("filled", on(**values))


def test_what_it_does_in_any_case_may_be_asked_for() -> None:
    plain = names(snap())
    for values in ({"mark_edges": True}, {"improve_mesh": True}, {"surface_step": "remesh"}):
        refuse_unsupported("filled", on(**values))
        assert names(snap(controls=on(**values))) == plain
    assert names(snap(controls=on(surface_step="pinch")))[1] == "pinchSurface"


def test_refinements_reach_the_surface_mesh_and_the_fill() -> None:
    places = (
        {"shape": "box", "min": (-0.01, 0.0, 0.0), "max": (0.01, 0.02, 0.02), "size": 0.002},
        {"shape": "sphere", "centre": (0.0, 0.0, -0.5), "radius": 0.01, "size": 0.001},
        {"shape": "cylinder", "point1": (0, 0, 0), "point2": (0, 0, 1), "radius": 0, "size": 0.001},
        {"shape": "near", "surface": "walls", "distance": 0.003, "size": 0.002},
        {"shape": "sphere", "centre": (0.0, 0.0, 0.0), "radius": 0.01, "size": 0.005},  # the base
    )
    record = snap(refinement_regions=places)
    filled.write(record)
    words = [
        *("--finer", "box:-0.01,0,0,0.01,0.02,0.02", "0.002"),
        *("--finer", "ball:0,0,-0.5,0.01", "0.001"),
        *("--finer", "cylinder:0,0,0,0,0,1,0.0005", "0.001"),
        *("--finer", "near:walls,0.003", "0.002"),
    ]
    for step in ("remeshSurface", "fillVolume"):
        said = argv(record, step)
        first = said.index("--finer")
        assert said[first : first + len(words)] == words
        assert said.count("--finer") == 4 and "--growth" in said
    bent = [*argv(record, "fillVolume")]
    bent[bent.index("--finer") + 1] = "near:../walls,0.003"
    assert not pinned(bent)


def test_squares_have_one_size_so_no_place_is_refined() -> None:
    record = snap(controls=on(volume_fill="hexahedra"), refinement_regions=({"shape": "box"},))
    with pytest.raises(MeshInvalid, match="cannot be refined in one place"):
        filled.write(record)


def test_the_fill_is_part_of_what_makes_a_mesh_the_same() -> None:
    def basis(**values: Any) -> str:
        return mesh_basis(snap(controls=on(**values)), filled.DRIVER_VERSION, "org-14")

    assert basis() == basis()
    assert len({basis(), basis(volume_fill="hexcore"), basis(fill_growth=0.5)}) == 3


def test_the_estimate_knows_the_fill_and_the_layers() -> None:
    from stokes.mesh.estimate import cell_factor, estimate

    def factor(fill: str, layers: int) -> float:
        return cell_factor(snap(controls=on(volume_fill=fill), layer_counts={"walls": layers}))

    assert factor("poly_hexcore", 0) == 0.37 and factor("poly_hexcore", 3) == 0.76
    assert factor("tetrahedra", 0) > 4 * factor("polyhedra", 0)
    low, high = (estimate(snap(layer_counts={"walls": n}))["low"] for n in (0, 3))
    assert 1.9 < high / low < 2.2


def test_the_agent_takes_nothing_else() -> None:
    good = argv(snap(layer_counts={"walls": 3}), "fillVolume")
    at = good.index("--surface") + 1
    for bad in (
        [*good, "--gmsh", "/tmp/x"],
        [*good[:at], "../../other.stl", *good[at + 1 :]],
        [*good[:2], "/tmp", *good[3:]],
        [*good, "-o", "/tmp/x"],
        ["stokesmesh", "surface-check", "constant/geometry/filled.stl", "--json", "x"],
    ):
        assert not pinned(bad), bad


def test_the_look_at_the_surface_mesh_becomes_a_warning() -> None:
    parser = PARSERS["surfaceCheck"]()
    line = (
        '{"triangles": 1200, "closed": true, "folds": 0, "smallest_angle": 4.52, '
        '"under_ten_degrees": 3, "crossings_at": [], "worst_at": [0, 0, 1]}'
    )
    assert parser.feed(["", "{broken", "[1]", line]) == []
    report = parser.report()
    assert report == {
        "triangles": 1200.0,
        "folds": 0.0,
        "smallest_angle": 4.52,
        "under_ten_degrees": 3.0,
    }
    (note,) = _surface_notes({"reports": {"checkSurface": report}})
    assert note.startswith("3 triangles") and "4.5" in note and "pinch" in note
    assert _surface_notes({"reports": {"checkSurface": {**report, "under_ten_degrees": 0.0}}}) == []
    assert _surface_notes({}) == []


def test_a_host_with_an_older_tool_is_told_before_anything_starts() -> None:
    def record(**install: Any) -> dict[str, Any]:
        return {"default_install_id": "a", "installs": [{"id": "a", **install}]}

    _refuse_old_tool("filled", record(mesh_fill=True))
    _refuse_old_tool("cfmesh", record())
    for said in ({}, {"mesh_fill": False}):
        with pytest.raises(MeshInvalid, match=r"win\.23 and later"):
            _refuse_old_tool("filled", record(**said))
        with pytest.raises(MeshInvalid, match=r"win\.23 and later"):
            _refuse_old_tool("filled", record(**said), several=True)
    with pytest.raises(MeshInvalid, match="one body at a time"):
        _refuse_old_tool("filled", record(mesh_fill=True), several=True)
    _refuse_old_tool("filled", record(mesh_fill=True, mesh_fill_bodies=True), several=True)


def test_the_tools_commands_are_read_off_its_own_help(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    page = b"stokesmesh: ...\n  fill        <case> --surface a.stl\n              [--walls a]\n"
    page += b"  check       [--cores n]\n"
    page += b"  surface-remesh  a.stl -o b.stl\nLooking\n"
    done = subprocess.CompletedProcess([], 0, stdout=page, stderr=b"")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: done)
    found = _commands_of("tool", 1, ())
    assert {name for name in found if name[0] != "-"} == {"fill", "check", "surface-remesh"}
    # And the options, for what an older release of the same command cannot do yet
    assert {name for name in found if name[0] == "-"} == {"--surface", "--walls", "--cores"}


def test_the_settings_reach_the_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from stokes.geometry.store import GeometryStore
    from stokes.mesh.model import SETTINGS_PATH
    from stokes.mesh.snapshot import snapshot_for
    from tests.test_project_save_as_portability import box, write_brep

    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    source = write_brep(box(10.0, 20.0, 30.0), tmp_path / "part.brep")
    session = Session()
    session.execute("project.new", name="demo")
    part = str(session.execute("geometry.import", path=str(source), units="mm")["id"])
    assert GeometryStore.of(session).wait(part, timeout=180), "the import did not finish"
    values = {"domain": "part", "domain_part": part, "volume_fill": "hexcore", "cores": 2}
    session.execute("mesh.configure", mesher="filled", values=values)
    settings = session.require_project().find(SETTINGS_PATH)
    assert settings is not None
    record = snapshot_for(session, settings)
    assert record.mesher == "filled" and record.controls["fill"]["with"] == "hexcore"
    for name in ("remeshSurface", "checkSurface", "fillVolume"):
        argv(record, name)
    session.execute("mesh.configure", values={"separate_bodies": True})
    settings = session.require_project().find(SETTINGS_PATH)
    assert settings is not None
    with pytest.raises(MeshInvalid, match="switch shared_faces on instead"):
        snapshot_for(session, settings)
    session.execute("mesh.configure", values={"shared_faces": True})
    settings = session.require_project().find(SETTINGS_PATH)
    assert settings is not None
    assert not snapshot_for(session, settings).apart, "one body has nothing to share"


def bodies(**over: Any) -> Any:
    """Water with layers in a block of metal; both have a boundary called walls."""
    from stokes.mesh.drivers.snappy import Surface, Zone

    def part(shared: str, size: float, layers: dict[str, int]) -> Any:
        one = snap(layer_counts=layers)
        wall = Surface(name=shared, file="", region=shared, patch_type="wall", level_min=0,
                       level_max=0, requested=size)  # fmt: skip
        return dataclasses.replace(one, surfaces=(*one.surfaces, wall))

    zones = tuple(
        Zone(name=n, kind=k, part=n, file="", level_min=0, level_max=0, inside_point=(0, 0, 0))
        for n, k in (("water", "fluid"), ("metal", "solid"))
    )
    flow = part("water_to_metal", 0.001, {"walls": 3, "water_to_metal": 3})
    block = part("metal_to_water", 0.002, {})
    values = {"zones": zones, "apart": (flow, block), "shared_faces": True, "stl_files": {}}
    return snap(**{**values, **over})


def test_hexahedra_stand_on_squares_of_one_size() -> None:
    even = tuple(dataclasses.replace(s, requested=0.002) for s in snap().surfaces)
    record = snap(controls=on(volume_fill="hexahedra"), surfaces=even)
    filled.write(record)
    said = argv(record, "remeshSurface")
    assert said[-1] == "--quads" and "--on" not in said
    assert "--with hexahedra" in " ".join(argv(record, "fillVolume"))
    uneven = (dataclasses.replace(even[0], requested=0.001), *even[1:])
    with pytest.raises(MeshInvalid, match="give every boundary the same"):
        filled.write(dataclasses.replace(record, surfaces=uneven))
    with pytest.raises(MeshInvalid, match="follow the curvature"):
        bent = on(volume_fill="hexahedra", curvature_angle=15)
        filled.write(dataclasses.replace(record, controls=bent))
    with pytest.raises(MeshInvalid, match="share their faces"):
        filled.write(bodies(controls=on(volume_fill="hexahedra")))


def test_several_bodies_are_filled_together() -> None:
    record = bodies()
    assert set(filled.write(record)) == {
        "system/controlDict",
        "constant/geometry/body_water.stl",
        "constant/geometry/body_metal.stl",
    }
    assert names(record) == ["checkTools", "splitMeshRegions", "checkMesh"]
    said = argv(record, "splitMeshRegions")
    assert said[1:5] == ["fill-bodies", ".", "--regions", "water,metal"]
    text = " ".join(said)
    assert "--on water/water_to_metal 0.001" in text
    walls = said[said.index("--walls") + 1].split(",")
    assert {"water/walls", "metal/walls", "metal/metal_to_water"} <= set(walls)
    bare = said[said.index("--bare") + 1].split(",")
    assert set(bare) == {"metal/walls", "metal/metal_to_water"}, "a solid has no layers"
    checked = next(s for s in with_check(filled.steps(record), 4) if s["name"] == "check")
    assert checked["argv"][-1] == "--regions-apart" and pinned(checked["argv"])
    assert "--regions-apart" not in str(with_check(filled.steps(snap()), 4))
    preview = argv(bodies(controls=on(stop_after="surface")), "splitMeshRegions")
    assert "--only-surface" in preview and "--with" not in preview


def test_several_bodies_have_one_layer_count_and_no_surface_repair() -> None:
    record = bodies()
    flow, block = record.apart
    block = dataclasses.replace(block, layer_counts={"walls": 5})
    with pytest.raises(MeshInvalid, match="same number of layers"):
        filled.write(dataclasses.replace(record, apart=(flow, block)))
    with pytest.raises(MeshInvalid, match="repair the bodies"):
        filled.write(bodies(controls=on(surface_step="pinch", surface_step_size=0.001)))
