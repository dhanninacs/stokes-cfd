"""A run that starts from a quick coarse one (`stokes.api.coarse_start`).

The meshing and the solving are stood in for; `tests/engine/test_coarse_start_engine.py` has them.
"""

from __future__ import annotations

import mmap
import threading
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.api import coarse_start as coarse
from stokes.api.coarse_start import CoarseStarts
from stokes.errors import StokesError
from stokes.run.errors import SolveInvalid
from stokes.run.store import RunStore
from tests.test_run_commands import FakeRunner, a_mesh, install_fake, session

__all__ = ["session"]  # the fixture, used by name below

MONITORS = {"inlet": {"p_mean": 2.0, "flow_rate": 1.0}, "outlet": {"p_mean": 0.0}}


class Stand:
    """The coarse mesh and solve, and what the private session was set to when they ran."""

    def __init__(self) -> None:
        self.settings: dict[str, Any] = {}
        self.fails = ""
        self.held: threading.Event | None = None
        self.stopped = 0

    def mesh(self, session: Session, **given: Any) -> dict[str, Any]:
        node = next(n for n in session.require_project().nodes() if n.type == "solver_settings")
        self.settings = dict(node.params)
        given["noted"]("j_mesh", "local")
        if self.held is not None:
            self.held.wait(10)
            given["check"]()
        if self.fails:
            raise StokesError(self.fails)
        return {"cells": 1234, "ok": True}

    def solve(self, session: Session, host: str, **given: Any) -> dict[str, Any]:
        given["noted"]("j_coarse")
        return {"state": "done", "iterations": 40, "monitors": MONITORS, "user_monitors": []}

    def stop(self, session: Session) -> None:
        self.stopped += 1
        if self.held is not None:
            self.held.set()


@pytest.fixture
def stand(monkeypatch: pytest.MonkeyPatch) -> Stand:
    made = Stand()
    monkeypatch.setattr(coarse, "make_mesh", made.mesh)
    monkeypatch.setattr(coarse, "solve", made.solve)
    monkeypatch.setattr(coarse, "stop", made.stop)
    monkeypatch.setattr(coarse, "LOOK_S", 0.02)
    return made


@pytest.fixture
def ready(session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeRunner:
    fake = FakeRunner()
    install_fake(session, fake, monkeypatch)
    a_mesh(session)
    session.execute("solve.configure", values={"iterations": 900, "initial_fields": "coarse"})
    session.execute("project.save_as", path=str(tmp_path / "duct.stokes"))
    return fake


def _created(fake: FakeRunner) -> list[dict[str, Any]]:
    return [params for method, params in fake.calls if method == "job.create"]


def _ended(session: Session, run: str) -> None:
    RunStore.of(session).finish(
        run, state="done", report={"converged": True}, history=[], monitors={}, status={}
    )
    assert CoarseStarts.of(session).wait(10)


def test_the_run_starts_from_the_coarse_one(
    session: Session, ready: FakeRunner, stand: Stand, tmp_path: Path
) -> None:
    reply = session.execute("run.start")
    assert reply["state"] == "queued" and reply["job"] == ""
    store = RunStore.of(session)
    while not (found := store.record(reply["run"])) or not found.job:
        assert CoarseStarts.of(session)._thread is not None
    steps = _created(ready)[0]["steps"]
    assert steps[0]["action"] == {"op": "start_fields", "job": "j_coarse", "mode": "map"}
    assert "mapFieldsPar" in steps[1]["argv"]
    assert not any("potentialFoam" in s["argv"] for s in steps), "it would write over the start"
    shown = session.execute("run.status", run=reply["run"])["coarse"]
    assert shown["cells"] == 1234 and shown["iterations"] == 40 and "run_job" not in shown
    assert stand.settings["initial_fields"] == "automatic"
    assert stand.settings["iterations"] == coarse.MOST_ITERATIONS
    _ended(session, reply["run"])
    deleted = [p["job"] for m, p in ready.calls if m == "job.delete"]
    assert deleted == ["j_mesh", "j_coarse"]
    assert not (tmp_path / "duct.stokes" / coarse.FOLDER / reply["run"]).exists()


def test_a_closed_project_lets_go_of_its_field_files(session: Session, tmp_path: Path) -> None:
    store, path = RunStore.of(session), tmp_path / "r_1.stkfld"
    path.write_bytes(b"x" * 64)
    with path.open("rb") as held:
        view = memoryview(mmap.mmap(held.fileno(), 0, access=mmap.ACCESS_READ))
    store._field_views[str(path)] = ((64, 0), view, {})
    store.project_closed()
    path.unlink()  # Windows refuses this while the file is mapped
    assert not store._field_views


def test_a_coarse_run_that_fails_does_not_lose_the_run(
    session: Session, ready: FakeRunner, stand: Stand
) -> None:
    stand.fails = "the mesher ran out of memory"
    reply = session.execute("run.start")
    assert CoarseStarts.of(session).wait(10)
    record = RunStore.of(session).record(reply["run"])
    assert record is not None and record.job
    assert record.coarse["error"] == "the mesher ran out of memory"
    assert all(s.get("action") is None for s in _created(ready)[0]["steps"])


@pytest.mark.parametrize("how", ["run.cancel", "project.close"])
def test_stopping_the_run_stops_the_coarse_one(
    session: Session, ready: FakeRunner, stand: Stand, how: str
) -> None:
    stand.held = threading.Event()
    session.execute("run.start")
    session.execute(how)
    assert CoarseStarts.of(session).wait(10)
    assert stand.stopped == 1
    assert _created(ready) == [], "a stopped run is not started after all"
    assert [p["job"] for m, p in ready.calls if m == "job.delete"] == ["j_mesh"]


def test_what_cannot_be_mapped_is_refused(
    session: Session, ready: FakeRunner, stand: Stand
) -> None:
    session.execute(
        "solve.configure", values={"transient": True, "delta_t": "0.01 [s]", "end_time": "1 [s]"}
    )
    with pytest.raises(SolveInvalid, match="in time") as caught:
        session.execute("run.start")
    assert caught.value.code == "run.no_coarse_start"
    assert session.execute("run.list")["runs"] == []


def test_a_project_without_a_folder_is_told_to_save(
    session: Session, ready: FakeRunner, stand: Stand
) -> None:
    session.project_path = None
    with pytest.raises(SolveInvalid, match="save the project first"):
        session.execute("run.start")


def test_the_answer_is_the_same_case_from_either_start(
    session: Session, ready: FakeRunner, stand: Stand
) -> None:
    first = session.execute("run.start")
    assert CoarseStarts.of(session)._thread is not None
    while not (found := RunStore.of(session).record(first["run"])) or not found.job:
        pass
    _ended(session, first["run"])
    session.execute("solve.configure", values={"initial_fields": "automatic"})
    assert session.execute("run.start")["reused"]
