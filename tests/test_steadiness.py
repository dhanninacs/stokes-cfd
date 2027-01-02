"""The push that shows whether a steady flow is stable: the agent's two halves on a hand-written
mesh, its argument checks, `run.start`'s `push` and `run.stability`'s verdict. The real solver's
part is ``tests/engine/test_stability_engine.py``."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from stokes.api import Session
from stokes.api.commands.run_stability import CHANGE_FILE, verdict
from stokes.errors import StokesError
from stokes.run.errors import SolveInvalid
from stokes.run.store import RunStore
from stokes_agent import steadiness
from stokes_agent.foamascii import FoamReadError, read_field, read_mesh
from stokes_agent.jobs import JobStore, Step
from tests.test_run_commands import FakeRunner, a_mesh, install_fake, session

__all__ = ["session"]  # the fixture, used by name below

HEAD = "FoamFile\n{{\n    format ascii;\n    class {};\n    object {};\n}}\n"


def row_of_cells(case: Path, count: int = 4) -> Path:
    """``count`` unit cubes side by side along x, with a flow along z."""
    points = [(x, y, z) for x in range(count + 1) for y in (0, 1) for z in (0, 1)]

    def at(x: int, y: int, z: int) -> int:
        return 4 * x + 2 * y + z

    def across(x: int) -> list[int]:
        return [at(x, 0, 0), at(x, 1, 0), at(x, 1, 1), at(x, 0, 1)]

    faces = [(across(x + 1), x, x + 1) for x in range(count - 1)]
    outside = [(across(0), 0), (across(count), count - 1)]
    for x in range(count):
        for y in (0, 1):
            outside.append(([at(x, y, 0), at(x + 1, y, 0), at(x + 1, y, 1), at(x, y, 1)], x))
        for z in (0, 1):
            outside.append(([at(x, 0, z), at(x + 1, 0, z), at(x + 1, 1, z), at(x, 1, z)], x))
    every = [f for f, _, _ in faces] + [f for f, _ in outside]
    owner = [o for _, o, _ in faces] + [o for _, o in outside]
    mesh = {
        "points": "\n".join(f"({x} {y} {z})" for x, y, z in points),
        "faces": "\n".join(f"4({' '.join(map(str, f))})" for f in every),
        "owner": "\n".join(map(str, owner)),
        "neighbour": "\n".join(str(n) for _, _, n in faces),
    }
    folder = case / "constant/polyMesh"
    folder.mkdir(parents=True)
    for name, rows in mesh.items():
        size = len(rows.splitlines())
        (folder / name).write_text(HEAD.format("list", name) + f"{size}\n(\n{rows}\n)\n")
    (folder / "boundary").write_text(
        HEAD.format("polyBoundaryMesh", "boundary")
        + f"1\n(\n    walls {{ type wall; nFaces {len(outside)}; startFace {len(faces)}; }}\n)\n"
    )
    return case


def velocity(case: Path, time: str, rows: Any) -> None:
    (case / time).mkdir(exist_ok=True)
    text = "\n".join("({:g} {:g} {:g})".format(*row) for row in rows)
    (case / time / "U").write_text(
        HEAD.format("volVectorField", "U")
        + "dimensions      [0 1 -1 0 0 0 0];\n\n"
        + f"internalField   nonuniform List<vector> \n{len(rows)}\n(\n{text}\n)\n;\n\n"
        + "boundaryField\n{\n    walls\n    {\n        type noSlip;\n    }\n}\n"
    )


def test_the_push_is_a_tenth_from_side_to_side_and_keeps_the_flow_rate(tmp_path: Path) -> None:
    case = row_of_cells(tmp_path / "case")
    velocity(case, "0", [(0, 0, 2)] * 4)
    mesh = read_mesh(case)
    assert np.allclose(steadiness.cell_middles(mesh), [(x + 0.5, 0.5, 0.5) for x in range(4)])
    assert "10%" in steadiness.push(case)
    pushed = read_field(case, "0", "U", mesh).internal
    assert np.allclose(pushed[:, 2], [1.8, 2 * (1 - 0.1 / 3), 2 * (1 + 0.1 / 3), 2.2])
    assert np.allclose(pushed[:, :2], 0.0) and pushed[:, 2].mean() == pytest.approx(2.0)
    assert "type noSlip" in (case / "0/U").read_text()


def test_nothing_is_pushed_where_nothing_flows(tmp_path: Path) -> None:
    case = row_of_cells(tmp_path / "case")
    velocity(case, "0", [(0, 0, 0)] * 4)
    with pytest.raises(FoamReadError, match="nothing flows"):
        steadiness.push(case)


def test_the_change_is_a_part_of_the_first_runs_speed(tmp_path: Path) -> None:
    first, after = row_of_cells(tmp_path / "first"), row_of_cells(tmp_path / "after")
    velocity(first, "359", [(0, 0, 2)] * 4)
    velocity(after, "500", [(0, 0, 2)] * 3 + [(0, 0, 3)])
    found = steadiness.change(after, "500", first, "359")
    assert found == pytest.approx({"whole": 0.25, "worst": 0.5})
    assert json.loads((after / steadiness.CHANGE_FILE).read_text()) == found
    assert CHANGE_FILE == steadiness.CHANGE_FILE


@pytest.mark.parametrize(
    "action",
    [
        {"op": "field_change", "job": "../elsewhere"},
        {"op": "field_change", "job": "j_aaaaaaaaaaaa", "path": "x"},
        {"op": "field_change", "job": "j_aaaaaaaaaaaa"},  # no such job
        {"op": "start_fields", "job": "j_aaaaaaaaaaaa", "mode": "pushed"},  # no such job
    ],
)
def test_the_actions_name_a_finished_job_and_nothing_else(
    tmp_path: Path, action: dict[str, Any]
) -> None:
    with pytest.raises(StokesError):
        JobStore(tmp_path / "jobs")._check_action(Step("check", (), action=action), None)


@pytest.mark.parametrize(
    ("whole", "state"), [(0.0007, "holds"), (0.02, "unclear"), (0.36, "left"), (0.17, "left")]
)
def test_the_verdict(whole: float, state: str) -> None:
    found, message = verdict(whole)
    assert found == state and message


# ---------------------------------------------------------------- the commands


def solved(session: Session, monkeypatch: pytest.MonkeyPatch) -> tuple[FakeRunner, str]:
    fake = FakeRunner()
    install_fake(session, fake, monkeypatch)
    a_mesh(session)
    session.execute("solve.configure", values={"iterations": 100})
    return fake, ended(session, session.execute("run.start")["run"])


def ended(session: Session, run: str) -> str:
    RunStore.of(session).finish(
        run, state="done", report={"converged": True}, history=[], monitors={}, status={}
    )
    return run


def test_a_check_pushes_the_finished_flow_and_compares_it_after_the_solve(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake, first = solved(session, monkeypatch)
    before = session.execute("run.stability")
    assert (before["state"], before["run"]) == ("unchecked", first)
    asked = before["next"]
    made = session.execute(asked["command"], **asked["params"])
    steps = [p for m, p in fake.calls if m == "job.create"][-1]["steps"]
    source = RunStore.of(session).record(first)
    assert source is not None
    assert steps[0]["action"] == {"op": "start_fields", "job": source.job, "mode": "pushed"}
    assert steps[-1]["action"] == {"op": "field_change", "job": source.job}
    assert "solve" in [step["name"] for step in steps[1:-1]]
    assert session.execute("run.stability", run=first)["state"] == "running"

    ended(session, made["run"])
    monkeypatch.setattr(
        "stokes.api.commands.run_stability._change", lambda *_: {"whole": 0.36, "worst": 0.58}
    )
    for asked_of in (first, made["run"]):  # of the run, or of the check made of it
        found = session.execute("run.stability", run=asked_of)
        assert (found["run"], found["check"]) == (first, made["run"])
        assert found["state"] == "left" and "36%" in found["message"]
    later = ended(session, session.execute("run.start", start_from=first, push=True)["run"])
    assert session.execute("run.stability", run=first)["check"] == later  # the newest check
    monkeypatch.setattr("stokes.api.commands.run_stability._change", lambda *_: None)
    assert session.execute("run.stability", run=first)["state"] == "failed"


def test_only_an_unchanged_converged_run_is_checked(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, first = solved(session, monkeypatch)
    store = RunStore.of(session)
    with pytest.raises(SolveInvalid, match="name it in start_from"):
        session.execute("run.start", push=True)
    good = store.record(first)
    assert good is not None
    store.add(dataclasses.replace(good, id="r_00000001", state="done_unconverged"))
    with pytest.raises(SolveInvalid, match="iteration limit"):
        session.execute("run.start", start_from="r_00000001", push=True)
    assert session.execute("run.stability", run="r_00000001")["next"] is None
    session.execute("solve.configure", values={"iterations": 100, "residual_target": 1e-5})
    with pytest.raises(SolveInvalid, match="has changed") as caught:
        session.execute("run.start", start_from=first, push=True)
    assert caught.value.code == "run.no_push"
