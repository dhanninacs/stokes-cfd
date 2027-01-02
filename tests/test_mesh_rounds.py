"""Refining in rounds until the answer stands still (`stokes.api.mesh_rounds`).

The meshing and the solving are stood in for; `tests/engine/test_mesh_rounds_engine.py` has them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session, journal
from stokes.api import mesh_rounds as rounds
from stokes.errors import StokesError
from stokes.run.records import RunRecord
from stokes.run.store import RunStore


@pytest.fixture
def duct(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    monkeypatch.syspath_prepend(str(Path(__file__).parent.parent))
    from tools.e2e_support import duct_project

    session = Session()
    made = duct_project(session, tmp_path / "duct.stokes")
    air = session.execute("material.create", name="air", kind="fluid", template="gas")
    session.execute("region.assign", target=made["part"], material=air["id"], name="fluid")
    session.execute("mesh.configure", mesher="cfmesh", values={"base_size": "4 [mm]"})
    session.execute("project.save")
    return session


class Stand:
    """What the mesher and the solver would answer, round by round, and what they were asked."""

    def __init__(self) -> None:
        self.cells = [1000, 3000, 9000, 27000, 81000, 243000, 729000, 2187000]
        self.drops = [100.0, 110.0, 114.0, 114.5, 114.6, 114.6, 114.6, 114.6]
        self.asked: list[dict[str, Any]] = []
        self.started: list[str] = []
        self.fails_at = -1

    def mesh(self, session: Session, **given: Any) -> dict[str, Any]:
        number = len(self.asked)
        found = session.execute("mesh.refine_list")["refinements"]
        self.asked.append(found[0] if found else {})
        given["noted"]("", "local")
        if number == self.fails_at:
            raise StokesError("the mesher ran out of memory")
        return {"cells": self.cells[number], "ok": True}

    def solve(self, session: Session, host: str, **given: Any) -> dict[str, Any]:
        number = len(self.asked) - 1
        self.started.append(given["start_from"])
        run = f"r_0000000{number}"
        RunStore.of(session).add(
            RunRecord(id=run, state="done", job=f"j{number}", host=host, kind="simulation")
        )
        given["noted"]("")
        return {"id": run, "state": "done", "iterations": 50}

    def outputs(self, session: Session, surfaces: Any) -> dict[str, Any]:
        value = self.drops[len(self.asked) - 1]
        return {
            "pressure_drop": {"label": "pressure drop", "units": "Pa", "value": value},
            "heat": {"label": "heat gained", "units": "W", "value": 7.0 * value},
        }


@pytest.fixture
def stand(monkeypatch: pytest.MonkeyPatch) -> Stand:
    made = Stand()
    monkeypatch.setattr(rounds, "make_mesh", made.mesh)
    monkeypatch.setattr(rounds, "solve", made.solve)
    monkeypatch.setattr("stokes.api.mesh_study_outputs.read_outputs", made.outputs)
    return made


def test_it_ends_when_the_number_stands_still(duct: Session, stand: Stand) -> None:
    heard: list[str] = []
    duct.events.subscribe("*", lambda name, data: heard.append(name))
    said = duct.execute("mesh.adapt_rounds", field="wakes", share=0.6, rounds=8, wait=True)
    assert said["state"] == "done" and said["ended"] == "settled" and said["settled"]
    assert [level["cells"] for level in said["levels"]] == [1000, 3000, 9000, 27000]
    # Each round follows the one before, and starts from it
    assert stand.started == ["", "r_00000000", "r_00000001", "r_00000002"]
    assert stand.asked[0] == {}
    assert [asked["run"] for asked in stand.asked[1:]] == stand.started[1:]
    assert {asked["field"] for asked in stand.asked[1:]} == {"wakes"}
    assert said["levels"][3]["moved"] == {"pressure_drop": pytest.approx(0.5 / 114.5)}
    assert (
        "Pressure drop 114.5 Pa (0.44 % from the round before), with 27,000 cells"
        in (said["verdict"])
    )
    assert "mesh_rounds.progress" in heard and "mesh_rounds.finished" in heard
    assert duct.execute("mesh.refine_list")["refinements"] == [], "the project stays as it is"


def test_it_ends_at_the_budget_and_at_the_last_round(duct: Session, stand: Stand) -> None:
    said = duct.execute("mesh.adapt_rounds", max_cells=5000, wait=True)
    assert said["ended"] == "cells" and not said["settled"]
    assert [level["state"] for level in said["levels"]] == ["done", "done", "left"]
    assert "9,000 cells, more than the 5,000 allowed" in said["levels"][2]["error"]
    assert "with 3,000 cells" in said["verdict"] and "budget" in said["verdict"]
    stand.asked.clear()
    said = duct.execute("mesh.adapt_rounds", rounds=2, wait=True)
    assert said["ended"] == "rounds" and "allow more rounds" in said["verdict"]


def test_an_answer_that_never_settles_is_said_to_be_one(duct: Session, stand: Stand) -> None:
    stand.drops = [17.97, 19.40, 21.38, 23.17, 25.0]  # a uniform inlet against a wall, measured
    said = duct.execute("mesh.adapt_rounds", rounds=4, wait=True)
    assert said["ended"] == "rounds"
    assert any("developed profile" in caution for caution in said["cautions"])
    stand.asked.clear()
    stand.drops = [100.0, 110.0, 115.0, 117.5]
    said = duct.execute("mesh.adapt_rounds", rounds=4, wait=True)
    assert said["ended"] == "rounds" and said["cautions"] == []


def test_a_later_round_that_fails_leaves_the_last_answer(duct: Session, stand: Stand) -> None:
    stand.fails_at = 2
    said = duct.execute("mesh.adapt_rounds", wait=True)
    assert said["state"] == "done" and said["ended"] == "failed"
    assert "with 3,000 cells" in said["verdict"] and "ran out of memory" in said["verdict"]
    stand.asked.clear()
    stand.fails_at = 0
    said = duct.execute("mesh.adapt_rounds", wait=True)
    assert said["state"] == "failed" and "verdict" not in said


def test_rounds_that_ended_early_go_on(duct: Session, stand: Stand) -> None:
    stand.fails_at = 1
    said = duct.execute("mesh.adapt_rounds", rounds=3, max_cells=5000, wait=True)
    assert said["ended"] == "failed" and said["next"] == [
        {"command": "mesh.adapt_resume", "params": {}}
    ]
    # A passing fault: the same round again. The stand-in counts what it is asked, so start it there
    stand.fails_at = -1
    del stand.asked[1:]
    said = duct.execute("mesh.adapt_resume", wait=True)
    assert said["ended"] == "cells" and len(said["levels"]) == 3
    assert said["next"][1] == {"command": "mesh.adapt_resume", "params": {"max_cells": 9000}}
    with pytest.raises(StokesError, match="next mesh has 9,000 cells"):
        duct.execute("mesh.adapt_resume", wait=True)
    del stand.asked[2:]
    said = duct.execute("mesh.adapt_resume", max_cells=90_000, wait=True)
    assert said["ended"] == "rounds"
    with pytest.raises(StokesError, match="how many rounds"):
        duct.execute("mesh.adapt_resume", wait=True)
    said = duct.execute("mesh.adapt_resume", rounds=5, wait=True)
    assert said["ended"] == "settled" and len(said["levels"]) == 4


def test_what_is_watched(duct: Session, stand: Stand) -> None:
    said = duct.execute("mesh.adapt_rounds", field="heat", rounds=2, wait=True)
    assert set(said["levels"][1]["moved"]) == {"pressure_drop", "heat"}
    stand.asked.clear()
    said = duct.execute("mesh.adapt_rounds", outputs=["heat"], rounds=2, wait=True)
    assert set(said["levels"][1]["moved"]) == {"heat"}
    stand.asked.clear()
    said = duct.execute("mesh.adapt_rounds", outputs=["lift"], rounds=2, wait=True)
    assert said["state"] == "failed" and "no output lift" in said["error"]


def test_the_last_round_is_taken_over(duct: Session, stand: Stand) -> None:
    duct.execute("mesh.adapt_rounds", rounds=3, share=0.7, wait=True)
    said = duct.execute("mesh.adapt_use")
    assert said["run"] == "r_00000002" and said["follows"] == "r_00000001"
    assert said["next"][1]["params"] == {"start_from": "r_00000002"}
    made = duct.execute("mesh.refine_list")["refinements"]
    assert [(r["name"], r["run"], r["share"]) for r in made] == [
        ("from_solution", "r_00000001", 0.7)
    ]
    assert made[0]["coarsen"] is True
    names = {record["id"]: record["name"] for record in RunStore.of(duct).all_records()}
    assert names == {"r_00000001": "Refined, round 1", "r_00000002": "Refined, round 2"}
    duct.execute("mesh.adapt_use")
    assert len(duct.execute("mesh.refine_list")["refinements"]) == 1, "the one there is pointed on"
    duct.execute("history.undo")
    duct.execute("history.undo")
    assert duct.execute("mesh.refine_list")["refinements"] == []


def test_what_is_refused(duct: Session, stand: Stand) -> None:
    for given, why in (
        ({"rounds": 1}, "rounds is 2 to 8"),
        ({"tolerance": 0.5}, "tolerance is"),
        ({"field": "eddies"}, "asked for once"),
        ({"max_cells": 5}, "max_cells"),
    ):
        with pytest.raises(StokesError, match=why):
            duct.execute("mesh.adapt_rounds", **given, wait=True)
    assert duct.execute("mesh.adapt_result")["state"] == "none"
    with pytest.raises(StokesError, match="nothing was refined in rounds"):
        duct.execute("mesh.adapt_resume", wait=True)
    duct.execute("mesh.configure", mesher="blockmesh")
    with pytest.raises(StokesError, match="cannot follow a run"):
        duct.execute("mesh.adapt_rounds", wait=True)
    assert stand.asked == [], "nothing was meshed"


def test_rounds_cut_short_go_on(duct: Session, stand: Stand) -> None:
    def cut(session: Session, host: str, **given: Any) -> dict[str, Any]:
        rounds.MeshRounds.of(duct).cancel()
        given["check"]()
        raise AssertionError("the check stops it")

    solve = rounds.solve
    rounds.solve = cut  # type: ignore[assignment]
    said = duct.execute("mesh.adapt_rounds", rounds=3, wait=True)
    rounds.solve = solve  # the fixture puts the real one back
    assert said["state"] == "cancelled" and "verdict" not in said
    with pytest.raises(StokesError, match="wait for them or resume"):
        duct.execute("mesh.adapt_use")
    stand.asked.clear()
    said = duct.execute("mesh.adapt_resume", wait=True)
    assert said["state"] == "done" and len(said["levels"]) == 3
    with pytest.raises(StokesError, match="how many rounds"):
        duct.execute("mesh.adapt_resume", wait=True)
    assert duct.execute("mesh.adapt_remove", adaptation=said["id"])["removed"] == said["id"]


def test_a_replay_needs_no_rounds(duct: Session, stand: Stand, tmp_path: Path) -> None:
    """What was taken over is in the journal as the refinement it set."""
    duct.execute("mesh.adapt_rounds", rounds=3, wait=True)
    path = tmp_path / "journal.jsonl"
    duct.journal = journal.Journal(path)
    duct.execute("mesh.adapt_use")
    made = duct.execute("mesh.refine_list")["refinements"]
    duct.execute("history.undo")
    assert duct.execute("mesh.refine_list")["refinements"] == []
    records = [r for r in journal.Journal.read(path) if r["command"] == "mesh.adapt_use"]
    assert len(records) == 1 and records[0]["params"]["values"]["run"] == "r_00000001"
    journal.replay(duct, records)
    again = duct.execute("mesh.refine_list")["refinements"]
    assert [{**r, "id": "", "path": ""} for r in again] == [
        {**r, "id": "", "path": ""} for r in made
    ]
