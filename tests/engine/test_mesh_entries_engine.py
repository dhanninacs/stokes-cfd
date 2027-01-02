"""A word set by hand in the mesher's own dictionary, on real meshes (`mesh.entry_set`).

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 \\
        python -m pytest -q tests/engine/test_mesh_entries_engine.py

It proves that the host takes the file with the entry in it, that the mesher reads it, and that a
variant of `mesh.try` brings it into the project.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from tests.engine.ducts import make_duct

pytestmark = [pytest.mark.engine, pytest.mark.slow]


@pytest.fixture
def duct(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    make_duct(session, tmp_path / "duct.stokes", 0.1, 0.02)
    return session


def _cells(session: Any) -> int:
    session.execute("mesh.generate", wait=True)
    status = session.execute("mesh.status")
    assert status["state"] == "done", (status, session.execute("mesh.log", lines=40))
    return int(session.require_project().find(status["path"]).params["quality"]["cells"])


@pytest.mark.parametrize(
    ("mesher", "path", "value", "least"),
    [
        ("cfmesh", ["boundaryCellSize"], 0.002, 1.5),  # half the base size at every wall
        ("snappy", ["castellatedMeshControls", "nCellsBetweenLevels"], 6, 1.01),
    ],
)
def test_the_mesher_reads_it(
    duct: Any, mesher: str, path: list[str], value: float, least: float
) -> None:
    sizes: dict[str, Any] = {"base_size": "4 [mm]", "layers": 0}
    if mesher == "snappy":
        sizes["surface_size"] = "2 [mm]"
    duct.execute("mesh.configure", mesher=mesher, values=sizes)
    plain = _cells(duct)
    duct.execute("mesh.entry_set", path=path, value=value)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and not duct.execute("mesh.status")["stale"]:
        time.sleep(0.1)
    assert duct.execute("mesh.status")["stale"] is True
    by_hand = _cells(duct)
    assert by_hand > least * plain
    assert any("set by hand" in line for line in duct.execute("mesh.status")["warnings"])
    duct.execute("mesh.entry_reset")
    assert _cells(duct) == plain


def test_a_variant_brings_it_into_the_project(duct: Any) -> None:
    duct.execute("mesh.configure", mesher="cfmesh", values={"base_size": "4 [mm]", "layers": 0})
    entry = {"path": ["boundaryCellSize"], "value": 0.002}
    duct.execute("project.save")
    made = duct.execute(
        "mesh.try",
        variants=[{"name": "fine", "also": [{"command": "mesh.entry_set", "params": entry}]}],
        wait=True,
    )
    rows = {row["name"]: row for row in made["variants"]}
    assert rows["fine"]["cells"] > 1.5 * rows["as_set"]["cells"]
    duct.execute("mesh.try_use", variant="fine")
    assert duct.execute("mesh.entries")["entries"][0]["value"] == 0.002
    assert _cells(duct) == rows["fine"]["cells"]
