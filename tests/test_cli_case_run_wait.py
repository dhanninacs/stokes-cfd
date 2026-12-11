"""`stokes case run` waits for the run's outcome, past `run.start`'s own two-hour wait."""

from __future__ import annotations

from typing import Any

import pytest

from stokes.cli import cases


class _Session:
    def __init__(self, states: list[str]) -> None:
        self.states = states
        self.asked = 0

    def execute(self, command: str, **_: Any) -> dict[str, Any]:
        assert command == "run.status"
        state = self.states[min(self.asked, len(self.states) - 1)]
        self.asked += 1
        return {"state": state, "iterations": self.asked}


def test_a_run_still_going_after_the_wait_is_waited_for(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("stokes.cli.cases.time.sleep", lambda _s: None)
    session = _Session(["running", "running", "finished"])
    assert cases._run_to_end(session, "r_1")["state"] == "finished"
    assert session.asked == 3


def test_a_finished_run_is_asked_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("stokes.cli.cases.time.sleep", lambda _s: pytest.fail("slept"))
    session = _Session(["failed"])
    assert cases._run_to_end(session, "r_1")["state"] == "failed"
