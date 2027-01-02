"""Words of the mesher's own dictionary set by hand (`mesh.entry_set`, issue #53)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.errors import StokesError
from stokes.mesh import entries
from stokes.mesh.basis import mesh_basis
from stokes.mesh.drivers import driver_for
from stokes.mesh.snapshot import snapshot_for


@pytest.fixture
def duct(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    monkeypatch.syspath_prepend(str(Path(__file__).parent.parent))
    from tools.e2e_support import duct_project

    session = Session()
    duct_project(session, tmp_path / "duct.stokes")
    session.execute("mesh.configure", mesher="cfmesh", values={"base_size": "4 [mm]"})
    return session


def _snap(session: Session) -> Any:
    return snapshot_for(session, session.require_project().get("/mesh/settings"))


def _basis(session: Session) -> str:
    return mesh_basis(_snap(session), "d", "org-14")


def test_an_entry_reaches_the_file_and_the_basis_and_comes_back(duct: Session) -> None:
    plain = _basis(duct)
    said = duct.execute("mesh.entry_set", path=["minContactAngle"], value=30)
    assert said["file"] == "system/meshDict" and said["text"] == "30" and said["original"] is None
    snap = _snap(duct)
    files = entries.apply(driver_for("cfmesh").write(snap), snap)
    assert "minContactAngle" in files["system/meshDict"]
    assert _basis(duct) != plain
    duct.execute("history.undo")
    assert _basis(duct) == plain
    duct.execute("history.redo")
    assert duct.execute("mesh.entry_reset") == {"removed": 1, "entries": 0}
    assert _basis(duct) == plain


def test_it_wins_over_the_setting_and_says_what_was_there(duct: Session) -> None:
    said = duct.execute("mesh.entry_set", path=["maxCellSize"], value=0.003, file="meshDict")
    assert said["text"] == "0.003" and said["original"] == "0.004"
    assert duct.execute("mesh.entry_set", path=["maxCellSize"], value=0.002)["entries"] == 1
    shown = duct.execute("mesh.entries")
    row = next(r for r in shown["rows"] if r["path"] == ["maxCellSize"])
    assert row["text"] == "0.002" and row["original"] == "0.004" and row["set"] is True
    assert sum(1 for r in shown["rows"] if r.get("set")) == 1
    assert entries.said(_snap(duct).controls["entries"]).endswith("dictionary: maxCellSize")


def test_an_entry_of_another_mesher_is_kept_and_not_used(duct: Session) -> None:
    duct.execute("mesh.entry_set", path=["minContactAngle"], value=30)
    duct.execute("mesh.configure", mesher="snappy")
    assert "entries" not in _snap(duct).controls
    assert [e["used"] for e in duct.execute("mesh.entries")["entries"]] == [False]
    path = ["snapControls", "nRelaxIter"]
    assert duct.execute("mesh.entry_set", path=path, value=9)["text"] == "9"
    duct.execute("mesh.configure", mesher="cfmesh")
    assert [e["path"] for e in _snap(duct).controls["entries"]] == [["minContactAngle"]]
    assert duct.execute("mesh.entry_reset", file="snappyHexMeshDict")["removed"] == 1


def test_it_is_recorded_before_there_is_a_shape(tmp_path: Path) -> None:
    """A trial's copy is changed before its geometry is read."""
    session = Session()
    session.execute("project.new", path=str(tmp_path / "empty.stokes"), name="empty")
    session.execute("mesh.configure", mesher="cfmesh")
    said = session.execute("mesh.entry_set", path=["minContactAngle"], value=30)
    assert said["entries"] == 1 and said["not_tried"] and "text" not in said
    with pytest.raises(StokesError):
        session.execute("mesh.entry_set", path=["minContactAngle"], value="#calc")


def test_a_mesher_without_a_dictionary_says_so(duct: Session) -> None:
    duct.execute("mesh.configure", mesher="filled")
    with pytest.raises(StokesError, match=r"mesh\.settings"):
        duct.execute("mesh.entry_set", path=["anything"], value=1)


@pytest.mark.parametrize(
    "call",
    [
        {"path": ["a"], "value": "#calc"},
        {"path": ["a"], "value": "1; functions { x"},
        {"path": ["a"], "value": '"$HOME"'},
        {"path": ["#include"], "value": "x"},
        {"path": [], "value": 1},
        {"path": ["a"], "value": 1, "file": "controlDict"},
        {"path": ["a"], "value": 1, "file": "../0/U"},
        {"path": ["boundaryLayers"], "value": {"text": "x"}},
    ],
)
def test_what_is_no_plain_value_is_refused_and_nothing_is_recorded(
    duct: Session, call: dict[str, Any]
) -> None:
    with pytest.raises(StokesError):
        duct.execute("mesh.entry_set", **call)
    assert not duct.require_project().get("/mesh/settings").params.get("entries")


def test_a_stored_entry_is_checked_too(duct: Session) -> None:
    """A project file is no more trusted than a call."""
    node = duct.require_project().get("/mesh/settings")
    for file, value in (("system/controlDict", 1), ("system/meshDict", "#include")):
        with pytest.raises(StokesError):
            duct.execute(
                "parameter.set",
                node=str(node.id),
                name="entries",
                value=[{"file": file, "path": ["a"], "value": value}],
            )


def test_a_variant_may_set_one(duct: Session) -> None:
    from stokes.api.mesh_trials import change

    call = {"command": "mesh.entry_set", "params": {"path": ["minContactAngle"], "value": 20}}
    change(duct, {"also": [call]})
    assert _snap(duct).controls["entries"][0]["value"] == 20
