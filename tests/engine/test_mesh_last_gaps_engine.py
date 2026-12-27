"""The last settings of ADR-0070 on real meshes: going on from a preview, layers on an inlet, marked
faces, cells joined, one covered gap, and a FIRE file. Needs StokesMesh on the host."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from tests.engine.test_mesh_edits_engine import WALLS, _duct, _mesh

pytestmark = pytest.mark.engine


def _set(session: Any, **values: Any) -> None:  # Any: JSON
    session.execute("mesh.configure", values=values)


def _job(session: Any, tmp_path: Path) -> Path:
    status = session.execute("mesh.status")
    node = session.require_project().find(status["path"])
    return tmp_path / "agent" / "jobs" / str(node.params["job"])


def _generate(session: Any, **how: Any) -> dict[str, Any]:  # Any: JSON
    session.execute("mesh.generate", wait=True, **how)
    status = session.execute("mesh.status")
    assert status["state"] == "done", (status, session.execute("mesh.log", lines=40))
    return dict(status)


def _points(session: Any, tmp_path: Path) -> Any:  # Any: an array
    from stokes_agent.foamascii import read_mesh

    return read_mesh(_job(session, tmp_path)).points


@pytest.mark.parametrize(
    ("mesher", "stop"),
    [
        ("cfmesh", "sizes"),
        ("cfmesh", "layers"),
        ("cfmesh_tet", "sizes"),
        ("cfmesh_tet", "surface"),
        ("cfmesh_poly", "surface"),
    ],
)
def test_the_finished_mesh_goes_on_from_the_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mesher: str, stop: str
) -> None:
    from stokes.errors import StokesError

    session = _duct(tmp_path, monkeypatch)
    session.execute("mesh.configure", mesher=mesher, values={"layers": 3})
    _mesh(session, tmp_path)
    whole = _points(session, tmp_path)
    # The layers come after the stop, so they may be asked for once the preview has been looked at
    _set(session, stop_after=stop, layers=3 if stop == "layers" else 0)
    _generate(session, force=True)
    _set(session, stop_after="finished", layers=3)
    _generate(session)  # goes on by itself
    log = "".join(p.read_text(errors="replace") for p in _job(session, tmp_path).glob("log*"))
    assert "Reading mesh generated after step" in log
    gone_on = _points(session, tmp_path)
    assert gone_on.shape == whole.shape
    print(f"{mesher} {stop}: {len(whole)} points, {abs(gone_on - whole).max():.2g} m apart at most")
    assert abs(gone_on - whole).max() < 5e-6

    # The cell size comes before it
    _set(session, stop_after=stop, base_size="2.5 [mm]", surface_size="2.5 [mm]")
    _generate(session, force=True)
    _set(session, stop_after="finished", base_size="2 [mm]")
    with pytest.raises(StokesError, match="changed after the preview"):
        session.execute("mesh.generate", wait=True, from_preview=True)


@pytest.mark.parametrize("kind", ["velocity_inlet", "symmetry"])
def test_layers_grow_on_an_opening_that_asks_for_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    session = _duct(tmp_path, monkeypatch)
    session.execute("boundary.assign", target="inlet", kind=kind)
    _set(session, layers=4)
    before, volume, plain = _mesh(session, tmp_path)
    boundary = next(
        n for n in session.require_project().nodes() if n.type == "boundary" and n.name == "inlet"
    )
    session.execute("parameter.set", node=boundary.id, name="layers", value=4)
    after, same, areas = _mesh(session, tmp_path)
    print(f"{kind}: {before} -> {after}")
    # Four rows more, of as many cells as the inlet has faces: 192 with the walls' own layers
    assert after - before == 4 * 192 and same == pytest.approx(volume, rel=1e-4)
    assert areas["inlet"] == pytest.approx(plain["inlet"], rel=1e-4)


def test_faces_are_marked_and_opened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = _duct(tmp_path, monkeypatch)
    _, volume, plain = _mesh(session, tmp_path)
    where = {
        "axis": "z",
        "centre": ["0 [mm]", "0 [mm]", "30.7 [mm]"],
        "size": ["30 [mm]", "30 [mm]", "1 [mm]"],
    }
    session.execute("mesh.edit_add", kind="mark", name="middle", **where)
    session.execute("mesh.edit_add", kind="mark", name="way_in", tag="inlet")
    _set(session, improve_mesh=True)
    _, same, areas = _mesh(session, tmp_path)
    zones = (_job(session, tmp_path) / "constant/polyMesh/faceZones").read_text()
    assert re.search(r"\bmiddle\b", zones) and re.search(r"\bway_in\b", zones)
    assert same == pytest.approx(volume, rel=1e-6)
    assert areas["walls"] == pytest.approx(plain["walls"], rel=1e-6)
    session.execute("mesh.edit_add", kind="open", tag="walls")
    _, same, areas = _mesh(session, tmp_path)
    assert same == pytest.approx(volume, rel=1e-6)
    assert areas["walls"] == pytest.approx(WALLS + 2 * 200e-6, rel=1e-4)  # both its sides


def test_a_fire_file_and_cells_joined(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = _duct(tmp_path, monkeypatch)
    _set(session, improve_mesh=True, join_bad_cells=True)
    cells, _, _ = _mesh(session, tmp_path)
    made = session.execute(
        "mesh.export", path="fire", folder=str(tmp_path), formats=["fire"], wait=True
    )
    lines = (tmp_path / "fire" / "mesh.fpma").read_text().splitlines()
    print(made.get("bytes"), lines[0])
    assert {"inlet", "outlet", "walls"} <= {line.strip() for line in lines}
    points, faces = int(lines[0]), int(lines[2])
    assert points > cells and faces > 3 * cells
    assert not (_job(session, tmp_path) / "FPMA").exists()
