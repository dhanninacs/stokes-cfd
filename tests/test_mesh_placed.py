"""Bodies meshed by themselves and put into the main mesh (`stokes.mesh.placed`): what is written,
in which order it runs, and what is refused."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("OCP", reason="needs the cad extra (OCP)")

from stokes.api import Session
from stokes.mesh.basis import mesh_basis
from stokes.mesh.controls import with_finish
from stokes.mesh.drivers import cfmesh
from stokes.mesh.errors import MeshInvalid
from stokes.mesh.model import SETTINGS_PATH
from stokes.mesh.snapshot import snapshot_for
from stokes_agent.flags import ARGV_PATTERNS


def build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sensor_at: str = "0 [mm]") -> Session:
    """A 60 x 60 x 120 mm tunnel, and a 10 mm ball in a 20 mm box of its own beside it."""
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    session = Session()
    session.execute("project.new", name="tunnel")
    size = {"width": "60 [mm]", "height": "60 [mm]", "depth": "120 [mm]"}
    made = session.execute(
        "cad.build",
        features=[{"name": "tunnel", "type": "box", "params": size}],
        tags={"inlet": {"at": "z_min"}, "outlet": {"at": "z_max"}, "far": "rest"},
    )
    assert made["ok"], made
    tunnel = made["bodies"][0]["id"]
    box = {"width": "20 [mm]", "height": "20 [mm]", "depth": "20 [mm]"}
    ball = {"radius": "5 [mm]", "origin": ["0 [mm]", "0 [mm]", "10 [mm]"], "combine": "cut"}
    made = session.execute(
        "cad.build",
        features=[
            {"name": "sensor", "type": "box", "params": box},
            {"name": "ball", "type": "sphere", "params": ball},
        ],
        tags={"ball": {"surface": "sphere"}},
    )
    assert made["ok"], made
    kinds = {"inlet": "velocity_inlet", "outlet": "pressure_outlet", "far": "symmetry"}
    for tag, kind in {**kinds, "ball": "wall"}.items():
        session.execute("boundary.assign", target=tag, kind=kind)
    values = {"domain_part": tunnel, "base_size": "4 [mm]", "surface_size": "4 [mm]"}
    session.execute("mesh.configure", mesher="cfmesh", values={**values, "cores": 4})
    wall = next(
        n for n in session.require_project().nodes() if n.type == "boundary" and n.name == "ball"
    )
    session.execute("parameter.set", node=wall.id, name="mesh_size", value="1 [mm]")
    session.execute("parameter.set", node=wall.id, name="layers", value=3)
    body = body_of(session)
    session.execute("parameter.set", node=body, name="body_base_size", value="2 [mm]")
    step = ["0 [mm]", sensor_at, "40 [mm]"]
    session.execute("mesh.edit_add", kind="place", name="put", body=body, step=step)
    return session


def body_of(session: Session) -> str:
    """The solid with the ball cut out of it, the last thing made."""
    parts = [n for n in session.require_project().nodes() if n.type == "part"]
    return str([p for p in parts if p.params.get("simulate") is not False][-1].id)


def record(session: Session) -> Any:  # Any: SnappySnapshot
    settings = session.require_project().find(SETTINGS_PATH)
    assert settings is not None
    return snapshot_for(session, settings)


def test_the_body_is_meshed_first_and_put_in_before_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = build(tmp_path, monkeypatch)
    snap = record(session)
    [body] = snap.placed
    assert body.outer == "unassigned" and body.snap.base_size == pytest.approx(0.002)
    assert cfmesh.patch_types(snap) == {
        "inlet": "patch",
        "outlet": "patch",
        "far": "symmetry",
        "ball": "wall",
    }
    files = cfmesh.write(snap)
    for name in (body.name, "around"):
        assert f"system/{name}/meshDict" in files
        assert f"constant/geometry/body_{name}.stl" in files
    assert files["system/around/meshDict"] == files["system/meshDict"]
    assert "nLayers" in files[f"system/{body.name}/meshDict"]
    steps = with_finish(cfmesh.steps(snap), snap)
    names = [s["name"] for s in steps]
    assert len(set(names)) == len(names)
    words = [" ".join(s["argv"]) for s in steps]
    order = [
        f"stokesmesh region-start . --name {body.name}",
        "cartesianMesh",
        f"stokesmesh region-store . --name {body.name}",
        "stokesmesh region-start . --name around",
        "cartesianMesh",
        f"stokesmesh insert . --mesh {body.name} --region --outer unassigned --by 0,0,0.04",
        "checkMesh",
    ]
    left = iter(words)
    assert all(any(w == wanted for w in left) for wanted in order), words
    for argv in (s["argv"] for s in steps if s["argv"] and s["argv"][0] == "stokesmesh"):
        said = " ".join(argv[1:])
        assert any(re.fullmatch(p, said) for p in ARGV_PATTERNS["stokesmesh"]), said


def test_another_place_is_another_mesh_with_the_same_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from stokes.mesh.placed import digests

    session = build(tmp_path, monkeypatch)
    before = record(session)
    edit = next(n for n in session.require_project().nodes() if n.type == "mesh_edit")
    session.execute("parameter.set", node=edit.id, name="angle", value="20 [deg]")
    after = record(session)
    assert digests(before.placed) == digests(after.placed)
    assert mesh_basis(before, "1", "org-14") != mesh_basis(after, "1", "org-14")
    turned = [s["argv"] for s in with_finish(cfmesh.steps(after), after) if "insert" in s["argv"]]
    assert "--turn 0,0,1 20 --about 0,0,0" in " ".join(turned[0])
    # Its own cells are another mesh of it, and so is a wall of its own
    wall = next(
        n for n in session.require_project().nodes() if n.type == "boundary" and n.name == "ball"
    )
    session.execute("parameter.set", node=wall.id, name="layers", value=5)
    finer = record(session)
    assert digests(finer.placed) != digests(after.placed)
    assert mesh_basis(finer, "1", "org-14") != mesh_basis(after, "1", "org-14")


def test_a_preview_shows_the_main_mesh_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = build(tmp_path, monkeypatch)
    session.execute("mesh.configure", values={"stop_after": "sizes"})
    snap = record(session)
    said = " ".join(" ".join(s["argv"]) for s in with_finish(cfmesh.steps(snap), snap))
    assert "insert" not in said and "region-start" not in said


def test_what_cannot_be_placed_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = build(tmp_path, monkeypatch)
    with pytest.raises(MeshInvalid, match="name the body to place"):
        session.execute("mesh.edit_add", kind="place")
    session.execute("mesh.configure", mesher="filled", values={})
    with pytest.raises(MeshInvalid, match="hex-dominant, tetrahedral or"):
        record(session)
    session.execute("mesh.configure", mesher="cfmesh", values={"domain_part": body_of(session)})
    with pytest.raises(MeshInvalid, match="cannot be placed in itself"):
        record(session)


def test_an_older_host_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from stokes.mesh.service import MeshService

    session = build(tmp_path, monkeypatch)
    service = MeshService.of(session)
    host = {"default_install_id": "a", "installs": [{"id": "a", "mesh_insert": False}]}
    with pytest.raises(MeshInvalid, match="cannot put a body into a mesh yet"):
        service._case_for(record(session), "org-14", host)
    host["installs"][0]["mesh_insert"] = True  # type: ignore[index]
    service._case_for(record(session), "org-14", host)
