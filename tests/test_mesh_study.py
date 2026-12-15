"""The mesh independence study's control flow and its answers, with the engine stood in for.

The meshing and solving of a level are replaced; everything else is real: the copies, the record on
disk, the private sessions, the events, cancel, resume and removal. The real thing runs in
`tests/engine/test_mesh_study_engine.py`.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.api.mesh_study import FOLDER, MeshStudies, MeshStudyError, level_project
from stokes.api.mesh_study_outputs import percent
from stokes.errors import StokesError

CELLS = {"coarse": 8000, "medium": 27000, "fine": 91125}


def _value(name: str) -> float:
    """10 Pa and a second-order error: the series of `test_post_gci`."""
    return 10.0 + 40.0 * CELLS[name] ** (-2.0 / 3.0)


@pytest.fixture
def duct(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    monkeypatch.syspath_prepend(str(Path(__file__).parent.parent))
    from tools.e2e_support import duct_project

    session = Session()
    made = duct_project(session, tmp_path / "duct.stokes")
    air = session.execute("material.create", name="air", kind="fluid", template="gas")
    session.execute("region.assign", target=made["part"], material=air["id"], name="fluid")
    session.execute("mesh.configure", values={"base_size": "4 [mm]"})
    session.execute("project.save")
    return session


@pytest.fixture
def levels(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, float]]:
    """Stand-ins for a level's mesh and solve; the list of (level, base size) they were given."""
    ran: list[tuple[str, float]] = []

    def mesh(self: Any, record: Any, level: Any, session: Session) -> None:
        settings = session.require_project().get("/mesh/settings")
        ran.append((level["name"], settings.params["base_size"].value))
        self._step(record, level, "solve", cells=CELLS[level["name"]], mesh_ok=True)

    def solve(self: Any, record: Any, level: Any, session: Session) -> None:
        self._step(record, level, "results", run_state="done")
        entry = {"label": "pressure drop", "units": "Pa", "value": _value(level["name"])}
        level.update(values={"pressure_drop": entry})

    monkeypatch.setattr(MeshStudies, "_mesh", mesh)
    monkeypatch.setattr(MeshStudies, "_solve", solve)
    return ran


def test_a_study_runs_three_sizes_and_answers(duct: Session, levels: list[Any]) -> None:
    heard: list[tuple[str, dict[str, Any]]] = []
    duct.events.subscribe("*", lambda name, data: heard.append((name, data)))
    before = duct.require_project().to_json()
    made = duct.execute("mesh.study_create", wait=True)
    assert made["state"] == "done"
    assert levels == [
        ("coarse", pytest.approx(0.006)),
        ("medium", pytest.approx(0.004)),
        ("fine", pytest.approx(0.004 / 1.5)),
    ]
    assert duct.require_project().to_json() == before
    steps = [(d["level"], d["step"]) for n, d in heard if n == "mesh_study.progress"]
    assert steps[:3] == [("coarse", "mesh"), ("coarse", "solve"), ("coarse", "results")]
    assert [d["state"] for n, d in heard if n == "mesh_study.finished"] == ["done"]

    found = duct.execute("mesh.study_result")
    (drop,) = found["outputs"]
    assert drop["cells"] == list(CELLS.values())
    assert drop["order"] == pytest.approx(2.0)
    assert drop["extrapolated"] == pytest.approx(10.0)
    assert drop["sentence"].startswith(
        "The pressure drop changes 0.25 % from medium to fine; estimated error 0.25 %."
    )
    assert found["cautions"] == []
    with pytest.raises(StokesError, match="it has pressure_drop"):
        duct.execute("mesh.study_result", outputs=["torque"])


def test_every_cell_size_is_scaled_and_nothing_else(duct: Session) -> None:
    duct.execute("mesh.configure", mesher="snappy", values={"surface_size": "2 [mm]"})
    box = duct.execute("mesh.refine_add", shape="box", cell_size="1 [mm]")
    walls = next(n for n in duct.require_project().nodes() if n.type == "boundary")
    duct.execute("parameter.set", node=walls.id, name="mesh_size", value="3 [mm]")
    made = level_project(duct.require_project(), 1.5)
    settings = made.get("/mesh/settings").params
    assert settings["base_size"].value == pytest.approx(0.006)
    assert settings["surface_size"].value == pytest.approx(0.003)
    assert made.get(walls.id).params["mesh_size"].value == pytest.approx(0.0045)
    region, kept = made.get(box["id"]).params, duct.require_project().get(box["id"]).params
    assert region["cell_size"].value == pytest.approx(0.0015)
    assert region["size.x"] == kept["size.x"], "the region stays where it is"
    part = next(n for n in made.nodes() if n.type == "part")
    assert not part.params["mesh_size"].value, "an unset size stays unset"


def test_a_failed_level_stops_the_study_and_resume_does_the_rest(
    duct: Session, levels: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    solve = MeshStudies._solve

    def broken(self: Any, record: Any, level: Any, session: Session) -> None:
        if level["name"] == "medium":
            raise MeshStudyError("the solve did not finish: it ended failed")
        solve(self, record, level, session)

    monkeypatch.setattr(MeshStudies, "_solve", broken)
    made = duct.execute("mesh.study_create", wait=True)
    assert made["state"] == "failed"
    assert made["error"] == "The medium mesh: the solve did not finish: it ended failed"
    assert [level["state"] for level in made["levels"]] == ["done", "failed", "queued"]
    with pytest.raises(StokesError) as refused:
        duct.execute("mesh.study_result")
    assert refused.value.code == "mesh.study_unfinished"

    monkeypatch.setattr(MeshStudies, "_solve", solve)
    levels.clear()
    again = duct.execute("mesh.study_resume", wait=True)
    assert again["state"] == "done"
    assert [name for name, _ in levels] == ["medium", "fine"], "the coarse one is not run again"
    with pytest.raises(StokesError, match="nothing to resume"):
        duct.execute("mesh.study_resume")


def test_cancel_keeps_what_is_done(
    duct: Session, levels: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    solve = MeshStudies._solve
    reached, go_on = threading.Event(), threading.Event()

    def slow(self: Any, record: Any, level: Any, session: Session) -> None:
        if level["name"] == "medium":
            reached.set()
            assert go_on.wait(30)
        solve(self, record, level, session)

    monkeypatch.setattr(MeshStudies, "_solve", slow)
    made = duct.execute("mesh.study_create")
    assert reached.wait(60)
    status = duct.execute("mesh.study_status")
    assert (status["state"], status["levels"][1]["state"]) == ("running", "running")
    assert duct.execute("mesh.study_list")["running"] == made["id"]
    for command, params in (
        ("mesh.study_create", {}),
        ("mesh.study_remove", {"study": made["id"]}),
    ):
        with pytest.raises(StokesError) as refused:
            duct.execute(command, **params)
        assert refused.value.code == "mesh.study_busy"
    assert duct.execute("mesh.study_cancel")["cancelled"] is True
    go_on.set()
    assert MeshStudies.of(duct).join(60)
    ended = duct.execute("mesh.study_status")
    assert ended["state"] == "cancelled" and ended["error"] == ""
    assert [level["state"] for level in ended["levels"]] == ["done", "cancelled", "queued"]
    assert duct.execute("mesh.study_cancel")["cancelled"] is False


def test_a_restart_leaves_an_interrupted_study_that_resumes(
    duct: Session, levels: list[Any], tmp_path: Path
) -> None:
    made = duct.execute("mesh.study_create", wait=True)
    path = tmp_path / "duct.stokes" / FOLDER / made["id"] / "study.json"
    record = json.loads(path.read_text())
    record["state"] = "running"
    record["levels"][2].update(state="running", values={})
    path.write_text(json.dumps(record))

    second = Session()
    second.execute("project.open", path=str(tmp_path / "duct.stokes"))
    cut = second.execute("mesh.study_status")
    assert (cut["state"], cut["levels"][2]["state"]) == ("interrupted", "interrupted")
    levels.clear()
    assert second.execute("mesh.study_resume", wait=True)["state"] == "done"
    assert [name for name, _ in levels] == ["fine"]


def test_removing_a_study_removes_its_folder_and_only_a_study(
    duct: Session, levels: list[Any], tmp_path: Path
) -> None:
    made = duct.execute("mesh.study_create", wait=True)
    root = tmp_path / "duct.stokes" / FOLDER
    assert (root / made["id"] / "fine.stokes").is_dir()
    for wrong in ("..", "../duct.stokes", "n_00000000"):
        with pytest.raises(StokesError) as refused:
            duct.execute("mesh.study_remove", study=wrong)
        assert refused.value.code == "mesh.study_not_found"
    duct.execute("mesh.study_remove", study=made["id"])
    assert not (root / made["id"]).exists()
    assert duct.execute("mesh.study_list") == {"studies": [], "running": None}


def test_what_cannot_be_studied_is_refused_before_anything_runs(
    duct: Session, levels: list[Any], tmp_path: Path
) -> None:
    def code(**params: Any) -> str:
        with pytest.raises(StokesError) as refused:
            duct.execute("mesh.study_create", **params)
        return str(refused.value.code)

    assert code(ratio=1.0) == "mesh.study_invalid"
    assert code(surfaces=[{"surface": "inlet", "quantity": "torque"}]) == "validation"
    duct.execute("mesh.configure", values={"max_cells": 5000})
    assert code() == "mesh.study_too_large"
    duct.execute("mesh.configure", values={"max_cells": 5_000_000})
    region = next(n for n in duct.require_project().nodes() if n.type == "region")
    duct.execute("parameter.set", node=region.id, name="material", value=None)
    assert code() == "mesh.study_not_ready"
    assert levels == []
    assert not (tmp_path / "duct.stokes" / FOLDER).exists()


def test_percentages_read_as_numbers() -> None:
    assert [percent(v) for v in (0.0, 1e-7, 0.0034, 0.012, 0.12, 1.5)] == [
        "0 %",
        "below 0.001 %",
        "0.34 %",
        "1.2 %",
        "12 %",
        "150 %",
    ]
