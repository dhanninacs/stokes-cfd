"""`monitor.*` and `results.forces` through the API (ADR-0023 addendum 2026-12-15).

The set-up is a real box duct (100 x 10 x 10 mm) with an inlet, an outlet and walls, so a point is
judged against geometry and a boundary is the kind the user gave it. No solver runs here: the engine
check of the same path is `tests/engine/test_monitors_engine.py`.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import tools.e2e_support as support
from stokes.api import Session
from stokes.api.commands.results_forces import results_forces  # noqa: F401 - registers it
from stokes.api.journal import Journal, replay
from stokes.compile.snapshot import PatchCondition, SolveSnapshot
from stokes.errors import StokesError
from stokes.run.monitor_specs import build
from stokes.run.records import RunRecord
from stokes.run.snapshot import solve_basis
from stokes.run.store import RunStore


@pytest.fixture(scope="module")
def duct(tmp_path_factory: pytest.TempPathFactory) -> tuple[Session, Path]:
    root = tmp_path_factory.mktemp("monitors")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(support, "LENGTH_MM", 100)
        patch.setattr(support, "SIDE_MM", 10)
        session = Session(journal_path=root / "journal.jsonl")
        support.duct_project(session, root / "duct")
    session.execute("solve.configure", values={})
    return session, root / "journal.jsonl"


@pytest.fixture
def session(duct: tuple[Session, Path]) -> Any:
    """The duct with no monitors: what a test adds is taken back, so each starts clean."""
    live = duct[0]
    yield live
    for monitor in live.execute("monitor.list")["monitors"]:
        live.execute("monitor.remove", monitor=monitor["id"])


def drop(session: Session, **more: Any) -> dict[str, Any]:
    return session.execute(
        "monitor.create",
        kind="surface",
        operation="difference",
        field="p",
        boundaries=["inlet"],
        against=["outlet"],
        **more,
    )


def snapshot(**changes: Any) -> SolveSnapshot:
    values: dict[str, Any] = {
        "settings_id": "s",
        "engine": "of14.incompressibleFluid",
        "turbulence": "laminar",
        "iterations": 100,
        "write_interval": 50,
        "residual_target": 1e-3,
        "nu": 1e-5,
        "rho": 2.0,
        "patches": (
            PatchCondition("inlet", "patch", "velocity_inlet", velocity=(0.1, 0, 0)),
            PatchCondition("outlet", "patch", "pressure_outlet", pressure=0.0),
            PatchCondition("walls", "wall", "wall"),
        ),
    }
    return SolveSnapshot(**{**values, **changes})


def built(session: Session, **changes: Any) -> SolveSnapshot:
    settings = session.require_project().get("/solver/settings")
    return build(session, settings, snapshot(**changes), {})


# ---------------------------------------------------------------- create, change, remove


def test_a_monitor_is_one_undo_step_and_names_itself(session: Session) -> None:
    made = drop(session, stop=True, tolerance=1e-4, window=20)
    assert (made["name"], made["problem"]) == ("pressure_drop", "")
    assert [b["name"] for b in made["boundaries"]] == ["inlet"]
    assert drop(session)["name"] == "pressure_drop_2"
    session.execute("history.undo")
    session.execute("history.undo")
    assert session.execute("monitor.list")["monitors"] == []
    session.execute("history.redo")
    assert [m["id"] for m in session.execute("monitor.list")["monitors"]] == [made["id"]]


def test_a_change_is_checked_and_a_refused_one_changes_nothing(session: Session) -> None:
    made = drop(session)
    changed = session.execute(
        "monitor.set", monitor="pressure_drop", name="dp", operation="area_average", window=10
    )
    assert (changed["id"], changed["name"], changed["window"]) == (made["id"], "dp", 10)
    with pytest.raises(StokesError) as caught:
        session.execute("monitor.set", monitor="dp", name="other", field="T")
    assert caught.value.code == "monitor.field_unavailable"
    listed = session.execute("monitor.list")["monitors"]
    assert [(m["name"], m["field"]) for m in listed] == [("dp", "p")]


POINT: dict[str, Any] = {"kind": "point", "field": "p"}
FORCE: dict[str, Any] = {"kind": "force", "boundaries": ["walls"]}


@pytest.mark.parametrize(
    ("params", "code", "words"),
    [
        ({**POINT, "position": [0.2, 0.005, 0.005]}, "monitor.point_outside", "nearest is box"),
        ({**POINT, "field": "T", "position": [0, 0, 0]}, "monitor.field_unavailable", "U_mag"),
        ({**FORCE, "boundaries": ["inlet"]}, "monitor.invalid", "not a wall"),
        ({**FORCE, "direction": [0, 0, 0]}, "monitor.invalid", "direction"),
        ({**FORCE, "quantity": "force_coefficient"}, "monitor.reference_missing", "velocity"),
        ({"kind": "surface", "boundaries": ["door"]}, "monitor.boundary_missing", "inlet"),
        ({"kind": "surface"}, "monitor.invalid", "boundary"),
        ({"kind": "volume", "operation": "integral"}, "monitor.invalid", "average"),
        ({"kind": "line"}, "monitor.invalid", "point"),
        ({**FORCE, "name": "2 bad"}, "monitor.name_invalid", "letter"),
        ({**FORCE, "stop": True, "tolerance": 3.0}, "monitor.invalid", "fraction"),
    ],
)
def test_what_cannot_be_measured_is_refused_with_the_way_on(
    session: Session, params: dict[str, Any], code: str, words: str
) -> None:
    with pytest.raises(StokesError, match=words) as caught:
        session.execute("monitor.create", **params)
    assert caught.value.code == code
    assert session.execute("monitor.list")["monitors"] == []


def test_a_taken_name_and_an_unknown_monitor_are_said(session: Session) -> None:
    drop(session, name="dp")
    for method, params, code in (
        ("monitor.create", {**FORCE, "name": "dp"}, "monitor.name_taken"),
        ("monitor.remove", {"monitor": "nope"}, "monitor.unknown"),
    ):
        with pytest.raises(StokesError) as caught:
            session.execute(method, **params)
        assert caught.value.code == code


def test_a_point_takes_quantities_and_is_judged_by_the_geometry(session: Session) -> None:
    made = session.execute(
        "monitor.create", kind="point", field="U_x", position=["50 [mm]", "5 [mm]", 0.005]
    )
    assert made["position"] == pytest.approx([0.05, 0.005, 0.005])


def test_a_click_gives_the_boundary_and_a_point_in_the_fluid(session: Session) -> None:
    on_wall = session.execute("monitor.pick", point=[0.05, 0.005, 0.01])
    assert on_wall["boundary"]["name"] == "walls"
    assert on_wall["inside"] == pytest.approx([0.05, 0.005, 0.005], abs=1e-6)
    on_inlet = session.execute("monitor.pick", point=[0.0, 0.004, 0.006])
    assert on_inlet["boundary"]["name"] == "inlet"
    assert on_inlet["inside"] == pytest.approx([0.05, 0.004, 0.006], abs=1e-6)


def test_the_list_says_what_the_engine_can_do(session: Session) -> None:
    said = session.execute("monitor.list")
    assert (said["during_run"], said["can_stop"], said["stop_rule"]) == (True, True, "any")
    assert said["fields"][0] == {"name": "p", "unit": "Pa"}
    session.execute("solve.configure", values={"engine": "coupled.simple", "stop_rule": "all"})
    try:
        after = session.execute("monitor.list")
        assert (after["during_run"], after["can_stop"], after["stop_rule"]) == (False, False, "all")
    finally:
        session.execute("history.undo")


def test_monitors_replay_from_the_journal(duct: tuple[Session, Path], tmp_path: Path) -> None:
    session, journal = duct
    made = drop(session, name="replayed")
    session.execute("monitor.set", monitor="replayed", window=12)
    session.execute("monitor.create", **FORCE, name="gone")
    session.execute("monitor.remove", monitor="gone")
    path = tmp_path / "copy"
    session.execute("project.save_as", path=str(path))
    again = Session()
    again.execute("project.open", path=session.execute("project.info")["path"])
    again.execute("monitor.remove", monitor="replayed")
    records = [r for r in Journal.read(journal) if r["command"].startswith("monitor.")]
    start = max(i for i, r in enumerate(records) if r.get("params", {}).get("name") == "replayed")
    replay(again, records[start:])
    listed = again.execute("monitor.list")["monitors"]
    assert [(m["id"], m["name"], m["window"]) for m in listed] == [(made["id"], "replayed", 12)]
    session.execute("monitor.remove", monitor="replayed")


# ---------------------------------------------------------------- what the writer is given


def test_the_solvers_numbers_become_the_users(session: Session) -> None:
    drop(session)
    for operation, boundary in (("flow_rate", "inlet"), ("flow_rate", "outlet")):
        session.execute(
            "monitor.create", kind="surface", operation=operation, boundaries=[boundary]
        )
    session.execute(
        "monitor.create",
        **FORCE,
        quantity="force_coefficient",
        direction=[0, 0, 2],
        reference_velocity="0.1 [m/s]",
        reference_area="1 [cm^2]",
    )
    dp, inflow, outflow, drag = built(session).user_monitors
    assert (dp.scale, dp.unit, dp.label) == (2.0, "Pa", "Pressure drop, inlet to outlet")
    assert (inflow.scale, inflow.unit, inflow.label) == (-1.0, "m3/s", "Flow into inlet")
    assert (outflow.scale, outflow.label) == (1.0, "Flow out of outlet")
    assert drag.scale == pytest.approx(1 / (0.5 * 2.0 * 0.01 * 1e-4))
    assert (drag.direction, drag.density) == ((0.0, 0.0, 1.0), 2.0)
    assert drag.label == "Force coefficient on walls, along z"


def test_the_energy_engines_pressure_is_read_as_gauge(session: Session) -> None:
    session.execute("monitor.create", kind="surface", field="p", boundaries=["inlet"])
    drop(session)
    average, dp = built(session, engine="of14.fluid", energy=True).user_monitors
    assert (average.offset, average.scale) == (101325.0, 1.0)
    assert dp.offset == 0.0  # the two absolute pressures already cancel


def test_the_case_is_checked_again_when_it_is_written(session: Session) -> None:
    drop(session)
    without = tuple(p for p in snapshot().patches if p.name != "outlet")
    with pytest.raises(StokesError, match="outlet") as caught:
        built(session, patches=without)
    assert caught.value.code == "monitor.boundary_missing"


def test_a_monitor_moves_the_basis_and_its_averaging_window_does_not(session: Session) -> None:
    def basis() -> str:
        return solve_basis(built(session), "m", "j", "e")

    bare = basis()
    assert bare == solve_basis(snapshot(), "m", "j", "e")
    drop(session)
    watched = basis()
    assert watched != bare
    session.execute("monitor.set", monitor="pressure_drop", window=77)
    session.execute("solve.configure", values={"stop_rule": "all"})
    assert basis() == watched
    session.execute("monitor.set", monitor="pressure_drop", stop=True)
    assert basis() != watched
    session.execute("solve.configure", values={"stop_rule": "any"})


# ---------------------------------------------------------------- a run's record


def finished(session: Session, **changes: Any) -> RunStore:
    store = RunStore.of(session)
    values: dict[str, Any] = {
        "id": "r_0000abcd",
        "state": "running",
        "engine": "of14.incompressibleFluid",
        "job": "j_1",
        "host": "local",
        "fluids": {"": {"density": 2.0, "nu": 1e-3, "p_ref": 0.0}},
    }
    store.add(RunRecord(**{**values, **changes}))
    return store


def test_a_run_that_ends_on_a_monitor_is_converged_and_says_so(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = finished(session)
    monkeypatch.setattr(store, "fetch_fields", lambda run_id: "")
    measured = [
        {
            "name": "drop",
            "label": "Pressure drop",
            "unit": "Pa",
            "value": 3.0,
            "average": 2.9,
            "averaged": 50,
        }
    ]
    store.finish(
        "r_0000abcd",
        state="done",
        report={"iterations": 40, "converged": False, "converged_on": ["drop"]},
        history=(),
        monitors={},
        status={},
        user_monitors=measured,
    )
    status = session.execute("run.status", run="r_0000abcd")
    assert (status["state"], status["converged_on"]) == ("done", ["drop"])
    assert status["user_monitors"][0]["value"] == 3.0
    from stokes.post.report import monitor_lines

    record = store.record("r_0000abcd")
    assert monitor_lines(record) == (
        (
            "drop (Pressure drop)",
            "3 Pa; average of the last 50: 2.9 Pa; the run converged on it",
        ),
    )


WALL = {
    "pressure": [1.0, 0.0, 0.0],
    "viscous": [0.5, 0.0, 0.0],
    "moment_pressure": [0.0, 0.0, 0.0],
    "moment_viscous": [0.0, 0.0, 0.0],
    "area": 0.1,
}


def test_the_forces_are_arithmetic_on_what_the_host_read_once(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[dict[str, Any]] = []

    class Runner:
        def call(self, method: str, **params: Any) -> dict[str, Any]:
            asked.append({"method": method, **params})
            return {"time": "40", "walls": {"walls": WALL, "lid": WALL}}

    from stokes.run.hosts import HostRegistry

    monkeypatch.setattr(HostRegistry, "runner", lambda self, name: Runner())
    finished(session, id="r_0000beef", state="done")
    found = session.execute(
        "results.forces",
        run="r_0000beef",
        wait=True,
        direction=[2, 0, 0],
        centre=[0.0, 1.0, 0.0],
        reference_velocity=1.0,
        reference_area=0.5,
        reference_length=2.0,
    )
    assert found["total"]["total"] == [3.0, 0.0, 0.0]
    # M = -c x F = -(0 1 0) x (3 0 0) = (0 0 3).
    assert found["total"]["moment"] == pytest.approx([0.0, 0.0, 3.0])
    assert found["along"]["viscous"] == 1.0
    assert found["coefficients"]["force"] == pytest.approx(3.0 / (0.5 * 2.0 * 1.0 * 0.5))
    one = session.execute("results.forces", run="r_0000beef", walls=["lid"])
    assert one["total"]["total"] == [1.5, 0.0, 0.0]
    assert len(asked) == 1 and asked[0]["density"] == 2.0
    with pytest.raises(StokesError, match="lid"):
        session.execute("results.forces", run="r_0000beef", walls=["roof"])


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"engine": "of14.external"}, "imported case"),
        ({"fluids": {"": {"density": 0.0, "nu": 1e-5, "p_ref": 1e5}}}, "gas"),
        ({"fluids": {}}, "run it again"),
        ({"state": "failed"}, "no solved fields"),
    ],
)
def test_forces_that_cannot_be_read_say_why(
    session: Session, changes: dict[str, Any], words: str
) -> None:
    finished(session, **{"id": "r_0000cafe", "state": "done", **changes})
    with pytest.raises(StokesError, match=words) as caught:
        session.execute("results.forces", run="r_0000cafe")
    assert caught.value.code == "results.forces_unavailable"
    RunStore.of(session).clear("r_0000cafe")


# ---------------------------------------------------------------- the agent's sums

MESH = {
    "points": "8\n(\n(0 0 0)\n(2 0 0)\n(2 1 0)\n(0 1 0)\n(0 0 1)\n(2 0 1)\n(2 1 1)\n(0 1 1)\n)",
    "faces": "6\n(\n4(0 4 7 3)\n4(1 2 6 5)\n4(0 1 5 4)\n4(3 7 6 2)\n4(0 3 2 1)\n4(4 5 6 7)\n)",
    "owner": "6\n(\n0\n0\n0\n0\n0\n0\n)",
    "neighbour": "0\n(\n)",
    "boundary": "2\n(\nends { type patch; nFaces 2; startFace 0; }\n"
    "walls { type wall; nFaces 4; startFace 2; }\n)",
}


def one_cell(job: Path) -> None:
    """One cell, 2 x 1 x 1 m, p/rho = 3 and U = (0.4 0 0) in it, at rest on its four walls."""
    mesh = job / "constant" / "polyMesh"
    mesh.mkdir(parents=True)
    for name, text in MESH.items():
        (mesh / name).write_text(f"FoamFile {{ format ascii; }}\n{text}\n")
    at = job / "10"
    at.mkdir()
    head = "FoamFile {{ format ascii; }}\ndimensions [0 2 -2 0 0 0 0];\n"
    walls = "boundaryField {{ ends {{ type zeroGradient; }} walls {{ type {}; }} }}\n"
    (at / "p").write_text(
        (head + "internalField uniform 3;\n" + walls).format("zeroGradient").replace("{{", "{")
    )
    (at / "U").write_text(
        (head + "internalField uniform (0.4 0 0);\n" + walls).format("noSlip").replace("{{", "{")
    )


def test_the_force_on_one_cell_is_the_hand_calculation(tmp_path: Path) -> None:
    """Four walls of 2 m2, half a metre from the centre: the pressures cancel, and the shear is
    mu dU/dn A = (2 x 0.1) x (0.4 / 0.5) x 2 = 0.32 N on each, 1.28 N in all."""
    from stokes_agent.forces import wall_forces

    one_cell(tmp_path)
    found = wall_forces(tmp_path, "10", nu=0.1, density=2.0)
    assert list(found) == ["walls"]
    assert found["walls"]["viscous"] == pytest.approx([1.28, 0.0, 0.0])
    assert found["walls"]["pressure"] == pytest.approx([0.0, 0.0, 0.0], abs=1e-12)
    assert found["walls"]["area"] == pytest.approx(8.0)


def test_job_forces_answers_and_refuses(tmp_path: Path) -> None:
    from stokes_agent.server import AgentServer

    one_cell(tmp_path)

    class Store:
        def job_dir(self, job: str) -> Path:
            return tmp_path

    server = AgentServer.__new__(AgentServer)
    server._job_store = Store  # type: ignore[assignment,return-value,method-assign]
    found = asyncio.run(server._job_forces("j_1", 0.1, 2.0))
    assert (found["time"], list(found["walls"])) == ("10", ["walls"])
    for bad in ({"density": 0.0}, {"region": "../x"}, {"time": "../10"}):
        with pytest.raises(StokesError):
            asyncio.run(server._job_forces(**{"job": "j_1", "nu": 0.1, "density": 2.0, **bad}))


# ---------------------------------------------------------------- end when settled


def test_settle_makes_the_monitors_a_flow_suggests_in_one_step(
    duct: tuple[Session, Path], session: Session
) -> None:
    start = len(list(Journal.read(duct[1])))
    said = session.execute("monitor.settle")
    assert said == {"on": True, "monitors": ["pressure_drop"], "made": ["pressure_drop"]}
    listed = session.execute("monitor.list")
    only = listed["monitors"][0]
    settled = {"stop": True, "tolerance": 0.002, "window": 50, "problem": ""}
    assert listed["stop_rule"] == "watched" and settled.items() <= only.items()
    snap = built(session)
    assert (snap.stop_rule, snap.user_monitors[0].tolerance) == ("watched", 0.002)
    records = list(Journal.read(duct[1]))[start:]
    session.execute("history.undo")
    after = session.execute("monitor.list")
    assert (after["monitors"], after["stop_rule"]) == ([], "any")
    replay(session, records)
    found = session.execute("monitor.list")["monitors"]
    assert [m["id"] for m in found] == [only["id"]], "a journal makes the same monitor"


def test_settle_watches_the_monitors_there_are_and_lets_go_again(session: Session) -> None:
    drop(session, name="mine", tolerance=0.1)
    said = session.execute("monitor.settle", tolerance=0.004, window=30)
    assert (said["monitors"], said["made"]) == (["mine"], [])
    mine = session.execute("monitor.list")["monitors"][0]
    assert (mine["stop"], mine["tolerance"], mine["window"]) == (True, 0.004, 30)
    assert session.execute("monitor.settle", on=False)["monitors"] == []
    listed = session.execute("monitor.list")
    assert (listed["monitors"][0]["stop"], listed["stop_rule"]) == (False, "any")


def test_a_temperature_is_held_to_a_twentieth(session: Session) -> None:
    session.execute("solve.configure", values={"energy": True, "engine": "of14.fluid"})
    try:
        said = session.execute("monitor.settle")
        assert said["made"] == ["pressure_drop", "T_outlet"]
        found = {m["name"]: m["tolerance"] for m in session.execute("monitor.list")["monitors"]}
        assert found == pytest.approx({"pressure_drop": 0.002, "T_outlet": 0.0001})
    finally:
        session.execute(
            "solve.configure", values={"energy": False, "engine": "of14.incompressibleFluid"}
        )


@pytest.mark.parametrize(
    ("given", "why"),
    [
        ({"tolerance": 1.5}, "between 0 and 1"),
        ({"window": 1}, "2 iterations or more"),
        ({"node_ids": ["x"]}, "not free node ids"),
    ],
)
def test_settle_refuses_what_it_cannot_use(
    session: Session, given: dict[str, Any], why: str
) -> None:
    with pytest.raises(StokesError, match=why):
        session.execute("monitor.settle", **given)
    assert session.execute("monitor.list")["monitors"] == []


def test_a_run_that_cannot_be_watched_says_so(session: Session) -> None:
    session.execute("solve.configure", values={"engine": "gpu.simple"})
    try:
        with pytest.raises(StokesError, match="only after it has finished"):
            session.execute("monitor.settle")
    finally:
        session.execute("solve.configure", values={"engine": "of14.incompressibleFluid"})
