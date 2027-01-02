"""Body zones (ADR-0057): the commands, where a body lies, the mesh's inside zone and the case."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from stokes.api import Session
from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.snapshot import PatchCondition, RegionCase, SolveSnapshot
from stokes.compile.zone_case import ZoneCase
from stokes.errors import StokesError, ValidationError
from stokes.physics.zones.resistance import fit_curve, plate, plate_loss, pressure_drop
from stokes.physics.zones.support import refusal
from tests.conjugate_support import rectangle
from tests.selection_support import add_part, mesh_from_corners, new_session, part

# ------------------------------------------------------------------------------- the bodies


def _box(low: tuple[float, ...], high: tuple[float, ...]) -> Any:
    """A box's triangles and a face id per side (x low, x high, y low, ...), metres."""
    faces, ids = [], []
    for axis in range(3):
        u, v = [a for a in range(3) if a != axis]
        for side, at in enumerate((low[axis], high[axis])):
            rows = rectangle(axis, at, 2.0 * side - 1.0, (low[u], high[u], 6), (low[v], high[v], 6))
            faces.append(rows)
            ids.append(np.full(len(rows), 2 * axis + side))
    return mesh_from_corners(np.concatenate(faces), np.concatenate(ids), name="box")


def _add(session: Session, name: str, low: tuple[float, ...], high: tuple[float, ...]) -> str:
    """A box body with the bounding box an import would store."""
    node_id = add_part(session, name, part(_box(low, high)))
    session.require_project().get(node_id).params["bbox"] = [*map(float, low), *map(float, high)]
    return node_id


@pytest.fixture
def duct(tmp_path: Path) -> tuple[Session, dict[str, str]]:
    """A 100 mm duct of water along x, a block filling its middle, and a chip lying on it."""
    session = new_session(tmp_path)
    ids = {
        "duct": _add(session, "duct", (0, 0, 0), (0.1, 0.02, 0.02)),
        "block": _add(session, "block", (0.03, 0, 0), (0.07, 0.02, 0.02)),
        "chip": _add(session, "chip", (0, 0, 0.02), (0.1, 0.02, 0.03)),
    }
    session.execute("material.add_from_library", fluid="water_liquid", name="water")
    session.execute(
        "region.create", name="fluid", kind="fluid", bodies=[ids["duct"]], material="water"
    )
    for name, face, kind in (("inlet", 0, "velocity_inlet"), ("outlet", 1, "pressure_outlet")):
        _boundary(session, ids["duct"], name, kind, [face])
    _boundary(session, ids["duct"], "walls", "wall", [2, 3, 4, 5])
    session.execute(
        "mesh.configure",
        mesher="snappy",
        values={"domain": "part", "domain_part": ids["duct"], "base_size": "2 [mm]"},
    )
    return session, ids


def _boundary(session: Session, body: str, name: str, kind: str, faces: list[int]) -> None:
    members = [{"part": body, "faces": [[f, f] for f in faces]}]
    session.execute("tag.create", name=name, kind="boundary", members=members)
    session.execute("boundary.assign", target=name, kind=kind, region="fluid")


def _snapshot(session: Session) -> Any:
    from stokes.mesh.snapshot import snapshot_for

    return snapshot_for(session, session.require_project().get("/mesh/settings"))


POROUS = {"darcy_1": "5e7 [1/m^2]", "forchheimer_1": "400 [1/m]"}


# ------------------------------------------------------------------------------- the commands


def test_a_body_in_no_region_is_a_volume_of_the_flow_it_lies_in(duct: Any) -> None:
    session, ids = duct
    made = session.execute("zone.create", kind="porous_zone", body="block", **POROUS)
    assert (made["placement"], made["region"]["name"]) == ("inside", "fluid")
    assert made["path"] == "/regions/fluid/zones/block_porous"
    assert made["problem"] == ""
    assert made["values"]["darcy_1"] == pytest.approx(5e7)
    whole = session.execute("zone.create", kind="heat_source", body=ids["duct"], power="5 [W]")
    assert whole["placement"] == "whole"
    assert "energy" in whole["problem"]


def test_a_body_its_region_also_holds_leaves_it_for_the_flow(duct: Any) -> None:
    session, ids = duct
    session.execute("region.set", region="fluid", members=[ids["duct"], ids["block"]])
    made = session.execute("zone.create", kind="porous_zone", body="block", **POROUS)
    assert made["placement"] == "inside"
    held = session.execute("region.list")[0]["bodies"]
    assert held == [ids["duct"]]
    session.execute("history.undo")
    assert len(session.execute("region.list")[0]["bodies"]) == 2, "one undo step"
    assert session.execute("zone.list")["zones"] == []


def test_a_body_neither_in_a_region_nor_in_a_flow_is_refused_with_the_way_on(duct: Any) -> None:
    session, ids = duct
    with pytest.raises(ValidationError, match="give it a material first"):
        session.execute("zone.create", kind="heat_source", body="chip", power="5 [W]")
    session.execute("material.add_from_library", fluid="aluminium", name="aluminium")
    session.execute(
        "region.create", name="chip", kind="solid", bodies=[ids["chip"]], material="aluminium"
    )
    assert session.execute("zone.create", kind="heat_source", body="chip")["placement"] == "whole"
    with pytest.raises(ValidationError, match="is solid"):
        session.execute("zone.create", kind="porous_zone", body="chip")


def test_set_delete_and_the_refusals_of_values(duct: Any) -> None:
    session, _ids = duct
    made = session.execute("zone.create", kind="porous_zone", body="block", name="filter")
    assert "coefficient" in made["problem"]
    changed = session.execute("zone.set", zone="filter", name="core", **POROUS)
    assert (changed["name"], changed["problem"]) == ("core", "")
    for bad in (
        {"darcy_1": "-1 [1/m^2]"},
        {"darcy_1": "3 [m]"},
        {"direction_2": [2.0, 0.0, 0.0]},
        {"direction_1": [0.0, 0.0, 0.0]},
        {"power": "3 [W]"},
        {"open_area": 2.0},
        {"curve": [[1.0, 2.0]]},
    ):
        try:
            session.execute("zone.set", zone="core", **bad)
        except StokesError:
            continue
        pytest.fail(f"{bad} was accepted")
    gone = session.execute("zone.delete", zone="core")
    assert gone["in_region"] is False
    assert session.execute("zone.list")["zones"] == []


def test_the_journal_replays_without_the_bodies_meshes(duct: Any, tmp_path: Path) -> None:
    from stokes.api.journal import replay

    session, _ids = duct
    made = session.execute("zone.create", kind="porous_zone", body="block", **POROUS)
    records = [dict(r) for r in session.journal.records]
    records[0] = {**records[0], "params": {"name": "again", "path": str(tmp_path / "again")}}
    again = Session()
    replay(again, records)
    (zone,) = again.execute("zone.list")["zones"]
    assert (zone["id"], zone["placement"]) == (made["id"], "inside")


def test_kinds_says_what_each_reads_and_who_runs_it(duct: Any) -> None:
    session, _ids = duct
    kinds = {k["kind"]: k for k in session.execute("zone.kinds")["kinds"]}
    assert kinds["porous_zone"]["given"] == ["coefficients", "curve", "perforated_plate"]
    assert "gpu.simple" in kinds["porous_zone"]["engines"]
    assert "gpu.simple" not in kinds["rotating_zone"]["engines"]


def test_fast_mode_refuses_a_zone_by_name(duct: Any) -> None:
    from stokes.api.fast_inputs import case_from_session

    session, _ids = duct
    session.execute("zone.create", kind="porous_zone", body="block", **POROUS)
    with pytest.raises(StokesError, match="block_porous"):
        case_from_session(session)


def test_a_zones_body_is_not_a_body_without_a_purpose(duct: Any) -> None:
    from stokes.mesh.tasks import _roles

    session, _ids = duct
    project = session.require_project()
    settings = project.get("/mesh/settings")
    assert _roles(project, settings)["unpurposed"] == ["block", "chip"]
    session.execute("zone.create", kind="porous_zone", body="block", **POROUS)
    assert _roles(project, settings)["unpurposed"] == ["chip"]


def test_setup_check_names_a_zone_that_cannot_run(duct: Any) -> None:
    session, _ids = duct
    session.execute("zone.create", kind="heat_source", body="duct")
    found = [
        f for f in session.execute("setup.check")["findings"] if f["code"] == "setup.zone_invalid"
    ]
    assert len(found) == 1
    assert "power" in found[0]["message"]
    assert found[0]["suggestion"].startswith("give duct_heat a ")


def test_the_way_out_of_a_zones_problem_is_what_the_reason_says() -> None:
    from stokes.physics.zones.checks import _way_out
    from stokes.physics.zones.support import sliding_refusal

    turning = sliding_refusal("of14.incompressibleFluid", transient=False, several=False)
    assert turning is not None
    said = _way_out(f"it {turning}", "rotating zone", "rotor")
    assert said.startswith("rotor: make the run transient, or ")
    assert _way_out("give it a speed", "rotating zone", "rotor") == "give rotor a speed"
    assert _way_out("a wall crosses it", "filter", "core") == "change the filter core, or delete it"


# ------------------------------------------------------------------------------- the curve


def test_a_curve_of_the_law_gives_its_coefficients_back() -> None:
    rho, mu, thick = 1.2, 1.8e-5, 0.02
    speeds = (0.2, 0.5, 1.0, 2.0, 4.0)
    curve = [[v, pressure_drop(v, 3e8, 900.0, thick, rho, mu)] for v in speeds]
    fit = fit_curve(curve, thick, rho, mu)
    assert fit.darcy == pytest.approx(3e8, rel=1e-9)
    assert fit.forchheimer == pytest.approx(900.0, rel=1e-9)
    assert fit.max_error < 1e-9


@pytest.mark.parametrize(("power", "zero"), [(3.0, "darcy"), (0.5, "forchheimer")])
def test_a_curve_steeper_or_flatter_than_the_law_keeps_both_coefficients_positive(
    power: float, zero: str
) -> None:
    fit = fit_curve([[v, v**power] for v in (1.0, 2.0, 3.0)], 0.01, 1.0, 1e-3)
    assert getattr(fit, zero) == 0.0
    assert min(fit.darcy, fit.forchheimer) >= 0.0
    assert fit.max_error > 0.1, "and the error says the curve is not of this form"


def test_a_plates_loss_by_hand() -> None:
    # f = 0.5: (0.7071 * 0.7071 + 0.5)^2 / 0.25 = 1 / 0.25 = 4.
    assert plate_loss(0.5) == pytest.approx(4.0, rel=1e-12)
    assert plate(0.5, 0.01).forchheimer == pytest.approx(400.0)
    assert plate_loss(1.0) == 0.0


def test_the_fit_is_made_with_the_regions_fluid_and_shown(duct: Any) -> None:
    session, _ids = duct
    made = session.execute(
        "zone.create",
        kind="porous_zone",
        body="block",
        given="curve",
        curve=[[0.5, 1000.0], [1.0, 3000.0], [2.0, 10000.0]],
    )
    assert made["values"]["thickness"] == pytest.approx(0.04), "the body's own, until it is given"
    assert made["fit"]["max_error"] < 1e-6
    # dp = 1000 v + 2000 v^2 with rho about 997: F = 2 * 2000 / (0.04 * rho).
    assert made["fit"]["forchheimer"] == pytest.approx(4000 / (0.04 * 997), rel=0.01)


# ------------------------------------------------------------------------------- the mesh


def test_a_block_that_fills_the_duct_is_an_open_zone_surface(duct: Any) -> None:
    from stokes.mesh.basis import mesh_basis_parts
    from stokes.mesh.drivers import snappy

    session, ids = duct
    before = mesh_basis_parts(_snapshot(session), "d", "e")
    session.execute("zone.create", kind="porous_zone", body="block", **POROUS)
    snap = _snapshot(session)
    (zone,) = snap.inner_zones
    assert (zone.name, zone.part, zone.host, zone.mode) == (
        "in_block",
        ids["block"],
        "",
        "insidePoint",
    )
    assert 0.03 < zone.inside_point[0] < 0.07
    # Only the two faces across the flow are staged: the four on the duct's walls are the walls'.
    text = snap.stl_files["constant/geometry/in_block.stl"]
    corners = np.array(
        [line.split()[1:] for line in text.splitlines() if "vertex" in line], dtype=float
    )
    assert np.unique(np.round(corners[:, 0], 6)).tolist() == [0.03, 0.07]
    written = snappy.write(snap)["system/snappyHexMeshDict"]
    assert "cellZone        in_block;" in written
    assert "faceZone        in_block;" in written
    after = mesh_basis_parts(snap, "d", "e")
    assert {k for k in after if after[k] != before[k]} == {"geometry"}
    # What the zone does is not the mesh's business.
    session.execute("zone.set", zone="block_porous", darcy_1="1e6 [1/m^2]")
    assert mesh_basis_parts(_snapshot(session), "d", "e") == after


def test_a_body_clear_of_the_walls_is_a_closed_zone(duct: Any) -> None:
    session, _ids = duct
    _add(session, "core", (0.04, 0.005, 0.005), (0.06, 0.015, 0.015))
    session.execute("zone.create", kind="porous_zone", body="core", **POROUS)
    (zone,) = _snapshot(session).inner_zones
    assert zone.mode == "inside"


def test_a_chip_smaller_than_the_face_it_sits_on_shares_just_its_own_footprint(
    tmp_path: Path,
) -> None:
    """A CAD box's side is two triangles, and neither centre is under a chip in its middle."""

    def box(low: tuple[float, ...], high: tuple[float, ...]) -> Any:
        faces, ids = [], []
        for axis in range(3):
            u, v = [a for a in range(3) if a != axis]
            for side, at in enumerate((low[axis], high[axis])):
                across = (low[u], high[u], 1), (low[v], high[v], 1)
                faces.append(rectangle(axis, at, 2.0 * side - 1.0, *across))
                ids.append(np.full(2, 2 * axis + side))
        return part(mesh_from_corners(np.concatenate(faces), np.concatenate(ids), name="box"))

    session = new_session(tmp_path)
    channel = add_part(session, "channel", box((0, 0, 0), (0.04, 0.01, 0.01)))
    chip = add_part(session, "chip", box((0.015, 0.002, 0.01), (0.025, 0.008, 0.014)))
    for fluid, name in (("water_liquid", "water"), ("aluminium", "aluminium")):
        session.execute("material.add_from_library", fluid=fluid, name=name)
    session.execute("region.create", name="f", kind="fluid", bodies=[channel], material="water")
    session.execute("region.create", name="s", kind="solid", bodies=[chip], material="aluminium")
    session.execute(
        "mesh.configure",
        mesher="snappy",
        values={"domain": "part", "domain_part": channel, "base_size": "1 [mm]"},
    )
    snap = _snapshot(session)
    assert snap.interfaces == (("f", "s"),)
    assert snap.surface_areas["f_zone"] == pytest.approx(60e-6, rel=1e-5)
    # Both boxes' sides, less the footprint on each: 1800 + 248 - 2 * 60 mm2.
    assert snap.surface_areas["unassigned"] == pytest.approx(1928e-6, rel=1e-5)


@pytest.mark.parametrize("mesher", ["blockmesh", "cfmesh", "cfmesh_poly", "gmsh"])
def test_the_other_meshers_refuse_a_volume_inside_the_flow(duct: Any, mesher: str) -> None:
    session, _ids = duct
    session.execute("zone.create", kind="porous_zone", body="block", **POROUS)
    session.execute("mesh.configure", mesher=mesher)
    with pytest.raises(StokesError, match="'block'") as caught:
        _snapshot(session)
    assert caught.value.details["code"] == "mesh.zone_unsupported"
    assert "snappyHexMesh" in session.execute("zone.list")["zones"][0]["problem"]


def test_a_wall_in_a_rotating_zone_turns_unless_it_is_marked_or_only_partly_in(duct: Any) -> None:
    session, _ids = duct
    made = session.execute("zone.create", kind="rotating_zone", body="block", speed="60 [rpm]")
    assert made["values"]["speed"] == pytest.approx(2 * np.pi)
    assert made["values"]["origin"] == pytest.approx([0.05, 0.01, 0.01])
    assert made["values"]["axis"] == [1.0, 0.0, 0.0], "the axis the body is square across"
    (wall,) = made["walls"]
    assert (wall["patch"], wall["state"]) == ("walls", "partly")
    assert wall["share"] == pytest.approx(0.4, abs=0.02)
    assert "only partly inside" in made["problem"]
    made = session.execute("zone.set", zone=made["id"], stationary=["walls"])
    assert made["walls"][0]["state"] == "still"
    assert "no wall inside it turns" in made["problem"]
    whole = session.execute("zone.create", kind="rotating_zone", body="duct", speed="1 [rad/s]")
    assert [w["state"] for w in whole["walls"]] == ["turns"]
    with pytest.raises(StokesError, match="no wall"):
        session.execute("zone.set", zone=whole["id"], stationary=["inlet"])


def test_the_share_of_a_side_of_two_triangles_is_its_area() -> None:
    from stokes.mesh.inner_zones import inside_exact
    from stokes.mesh.zone_walls import _share

    side = rectangle(2, 0.0, -1.0, (0.0, 0.1, 1), (0.0, 0.02, 1))
    zone = np.concatenate(
        [
            rectangle(axis, at, 1.0, *[(lo, hi, 1) for k, (lo, hi) in enumerate(BOX) if k != axis])
            for axis in range(3)
            for at in BOX[axis]
        ]
    )
    assert _share(side, zone, 1e-4, inside_exact) == pytest.approx(0.4, abs=0.03)


BOX = ((0.03, 0.07), (0.0, 0.02), (0.0, 0.02))


# ------------------------------------------------------------------------------- the case

HEAT = ZoneCase("chip", "heat_source", power=5.0)
BLOCK = ZoneCase(
    "filter",
    "porous_zone",
    "in_block",
    darcy=(5e7, 1e9, 1e9),
    forchheimer=(400.0, 0.0, 0.0),
    axis_1=(0.0, 0.0, 2.0),
    axis_2=(1.0, 0.0, 1.0),
)
ROTOR = ZoneCase(
    "fan", "rotating_zone", "in_rotor", origin=(0.0, 0.0, 0.1), axis=(0.0, 0.0, 1.0), speed=157.0
)


def flow(engine: str = "of14.incompressibleFluid", **changes: Any) -> SolveSnapshot:
    patches = (
        PatchCondition("inlet", "patch", "velocity_inlet", velocity=(1.0, 0.0, 0.0)),
        PatchCondition("outlet", "patch", "pressure_outlet", pressure=0.0, centroid=(1, 0, 0)),
        PatchCondition("blades", "wall", "wall"),
    )
    given: dict[str, Any] = {
        "settings_id": "n_1",
        "engine": engine,
        "turbulence": "laminar",
        "iterations": 10,
        "write_interval": 10,
        "residual_target": 1e-4,
        "nu": 1e-6,
        "rho": 1000.0,
        "patches": patches,
    }
    if engine == "of14.fluid":
        thermal = ("fixedValue", "inletOutlet", "zeroGradient")
        given["patches"] = tuple(
            dataclasses.replace(p, thermal=t, temperature=300.0)
            for p, t in zip(patches, thermal, strict=True)
        )
        given |= {"energy": True, "mu": 1e-3, "cp": 4180.0, "kappa": 0.6}
    return SolveSnapshot(**{**given, **changes})


def case(snap: SolveSnapshot) -> tuple[dict[str, str], list[dict[str, Any]]]:
    from stokes.run.executors import case_for

    return case_for(snap)


def squeezed(text: str) -> str:
    return " ".join(text.split())


def test_each_zone_is_the_dictionary_openfoam_reads() -> None:
    walls = tuple(
        dataclasses.replace(p, mrf_zone="fan") if p.name == "blades" else p
        for p in flow("of14.fluid").patches
    )
    files, steps = case(flow("of14.fluid", zones=(HEAT, BLOCK, ROTOR), patches=walls))
    models = squeezed(files["constant/fvModels"])
    assert "zone_chip { type heatSource; cellZone all; Q 5.0; }" in models
    assert "type DarcyForchheimer; cellZone in_block; d (50000000 1000000000 1000000000);" in models
    assert "e1 (0 0 1); e2 (1 0 0);" in models, "unit, and the second square to the first"
    turning = squeezed(files["constant/MRFProperties"])
    assert "fan { cellZone in_rotor; origin (0 0 0.1); axis (0 0 1); omega 157.0; }" in turning
    assert "blades { type MRFnoSlip; MRFZoneName fan;" in squeezed(files["0/U"])
    assert [s["argv"][0] for s in steps] == ["foamRun"]
    from stokes_agent.lint import lint_text

    assert not [f for path, text in files.items() for f in lint_text(path, text)]


def test_a_heat_exchanger_is_a_source_over_its_cells(tmp_path: Path) -> None:
    from stokes_agent.jobs import wants_exchanger

    core = ZoneCase("core", "heat_exchanger", "in_core", conductance=2.5e6, other_temperature=350.0)
    files, _steps = case(flow("of14.fluid", zones=(core,)))
    text = squeezed(files["constant/fvModels"])
    assert "zone_core { type heatTransfer; cellZone in_core; semiImplicit yes; Ta 350.0;" in text
    assert "heatTransferCoefficientModel constant; htc 2500000.0;" in text
    (tmp_path / "constant").mkdir()
    (tmp_path / "constant/fvModels").write_text(files["constant/fvModels"])
    assert wants_exchanger("foamRun", tmp_path) and not wants_exchanger("checkMesh", tmp_path)
    with pytest.raises(CompileInvalid, match="conductance"):
        case(flow("of14.fluid", zones=(dataclasses.replace(core, conductance=None),)))
    with pytest.raises(CompileUnsupported, match="core"):
        case(flow(zones=(core,)))  # no temperature is solved
    from stokes.run.zones import prune

    held = dataclasses.asdict(flow(zones=(BLOCK,)))
    prune(held)
    assert "conductance" not in held["zones"][0], "a run without one keeps its basis"


def test_a_heat_exchangers_conductance_from_its_effectiveness(
    duct: tuple[Session, dict[str, str]],
) -> None:
    from stokes.run.zones import conductance_of

    session, ids = duct
    made = session.execute(
        "zone.create",
        kind="heat_exchanger",
        body=ids["block"],
        given="effectiveness",
        effectiveness=0.6321205588,
        rated_flow="0.2 [kg/s]",
    )
    assert "rated_flow" in made["uses"] and "conductance" not in made["uses"]
    node = session.require_project().get(made["id"])
    assert conductance_of(node, 4180.0) == pytest.approx(0.2 * 4180.0)  # NTU = 1
    session.execute("zone.set", zone=made["id"], given="conductance", conductance="250 [W/K]")
    assert conductance_of(node, 4180.0) == 250.0
    with pytest.raises(ValidationError, match="below 1"):
        session.execute("zone.set", zone=made["id"], effectiveness=1.0)


def test_a_heat_exchanger_whose_other_side_changes_temperature(
    duct: tuple[Session, dict[str, str]],
) -> None:
    """The heat to a side that stays at its inlet temperature is made the exchanger's own."""
    import math

    from stokes.run.zones import conductance_of, effectiveness

    # Kays and London's tables: NTU 2, equal capacities and a quarter
    assert effectiveness(2.0, 1.0, "crossflow") == pytest.approx(0.614, abs=0.005)
    assert effectiveness(2.0, 0.25, "crossflow") == pytest.approx(0.809, abs=0.01)
    assert effectiveness(2.0, 1.0, "counterflow") == pytest.approx(2 / 3)
    assert effectiveness(2.0, 0.5, "counterflow") == pytest.approx(0.775, abs=0.001)
    session, ids = duct
    values = {"conductance": "400 [W/K]", "other_flow": "0.1 [kg/s]"}
    plain = session.execute("zone.create", kind="heat_exchanger", body=ids["block"])
    assert plain["uses"] == ["conductance", "other_temperature", "other_flow"]
    session.execute("node.remove", node=plain["id"])
    made = session.execute("zone.create", kind="heat_exchanger", body=ids["block"], **values)
    assert made["uses"][3:] == ["other_specific_heat", "arrangement", "rated_flow"]
    assert "rated flow" in made["problem"], "the other side's flow needs this one's"
    session.execute("zone.set", zone=made["id"], rated_flow="0.05 [kg/s]")
    node = session.require_project().get(made["id"])
    here, there = 0.05 * 1000.0, 0.1 * 4180.0
    share = effectiveness(400.0 / here, here / there, "crossflow")
    passed = 1.0 - math.exp(-conductance_of(node, 1000.0) / here)
    assert passed * here == pytest.approx(share * min(here, there))
    session.execute("zone.set", zone=made["id"], other_flow="1000 [kg/s]")
    assert conductance_of(node, 1000.0) == pytest.approx(400.0, rel=0.01), "it hardly changes"
    session.execute("zone.set", zone=made["id"], other_flow="0.001 [kg/s]")
    small = (1.0 - math.exp(-conductance_of(node, 1000.0) / here)) * here
    assert small == pytest.approx(0.001 * 4180.0, rel=0.01), "no more than the coolant can carry"


def sliding_flow(**changes: Any) -> SolveSnapshot:
    zone = dataclasses.replace(ROTOR, sliding=True)
    walls = tuple(
        dataclasses.replace(p, moves=True) if p.name == "blades" else p for p in flow().patches
    )
    timed = {"transient": True, "delta_t": 1e-4, "end_time": 0.1}
    return flow(**{"zones": (zone,), "patches": walls, **timed, **changes})


def test_a_sliding_zones_mesh_is_cut_coupled_and_turned() -> None:
    from stokes_agent import jobs
    from stokes_agent.flags import ARGV_PATTERNS, PINNED_ARGV
    from stokes_agent.lint import lint_text

    files, steps = case(sliding_flow(cores=4))
    assert "constant/MRFProperties" not in files, "the mesh turns, so the frame does not"
    motion = squeezed(files["constant/dynamicMeshDict"])
    assert "type solidBody; cellZone in_rotor;" in motion
    assert "origin (0 0 0.1); axis (0 0 1); omega 157.0 [rad/s];" in motion
    cut = squeezed(files["system/createBafflesDict"])
    assert "type faceZone; zoneName in_rotor;" in cut and "name slide_inside; type patch;" in cut
    velocity = squeezed(files["0/U"])
    assert "blades { type movingWallVelocity;" in velocity
    assert "slide_outside { type movingWallSlipVelocity;" in velocity
    for name in ("0/U", "0/p"):
        assert "nonConformalCyclic { type nonConformalCyclic; }" in squeezed(files[name])
    solution = squeezed(files["system/fvSolution"])
    assert "correctMeshPhi yes;" in solution and "MeshPhi {" in solution
    # Cut and coupled before it is split over the cores
    assert [s["argv"][0] for s in steps] == [
        "createBaffles",
        "splitBaffles",
        "createNonConformalCouples",
        "decomposePar",
        "foamRun",
        "reconstructPar",
    ]
    for step in steps[:3]:
        program, *rest = step["argv"]
        assert program in jobs.ALLOWED_UTILITIES and program in jobs.MESHERS
        if program in PINNED_ARGV:
            assert tuple(rest) == PINNED_ARGV[program]
        else:
            assert any(re.fullmatch(p, " ".join(rest)) for p in ARGV_PATTERNS[program])
    assert not [f for path, text in files.items() for f in lint_text(path, text)]


def test_a_sliding_rotor_alone_drives_a_turbulent_flow() -> None:
    patches = tuple(p for p in sliding_flow().patches if p.name == "blades")
    files, _steps = case(sliding_flow(patches=patches, turbulence="kOmegaSST"))
    assert "slide_inside { type zeroGradient; }" in squeezed(files["0/k"])
    assert "nonConformalError { type nonConformalError; }" in squeezed(files["0/nut"])


def test_the_agent_loads_the_library_a_turning_mesh_needs(tmp_path: Path) -> None:
    from stokes_agent.jobs import wants_moving_mesh

    files, _steps = case(sliding_flow())
    (tmp_path / "constant").mkdir()
    assert not wants_moving_mesh("foamRun", tmp_path)
    (tmp_path / "constant/dynamicMeshDict").write_text(files["constant/dynamicMeshDict"])
    assert wants_moving_mesh("foamRun", tmp_path)
    assert not wants_moving_mesh("checkMesh", tmp_path)


def test_a_frozen_rotors_basis_does_not_know_of_sliding() -> None:
    from stokes.run.zones import prune

    held = dataclasses.asdict(flow(zones=(ROTOR,)))
    prune(held)
    assert "sliding" not in held["zones"][0]
    held = dataclasses.asdict(sliding_flow())
    prune(held)
    assert held["zones"][0]["sliding"] is True


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"transient": False}, "make the run transient"),
        ({"engine": "of14.fluid"}, "only the OpenFOAM 14 incompressible engine"),
        (
            {"zones": tuple(dataclasses.replace(ROTOR, name=n, sliding=True) for n in ("a", "b"))},
            "both slide",
        ),
    ],
)
def test_a_sliding_mesh_is_refused_where_it_was_not_solved(
    changes: dict[str, Any], says: str
) -> None:
    with pytest.raises(CompileUnsupported, match=says):
        case(sliding_flow(**changes))


def test_a_porous_region_names_its_cells_first() -> None:
    whole = dataclasses.replace(BLOCK, cell_zone="all")
    files, steps = case(flow(zones=(whole,), cores=2))
    assert [s["argv"][0] for s in steps][:2] == ["topoSet", "decomposePar"]
    assert "cellZone wholeRegion;" in squeezed(files["constant/fvModels"])
    assert "name wholeRegion; type cellZoneSet;" in squeezed(files["system/topoSetDict"])


@pytest.mark.parametrize("engine", ["coupled.simple", "coupled.gpu", "gpu.simple"])
def test_the_coupled_and_gpu_engines_take_porous_zones_only(engine: str) -> None:
    files, _steps = case(flow(engine, zones=(BLOCK,)))
    assert "porosityForce" in files["constant/fvModels"]
    for zone in (HEAT, ROTOR):
        with pytest.raises(CompileUnsupported, match=zone.name):
            case(flow(engine, zones=(zone,)))


def test_the_adjoint_takes_none() -> None:
    for kind in ("heat_source", "porous_zone", "rotating_zone"):
        assert refusal(kind, "of14.adjoint", energy=True)


@pytest.mark.parametrize("engine", ["coupled.simple", "coupled.gpu"])
def test_several_regions_on_a_coupled_engine_take_heat_in_solids_only(engine: str) -> None:
    assert refusal("heat_source", engine, energy=True, several=True, solid=True) is None
    assert refusal("heat_source", engine, energy=True, several=True) is not None
    assert refusal("porous_zone", engine, energy=True, several=True) is not None


@pytest.mark.parametrize(
    "zone",
    [
        dataclasses.replace(BLOCK, darcy=(-1.0, 0.0, 0.0)),
        dataclasses.replace(BLOCK, darcy=(0.0, 0.0, 0.0), forchheimer=(0.0, 0.0, 0.0)),
        dataclasses.replace(BLOCK, axis_2=(0.0, 0.0, -1.0)),
        ROTOR,
        dataclasses.replace(ROTOR, speed=0.0),
        dataclasses.replace(BLOCK, name="a b"),
    ],
)
def test_a_zone_that_would_do_something_else_is_refused(zone: ZoneCase) -> None:
    with pytest.raises(CompileInvalid):
        case(flow(zones=(zone,)))


def test_a_solids_heat_is_in_its_own_folder() -> None:
    from stokes.compile.of14.zones import solid_files

    region = RegionCase("board", "solid", zones=(HEAT,))
    assert list(solid_files(region)) == ["constant/board/fvModels"]
    assert solid_files(RegionCase("board", "solid")) == {}


def test_a_run_without_zones_keeps_its_basis() -> None:
    from stokes.run.zones import prune

    regions = (RegionCase("a", "fluid", fluid=flow()), RegionCase("b", "solid"))
    body = dataclasses.asdict(flow(regions=regions))
    prune(body)
    assert "zones" not in body
    assert all("zones" not in r for r in body["regions"])
    assert "zones" not in body["regions"][0]["fluid"]
    body = dataclasses.asdict(flow(zones=(BLOCK,)))
    prune(body)
    assert body["zones"]


# ------------------------------------------------------------------------------- the agent


def test_the_fold_and_the_split_keep_a_block_in_its_channel(tmp_path: Path) -> None:
    """Six cells in a row and a solid beside each: the block is cells 2 and 3, and the host's own
    walk found only 0 and 1, and the block's walk took the solid over it (cell 8) for the host."""
    from stokes_agent.inner_zones import fold_zones, region_zones
    from stokes_agent.zones import _write_zones, _zones

    mesh = tmp_path / "constant" / "polyMesh"
    mesh.mkdir(parents=True)

    def labels(path: Path, values: list[int]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        body = "\n".join(map(str, values))
        path.write_text(f"FoamFile\n{{\n}}\n\n{len(values)}\n(\n{body}\n)\n", newline="\n")

    along = [(i, i + 1) for i in range(5)] + [(i, i + 1) for i in range(6, 11)]
    across = [(i, i + 6) for i in range(6)]
    labels(mesh / "owner", [a for a, _ in along + across])
    labels(mesh / "neighbour", [b for _, b in along + across])
    _write_zones(
        mesh / "cellZones",
        b"FoamFile\n{\n}\n",
        [("fluid", np.array([0, 1, 8])), ("in_block", np.array([2, 3]))],
        b")\n",
    )
    walls = "\n".join(str(i) for i in range(10, 16))
    (mesh / "faceZones").write_text(
        f"2\n(\nfluid_zone\n{{\nfaceLabels List<label>\n6\n(\n{walls}\n)\n;\nflipMap List<bool> "
        "6{0};\n}\nin_block\n{\nfaceLabels List<label>\n2\n(\n1\n3\n)\n;\nflipMap List<bool> "
        "2{0};\n}\n)\n",
        newline="\n",
    )
    hosts = {"in_block": "fluid"}
    fold_zones(tmp_path, hosts)
    _head, zones, _tail = _zones(mesh / "cellZones")
    assert [(n, c.tolist()) for n, c in zones] == [("fluid", [0, 1, 2, 3, 4, 5])]
    labels(tmp_path / "constant" / "cellToRegion", [1] * 6 + [0] * 6)
    labels(tmp_path / "constant" / "fluid" / "polyMesh" / "owner", [0, 1, 2, 3, 4, 5])
    region_zones(tmp_path, hosts)
    own = _zones(tmp_path / "constant" / "fluid" / "polyMesh" / "cellZones")[1]
    assert [(n, c.tolist()) for n, c in own] == [("in_block", [2, 3])]
