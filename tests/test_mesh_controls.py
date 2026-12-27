"""The finer mesh settings (ADR-0070): what is written, what is refused, and that nothing changes
while none is on. The meshes themselves are in `tests/engine/test_mesh_controls_engine.py`."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.mesh.basis import mesh_basis
from stokes.mesh.controls import controls_of, programs_for, refuse_unsupported, with_finish
from stokes.mesh.drivers import cfmesh, snappy
from stokes.mesh.errors import MeshInvalid
from stokes_agent.flags import ARGV_PATTERNS
from tests.test_mesh_cfmesh import snap


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    return tmp_path


DEFAULTS = {"base_size": 0.005, "layer_mode": "final_ratio", "size_rows": 1, "core_rows": 3}


def on(**values: Any) -> dict[str, Any]:
    return controls_of({**DEFAULTS, **values})


def dictionary(mesher: str = "cfmesh", *, controls: dict[str, Any], **over: Any) -> str:
    text = cfmesh.write(snap(mesher, controls=controls, **over))["system/meshDict"]
    return " ".join(text.split())


def _pinned(argv: list[str]) -> bool:
    import re

    line = " ".join(argv[1:])
    return any(re.fullmatch(pattern, line) for pattern in ARGV_PATTERNS[argv[0]])


def names(steps: list[dict[str, Any]]) -> list[str]:
    return [str(step["name"]) for step in steps]


# ------------------------------------------------------------------------------------ nothing on


def test_nothing_is_recorded_while_nothing_is_on() -> None:
    assert controls_of(dict(DEFAULTS)) == {}
    # The limits on the automatic sizes mean nothing without a rule.
    assert on(largest_gap=0.01, sticky_gap=1e-5, smallest_size=0.001, size_rows=3) == {}
    assert on(outer_ratio=1.5, wrap_gap=0.01, layer_aspect_ratio=20.0) == {}


def test_a_project_without_them_keeps_its_basis_and_steps() -> None:
    plain = snap()
    steps = cfmesh.steps(plain)
    assert with_finish(steps, plain) == steps
    assert names(steps) == ["cartesianMesh", "checkMesh"]
    changed = snap(controls=on(curvature_angle=15.0))
    assert mesh_basis(plain, "d", "e") == mesh_basis(snap(controls={}), "d", "e")
    assert mesh_basis(plain, "d", "e") != mesh_basis(changed, "d", "e")


# ------------------------------------------------------------------------------ what is written


def test_the_automatic_sizes_are_written_in_the_meshers_words() -> None:
    text = dictionary(controls=on(curvature_angle=12.0, gap_cells=4, largest_gap=0.02, size_rows=2))
    want = (
        "automaticSizing { minCellSize 0.0003125; curvatureAngle 12; cellsAcrossGaps 4; "
        "largestGap 0.02; cellsBetweenLevels 2; }"
    )
    assert want in text


def test_curvature_from_the_exact_shape_is_written_as_sizes_at_points() -> None:
    exact = on(curvature_angle=12.0, curvature_source="exact")
    assert exact["curvature_source"] == "exact"
    text = dictionary(controls={**exact, "sizes_from": "exact"})
    assert 'sizesFrom "constant/geometry/sizes.txt";' in text and "curvatureAngle" not in text
    # It says where the rule reads from, so without the rule it says nothing
    assert on(curvature_source="exact") == {}
    assert "curvature_source" not in on(gap_cells=3, curvature_source="exact")


def test_sizes_from_two_sources_go_in_one_file() -> None:
    import numpy as np

    from stokes.mesh.edge_sizes import joined_sizes, sizes_text

    first, second = np.array([[0.0, 0.0, 0.0, 1.0]]), np.array([[1.0, 2.0, 3.0, 0.5]])
    assert joined_sizes("", first) == sizes_text([first])
    assert joined_sizes(sizes_text([first]), second) == sizes_text([first, second])
    assert joined_sizes(sizes_text([first]), np.zeros((0, 4))) == sizes_text([first])
    assert joined_sizes("", np.zeros((0, 4))).startswith("0\n(")


def test_a_structured_mesh_is_one_step_of_the_tool() -> None:
    from stokes.mesh.inner_zones import InnerZone

    zone = InnerZone("in_filter", "n_1", "", "in_filter.stl", 0, 0, "inside", (0.0, 0.0, 0.0), "x")
    controls = on(mesher="structured", along_size=0.02)
    record = snap("structured", controls=controls, layer_counts={"walls": 3}, inner_zones=(zone,))
    assert "system/meshDict" not in cfmesh.write(record)
    run = with_finish(cfmesh.steps(record), record)
    assert names(run) == ["checkTools", "structuredMesh", "checkMesh"]
    argv = run[1]["argv"]
    assert _pinned(argv), argv
    text = " ".join(argv)
    # Three layers growing by 1.2 to the base size of 5 mm
    assert "--first 0.002893519 --ratio 1.2 --along 0.02" in text
    assert "--zones in_filter=constant/geometry/in_filter.stl" in text and "--walls " in text
    height = {"mode": "first_height", "first_layer_height": 1e-4, "expansion_ratio": 1.2}
    exact = snap("structured", controls=controls, layer_counts={"walls": 3}, layer_settings=height)
    assert "--first 0.0001 " in " ".join(cfmesh.steps(exact)[0]["argv"])
    bare = snap("structured", controls=controls, layer_counts={})
    assert "--first" not in cfmesh.steps(bare)[0]["argv"]
    assert not _pinned([*argv[:-1], "1; rm"])
    for values in ({"curvature_angle": 15.0}, {"mark_edges": True}, {"cell_finish": "all_hex"}):
        with pytest.raises(MeshInvalid, match="one regular grid"):
            refuse_unsupported("structured", on(mesher="structured", **values))


def test_edges_that_are_no_corners_are_left_out() -> None:
    assert on(shortest_edge=0.004) == {}  # no edges are marked, so there is none to leave out
    marked = on(mark_edges=True, shortest_edge=0.004)
    record = snap(controls={**marked, "smooth_walls": ["cast", "walls"]})
    argv = next(s["argv"] for s in cfmesh.steps(record) if s["name"] == "markEdges")
    assert argv[-6:] == ["-angle", "30", "-smooth", "cast,walls", "-shortest", "0.004"]
    assert _pinned(argv)
    assert not _pinned([*argv[:-4], "-smooth", "a,../b"])


def test_a_finer_surface_is_another_mesh() -> None:
    plain, finer = snap(), snap(surface_detail={"n_1": "fine"})
    assert mesh_basis(plain, "d", "e") == mesh_basis(snap(surface_detail={}), "d", "e")
    assert mesh_basis(plain, "d", "e") != mesh_basis(finer, "d", "e")


def test_the_smallest_size_must_be_below_the_base_size() -> None:
    with pytest.raises(MeshInvalid, match="smallest size"):
        on(gap_cells=4, smallest_size=0.005)


@pytest.mark.parametrize(
    ("values", "settings", "want"),
    [
        (
            {"layer_mode": "total", "total_layer_thickness": 0.002},
            {"mode": "total"},
            "nLayers 4; thicknessRatio 1.2; totalThickness 0.002; allowDiscontinuity 0;",
        ),
        (
            {"layer_mode": "first_and_total", "total_layer_thickness": 0.002},
            {"mode": "first_and_total", "first_layer_height": 0.0001},
            "firstLayerThickness 0.0001; totalThickness 0.002;",
        ),
        (
            {"layer_mode": "aspect_ratio", "layer_aspect_ratio": 40.0},
            {"mode": "aspect_ratio"},
            "firstLayerAspectRatio 40;",
        ),
        (
            {"layer_mode": "first_height", "layer_fit": "drop", "max_layer_step": 1},
            {"mode": "first_height", "first_layer_height": 0.0001},
            "firstLayerThickness 0.0001; keepFirstLayerThickness yes; maxLayerStep 1;",
        ),
        ({"outer_layers": 2}, {}, "nOuterLayers 2; outerThicknessRatio automatic;"),
        (
            {"outer_layers": 2, "outer_ratio": 1.6, "layer_exit_angle": 50.0},
            {},
            "nOuterLayers 2; outerThicknessRatio 1.6; layerExitAngle 50;",
        ),
    ],
)
def test_the_layer_settings_are_written(
    values: dict[str, Any], settings: dict[str, Any], want: str
) -> None:
    text = dictionary(
        controls=on(**values),
        layer_counts={"walls": 4},
        layer_settings={"mode": "final_ratio", "expansion_ratio": 1.2, **settings},
    )
    assert want in text
    assert "maxFirstLayerThickness" not in text


def test_a_first_height_alone_is_written_as_it_was() -> None:
    settings = {"mode": "first_height", "expansion_ratio": 1.2, "first_layer_height": 0.0001}
    text = dictionary(controls={}, layer_counts={"walls": 4}, layer_settings=settings)
    assert "maxFirstLayerThickness 0.0001;" in text


def test_a_layer_mode_without_its_number_is_refused() -> None:
    for mode, code in (("total", "mesh.no_total_thickness"), ("aspect_ratio", "mesh.no_aspect")):
        with pytest.raises(MeshInvalid) as caught:
            dictionary(
                controls=on(layer_mode=mode),
                layer_counts={"walls": 4},
                layer_settings={"mode": mode, "expansion_ratio": 1.2},
            )
        assert str(caught.value.details["code"]).startswith(code)


def test_snappy_takes_a_total_thickness_in_its_own_words() -> None:
    base = snap(
        "snappy",
        layer_counts={"walls": 3},
        layer_settings={"mode": "total", "expansion_ratio": 1.2, "min_thickness_ratio": 0.1},
        controls=on(layer_mode="total", total_layer_thickness=0.00364),
    )
    block = {e.key: e.value for e in snappy._add_layers_controls(base, True).items}  # type: ignore[union-attr]
    assert "firstLayerThickness" not in block and "expansionRatio" in block
    assert str(block["thickness"].text) == "0.00364"  # type: ignore[union-attr]
    # A tenth of the first layer, which is 1 mm of 1 + 1.2 + 1.44
    assert float(block["minThickness"].text) == pytest.approx(1e-4)  # type: ignore[union-attr]


# ------------------------------------------------------------------------------------ the steps


def test_the_surface_is_prepared_before_and_the_mesh_finished_after() -> None:
    controls = on(
        surface_step="wrap",
        wrap_gap=0.002,
        mark_edges=True,
        cell_finish="hex_core",
        improve_mesh=True,
    )
    record = snap(
        controls=controls,
        inside_point=(0.05, -0.01, 0.2),
        max_non_ortho=70.0,
        max_skewness=4.0,
        layer_counts={"walls": 3},
    )
    steps = with_finish(cfmesh.steps(record), record)
    assert names(steps) == [
        "checkTools",
        "wrapSurface",
        "markEdges",
        "cartesianMesh",
        "convertCells",
        "improveMesh",
        "checkMesh",
    ]
    wrap = steps[1]["argv"]
    assert wrap[-1] == "0.05,-0.01,0.2" and wrap[wrap.index("--size") + 1] == "0.0025"
    convert = steps[4]["argv"]
    assert convert[convert.index("--walls") + 1] == "inlet,outlet,walls"
    assert convert[convert.index("--layers") + 1] == "3"
    text = dictionary(controls=controls)
    assert 'surfaceFile "constant/geometry/domain.fms";' in text
    assert "cover { newName unassigned; type wall; }" in text


def test_a_swept_mesh_is_drawn_in_the_plane_and_carried_through() -> None:
    controls = on(mesher="swept", sweep_layers=40, sweep_ratio=1.2)
    record = snap("swept", controls=controls)
    steps = with_finish(cfmesh.steps(record), record)
    assert names(steps) == [
        "checkTools",
        "sweepPrepare",
        "markEdges",
        "cartesian2DMesh",
        "sweepFinish",
        "checkMesh",
    ]
    assert _pinned(steps[2]["argv"]) and steps[2]["argv"][2].endswith("ribbon.fms")
    finish = " ".join(steps[4]["argv"])
    assert "--layers 40 --ratio 1.2 --both-ends --walls walls" in finish
    assert "ribbon.fms" in dictionary("swept", controls=controls)
    even = on(mesher="swept", sweep_thin=True)
    argv = [s["argv"] for s in cfmesh.steps(snap("swept", controls=even))]
    assert argv[0][-1] == "--thin" and "--size" in argv[3]
    with pytest.raises(MeshInvalid, match="exact outline"):
        refuse_unsupported("swept", on(mesher="swept", surface_step="wrap"))
    assert "sweep" not in on(mesher="cfmesh", sweep_layers=40)


def test_a_swept_mesh_in_2d_is_one_layer_between_empty_sides() -> None:
    controls = on(mesher="swept", two_d="planar", plane="xz", sweep_layers=40)
    assert controls["sweep"] == {"layers": 1, "ratio": 1.0, "thin": False, "flat": "y"}
    steps = cfmesh.steps(snap("swept", controls=controls))
    prepare, finish = " ".join(steps[0]["argv"]), " ".join(steps[3]["argv"])
    assert prepare.endswith("--direction 0,1,0")
    assert "--layers 1 " in finish and finish.endswith("--flat frontAndBack")
    assert all(_pinned(s["argv"]) for s in steps if s["argv"][0] in ARGV_PATTERNS)

    from stokes.mesh.two_d import across, swept_two_d

    two = swept_two_d({"two_d": "planar", "plane": "xz"}, "swept")
    assert two is not None and across(two, (0, 1, 2, 3, 1.5, 4))["thickness"] == 0.5
    assert swept_two_d({"two_d": "off"}, "cfmesh") is None
    for own, mesher, why in (
        ({"two_d": "planar"}, "cfmesh", "only the swept one"),
        ({"two_d": "axisymmetric"}, "swept", "blockMesh only"),
        ({"two_d": "planar", "thickness": 0.01}, "swept", "as thick as its body"),
    ):
        with pytest.raises(MeshInvalid, match=why):
            swept_two_d(own, mesher)


def test_every_step_is_one_the_agent_allows_and_nothing_else_is() -> None:
    import re

    def allowed(argv: list[str]) -> bool:
        patterns = ARGV_PATTERNS[argv[0]]
        return any(re.fullmatch(p, " ".join(argv[1:])) for p in patterns)

    for step in ("wrap", "remesh"):
        for finish in ("standard_shapes", "hex_core", "tetrahedra", "all_hex"):
            controls = on(surface_step=step, mark_edges=True, cell_finish=finish, improve_mesh=True)
            record = snap(controls=controls, inside_point=(1e-7, 0.0, 12.5))
            for made in with_finish(cfmesh.steps(record), record):
                if made["argv"][0] in ARGV_PATTERNS:
                    assert allowed(made["argv"]), made["argv"]
    for thin, layers in ((True, 0), (False, 12)):
        controls = on(mesher="swept", sweep_thin=thin, sweep_layers=layers)
        for made in cfmesh.steps(snap("swept", controls=controls)):
            if made["argv"][0] in ARGV_PATTERNS:
                assert allowed(made["argv"]), made["argv"]
    for argv in (
        ["stokesmesh", "improve", "../other", "--non-orthogonality", "65", "--skewness", "3"],
        ["stokesmesh", "export", ".", "--cgns", "/tmp/x"],
        ["stokesmesh", "convert", ".", "--all-hex", "-o", "/tmp/x"],
        ["stokesmesh", "convert", ".", "--hex-core", "--walls", "a,../b", "--rows", "3"],
        ["surfaceFeatureEdges", "constant/geometry/domain.stl", "/tmp/x.fms", "-angle", "30"],
    ):
        assert not allowed(argv), argv


def test_a_host_needs_the_tool_for_what_only_stokesmesh_reads() -> None:
    assert programs_for("cfmesh", {}) == ()
    assert programs_for("cfmesh", on(curvature_angle=10.0)) == ("stokesmesh",)
    assert programs_for("snappy", on(improve_mesh=True)) == ("stokesmesh",)
    # snappyHexMesh has always had a total thickness.
    total = on(layer_mode="total", total_layer_thickness=0.001)
    assert programs_for("snappy", total) == ()
    assert programs_for("cfmesh", on(mark_edges=True)) == ("stokesmesh", "surfaceFeatureEdges")


# ------------------------------------------------------------------------------------- refusals


@pytest.mark.parametrize(
    ("mesher", "values"),
    [
        ("snappy", {"curvature_angle": 10.0}),
        ("snappy", {"layer_mode": "aspect_ratio", "layer_aspect_ratio": 20.0}),
        ("gmsh", {"layer_mode": "total", "total_layer_thickness": 0.001}),
        ("blockmesh", {"surface_step": "wrap"}),
        ("polyhex", {"mark_edges": True}),
    ],
)
def test_a_mesher_without_the_setting_says_so(mesher: str, values: dict[str, Any]) -> None:
    with pytest.raises(MeshInvalid) as caught:
        refuse_unsupported(mesher, on(**values))
    assert caught.value.details["code"] == "mesh.control_unsupported"


def test_a_2d_mesh_keeps_its_cells() -> None:
    refuse_unsupported("snappy", on(improve_mesh=True), two_d=True)
    with pytest.raises(MeshInvalid):
        refuse_unsupported("snappy", on(cell_finish="tetrahedra"), two_d=True)


def test_values_from_a_project_file_are_checked_again() -> None:
    for values in ({"curvature_angle": 1e9}, {"gap_cells": -1}, {"cell_finish": "x; #calc"}):
        with pytest.raises(MeshInvalid):
            on(**values)


# ---------------------------------------------------------------------------------- the commands


def test_the_settings_are_set_and_replayed_through_the_api(home: Path) -> None:
    from stokes.geometry.store import GeometryStore
    from tests.test_project_save_as_portability import box, write_brep

    source = write_brep(box(10.0, 20.0, 30.0), home / "part.brep")
    session = Session()
    session.execute("project.new", name="demo")
    part = str(session.execute("geometry.import", path=str(source), units="mm")["id"])
    assert GeometryStore.of(session).wait(part, timeout=180), "the import did not finish"
    values = {
        "domain_part": part,
        "gap_cells": 4,
        "smallest_size": "0.2 [mm]",
        "layer_fit": "drop",
        "improve_mesh": True,
    }
    session.execute("mesh.configure", mesher="cfmesh", values=values)
    settings = session.require_project().find("/mesh/settings")
    from stokes.mesh.snapshot import snapshot_for

    assert settings is not None
    record = snapshot_for(session, settings)
    assert record.controls["gap_cells"] == 4
    assert record.controls["smallest_size"] == pytest.approx(0.0002)
    assert record.controls["layer_fit"] == "drop"
    session.execute("mesh.configure", mesher="snappy")
    codes = [f["code"] for f in session.execute("mesh.precheck")["findings"]]
    assert "mesh.control_unsupported" in codes


# --------------------------------------------------------------------------- one wall on its own


def test_a_surface_is_cleaned_by_size_before_it_is_meshed() -> None:
    controls = on(surface_step="clean", clean_holes=0.002)
    record = snap("cfmesh", controls=controls)
    step = next(s for s in cfmesh.steps(record) if s["name"] == "cleanSurface")
    surface = "constant/geometry/domain.stl"
    assert step["argv"][1:5] == ["surface-clean", surface, "-o", surface]
    assert step["argv"][5] == "--merge" and step["argv"][7:] == ["--holes", "0.002"]
    assert _pinned(step["argv"])
    # Its sizes mean nothing with another step
    assert "clean_holes" not in on(surface_step="wrap", clean_holes=0.002)


def test_an_exact_first_layer_needs_a_first_height() -> None:
    def written(settings: dict[str, Any], **walls: Any) -> str:
        controls = {**on(layer_fit="exact"), **walls}
        return dictionary(controls=controls, layer_counts={"walls": 5}, layer_settings=settings)

    by_growth = {"mode": "final_ratio", "expansion_ratio": 1.2}
    text = written({**by_growth, "mode": "first_height", "first_layer_height": 0.0001})
    assert "firstLayerThickness 0.0001; exactFirstLayerThickness yes;" in text
    assert "keepFirstLayerThickness" not in text
    with pytest.raises(MeshInvalid, match="needs a first height"):
        written(by_growth)
    # A wall with only a total height of its own is left as it is
    assert "exactFirst" not in written(by_growth, wall_layers={"walls": {"total": 0.002}})


def test_a_wall_sets_its_own_heights() -> None:
    """Only the wall that sets them gets them, and they stand instead of the mesh's."""
    controls = on(layer_mode="total", total_layer_thickness=0.002)
    text = dictionary(
        controls={**controls, "wall_layers": {"walls": {"first": 0.0002, "ratio": 1.4}}},
        layer_counts={"walls": 4, "unassigned": 3},
    )
    walls = text[text.index("walls {", text.index("patchBoundaryLayers")) :].split("}")[0]
    rest = text[text.index("unassigned {", text.index("patchBoundaryLayers")) :].split("}")[0]
    assert "nLayers 4; thicknessRatio 1.4; firstLayerThickness 0.0002;" in walls
    assert "totalThickness" not in walls
    assert "nLayers 3;" in rest and "totalThickness 0.002;" in rest
    assert "firstLayerThickness" not in rest


def test_snappy_refuses_a_walls_own_heights_by_name() -> None:
    with pytest.raises(MeshInvalid, match="a wall's own layer heights"):
        refuse_unsupported("snappy", {"wall_layers": {"walls": {"first": 1e-4}}})


# ------------------------------------------------------------------------ bodies one at a time


def test_each_body_has_its_own_dictionary_surface_and_steps() -> None:
    from stokes.mesh.drivers.cfmesh import SURFACE_FILE
    from stokes.mesh.drivers.snappy import Zone

    flow = snap("cfmesh", controls={"mark_edges": True})
    solid = snap("cfmesh_tet", controls={"improve_mesh": True}, layer_counts={})
    zones = tuple(
        Zone(name=n, kind=k, part=n, file="", level_min=0, level_max=0, inside_point=(0, 0, 0))
        for n, k in (("water", "fluid"), ("metal", "solid"))
    )
    both = snap("cfmesh", zones=zones, apart=(flow, solid), stl_files={})
    files = cfmesh.write(both)
    assert files["constant/geometry/body_water.stl"] == flow.stl_files[SURFACE_FILE]
    assert {"system/water/meshDict", "system/metal/meshDict"} <= set(files)
    assert "system/meshDict" not in files, "region-start puts one body's in place"
    assert "domain.fms" in files["system/water/meshDict"]
    assert "domain.stl" in files["system/metal/meshDict"]

    steps = with_finish(cfmesh.steps(both), both)
    assert names(steps) == [
        "checkTools",
        "start",
        "markEdges",
        "cartesianMesh",
        "store",
        "start2",
        "tetMesh",
        "improveMesh",
        "store2",
        "splitMeshRegions",
        "checkMesh",
    ]
    assert steps[9]["argv"][1:] == ["couple", ".", "--regions", "water,metal"]
    for step in steps:
        if step["argv"][0] in ARGV_PATTERNS:
            assert _pinned(step["argv"]), step["argv"]
    assert mesh_basis(both, "d", "e") != mesh_basis(snap("cfmesh"), "d", "e")


def test_tiny_details_are_pinched_out_before_the_edges_are_marked() -> None:
    controls = on(surface_step="pinch", mark_edges=True, base_size=0.002)
    assert controls["surface_step_size"] == pytest.approx(0.0002), "a tenth of the base size"
    record = snap(controls=controls)
    steps = with_finish(cfmesh.steps(record), record)
    assert names(steps)[1:3] == ["pinchSurface", "markEdges"]
    assert all(_pinned(s["argv"]) for s in steps if s["argv"][0] in ARGV_PATTERNS)


def test_the_fitting_is_written_only_as_far_as_it_is_set() -> None:
    text = dictionary(controls=on(fit_passes=4, fit_move=0.25))
    assert "surfaceFitting { passes 4; largestMove 0.25; }" in text
    assert "surfaceFitting" not in dictionary(controls=on(improve_mesh=True))
    with pytest.raises(MeshInvalid, match="fitted to the surface"):
        refuse_unsupported("snappy", on(fit_smoothing=8))


def test_a_boundary_can_keep_its_cells_from_the_automatic_sizes() -> None:
    controls = {**on(curvature_angle=10.0, base_size=0.01), "fixed_sizes": ["walls"]}
    text = dictionary(controls=controls)
    assert "curvatureAngle 10; " in text and "patches { walls { fixedSize yes; } }" in text


def test_cells_are_lined_up_with_a_boundary_and_the_mesh_turned_back() -> None:
    record = snap(controls={**on(mark_edges=True, strict_features=True), "align_with": "walls"})
    steps = with_finish(cfmesh.steps(record), record)
    assert names(steps) == [
        "checkTools",
        "alignSurface",
        "markEdges",
        "cartesianMesh",
        "alignBack",
        "fitCheck",
        "checkMesh",
    ]
    assert all(_pinned(s["argv"]) for s in steps if s["argv"][0] in ARGV_PATTERNS)
    assert steps[5]["argv"][4].endswith("domain.stl"), "compared with the part where it is"
    plain = {"align_with": "walls"}
    assert 'surfaceFile "constant/geometry/aligned.stl";' in dictionary(controls=plain)
    with pytest.raises(MeshInvalid, match="hex-dominant mesher only"):
        refuse_unsupported("cfmesh_tet", plain)


def test_bodies_are_meshed_at_the_same_time_when_their_steps_allow() -> None:
    from stokes.mesh.drivers.snappy import Zone

    def zone(name: str, kind: str) -> Zone:
        return Zone(name, kind, name, "", level_min=0, level_max=0, inside_point=(0, 0, 0))

    alike = {"mark_edges": True, "improve_mesh": True}
    flow, solid = (snap(m, controls=alike, layer_counts={}) for m in ("cfmesh", "cfmesh_tet"))
    zones = (zone("water", "fluid"), zone("metal", "solid"))
    both = snap("cfmesh", zones=zones, apart=(flow, solid), stl_files={}, cores=4)
    steps = with_finish(cfmesh.steps(both), both)
    assert names(steps) == ["checkTools", "meshBodies", "splitMeshRegions", "checkMesh"]
    argv = steps[1]["argv"]
    assert _pinned(argv), argv
    assert argv[2:9] == [".", "--body", "water", "cartesianMesh", "--body", "metal", "tetMesh"]
    assert argv[9:13] == ["--cores", "4", "--mark", "30"] and argv[13] == "--improve"

    def in_turn(**changes: Any) -> bool:
        changed = dataclasses.replace(both, **changes)
        return "meshBodies" not in names(cfmesh.steps(changed))

    assert in_turn(cores=1)
    assert in_turn(reuse={"metal": "m_1"}), "one body left is meshed on every core"
    plain = dataclasses.replace(solid, controls={})
    assert in_turn(apart=(flow, plain)), "one is marked and the other is not"
    rounded = {**alike, "shortest_edge": 0.001}
    assert in_turn(apart=tuple(dataclasses.replace(b, controls=rounded) for b in (flow, solid)))


# ------------------------------------------------------------------- previews and lost features


def test_a_preview_stops_early_and_is_left_alone() -> None:
    text = dictionary(controls=on(stop_after="sizes", improve_mesh=True))
    assert "workflowControls { stopAfter templateGeneration; }" in text
    plain = snap(controls=on(stop_after="surface", improve_mesh=True))
    assert names(with_finish(cfmesh.steps(plain), plain))[-2:] == ["cartesianMesh", "checkMesh"]
    assert "workflowControls" not in dictionary(controls=on(improve_mesh=True))
    with pytest.raises(MeshInvalid, match="a preview"):
        refuse_unsupported("snappy", on(stop_after="layers"))


def test_a_preview_is_not_solved(home: Path) -> None:
    from stokes.run.errors import SolveInvalid
    from stokes.run.snapshot import build_solve_snapshot

    session = Session()
    session.execute("project.new", name="p")
    session.execute("mesh.configure", values={"base_size": "1 [mm]"})
    settings = session.require_project().find("/mesh/settings")
    assert settings is not None
    status = {"state": "done", "result": "n_1", "ok": True, "patch_types": {}, "preview": "sizes"}
    with pytest.raises(SolveInvalid, match="a preview that stopped early"):
        build_solve_snapshot(session, settings, status)


def test_a_lost_feature_can_stop_the_mesh() -> None:
    held = snap(controls=on(strict_features=True, improve_mesh=True))
    steps = with_finish(cfmesh.steps(held), held)
    assert names(steps)[-3:] == ["fitCheck", "improveMesh", "checkMesh"]
    assert steps[-3]["argv"][-1] == "--stop" and _pinned(steps[-3]["argv"])


def test_the_tools_own_words_say_why_a_step_failed(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from stokes_agent.jobs import _reason

    log = tmp_path / "log.couple"
    log.write_text("3 regions\nError: The wall is missing: use \x1b[1msmaller cells\n", "utf-8")
    tool = SimpleNamespace(argv=["stokesmesh", "couple", "."])
    assert _reason(tool, log) == "The wall is missing: use [1msmaller cells"
    assert _reason(SimpleNamespace(argv=["checkMesh"]), log) == ""
    assert _reason(tool, tmp_path / "none") == ""


def test_shared_faces_are_one_dictionary_cut_apart_afterwards() -> None:
    from stokes.mesh.drivers.cfmesh import SHARED_WALLS, SURFACE_FILE
    from stokes.mesh.drivers.snappy import Surface, Zone

    def solid(name: str) -> str:
        return f"solid {name}\nfacet normal 0 0 1\nendfacet\nendsolid {name}\n"

    def wall(name: str) -> Surface:
        return Surface(name=name, file="", region=name, patch_type="wall", level_min=0,
                       level_max=0, requested=0.001)  # fmt: skip

    flow = snap("cfmesh", layer_counts={"water_to_metal": 3})
    flow = dataclasses.replace(
        flow,
        surfaces=(*flow.surfaces, wall("water_to_metal")),
        stl_files={SURFACE_FILE: solid("inlet") + solid("water_to_metal")},
    )
    block = snap("cfmesh", layer_counts={})
    block = dataclasses.replace(
        block,
        surfaces=(*block.surfaces, wall("metal_to_water")),
        stl_files={SURFACE_FILE: solid("hot") + solid("metal_to_water")},
    )
    zones = tuple(
        Zone(name=n, kind=k, part=n, file="", level_min=0, level_max=0, inside_point=(0, 0, 0))
        for n, k in (("water", "fluid"), ("metal", "solid"))
    )
    both = snap("cfmesh", zones=zones, apart=(flow, block), shared_faces=True, stl_files={})
    files = cfmesh.write(both)
    outer, walls = files[SURFACE_FILE], files[SHARED_WALLS]
    assert "solid inlet" in outer and "solid hot" in outer and "_to_" not in outer
    assert "solid water_to_metal" in walls and "solid hot" not in walls
    assert "constant/geometry/body_water.stl" in files
    assert "constant/geometry/body_metal.stl" in files, "it names the last body's patches"
    text = " ".join(files["system/meshDict"].split())
    assert "sharedWalls { surfaceFile" in text and "cellSize 0.001001;" in text
    assert "boundaryLayers" not in text
    assert "water_to_metal { nLayers 3;" in " ".join(files["system/water/meshDict"].split())
    steps = with_finish(cfmesh.steps(both), both)
    assert names(steps) == [
        "checkTools",
        "cartesianMesh",
        "splitMeshRegions",
        "layersStart",
        "generateBoundaryLayers",
        "layersFinish",
        "couple",
        "checkMesh",
    ]
    for step in steps:
        if step["argv"][0] in ARGV_PATTERNS:
            assert _pinned(step["argv"]), step["argv"]
    apart = dataclasses.replace(both, shared_faces=False)
    assert mesh_basis(both, "d", "e") != mesh_basis(apart, "d", "e")


# ----------------------------------------------------------------- smoothing, stepping, thin places


def test_the_layers_are_evened_out_within_limits() -> None:
    settings = {"mode": "final_ratio", "expansion_ratio": 1.2}
    asked = {"controls": {}, "layer_counts": {"walls": 4}, "layer_settings": settings}
    assert "optimiseLayer 1;" in dictionary(**asked)
    assert "optimisationParameters" not in dictionary(**asked)
    asked["controls"] = on(layer_smoothing="limits", layer_evenness=0.05)
    text = dictionary(**asked)
    for want in (
        "allowedSkewness 2;",
        "allowedNonOrthogonality 65;",
        "relThicknessTol 0.05;",
    ):
        assert want in text
    assert "featureSizeFactor" not in text
    asked["controls"] = on(layer_smoothing="off")
    assert "optimiseLayer 0;" in dictionary(**asked)
    # The limits alone ask for nothing
    assert on(smoothing_skewness=3.0) == {}


def test_walls_keep_their_own_number_of_layers() -> None:
    """cfMesh gives both the larger number where two walls meet without a corner."""
    settings = {"mode": "final_ratio", "expansion_ratio": 1.2}
    same = dictionary(controls={}, layer_counts={"walls": 4}, layer_settings=settings)
    assert "allowDiscontinuity 0;" in same
    differ = dictionary(controls={}, layer_counts={"a": 5, "b": 2}, layer_settings=settings)
    assert differ.count("allowDiscontinuity 1;") == 2


@pytest.mark.parametrize(
    ("controls", "want", "absent"),
    [
        ({"thin_walls": {"keep": ["slot"]}}, "keepCellsIntersectingPatches (slot);", "Boundary 1"),
        ({"thin_walls": {"remove": ["slot"]}}, "", "Intersecting"),
        (
            {"keep_thin_passages": True, "thin_walls": {"remove": ["slot"]}},
            "removeCellsIntersectingPatches (slot);",
            "checkForGluedMesh",
        ),
        ({"open_touching": True}, "checkForGluedMesh 1;", "Patches"),
    ],
)
def test_thin_places_are_written_for_the_part_and_by_wall(
    controls: dict[str, Any], want: str, absent: str
) -> None:
    text = dictionary(controls=controls)
    assert want in " ".join(text.split())
    assert absent not in text
    whole = "keep_thin_passages" in controls or "open_touching" in controls
    assert ("keepCellsIntersectingBoundary 1;" in text) is whole


def test_the_smoothing_the_mesher_undid_is_told() -> None:
    from stokes.mesh.service import _smoothing_notes
    from stokes_agent.parsers import PARSERS

    line = "Boundary layer optimisation rejected: badFaces 0->0, skew 0.9->2.4 -- rolling back"
    parser = PARSERS["cfMesh"]()
    parser.feed(["Starting", line])
    notes = _smoothing_notes({"reports": {"cartesianMesh": parser.report()}})
    assert len(notes) == 1 and "not evened out" in notes[0]
    parser.feed(["Boundary layer optimisation accepted: badFaces 0->0"])
    assert _smoothing_notes({"reports": {"cartesianMesh": parser.report()}}) == []
    assert _smoothing_notes({}) == []
