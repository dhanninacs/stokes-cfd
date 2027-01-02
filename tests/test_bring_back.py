"""A finished run's case comes home by itself (`stokes.run.bring_back`). The host is the agent's own
code in this process, as in `test_export_commands`."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.run import bring_back
from stokes.run.records import RunRecord
from stokes.run.store import RunStore
from tests.test_export_commands import JOB, AgentHost, host
from tests.test_run_commands import session

__all__ = ["host", "session"]  # the fixtures, used by name below


@pytest.fixture
def saved(session: Session, tmp_path: Path) -> Path:
    session.execute("project.save_as", path=str(tmp_path / "duct.stokes"))
    return tmp_path / "duct.stokes"


def _run(session: Session, times: str, ident: str = "r_00000001") -> RunRecord:
    record = RunRecord(
        id=ident, name="duct / one", state="running", job=JOB, host="rented", bring_back=times
    )
    return RunStore.of(session).add(record)


def _finish(session: Session, run: str, state: str = "done") -> RunRecord:
    """End a run as its executor does, and wait for its case."""
    store = RunStore.of(session)
    store.finish(run, state=state, report={"converged": True}, history=[], monitors={}, status={})
    end = time.monotonic() + 20
    while True:
        record = store.record(run)
        assert record is not None and time.monotonic() < end
        if record.brought.get("state") != "running":
            return record
        time.sleep(0.02)


def test_the_case_comes_home_when_the_run_ends(
    session: Session, host: AgentHost, saved: Path
) -> None:
    run = _run(session, "latest")
    record = _finish(session, run.id)
    assert record.brought["state"] == "done", record.brought
    place = saved / record.brought["path"]
    assert place == saved / "brought-back" / f"duct-one-{run.id}"
    assert (place / "system/controlDict").is_file()
    assert (place / "constant/polyMesh/points").is_file()
    assert "Written times taken along: latest" in (place / "README.txt").read_text()


def test_a_run_never_looks_finished_before_its_case_is_on_the_way(
    session: Session, host: AgentHost, saved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, run = RunStore.of(session), _run(session, "latest")
    seen: list[tuple[str, str]] = []
    update = store.update

    def watched(ident: str, **changes: Any) -> RunRecord | None:
        found = update(ident, **changes)
        if found is not None:
            seen.append((found.state, found.brought.get("state", "")))
        return found

    monkeypatch.setattr(store, "update", watched)
    _finish(session, run.id)
    assert ("done", "") not in seen and ("done", "running") in seen


def test_a_fetch_that_fails_is_on_the_record_and_the_run_stays_done(
    session: Session, host: AgentHost, saved: Path
) -> None:
    host.old = True
    record = _finish(session, _run(session, "all").id)
    assert record.state == "done"
    assert record.brought["state"] == "failed" and "older" in record.brought["error"]


def test_it_waits_for_an_export_that_is_going(
    session: Session, host: AgentHost, saved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bring_back, "AGAIN_S", 0.05)
    first, second = _run(session, "latest"), _run(session, "latest", "r_00000002")
    store = RunStore.of(session)
    host.hold.clear()
    for run in (first, second):
        ended = {"report": {"converged": True}, "history": [], "monitors": {}, "status": {}}
        store.finish(run.id, state="done", **ended)
    time.sleep(0.3)
    host.hold.set()
    end = time.monotonic() + 20
    for run in (first, second):
        while (found := store.record(run.id)) is None or found.brought.get("state") != "done":
            assert time.monotonic() < end, found
            time.sleep(0.05)


@pytest.mark.parametrize("why", ["nothing asked", "a private session", "it failed"])
def test_when_nothing_is_brought(session: Session, host: AgentHost, saved: Path, why: str) -> None:
    run = _run(session, "" if why == "nothing asked" else "latest")
    session.private = why == "a private session"
    record = _finish(session, run.id, "failed" if why == "it failed" else "done")
    assert record.brought == {} and "job.export" not in host.calls


def test_a_run_on_this_computer_ignores_the_setting() -> None:
    assert bring_back.chosen({"bring_back": "all"}, "local") == ""
    assert bring_back.chosen({"bring_back": "all"}, "rented") == "all"
    assert bring_back.chosen({}, "rented") == ""
