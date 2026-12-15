"""Runs that wait their turn: order, reorder, cancel, a refused start, and a study's turns."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.errors import StokesError
from stokes.run.queue import RunQueue, TurnStopped
from stokes.run.records import RunRecord
from stokes.run.store import RunStore


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    made = Session()
    made.execute("project.new", name="line", path=str(tmp_path / "line.stokes"))
    return made


def _run(session: Session, name: str, started: list[str]) -> tuple[RunRecord, Any]:
    """A record and the launch that puts it in, as `run.start` makes them."""
    store = RunStore.of(session)
    record = RunRecord(id=store.new_id(), name=name, state="running")

    def launch() -> None:
        store.add(record)
        started.append(name)

    return record, launch


def _until(done: Any) -> None:
    end = time.monotonic() + 10
    while not done():
        assert time.monotonic() < end, "it did not happen in time"
        time.sleep(0.02)


def test_runs_start_one_after_another_in_the_order_given(session: Session) -> None:
    store, queue, started = RunStore.of(session), RunQueue.of(session), []
    current = store.add(RunRecord(id=store.new_id(), name="now", state="running"))
    records = {}
    for name in ("a", "b", "c"):
        records[name], launch = _run(session, name, started)
        queue.add(name, records[name].id, launch)
    found = session.execute("run.queue")
    assert [e["label"] for e in found["running"]] == ["now"]
    assert [e["label"] for e in found["waiting"]] == ["a", "b", "c"]

    session.execute("run.queue_move", entry=records["c"].id, place=0)
    session.execute("run.queue_cancel", entry=records["a"].id)
    assert [e["label"] for e in session.execute("run.queue")["waiting"]] == ["c", "b"]
    time.sleep(0.7)
    assert started == [], "nothing starts while something solves"

    store.update(current.id, state="done")
    _until(lambda: started == ["c"])
    store.update(records["c"].id, state="failed", error="it diverged")
    _until(lambda: started == ["c", "b"])
    with pytest.raises(StokesError, match="has started"):
        session.execute("run.queue_move", entry=records["b"].id, place=0)
    store.update(records["b"].id, state="done")
    assert queue.wait(10)
    ended = session.execute("run.queue")["done"]
    assert [(e["label"], e["state"]) for e in ended] == [
        ("b", "done"),
        ("c", "failed"),
        ("a", "cancelled"),
    ]
    assert ended[1]["error"] == "it diverged"


def test_a_refused_start_is_said_and_the_next_goes_on(session: Session) -> None:
    store, queue, started = RunStore.of(session), RunQueue.of(session), []
    current = store.add(RunRecord(id=store.new_id(), name="now", state="running"))

    def refused() -> None:
        raise StokesError("the host is away")

    queue.add("bad", "r_00000001", refused)
    good, launch = _run(session, "good", started)
    queue.add("good", good.id, launch)
    store.update(current.id, state="done")
    _until(lambda: started == ["good"])
    (bad,) = session.execute("run.queue")["done"]
    assert (bad["state"], bad["error"]) == ("failed", "the host is away")


def test_a_study_and_a_run_take_turns(session: Session) -> None:
    store, queue, started = RunStore.of(session), RunQueue.of(session), []
    study = queue.join("Study s", lambda: None)
    record, launch = _run(session, "mine", started)
    with queue.turn(study, lambda: False):
        assert queue.busy()
        queue.add("mine", record.id, launch)
        time.sleep(0.7)
        assert started == [], "the study has the machine"
    _until(lambda: started == ["mine"])
    took: list[str] = []

    def second() -> None:
        with queue.turn(study, lambda: False):
            took.append("second point")

    thread = threading.Thread(target=second)
    thread.start()
    time.sleep(0.2)
    assert took == []
    store.update(record.id, state="done")
    thread.join(10)
    assert took == ["second point"]
    with pytest.raises(TurnStopped), queue.turn(study, lambda: True):
        pass


def test_a_closed_project_drops_what_waits(session: Session) -> None:
    store, queue, started = RunStore.of(session), RunQueue.of(session), []
    store.add(RunRecord(id=store.new_id(), name="now", state="running"))
    record, launch = _run(session, "later", started)
    queue.add("later", record.id, launch)
    session.execute("project.close")
    time.sleep(0.7)
    assert started == [] and queue.waiting() == 0
    with pytest.raises(StokesError):
        queue.cancel(record.id)
