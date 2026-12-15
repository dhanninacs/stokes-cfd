"""`stokes_agent.export`: what an export packs, what it leaves behind, and that it stops.

The case is the hand-written hex case of `test_agent_extract`, so VTK reads a real polyMesh.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from stokes_agent import export
from tests.test_agent_extract import _can_symlink, write_hex_case

TOKEN = "0123456789ab"


def never() -> bool:
    return False


def quiet(_stage: str, _fraction: float) -> None:
    return


@pytest.fixture
def job(tmp_path: Path) -> Path:
    """A finished job: the case, two written times, and the agent's own files beside them."""
    case = tmp_path / "jobs" / "j_000000000001"
    case.mkdir(parents=True)
    write_hex_case(case)
    for name in ("0", "10", "20"):
        (case / name).mkdir(exist_ok=True)
        (case / name / "marker").write_text(f"time {name}")
    (case / "postProcessing" / "flow" / "0").mkdir(parents=True)
    (case / "postProcessing" / "flow" / "0" / "a.dat").write_text("# Time\n")
    (case / "log.solve").write_text("the agent's log")
    (case / "processor0" / "constant" / "polyMesh").mkdir(parents=True)
    (case / "processor0" / "constant" / "polyMesh" / "points").write_text("x")
    return case


def names(case: Path) -> set[str]:
    with zipfile.ZipFile(case / "artifacts" / export.artifact_name(TOKEN)) as archive:
        return set(archive.namelist())


def test_a_mesh_export_holds_the_mesh_and_nothing_else(job: Path) -> None:
    (job / "constant" / "fluid" / "polyMesh").mkdir(parents=True)
    (job / "constant" / "fluid" / "polyMesh" / "points").write_text("region")
    reply = export.pack(job, TOKEN, ["mesh"], "none", quiet, never)
    found = names(job)
    assert "constant/polyMesh/points" in found and "constant/fluid/polyMesh/points" in found
    assert all("polyMesh" in name for name in found)
    assert reply["files"] == len(found)


@pytest.mark.parametrize(
    ("times", "kept"), [("none", set()), ("latest", {"20"}), ("all", {"10", "20"})]
)
def test_a_case_export_takes_the_times_asked_for(job: Path, times: str, kept: set[str]) -> None:
    export.pack(job, TOKEN, ["case"], times, quiet, never)
    tops = {name.split("/")[0] for name in names(job)}
    assert {"0", "constant"} <= tops
    assert tops & {"10", "20"} == kept
    assert ("postProcessing" in tops) is (times != "none")
    assert not tops & {"log.solve", "artifacts", "processor0"}


def test_the_index_has_the_digest_and_drop_removes_both(job: Path) -> None:
    reply = export.pack(job, TOKEN, ["mesh"], "none", quiet, never)
    index = json.loads((job / "artifacts" / "index.json").read_text())
    assert index[reply["artifact"]] == {"size": reply["size"], "sha256": reply["sha256"]}
    assert export.drop(job, TOKEN) is True
    assert export.drop(job, TOKEN) is False
    assert reply["artifact"] not in json.loads((job / "artifacts" / "index.json").read_text())
    assert [p.name for p in (job / "artifacts").iterdir()] == ["index.json"]


def test_a_cancel_leaves_nothing(job: Path) -> None:
    asked = iter([False, False, True])
    with pytest.raises(export.ExportCancelled):
        export.pack(job, TOKEN, ["case"], "all", quiet, lambda: next(asked, True))
    assert list((job / "artifacts").iterdir()) == []


def test_refusals(job: Path, tmp_path: Path) -> None:
    for token in ("", "../../evil", "0123456789AB", "0123456789abc"):
        with pytest.raises(ValueError, match="not an export id"):
            export.artifact_name(token)
    with pytest.raises(ValueError, match="include"):
        export.pack(job, TOKEN, ["everything"], "none", quiet, never)
    with pytest.raises(ValueError, match="times"):
        export.pack(job, TOKEN, ["case"], "first", quiet, never)
    bare = tmp_path / "bare"
    (bare / "system").mkdir(parents=True)
    (bare / "system" / "controlDict").write_text("x")
    with pytest.raises(ValueError, match="no mesh"):
        export.pack(bare, TOKEN, ["mesh"], "none", quiet, never)


@pytest.mark.skipif(not _can_symlink(), reason="this account cannot make links")
def test_a_link_is_never_packed(job: Path, tmp_path: Path) -> None:
    secret = tmp_path / "secret"
    secret.write_text("key")
    (job / "constant" / "polyMesh" / "leak").symlink_to(secret)
    (job / "system").mkdir(exist_ok=True)
    (job / "system" / "leak").symlink_to(secret)
    export.pack(job, TOKEN, ["case"], "none", quiet, never)
    assert not any("leak" in name for name in names(job))


def test_the_vtk_files_read_back(job: Path, tmp_path: Path) -> None:
    pytest.importorskip("vtkmodules")
    from vtkmodules.vtkIOXML import vtkXMLPolyDataReader, vtkXMLUnstructuredGridReader

    export.pack(job, TOKEN, ["vtk"], "latest", quiet, never)
    with zipfile.ZipFile(job / "artifacts" / export.artifact_name(TOKEN)) as archive:
        archive.extractall(tmp_path / "out")
    folder = tmp_path / "out" / "VTK"
    volumes, patches = list(folder.rglob("*.vtu")), list(folder.rglob("*.vtp"))
    assert len(volumes) == 1 and patches
    grid = vtkXMLUnstructuredGridReader()
    grid.SetFileName(str(volumes[0]))
    grid.Update()
    assert grid.GetOutput().GetNumberOfCells() >= 1
    surface = vtkXMLPolyDataReader()
    surface.SetFileName(str(patches[0]))
    surface.Update()
    assert surface.GetOutput().GetNumberOfCells() >= 1
    collection = (folder / "results.pvd").read_text()
    for path in (*volumes, *patches):
        assert f'file="{path.relative_to(folder).as_posix()}"' in collection
