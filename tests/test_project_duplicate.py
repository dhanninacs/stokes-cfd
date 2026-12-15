"""Duplicating a project: everything, or its set-up alone; the open one or one from a list."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.errors import StokesError
from stokes.run.records import RunRecord
from stokes.run.store import RunStore


@pytest.fixture
def duct(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    monkeypatch.syspath_prepend(str(Path(__file__).parent.parent))
    from tools.e2e_support import duct_project

    session = Session()
    duct_project(session, tmp_path / "duct.stokes")
    project = session.require_project()
    group = project.find("/mesh/results") or project.add("/mesh", "group", "results")
    project.add(group.path, "mesh_result", "blockmesh", {"mesher": "blockmesh", "state": "done"})
    store = RunStore.of(session)
    store.add(RunRecord(id=store.new_id(), name="duct", state="done"))
    session.execute("study.create", name="sweep")
    session.execute("parameter.define", name="U", dimension="velocity", value=1.0)
    session.execute("study.add_variable", study="sweep", parameter="U", values=[1.0, 2.0])
    session.execute("study.generate", study="sweep")
    session.execute("project.save")
    return session


def _contents(path: str) -> dict[str, Any]:
    session = Session()
    session.execute("project.open", path=path)
    project = session.require_project()
    return {
        "name": project.name,
        "parts": sum(n.type == "part" for n in project.nodes()),
        "boundaries": sum(n.type == "boundary" for n in project.nodes()),
        "meshes": sum(n.type == "mesh_result" for n in project.nodes()),
        "runs": len(session.execute("run.list")["runs"]),
        "points": len(session.execute("study.results", study="sweep")["points"]),
        "status": project.get("/studies/sweep").params["status"],
        "base": project.get("/mesh/settings").params["base_size"].value,
    }


SETUP = {"parts": 1, "boundaries": 3, "base": 0.001}


def test_the_open_project_with_everything_or_set_up_only(duct: Session, tmp_path: Path) -> None:
    home = duct.project_path
    duct.execute("mesh.configure", values={"base_size": "1 [mm]"})  # not saved: it is in both
    whole = duct.execute("project.duplicate", name="whole")
    assert whole["path"] == str(tmp_path / "whole.stokes")
    assert _contents(whole["path"]) == {
        **SETUP, "name": "whole", "meshes": 1, "runs": 1, "points": 2, "status": "generated"
    }  # fmt: skip
    bare = duct.execute("project.duplicate", name="bare", content="setup")
    assert bare["warnings"] == []
    assert _contents(bare["path"]) == {
        **SETUP, "name": "bare", "meshes": 0, "runs": 0, "points": 0, "status": "idle"
    }  # fmt: skip
    assert duct.project_path == home and duct.require_project().name == "duct"
    recent = [p["name"] for p in duct.execute("project.recent")["projects"]]
    assert {"whole", "bare"} <= set(recent)


def test_a_listed_project_without_opening_it(duct: Session, tmp_path: Path) -> None:
    session = Session()
    source = str(tmp_path / "duct.stokes")
    for content, runs in (("everything", 1), ("setup", 0)):
        made = session.execute("project.duplicate", source=source, content=content)
        assert session.project is None
        assert _contents(made["path"])["runs"] == runs
    assert Path(made["path"]).name == "duct_copy_2.stokes", "the default name is numbered"


def test_what_is_refused(duct: Session, tmp_path: Path) -> None:
    with pytest.raises(StokesError, match="content is"):
        duct.execute("project.duplicate", content="mesh")
    duct.execute("project.duplicate", name="taken", content="setup")
    with pytest.raises(StokesError):
        duct.execute("project.duplicate", name="taken")
    with pytest.raises(StokesError) as inside:
        duct.execute("project.duplicate", path=str(tmp_path / "duct.stokes" / "x.stokes"))
    assert inside.value.code == "project.copy_inside_source"
    with pytest.raises(StokesError, match="no project is open"):
        Session().execute("project.duplicate")
