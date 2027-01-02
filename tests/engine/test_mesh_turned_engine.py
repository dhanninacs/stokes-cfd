"""Cells lined up with a tilted boundary, where there is more than one plain body (ADR-0070
addendum): a refined volume, sizes from the exact shape, and two bodies each with a direction of
its own. Needs StokesMesh on the host."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from tests.engine.ducts import check_log

pytestmark = [pytest.mark.engine, pytest.mark.slow]

LEAN = {"angle": "25 [deg]", "axis": "x"}
TURN = {"angle": "15 [deg]", "axis": "z"}


def _leaning(features: list[dict[str, Any]], last: str) -> list[dict[str, Any]]:
    return [
        *features,
        {"name": "leaning", "type": "rotate", "on": last, "params": LEAN},
        {"name": "turned", "type": "rotate", "on": "leaning", "params": TURN},
    ]


def _wall_along(session: Any, part: str, name: str, face: int) -> None:
    session.execute("tag.create", name=name, members=[{"part": part, "faces": [face]}])
    session.execute("boundary.assign", target=name, kind="wall")
    nodes = [n for n in session.require_project().nodes() if n.type == "boundary"]
    mine = next(n for n in nodes if n.name == name)
    session.execute("parameter.set", node=str(mine.id), name="align_cells", value="along")


def _meshed(session: Any, tmp_path: Path) -> Path:
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    assert status["state"] == "done", (status, session.execute("mesh.log", lines=40))
    node = session.require_project().find(status["path"])
    assert node is not None
    return tmp_path / "agent/jobs" / str(node.params["job"])


def _free(session: Any, tmp_path: Path, region: str) -> Any:
    """The same mesh with its cells as the grid has them."""
    from stokes_agent.foamascii import read_mesh

    for node in [n for n in session.require_project().nodes() if n.type == "boundary"]:
        session.execute("parameter.set", node=str(node.id), name="align_cells", value="free")
    return read_mesh(_meshed(session, tmp_path), region)


def _at_a_slant(mesh: Any) -> float:
    """The mean angle, in degrees, between a face inside the mesh and the line across it."""
    corners = mesh.points
    centres = np.zeros((mesh.cells, 3))
    count = np.zeros(mesh.cells)
    middle = np.array([corners[f].mean(axis=0) for f in mesh.faces])
    for cells, at in ((mesh.owner, middle), (mesh.neighbour, middle[: len(mesh.neighbour)])):
        np.add.at(centres, cells, at)
        np.add.at(count, cells, 1)
    centres /= count[:, None]
    n = len(mesh.neighbour)
    across = centres[mesh.neighbour] - centres[mesh.owner[:n]]
    normal = np.array(
        [
            np.cross(corners[f[1]] - corners[f[0]], corners[f[2]] - corners[f[0]])
            for f in mesh.faces[:n]
        ]
    )
    cosine = np.einsum("ij,ij->i", across, normal) / (
        np.linalg.norm(across, axis=1) * np.linalg.norm(normal, axis=1)
    )
    return float(np.degrees(np.arccos(np.clip(np.abs(cosine), 0, 1))).mean())


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    made = Session()
    made.execute("project.new", name="tilted")
    return made


def test_a_refined_box_leans_as_it_was_drawn(session: Any, tmp_path: Path) -> None:
    """Small cells in a box along the drawing's axes, in a duct at a slant to them."""
    from stokes_agent.foamascii import read_mesh

    size = {"width": "20 [mm]", "height": "10 [mm]", "depth": "40 [mm]"}
    made = session.execute(
        "cad.build",
        features=_leaning([{"name": "box", "type": "box", "params": size}], "box"),
    )
    part = made["bodies"][0]["id"]
    faces = session.execute("geometry.faces", part=part)["faces"]
    _wall_along(session, part, "floor", max(faces, key=lambda f: f["area"])["id"])
    values = {"domain_part": part, "cores": 2, "base_size": "1 [mm]", "accept_unassigned": True}
    session.execute("mesh.configure", mesher="cfmesh", values={**values, "mark_edges": True})
    session.execute("mesh.refine_add", shape="box", cell_size="0.5 [mm]")
    node = next(n for n in session.require_project().nodes() if n.type == "mesh_refinement")
    box = made["bodies"][0]["box"]
    middle = 0.5 * (np.array(box["min"]) + np.array(box["max"]))
    half = np.array([3e-3, 2e-3, 6e-3])
    session.execute(
        "mesh.refine_set", refinement=node.id, centre=middle.tolist(), size=(2 * half).tolist()
    )
    job = _meshed(session, tmp_path)
    assert (job / "log.alignBack").is_file() and not (job / "log.alignSurface").exists()
    mesh = read_mesh(job)
    off = np.abs(mesh.points - middle)
    inside = np.all(off < half - 5e-4, axis=1).sum() / np.prod(2 * (half - 5e-4))
    ring = np.all(off < half + 2.5e-3, axis=1) & np.any(off > half + 1.5e-3, axis=1)
    beside = ring.sum() / (np.prod(2 * (half + 2.5e-3)) - np.prod(2 * (half + 1.5e-3)))
    print(f"points a cubic mm: {1e-9 * inside:.1f} inside the box, {1e-9 * beside:.1f} beside it")
    assert 1e-9 * inside == pytest.approx(8.0, rel=0.15)
    assert 1e-9 * beside < 2.5, "cells of the base size, and what joins the two"
    slant = {"along": _at_a_slant(mesh), "free": _at_a_slant(_free(session, tmp_path, ""))}
    print(f"cells at a slant, degrees: {slant}")
    assert slant["along"] < 0.6 * slant["free"]
    assert "Mesh OK" in check_log(job)


def test_each_body_has_a_direction_of_its_own(session: Any, tmp_path: Path) -> None:
    """A leaning block, twisted by 30 degrees about the square channel in it."""
    from stokes_agent.foamascii import read_mesh

    block = {"width": "30 [mm]", "height": "30 [mm]", "depth": "20 [mm]"}
    channel = {"width": "10 [mm]", "height": "10 [mm]", "depth": "20 [mm]"}
    twist = {"angle": "30 [deg]", "axis": "z"}
    shapes: list[dict[str, Any]] = [
        {"name": "block", "type": "box", "params": block},
        {"name": "twisted", "type": "rotate", "on": "block", "params": twist},
        {"name": "bored", "type": "box", "params": {**channel, "combine": "cut"}},
    ]
    built = session.execute(
        "cad.build",
        features=[*_leaning(shapes, "bored"), {"name": "flow", "type": "fluid_volume"}],
    )
    assert built["ok"], built
    water = built["bodies"][0]["id"]
    parts = [n for n in session.require_project().nodes() if n.type == "part"]
    metal = next(str(n.id) for n in parts if n.params["simulate"] and str(n.id) != water)
    for name, kind, part in (("water", "fluid", water), ("metal", "solid", metal)):
        session.execute("region.create", name=name, kind=kind, bodies=[part])
    for name, part in (("end", water), ("side", metal)):
        faces = session.execute("geometry.faces", part=part)["faces"]
        flat = [
            f
            for f in faces
            if f["area"] == pytest.approx(1e-4 if part == water else 6e-4, rel=1e-3)
        ]
        _wall_along(session, part, name, flat[0]["id"])
    values = {"domain_part": water, "base_size": "1 [mm]", "cores": 2, "layers": 0}
    values |= {"separate_bodies": True, "accept_unassigned": True}
    session.execute("mesh.configure", mesher="cfmesh", values=values)
    job = _meshed(session, tmp_path)
    for name in ("water", "metal"):
        slant = {"along": _at_a_slant(read_mesh(job, name))}
        slant["free"] = _at_a_slant(_free(session, tmp_path, name))
        print(f"{name}, cells at a slant, degrees: {slant}")
        assert slant["along"] < 0.6 * slant["free"]
    turns = [(job / f).read_text() for f in ("log.alignSurface", "log.alignSurface2")]
    assert turns[0] != turns[1], "each its own turn"
