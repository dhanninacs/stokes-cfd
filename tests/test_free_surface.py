"""Two fluids with a free surface (ADR-0059): the commands, the snapshot, the case files, what is
refused, and the numbers read from a run. What OpenFOAM makes of the files is
``tests/engine/test_free_surface_engine.py``.

Synthetic 10 mm cube, no OpenFOAM and no OCP. ``STOKES_UPDATE_GOLDEN=1`` writes the goldens after a
review of the diff.
"""

from __future__ import annotations

import dataclasses
import json
import math
import os
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.api.journal import replay
from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.of14 import vof, vof_setup
from stokes.compile.snapshot import InitialFields, PatchCondition, SolveSnapshot
from stokes.compile.two_phase import Fill, PhaseFluid, TwoPhaseCase
from stokes.errors import ValidationError
from stokes.run import phase_volume
from stokes.run.errors import SolveInvalid
from stokes.run.executors import case_for
from stokes.run.snapshot import solve_basis
from stokes.run.two_phase import capillary_step
from tests.test_solve_snapshot_energy import BOUNDARIES, set_up, snapshot

GOLDEN = Path(__file__).parent / "golden" / "compile" / "of14" / "free_surface"
SETTINGS = "/solver/settings"


def two_fluids(tmp_path: Path, **values: Any) -> Session:
    """The water cube with air as its second fluid."""
    session = set_up(tmp_path)
    project = session.require_project()
    cube = next(n for n in project.nodes() if n.type == "part")
    cube.params["bbox"] = [0.0, 0.0, 0.0, 0.01, 0.01, 0.01]  # as a built part has
    air = session.execute("material.create", name="air", kind="fluid", template="gas")
    session.execute("fluids.free_surface", second_fluid=air["id"], **values)
    return session


def settings(session: Session) -> Any:
    return session.require_project().get(SETTINGS).params


# ---------------------------------------------------------------- the commands


def test_one_press_sets_the_engine_the_run_and_gravity_in_one_undo_step(tmp_path: Path) -> None:
    session = two_fluids(tmp_path)
    params = settings(session)
    assert params["engine"] == "of14.incompressibleVoF"
    assert params["transient"] is True and params["adjustable_time_step"] is True
    assert list(params["gravity"]) == [0.0, -9.81, 0.0]
    assert params["energy"] is False
    status = session.execute("fluids.status")
    assert status["heavier"]["name"] == "water" and status["lighter"]["name"] == "air"
    assert status["problem"] is None
    fill = status["fill"]
    # Half full the first time: the middle of the cube along gravity, and the level cuts its box.
    assert fill["level"] == pytest.approx(0.5 * (fill["bottom"] + fill["top"]))
    assert len(fill["polygon"]) == 4
    session.execute("history.undo")
    assert session.execute("fluids.status")["on"] is False


def test_the_commands_replay(tmp_path: Path) -> None:
    session = two_fluids(
        tmp_path, fill={"shape": "sphere", "centre": [0, 0, "5 [mm]"], "radius": "2 [mm]"}
    )
    records = [r for r in session.journal.records if r["command"] == "fluids.free_surface"]
    assert json.loads(json.dumps(records[0]["params"]))["fill"]["shape"] == "sphere"
    before = session.execute("fluids.status")
    session.execute("history.undo")
    replay(session, records)
    assert session.execute("fluids.status") == before


def test_a_tank_needs_no_inlet_but_a_filled_one_needs_a_way_out(tmp_path: Path) -> None:
    def codes(session: Session) -> set[str]:
        return {f["code"] for f in session.execute("setup.check")["findings"]}

    session = two_fluids(tmp_path)
    for name in ("inlet", "outlet"):
        session.execute("boundary.set", boundary=f"{BOUNDARIES}/{name}", kind="wall")
    assert not codes(session) & {"setup.no_inlet", "setup.no_outlet", "setup.no_pressure"}
    inlet = {"velocity": "1 [m/s]"}
    session.execute(
        "boundary.set", boundary=f"{BOUNDARIES}/inlet", kind="velocity_inlet", values=inlet
    )
    assert "setup.no_outlet" in codes(session)


def test_taking_the_second_fluid_away_goes_back_to_one(tmp_path: Path) -> None:
    session = two_fluids(tmp_path)
    assert session.execute("fluids.free_surface", on=False)["on"] is False
    assert settings(session)["engine"] == "of14.incompressibleFluid"
    assert snapshot(session).two_phase is None


def test_the_second_fluid_is_needed_and_is_another_fluid(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    with pytest.raises(ValidationError, match="choose the second fluid"):
        session.execute("fluids.free_surface")
    with pytest.raises(ValidationError, match="already this region's fluid"):
        session.execute("fluids.free_surface", second_fluid="water")
    with pytest.raises(ValidationError, match=r"fill\.shape"):
        two_fluids(tmp_path / "b", fill={"shape": "cone"})


# ---------------------------------------------------------------- the snapshot


def test_the_heavier_fluid_comes_first_whichever_was_chosen_first(tmp_path: Path) -> None:
    session = two_fluids(tmp_path)
    case = snapshot(session).two_phase
    assert case is not None
    assert case.heavy.label == "water" and case.heavy.rho > 100 * case.light.rho
    region = session.require_project().get("/regions/fluid")
    water, air = region.params["material"], region.params["second_material"]
    for name, value in (("second_material", None), ("material", air), ("second_material", water)):
        session.execute("parameter.set", node=region.id, name=name, value=value)
    turned = snapshot(session).two_phase
    assert turned is not None and turned.heavy == case.heavy and turned.light == case.light


def test_openings_carry_a_share_and_walls_an_angle(tmp_path: Path) -> None:
    session = two_fluids(tmp_path, contact_angle="60 [deg]")
    session.execute(
        "boundary.set", boundary=f"{BOUNDARIES}/inlet", kind=None, values={"phase_fraction": 0.25}
    )
    snap = snapshot(session)
    assert snap.patch("inlet").phase_fraction == 0.25
    assert snap.patch("outlet").phase_fraction == 0.0
    assert snap.patch("wall").contact_angle == pytest.approx(math.radians(60))
    session.execute(
        "boundary.set",
        boundary=f"{BOUNDARIES}/wall",
        kind=None,
        values={"contact_angle": "120 [deg]"},
    )
    assert snapshot(session).patch("wall").contact_angle == pytest.approx(math.radians(120))


def test_a_single_fluid_run_keeps_its_basis_and_a_renamed_fluid_this_one_s(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    plain = snapshot(session)
    assert plain.two_phase is None
    assert not any(m.name == phase_volume.VOLUME_NAME for m in plain.user_monitors)
    with_air = two_fluids(tmp_path / "b")
    snap = snapshot(with_air)
    basis = solve_basis(snap, "m", "j", "e")
    assert snap.two_phase is not None
    named = dataclasses.replace(
        snap,
        two_phase=dataclasses.replace(
            snap.two_phase, heavy=dataclasses.replace(snap.two_phase.heavy, label="brine")
        ),
    )
    assert solve_basis(named, "m", "j", "e") == basis
    with_air.execute("fluids.free_surface", surface_tension="0.05 [N/m]")
    assert solve_basis(snapshot(with_air), "m", "j", "e") != basis


def test_two_equal_densities_are_refused(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    region = session.require_project().get("/regions/fluid")
    twin = session.execute("material.duplicate", material=region.params["material"])["id"]
    status = session.execute("fluids.free_surface", second_fluid=twin)
    assert "same density" in status["problem"]
    with pytest.raises(SolveInvalid, match="same density"):
        snapshot(session)


def test_the_capillary_step_by_hand() -> None:
    """Water and air on 1 mm cells: sqrt(1000 x 1e-9 / (4 pi x 0.072)) = 1.0513 ms."""
    assert capillary_step(1000.0, 0.072, 1e-3) == pytest.approx(1.0513e-3, rel=1e-4)
    assert capillary_step(1000.0, 0.0, 1e-3) == 0.0


# ---------------------------------------------------------------- the case


def tank(**changes: Any) -> SolveSnapshot:
    """A tank with an inlet, an open top and a wetted wall, as the snapshot builder makes it."""
    case = TwoPhaseCase(
        heavy=PhaseFluid("water", 998.0, 1.0e-3),
        light=PhaseFluid("air", 1.2, 1.8e-5),
        sigma=0.072,
        gravity=(0.0, 0.0, -9.81),
        fill=Fill("level", level=0.05),
        max_delta_t=1e-3,
    )
    snap = SolveSnapshot(
        settings_id="n_1",
        engine=vof.ENGINE,
        turbulence="laminar",
        iterations=500,
        write_interval=50,
        residual_target=1e-3,
        nu=1.0e-3 / 998.0,
        rho=998.0,
        patches=(
            PatchCondition(
                "inlet", "patch", "velocity_inlet", velocity=(0.1, 0.0, 0.0), phase_fraction=1.0
            ),
            PatchCondition("top", "patch", "pressure_outlet", pressure=0.0, phase_fraction=0.0),
            PatchCondition("walls", "wall", "wall", contact_angle=math.radians(45)),
            PatchCondition("floor", "wall", "wall", contact_angle=math.pi / 2),
        ),
        monitor_patches=("inlet", "top"),
        transient=True,
        delta_t=1e-3,
        end_time=1.0,
        max_courant=0.5,
        write_time=0.05,
        p_ref=0.0,
        two_phase=case,
    )
    return phase_volume.with_phase_monitors(dataclasses.replace(snap, **changes))


def filled(fill: Fill, gravity: tuple[float, float, float] = (0.0, 0.0, -9.81)) -> SolveSnapshot:
    base = tank()
    assert base.two_phase is not None
    return dataclasses.replace(
        base, two_phase=dataclasses.replace(base.two_phase, fill=fill, gravity=gravity)
    )


@pytest.mark.parametrize("cores", [1, 4])
def test_the_goldens(cores: int) -> None:
    files, steps = case_for(tank(cores=cores))
    files["steps.json"] = json.dumps(steps, indent=1) + "\n"
    folder = GOLDEN / f"tank_{cores}"
    if os.environ.get("STOKES_UPDATE_GOLDEN"):
        for name, text in files.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
    held = {
        p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8")
        for p in folder.rglob("*")
        if p.is_file()
    }
    assert files == held


def test_the_fill_runs_first_and_only_on_a_fresh_start() -> None:
    _files, steps = case_for(tank(cores=4))
    assert [s["name"] for s in steps] == ["fill", "decomposePar", "solve", "reconstructPar"]
    assert [s["name"] for s in vof.without_fill(steps)] == [
        "decomposePar",
        "solve",
        "reconstructPar",
    ]


def test_a_level_follows_gravity() -> None:
    def zone(gravity: tuple[float, float, float]) -> str:
        text = case_for(filled(Fill("level", level=0.2), gravity))[0]["system/setFieldsDict"]
        return " ".join(text.split("zones")[1].split())

    assert "max (1e+300 1e+300 0.2)" in zone((0.0, 0.0, -9.81))
    # Gravity up x: "below" is towards +x, and the level is measured the other way.
    assert "min (-0.2 -1e+300 -1e+300)" in zone((9.81, 0.0, 0.0))
    tilted = zone((-9.81, 0.0, -9.81))
    half = 0.2 / math.sqrt(2)
    assert "type cylinder" in tilted and f"{half:.12f}"[:10] in tilted


def test_every_shape_is_written_and_a_bubble_is_the_lighter_fluid() -> None:
    def text(fill: Fill) -> str:
        return " ".join(case_for(filled(fill))[0]["system/setFieldsDict"].split())

    ball = text(Fill("sphere", centre=(0.0, 0.0, 0.1), radius=0.01, inside="light"))
    assert "defaultValues { alpha.heavy 1.0; }" in ball
    assert "centre (0.0 0.0 0.1); radius 0.01; values { alpha.heavy 0.0; }" in ball
    body = case_for(filled(Fill("body", surface="solid fill\nendsolid fill\n")))[0]
    assert vof_setup.FILL_SURFACE in body
    assert "zones" not in text(Fill("none"))


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"transient": False}, "always transient"),
        ({"energy": True}, "no temperature"),
        ({"density_model": "boussinesq"}, "density constant"),
        ({"turbulence": "kOmegaSST"}, "laminar only"),
        ({"pressure_solver": "gpu"}, "pressure on the CPU"),
        ({"initial": InitialFields(potential=True)}, "potential flow"),
    ],
)
def test_what_it_cannot_do_is_refused_by_name(change: dict[str, Any], words: str) -> None:
    with pytest.raises(CompileUnsupported, match=words):
        vof.write(tank(**change))


def test_a_mass_flow_outlet_a_zero_gravity_and_another_engine_are_refused() -> None:
    base = tank()
    outlet = PatchCondition("top", "patch", "mass_flow_outlet", mass_flow=1.0)
    with pytest.raises(CompileUnsupported, match="mass flow outlet"):
        vof.write(
            dataclasses.replace(base, patches=(outlet, *base.patches[2:]), monitor_patches=())
        )
    with pytest.raises(CompileInvalid, match="needs gravity"):
        vof.write(filled(Fill("none"), (0.0, 0.0, 0.0)))
    with pytest.raises(CompileInvalid, match="two fluids"):
        vof.write(tank(two_phase=None))


def test_several_regions_are_refused_by_name(tmp_path: Path) -> None:
    from stokes.run.two_phase import refuse_regions

    session = two_fluids(tmp_path)
    node = session.require_project().get(SETTINGS)
    with pytest.raises(CompileUnsupported, match="one region"):
        refuse_regions(node, {"regions": [{"name": "a"}, {"name": "b"}]})


# ---------------------------------------------------------------- the agent


def test_the_agent_runs_the_fill_with_no_argument_and_the_solver_by_name() -> None:
    import re

    from stokes_agent.extract import fields_for, units_for
    from stokes_agent.flags import ALLOWED_FLAGS, PINNED_ARGV
    from stokes_agent.jobs import ALLOWED_UTILITIES, SPLITTERS

    assert PINNED_ARGV["setFields"] == () and "setFields" in ALLOWED_UTILITIES
    assert "setFields" in SPLITTERS  # a wall's contactAngle is read through the generic fields
    pattern = ALLOWED_FLAGS["foamRun"]["-solver"].pattern
    assert pattern is not None and re.fullmatch(pattern, vof.SOLVER)
    assert "alpha.heavy" in fields_for(vof.ENGINE)
    assert units_for(vof.ENGINE)["p"] == "Pa"


def test_the_agent_lint_accepts_the_case() -> None:
    from stokes_agent.lint import lint_text

    for cores in (1, 4):
        for name, text in case_for(tank(cores=cores))[0].items():
            assert not lint_text(name, text), name


def test_a_pure_number_starts_from_another_run() -> None:
    from stokes_agent.start_fields import _dimensions

    assert _dimensions("dimensions      [];\n") == (0.0,) * 7
    assert _dimensions("dimensions [0 0 0 0 0 0 0];\n") == (0.0,) * 7


# ---------------------------------------------------------------- what is read from a run


def test_the_volume_is_balanced_against_the_openings() -> None:
    """Filled at 2 m3/s for two steps of 0.5 s, of which a hundredth is missing at the end."""
    volume = phase_volume.rows_of(["# Time volIntegrate\n0 1\n0.5 2\n1 2.97\n"])
    outflow = phase_volume.rows_of(["0 0\n0.5 -2\n1 -2\n"])
    found = phase_volume.balance(volume, outflow)
    assert found is not None
    assert found["left"] == pytest.approx(-2.0)
    assert found["unaccounted"] == pytest.approx(-0.03)
    assert found["percent"] == pytest.approx(-100 * 0.03 / 2.97)
    text = phase_volume.sentence("water", found, openings=True)
    assert text == "water volume agrees with its inflow and outflow to 1 %"
    closed = phase_volume.balance([(0.0, 1.0), (1.0, 0.9998)], [])
    assert closed is not None
    assert phase_volume.sentence("water", closed, openings=False) == "water volume changed 0.02 %"
    assert phase_volume.balance([(0.0, 1.0)], []) is None


def test_a_run_that_is_going_compares_the_same_step() -> None:
    found = phase_volume.balance([(0.0, 1.0), (1.0, 2.0), (2.0, 3.0)], [(0.0, 0.0), (1.0, -1.0)])
    assert found is not None and found["time"] == 1.0
    assert found["unaccounted"] == pytest.approx(0.0)


def test_the_level_on_a_line_and_on_a_wall() -> None:
    """A unit square in xz, one column of two cells: a fraction falling from 1 at z = 0.4 to 0 at
    z = 0.6 crosses one half at z = 0.5."""
    import numpy as np

    from stokes.post.level import crossings, highest

    heights = [0.0, 0.4, 0.6, 1.0]
    positions = np.array([[x, 0.0, z] for z in heights for x in (0.0, 1.0)])
    values = np.array([v for v in (1.0, 1.0, 0.0, 0.0) for _ in range(2)])
    triangles = np.array(
        [t for n in (0, 2, 4) for t in ((n, n + 1, n + 3), (n, n + 3, n + 2))], dtype="int64"
    )
    up, normal = (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)
    for x in (0.0, 0.3, 1.0):
        found, bottom, top = crossings(positions, triangles, values, (x, 0.0, 0.7), up, normal)
        assert found == pytest.approx([0.5]) and (bottom, top) == (0.0, 1.0)
    assert highest(positions, triangles, values, up) == pytest.approx(0.5)
    assert highest(positions, triangles, 0.0 * values, up) is None
    with pytest.raises(ValueError, match="does not meet"):
        crossings(positions, triangles, values, (3.0, 0.0, 0.5), up, normal)


def test_the_monitors_read_the_level_and_the_share() -> None:
    from stokes.compile.monitors import functions, reading
    from stokes.compile.snapshot import MonitorSpec

    gauge = MonitorSpec(name="g", kind="point", field="liquid_level", position=(0.0, 0.0, 0.1))
    texts = [f.call for f in functions(tank(user_monitors=(gauge,)))]
    assert any("interfaceHeight(" in t and "alpha=alpha.heavy" in t for t in texts)
    assert any("volIntegrate(" in t for t in texts)
    assert any("fields=(alphaPhi.heavy)" in t and 'patch="(inlet|top)"' in t for t in texts)
    assert reading(gauge).file == "height.dat"
