"""What is handed to StokesMesh when a mesh is written for another program."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from stokes_agent import mesh_files

ZONES = """FoamFile { format ascii; class cellZoneList; object cellZones; }
2
(
air { type cellZone; cellLabels List<label> 2(0 1); }
fin { type cellZone; cellLabels List<label> 2(2 3); }
)
"""


@pytest.mark.parametrize(
    ("zones", "solids", "asked"),
    [
        (ZONES, ["fin", "gone"], ["--solids", "fin"]),
        (ZONES, ["gone"], []),
        (ZONES, [], []),
        ("", ["fin"], []),
    ],
)
def test_cgns_is_told_the_solids_the_mesh_has(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, zones: str, solids: list[str], asked: list[str]
) -> None:
    job = tmp_path / "job"
    (job / "constant" / "polyMesh").mkdir(parents=True)
    if zones:
        (job / "constant" / "polyMesh" / "cellZones").write_text(zones)
    calls: list[list[str]] = []

    def run(_program: str, argv: list[str], *_rest: Any) -> None:
        calls.append(argv)
        (tmp_path / "mesh.cgns").write_bytes(b"x")

    monkeypatch.setattr(mesh_files, "_tool", lambda _name: ("stokesmesh", {}))
    monkeypatch.setattr(mesh_files, "_run", run)
    made = mesh_files.write_formats(job, tmp_path, ["cgns"], lambda: False, {"solids": solids})
    target = tmp_path / "mesh.cgns"
    assert list(made) == [target]
    assert calls == [["export", str(job), "--cgns", str(target), *asked]]
