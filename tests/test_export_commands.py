"""`case.export`, `mesh.export`, `results.export` and `export.*`, through `Session.execute`.

The host is the agent's own code called in this process (`AgentHost`): no OpenFOAM and no socket,
but the zip, its digest and its chunks are the real ones.
"""

from __future__ import annotations

import asyncio
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from stokes.api import Session
from stokes.errors import StokesError, ValidationError
from stokes.run import export_case, export_tables
from stokes.run.exporter import ExportBusy, ExportCancelled, ExportService, ExportTargetExists
from stokes.run.records import RunRecord
from stokes.run.store import RunStore
from stokes_agent.jobs import JobStore, write_state
from stokes_agent.server import AgentServer
from tests.selection_support import events_of
from tests.test_agent_extract import write_hex_case
from tests.test_run_commands import a_mesh, session  # noqa: F401 - the fixture

JOB = "j_000000000001"


class AgentHost:
    """`Runner` over the agent's handlers; ``hold`` keeps `job.export` waiting for a cancel."""

    name, available, why = "local", True, ""

    def __init__(self, root: Path, *, old: bool = False) -> None:
        self.case = root / "jobs" / JOB
        self.case.mkdir(parents=True)
        write_hex_case(self.case)
        (self.case / "system").mkdir(exist_ok=True)
        (self.case / "system" / "controlDict").write_text("endTime 5;\n")
        (self.case / "postProcessing" / "flow" / "0").mkdir(parents=True)
        (self.case / "postProcessing" / "flow" / "0" / "x.dat").write_text(
            "# Time p U\n1 2.5 (1 0 0)\n2 2.75 (1 0 0)\n"
        )
        step = {"name": "solve", "argv": ["foamRun", "-solver", "incompressibleFluid"], "ranks": 2}
        write_state(self.case, {"id": JOB, "state": "done", "steps": [step]})
        self.server = AgentServer(jobs=JobStore(root / "jobs"))
        self.old, self.hold, self.calls = old, threading.Event(), list[str]()
        self.hold.set()

    def call(self, method: str, timeout: float = 60.0, **params: Any) -> Any:
        self.calls.append(method)
        if self.old and method.startswith("job.export"):
            raise StokesError(f"unknown method {method!r}")
        if method == "job.export":
            self.hold.wait(10)
        answer = self.server._methods[method](**params)
        return asyncio.run(answer) if asyncio.iscoroutine(answer) else answer

    def subscribe(self, _listener: Any) -> Any:
        return lambda: None

    def close(self) -> None:
        return


@pytest.fixture
def host(session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AgentHost:  # noqa: F811
    from stokes.run.hosts import HostRegistry

    made = AgentHost(tmp_path / "host")
    monkeypatch.setattr(
        HostRegistry, "of", classmethod(lambda cls, s: SimpleNamespace(runner=lambda name: made))
    )
    a_mesh(session)
    node = session.require_project().find("n_mesh")
    assert node is not None
    node.params["job"] = JOB
    return made


def a_run(session: Session, state: str = "done", ident: str = "r_00000001") -> str:  # noqa: F811
    record = RunRecord(id=ident, name="duct", state=state, job=JOB, host="local")
    return RunStore.of(session).add(record).id


def test_a_run_s_case_is_whole_and_names_its_commands(
    session: Session,  # noqa: F811
    host: AgentHost,
    tmp_path: Path,
) -> None:
    run = a_run(session)
    events = events_of(session)
    reply = session.execute("case.export", path="one", folder=str(tmp_path), run=run, wait=True)
    folder = tmp_path / "one"
    assert reply["state"] == "done" and Path(reply["path"]) == folder
    assert (folder / "system" / "controlDict").read_text() == "endTime 5;\n"
    assert (folder / "constant" / "polyMesh" / "points").is_file()
    assert (
        "mpiexec -n 2 foamRun -solver incompressibleFluid -parallel"
        in (folder / "README.txt").read_text()
    )
    # The host keeps nothing, the target's folder has no left-overs, the journal no export.
    assert not list((host.case / "artifacts").glob("export-*"))
    assert not list(tmp_path.glob(".x_*"))
    assert not any(r["command"] == "case.export" for r in session.journal.records)
    ended = [data for name, data in events if name == "export.done"]
    assert len(ended) == 1 and ended[0]["path"] == str(folder)


def test_the_set_up_is_exported_before_any_run(
    session: Session,  # noqa: F811
    host: AgentHost,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The case `run.start` would stage, with the mesh job's polyMesh in it."""
    from stokes.run import executors, snapshot

    monkeypatch.setattr(
        snapshot, "build_solve_snapshot", lambda *_a: SimpleNamespace(engine="of14.x")
    )
    files = {"system/controlDict": "endTime 9;\n", "0/U": "uniform (1 0 0);\n"}
    steps = [{"name": "solve", "argv": ["foamRun", "-func", "patchFlowRate(patch=in)"]}]
    monkeypatch.setattr(executors, "case_for", lambda _snap: (files, steps))
    session.execute("solve.configure", values={"iterations": 5})
    reply = session.execute("case.export", path="set-up.zip", folder=str(tmp_path), wait=True)
    assert reply["files"] >= 8
    with zipfile.ZipFile(tmp_path / "set-up.zip") as archive:
        assert archive.read("system/controlDict") == b"endTime 9;\n"
        assert "constant/polyMesh/owner" in archive.namelist()
        assert 'foamRun -func "patchFlowRate(patch=in)"' in archive.read("README.txt").decode()


def test_the_refusals_come_before_anything_is_written(
    session: Session,  # noqa: F811
    host: AgentHost,
    tmp_path: Path,
) -> None:
    run, going = a_run(session), a_run(session, "running", "r_00000002")
    full = tmp_path / "full"
    full.mkdir()
    (full / "mine.txt").write_text("keep")
    with pytest.raises(ExportTargetExists):
        session.execute("case.export", path="full", folder=str(tmp_path), run=run)
    assert (full / "mine.txt").read_text() == "keep"
    for path in ("../out", "."):
        with pytest.raises(ValidationError):
            session.execute("case.export", path=path, folder=str(full), run=run)
    with pytest.raises(ValidationError, match="written times"):
        session.execute("case.export", path="a", folder=str(tmp_path), times="all")
    with pytest.raises(ValidationError, match="formats"):
        session.execute("mesh.export", path="a", folder=str(tmp_path), formats=["msh"])
    with pytest.raises(StokesError) as caught:
        session.execute("mesh.export", path="a", folder=str(tmp_path), formats=["stl"])
    assert caught.value.code == "export.nothing"
    with pytest.raises(StokesError) as caught:
        session.execute("results.export", path="a", folder=str(tmp_path), run=going)
    assert caught.value.code == "run.not_finished"
    assert "job.export" not in host.calls


def test_one_at_a_time_and_a_cancel_leaves_nothing(
    session: Session,  # noqa: F811
    host: AgentHost,
    tmp_path: Path,
) -> None:
    host.hold.clear()
    first = session.execute("mesh.export", path="m", folder=str(tmp_path))
    assert first["state"] == "running"
    with pytest.raises(ExportBusy):
        session.execute("mesh.export", path="n", folder=str(tmp_path))
    assert session.execute("export.cancel", export=first["export"]) == {"cancelled": True}
    host.hold.set()
    export = ExportService.of(session).get(first["export"])
    assert export.done.wait(10)
    assert session.execute("export.status")["state"] == "cancelled"
    assert not (tmp_path / "m").exists() and not list(tmp_path.glob(".x_*"))
    assert not list((host.case / "artifacts").glob("export-*"))
    assert session.execute("export.cancel") == {"cancelled": False}


def test_an_older_agent_says_what_to_do(
    session: Session,  # noqa: F811
    host: AgentHost,
    tmp_path: Path,
) -> None:
    host.old = True
    with pytest.raises(StokesError, match="older Stokes agent") as caught:
        session.execute("mesh.export", path="m", folder=str(tmp_path), wait=True)
    assert caught.value.code == "export.agent_old"
    assert not (tmp_path / "m").exists()


def test_results_tables_come_from_the_host_and_say_what_is_missing(
    session: Session,  # noqa: F811
    host: AgentHost,
    tmp_path: Path,
) -> None:
    run = a_run(session)
    reply = session.execute("results.export", path="r", folder=str(tmp_path), run=run, wait=True)
    table = (tmp_path / "r" / "monitors" / "flow_0_x.csv").read_text(encoding="utf-8-sig")
    assert table.splitlines() == [
        "Time,p,U_x,U_y,U_z",
        "1.0,2.5,1.0,0.0,0.0",
        "2.0,2.75,1.0,0.0,0.0",
    ]
    assert any("No surface tables" in note for note in reply["notes"])


def test_an_imported_case_is_exported_with_no_host(
    session: Session,  # noqa: F811
    host: AgentHost,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from stokes.api.commands import case
    from stokes.run import external

    plan = external.CasePlan()
    plan.files["system/controlDict"] = b"application icoFoam;\n"
    plan.steps.append({"name": "s1", "argv": ["blockMesh"]})
    monkeypatch.setattr(case, "_case_node", lambda _ctx, _ref: SimpleNamespace(name="cavity"))
    monkeypatch.setattr(external, "plan_case", lambda *_a, **_k: plan)
    session.execute("case.export", path="c", folder=str(tmp_path), case="cavity", wait=True)
    assert (tmp_path / "c" / "system" / "controlDict").read_bytes() == b"application icoFoam;\n"
    assert "    blockMesh\n" in (tmp_path / "c" / "README.txt").read_text()
    assert "job.export" not in host.calls


@pytest.mark.parametrize("name", ["../evil", "/evil", "a/../../evil", "..\\evil"])
def test_a_host_s_zip_cannot_write_outside(tmp_path: Path, name: str) -> None:
    zipped, folder = tmp_path / "z.zip", tmp_path / "out"
    folder.mkdir()
    with zipfile.ZipFile(zipped, "w") as archive:
        info = zipfile.ZipInfo("x")
        info.filename = name
        archive.writestr(info, "bad")
    export = SimpleNamespace(
        folder=folder, notes=[], need_space=lambda _n: None, check=lambda: None, progress=print
    )
    with pytest.raises(StokesError, match="outside the export"):
        export_case.unpack(export, zipped, lambda part: part)  # type: ignore[arg-type]
    assert list(folder.iterdir()) == [] and not (tmp_path / "evil").exists()


def test_a_long_monitor_keeps_every_row() -> None:
    text = "# Time p\n" + "".join(f"{i} {i / 2}\n" for i in range(45_000))
    columns, rows = export_tables.monitor_table(text)
    assert columns == ["Time", "p"] and len(rows) == 45_000 and rows[-1] == [44_999.0, 22_499.5]


def test_tables_have_units_and_empty_cells(tmp_path: Path) -> None:
    columns, rows = export_tables.streams_table(
        {
            "units": {"mass_flow": "kg/s", "pressure": "Pa", "temperature": "K", "heat": "W"},
            "streams": [{"region": "air", "inlets": ["a", "b"], "mass_flow": 0.5, "heat": None}],
        }
    )
    export_tables.write_csv(tmp_path / "s.csv", columns, rows)
    head, row = (tmp_path / "s.csv").read_text(encoding="utf-8-sig").splitlines()
    assert head.startswith("region,inlets,outlets,flow_in [kg/s]") and head.endswith("heat [W]")
    assert row == "air,a b,,0.5,,,,,,,"
    columns, rows = export_tables.residual_table(
        [{"iteration": 1, "time": 1.0, "residuals": {"p": 1.0}}, {"iteration": 2, "time": 2.0}]
    )
    assert columns == ["iteration", "time", "p"] and rows[1] == [2, 2.0, None]


def test_wait_raises_the_cancel(session: Session, host: AgentHost, tmp_path: Path) -> None:  # noqa: F811
    host.hold.clear()
    service = ExportService.of(session)

    def stop() -> None:
        while not service.cancel():
            pass
        host.hold.set()

    threading.Thread(target=stop, daemon=True).start()
    with pytest.raises(ExportCancelled):
        session.execute("mesh.export", path="m", folder=str(tmp_path), wait=True)


def test_a_fluent_mesh_needs_nothing_on_the_host_and_has_the_model_s_names(
    session: Session,  # noqa: F811
    host: AgentHost,
    tmp_path: Path,
) -> None:
    node = session.require_project().find("n_mesh")
    assert node is not None
    node.meta["patch_types"] = {"a": "patch", "b": "wall"}
    session.execute("mesh.export", path="f", folder=str(tmp_path), formats=["fluent"], wait=True)
    text = (tmp_path / "f" / "mesh.msh").read_text()
    assert "(12 (2 1 1 1 4))" in text and "fluid" in text
    said = (tmp_path / "f" / "README.txt").read_text()
    assert "Ansys Fluent mesh" in said and "Cell zones: " in said and "b (wall)" in said
    assert not list((host.case / "artifacts").glob("export-*"))
