"""Design points that run CFD, with the mesher and the solver stood in for.

The copies, the order, the notes, reuse, failure, cancel, restart and the events are real; the real
thing runs in `tests/engine/test_design_points_engine.py`.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session, private_runs
from stokes.api.design_runs import DesignRuns
from stokes.errors import StokesError
from stokes.explore.definition import read_definition
from stokes.explore.engine_run import base_key, in_mesh_order, point_key
from stokes.explore.evaluate import PointRequest
from stokes.model import Project
from stokes.run.records import RunRecord
from stokes.run.store import RunStore

INLET = "/regions/fluid/boundaries/inlet.velocity"


@pytest.fixture
def duct(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    monkeypatch.syspath_prepend(str(Path(__file__).parent.parent))
    from tools.e2e_support import duct_project

    session = Session()
    made = duct_project(session, tmp_path / "duct.stokes")
    air = session.execute("material.create", name="air", kind="fluid", template="gas")
    session.execute("region.assign", target=made["part"], material=air["id"], name="fluid")
    session.execute("project.save")
    session.execute("study.create", name="sweep", engine="run")
    session.execute(
        "study.add_variable", study="sweep", parameter=INLET, values=[1.0, 2.0, 3.0], name="U"
    )
    session.execute("study.add_response", study="sweep", expression="run.pressure_drop", name="dp")
    return session


class Solver:
    """A stand-in: each solve's pressure drop is ten times the inlet speed it was given."""

    def __init__(self) -> None:
        self.meshed: list[float] = []
        self.solved: list[float] = []
        self.fail_at: float | None = None
        self.reached, self.go_on = threading.Event(), threading.Event()
        self.hold_at: float | None = None

    def mesh(self, session: Session, *, force: bool, noted: Any, check: Any) -> dict[str, Any]:
        size = session.require_project().get("/mesh/settings").params["base_size"].value
        noted(f"m{len(self.meshed)}", "local")
        # Reuse is the mesh service's; here a size meshed before in this project is kept.
        reused = not force and self.meshed[-1:] == [size]
        if not reused:
            self.meshed.append(size)
        return {"cells": 1000, "ok": True, "state": "done", "reused": reused}

    def solve(
        self, session: Session, host: str, *, force: bool, noted: Any, check: Any
    ) -> dict[str, Any]:
        speed = session.require_project().get(INLET.rpartition(".")[0]).params["velocity"].value
        noted(f"j{len(self.solved)}")
        if speed == self.hold_at:
            self.reached.set()
            assert self.go_on.wait(30)
            check()
        if speed == self.fail_at:
            raise private_runs.PrivateRunFailed("the solve did not finish: it diverged")
        self.solved.append(speed)
        store = RunStore.of(session)
        record = store.add(
            RunRecord(
                id=store.new_id(),
                name="duct",
                state="done",
                engine="of14.incompressibleFluid",
                density=10.0,
                mesh_basis="basis",
                monitors={
                    "inlet": {"flow_rate": -speed, "p_mean": speed},
                    "outlet": {"flow_rate": speed, "p_mean": 0.0},
                },
            )
        )
        return {"id": record.id, "state": "done", "iterations": 5, "converged": True}


@pytest.fixture
def solver(monkeypatch: pytest.MonkeyPatch) -> Solver:
    made = Solver()
    monkeypatch.setattr(private_runs, "make_mesh", made.mesh)
    monkeypatch.setattr(private_runs, "solve", made.solve)
    return made


def _outputs(session: Session) -> list[float | None]:
    rows = session.execute("study.results", study="sweep")["points"]
    return [r["outputs"].get("dp") for r in rows]


def test_a_sweep_meshes_once_and_solves_each_point(duct: Session, solver: Solver) -> None:
    heard: list[tuple[str, dict[str, Any]]] = []
    duct.events.subscribe("*", lambda name, data: heard.append((name, data)))
    duct.execute("study.generate", study="sweep")
    before = [n.to_json() for n in duct.require_project().get("/regions").children]
    done = duct.execute("study.update", study="sweep")
    assert (done["done"], done["failed"], done["status"]) == (3, 0, "done")
    assert len(solver.meshed) == 1 and solver.solved == [1.0, 2.0, 3.0]
    assert _outputs(duct) == [10.0, 20.0, 30.0], "in Pa, with the run's own density"
    assert [n.to_json() for n in duct.require_project().get("/regions").children] == before
    steps = [d["step"] for n, d in heard if n == "study.step" and d["index"] == 0]
    assert steps == ["wait", "mesh", "solve", "results"]
    states = [(d["index"], d["status"]) for n, d in heard if n == "study.point"]
    assert states[:2] == [(0, "running"), (0, "done")]

    found = duct.execute("study.results", study="sweep")
    assert found["stale"] == [] and found["details"]["1"]["cells"] == 1000
    assert duct.execute("study.update", study="sweep")["evaluated"] == 0, "nothing is left to do"
    # The selected points again: their inputs are unchanged, so their runs are read, not repeated.
    duct.execute("study.update", study="sweep", points=[0, 1])
    assert len(solver.solved) == 3
    duct.execute("study.update", study="sweep", points=[0], force=True)
    assert len(solver.solved) == 4


def test_a_change_to_the_case_makes_points_stale_and_the_varied_value_does_not(
    duct: Session, solver: Solver
) -> None:
    duct.execute("study.generate", study="sweep")
    duct.execute("study.update", study="sweep")
    inlet = INLET.rpartition(".")[0]
    duct.execute("parameter.set", node=inlet, name="velocity", value="9 [m/s]")
    part = next(n for n in duct.require_project().nodes() if n.type == "part")
    duct.execute("parameter.set", node=part.id, name="visible", value=False)
    assert duct.execute("study.results", study="sweep")["stale"] == []
    duct.execute("solve.configure", values={"iterations": 77})
    assert duct.execute("study.results", study="sweep")["stale"] == [0, 1, 2]
    assert duct.execute("study.update", study="sweep")["done"] == 3
    assert duct.execute("study.results", study="sweep")["stale"] == []


def test_a_failed_point_says_why_and_the_rest_go_on(duct: Session, solver: Solver) -> None:
    duct.execute("study.generate", study="sweep")
    solver.fail_at = 2.0
    done = duct.execute("study.update", study="sweep")
    assert (done["done"], done["failed"], done["status"]) == (2, 1, "failed")
    row = duct.execute("study.results", study="sweep")["points"][1]
    assert row["error"] == "the solve did not finish: it diverged"
    solver.fail_at = None
    assert duct.execute("study.update", study="sweep")["evaluated"] == 1
    assert _outputs(duct) == [10.0, 20.0, 30.0]


def test_cancel_stops_and_the_next_update_does_what_is_left(
    duct: Session, solver: Solver, tmp_path: Path
) -> None:
    duct.execute("study.generate", study="sweep")
    solver.hold_at = 2.0
    started = duct.execute("study.update", study="sweep", wait=False)
    assert started["started"] is True and started["points"] == [0, 1, 2]
    assert solver.reached.wait(60)
    assert duct.execute("study.results", study="sweep")["points"][1]["status"] == "running"
    (held,) = duct.execute("run.queue")["running"]
    assert (held["kind"], held["label"]) == ("study", "Study sweep")
    with pytest.raises(StokesError) as refused:
        duct.execute("study.update", study="sweep")
    assert refused.value.code == "explore.study_busy"
    assert len(duct.execute("study.cancel")["cancelled"]) == 1
    solver.go_on.set()
    assert DesignRuns.of(duct).join(60)
    rows = duct.execute("study.results", study="sweep")["points"]
    assert [r["status"] for r in rows] == ["done", "pending", "pending"]
    assert duct.execute("run.queue")["done"][0]["state"] == "cancelled"

    # After a restart: the finished point is in the table on disk and is not solved again.
    duct.execute("project.save")
    second = Session()
    second.execute("project.open", path=str(tmp_path / "duct.stokes"))
    solver.hold_at = None
    solver.solved.clear()
    assert second.execute("study.update", study="sweep")["done"] == 2
    assert solver.solved == [2.0, 3.0]


def test_closing_the_project_keeps_what_is_finished(
    duct: Session, solver: Solver, tmp_path: Path
) -> None:
    duct.execute("study.generate", study="sweep")
    duct.execute("project.save")
    solver.hold_at = 3.0
    duct.execute("study.update", study="sweep", wait=False)
    assert solver.reached.wait(60)
    runs = DesignRuns.of(duct)
    duct.execute("project.close")
    solver.go_on.set()
    assert runs.join(60)
    second = Session()
    second.execute("project.open", path=str(tmp_path / "duct.stokes"))
    rows = second.execute("study.results", study="sweep")["points"]
    assert [r["status"] for r in rows] == ["done", "done", "pending"]


def test_points_of_one_mesh_are_taken_together(duct: Session, solver: Solver) -> None:
    duct.execute(
        "study.add_variable",
        study="sweep",
        parameter="/mesh/settings.base_size",
        values=[0.002, 0.004],
        name="h",
    )
    duct.execute("study.generate", study="sweep")
    done = duct.execute("study.update", study="sweep")
    assert done["done"] == 6 and len(solver.meshed) == 2
    project = duct.require_project()
    definition = read_definition(project, project.get("/studies/sweep"))
    points = [
        PointRequest(i, {"U": u, "h": h}) for i, (u, h) in enumerate([(1, 1), (1, 2), (2, 1)])
    ]
    assert [p.index for p in in_mesh_order(project, definition, points)] == [0, 2, 1]


def test_a_point_is_shown_only_on_the_mesh_it_was_solved_on(
    duct: Session, solver: Solver, monkeypatch: pytest.MonkeyPatch
) -> None:
    from stokes.mesh.service import MeshService

    duct.execute("study.generate", study="sweep")
    with pytest.raises(StokesError) as none:
        duct.execute("study.open_point", study="sweep", index=1)
    assert none.value.code == "study.no_result"
    duct.execute("study.update", study="sweep")
    assert duct.execute("study.open_point", study="sweep", index=1)["shown"] is False
    monkeypatch.setattr(MeshService, "status", lambda self: {"state": "done", "basis": "basis"})
    shown = duct.execute("study.open_point", study="sweep", index=1)
    assert (shown["shown"], shown["name"]) == (True, "sweep 1")
    (kept,) = duct.execute("run.list")["runs"]
    assert kept["id"] == shown["run"]
    assert duct.execute("study.open_point", study="sweep", index=1)["run"] == shown["run"]
    assert len(duct.execute("run.list")["runs"]) == 1


def test_a_run_response_needs_the_run_engine_and_a_known_name(duct: Session) -> None:
    duct.execute("study.create", name="plain")
    with pytest.raises(StokesError, match="set the study's engine to run"):
        duct.execute("study.add_response", study="plain", expression="run.pressure_drop")
    with pytest.raises(StokesError, match="measures no 'torque'"):
        duct.execute("study.add_response", study="sweep", expression="run.torque")
    power = duct.execute(
        "study.add_response", study="sweep", expression="run.pressure_drop * run.flow"
    )
    assert power["params"]["dimension"] == "power"
    limit = duct.execute(
        "study.add_constraint", study="sweep", expression="dp", operator="<=", limit="25 [Pa]"
    )
    assert limit["params"]["dimension"] == "pressure"
    names = [m["expression"] for m in duct.execute("study.measures")["measures"]]
    assert names[:2] == ["run.pressure_drop", "run.flow"] and "run.force.x" in names
    assert "run.outlet_temperature" not in names, "no energy is solved"


def test_the_inputs_are_what_the_case_uses(duct: Session) -> None:
    duct.execute("parameter.define", name="U_in", dimension="velocity", value="2 [m/s]")
    found = {i["parameter"]: i for i in duct.execute("study.inputs")["inputs"]}
    assert next(iter(found)) == "U_in", "the named parameters come first"
    assert found[INLET]["group"] == "flow" and found[INLET]["label"] == "inlet: Velocity"
    assert "/mesh/settings.base_size" in found
    assert "/mesh/settings.first_layer_height" not in found, "zero is not set"
    assert not any(p.startswith("/regions/fluid/boundaries/walls.velocity") for p in found)
    assert not any(p.startswith("/studies") for p in found)


def test_the_inputs_leave_out_what_the_solver_does_not_read(duct: Session) -> None:
    inputs = duct.execute("study.inputs")["inputs"]
    names = {i["parameter"].rpartition(".")[2] for i in inputs}
    assert not names & {"delta_t", "end_time", "write_time", "average_start"}, "steady"
    assert not names & {"T_min", "T_max", "valid_min", "valid_max"}, "bookkeeping"
    labels = [i["label"] for i in inputs]
    assert len(labels) == len(set(labels)), "two inputs read the same"


def test_pasted_points_are_all_read_or_none(duct: Session) -> None:
    rows = duct.execute("study.add_points", study="sweep", points=[{"U": "4 [m/s]"}, {"U": 5}])
    assert [r["inputs"]["U"] for r in rows["points"]] == [4.0, 5.0]
    with pytest.raises(StokesError, match="row 2"):
        duct.execute("study.add_points", study="sweep", points=[{"U": 1}, {"V": 2}])
    assert len(duct.execute("study.results", study="sweep")["points"]) == 2


def test_the_key_leaves_the_varied_value_and_the_looks_out(duct: Session) -> None:
    project = duct.require_project()
    definition = read_definition(project, project.get("/studies/sweep"))
    base = base_key(definition.project, definition.variables)
    changed = Project.from_json(dict(definition.project))
    changed.set_param(INLET.rpartition(".")[0], "velocity", 7.0)
    assert base_key(changed.to_json(), definition.variables) == base
    changed.set_param("/mesh/settings", "base_size", 0.001)
    assert base_key(changed.to_json(), definition.variables) != base
    one, two = ({"U": v} for v in (1.0, 2.0))
    assert point_key(base, one, definition.variables) != point_key(base, two, definition.variables)


def test_clearing_every_point_removes_the_copies(
    duct: Session, solver: Solver, tmp_path: Path
) -> None:
    duct.execute("study.generate", study="sweep")
    duct.execute("study.update", study="sweep")
    folder = tmp_path / "duct.stokes" / "studies"
    assert len(list(folder.glob("*/mesh_*.stokes"))) == 1
    duct.execute("study.clear", study="sweep")
    assert list(folder.glob("*/mesh_*.stokes")) == []
    assert duct.execute("study.results", study="sweep")["details"] == {}
