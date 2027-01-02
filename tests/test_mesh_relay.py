"""A mesh made on one host and solved on another comes through this computer (ADR-0060, step 1c)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.compile.snapshot import SolveSnapshot
from stokes.errors import StokesError
from stokes.run import executors, mesh_relay
from stokes.run.executors import FoamRunExecutor
from stokes.run.records import RunRecord
from stokes.run.store import RunStore

MESH = {
    "constant/polyMesh/points": b"points",
    "constant/polyMesh/faces": b"faces",
    "constant/fluid/polyMesh/owner": b"owner",
    "constant/cellToRegion": b"regions",
}


def a_zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


@pytest.mark.parametrize(
    ("name", "ok"),
    [
        ("constant/polyMesh/points", True),
        ("constant/fluid/polyMesh/owner", True),
        ("constant/cellToRegion", True),
        ("constant/transportProperties", False),
        ("system/controlDict", False),
        ("constant/polyMesh/../../system/controlDict", False),
        ("/constant/polyMesh/points", False),
    ],
)
def test_only_mesh_files_are_accepted(name: str, ok: bool) -> None:
    assert mesh_relay.mesh_member(name) is ok


def test_a_mesh_zip_is_read_whole(tmp_path: Path) -> None:
    assert mesh_relay.read_mesh_zip(a_zip(tmp_path / "m.zip", MESH)) == MESH


def test_a_zip_with_anything_else_is_refused(tmp_path: Path) -> None:
    zipped = a_zip(tmp_path / "m.zip", {**MESH, "system/controlDict": b"x"})
    with pytest.raises(StokesError) as caught:
        mesh_relay.read_mesh_zip(zipped)
    assert caught.value.code == "run.mesh_relay_refused"


def test_a_mesh_too_large_for_one_job_is_refused(tmp_path: Path) -> None:
    with pytest.raises(StokesError) as caught:
        mesh_relay.read_mesh_zip(a_zip(tmp_path / "m.zip", MESH), limit=10)
    assert caught.value.code == "run.mesh_too_large_to_relay"
    assert "mesh on the machine that will solve" in str(caught.value)


class MeshHost:
    """The host that meshed: packs on `job.export`, drops on `job.export_drop`."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def call(self, method: str, timeout: float = 60.0, **params: Any) -> dict[str, Any]:
        self.calls.append(method)
        if method == "job.export":
            assert params["include"] == ["mesh"]
            return {"artifact": "export-x.zip", "sha256": "0" * 64, "size": 100}
        return {}

    def subscribe(self, listener: Any) -> Any:
        return lambda: None


def test_the_relay_fetches_and_drops_the_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_fetch(runner: Any, job: str, name: str, target: Path, *args: Any, **kw: Any) -> Path:
        return a_zip(target, MESH)

    monkeypatch.setattr(mesh_relay, "fetch_artifact", fake_fetch)
    source = MeshHost()
    assert mesh_relay.relay_mesh(source, "j_mesh") == MESH
    assert source.calls == ["job.export", "job.export_drop"]


class SolveHost(MeshHost):
    """The host that solves: records what `job.create` was given."""

    def __init__(self) -> None:
        super().__init__()
        self.created: dict[str, Any] = {}

    def call(self, method: str, timeout: float = 60.0, **params: Any) -> dict[str, Any]:
        self.calls.append(method)
        if method == "job.create":
            self.created = params
            return {"job": "j_" + "e" * 12}
        return {}


def test_a_solve_elsewhere_carries_the_mesh_in_its_case(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mesh_relay, "relay_mesh", lambda source, job, limit=0: dict(MESH))
    monkeypatch.setattr(executors, "case_for", lambda snap: ({"system/controlDict": "x"}, []))
    session = Session()
    session.execute("project.new", name="duct")
    store = RunStore.of(session)
    record = store.add(RunRecord(id=store.new_id(), name="duct", state="queued"))
    snap = SolveSnapshot(
        settings_id="n_s",
        engine="of14.incompressibleFluid",
        turbulence="laminar",
        iterations=10,
        write_interval=10,
        residual_target=1e-5,
        nu=1.5e-5,
        rho=1.2,
        patches=(),
    )
    target = SolveHost()
    FoamRunExecutor(session, store).start(
        run=record,
        snap=snap,
        runner=target,
        host="rented",
        engine="of14",
        mesh_job="j_mesh",
        mesh_source=MeshHost(),
    )
    assert target.created["copy_from"] is None
    assert set(MESH) <= set(target.created["files"])


def test_a_resume_on_another_host_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mesh_relay, "relay_mesh", lambda source, job, limit=0: dict(MESH))
    monkeypatch.setattr(executors, "case_for", lambda snap: ({"system/controlDict": "x"}, []))
    session = Session()
    session.execute("project.new", name="duct")
    store = RunStore.of(session)
    record = store.add(RunRecord(id=store.new_id(), name="duct", state="queued"))
    snap = SolveSnapshot(
        settings_id="n_s",
        engine="of14.incompressibleFluid",
        turbulence="laminar",
        iterations=10,
        write_interval=10,
        residual_target=1e-5,
        nu=1.5e-5,
        rho=1.2,
        patches=(),
    )
    with pytest.raises(StokesError) as caught:
        FoamRunExecutor(session, store).start(
            run=record,
            snap=snap,
            runner=SolveHost(),
            host="rented",
            engine="of14",
            mesh_job="j_mesh",
            resume_job="j_old",
            mesh_source=MeshHost(),
        )
    assert caught.value.code == "run.no_resume"
