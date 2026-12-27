"""A body meshed by itself and put into a tunnel, for real (ADR-0070 addendum): the flow past it is
the flow past the same body cut out of the tunnel. Needs a StokesMesh with `insert`."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.engine
MM3 = 1e-9
BALL = 4 / 3 * math.pi * 125 * MM3
SPEED, DENSITY, VISCOSITY = 0.1, 900.0, 0.09  # Reynolds number 10 on the ball's 10 mm


def _tunnel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, placed: bool) -> Any:
    """A 10 mm ball in the middle of a tunnel of 60 x 60 x 120 mm, cut out of it or placed."""
    from stokes.api import Session

    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    session = Session()
    session.execute("project.new", name="tunnel")
    size = {"width": "60 [mm]", "height": "60 [mm]", "depth": "120 [mm]"}
    features = [{"name": "tunnel", "type": "box", "params": size}]
    ball = {"radius": "5 [mm]", "combine": "cut"}
    tags: dict[str, Any] = {"inlet": {"at": "z_min"}, "outlet": {"at": "z_max"}}
    if not placed:
        cut = {**ball, "origin": ["0 [mm]", "0 [mm]", "50 [mm]"]}
        features.append({"name": "ball", "type": "sphere", "params": cut})
        tags["ball"] = {"surface": "sphere"}
    built = session.execute("cad.build", features=features, tags={**tags, "far": "rest"})
    assert built["ok"], built
    tunnel = built["bodies"][0]["id"]
    values = {"domain_part": tunnel, "base_size": "3 [mm]", "surface_size": "3 [mm]"}
    values |= {"cores": 4, "mark_edges": True}
    if placed:
        box = {"width": "24 [mm]", "height": "24 [mm]", "depth": "24 [mm]"}
        cut = {**ball, "origin": ["0 [mm]", "0 [mm]", "12 [mm]"]}
        built = session.execute(
            "cad.build",
            features=[
                {"name": "own", "type": "box", "params": box},
                {"name": "ball", "type": "sphere", "params": cut},
            ],
            tags={"ball": {"surface": "sphere"}},
        )
        assert built["ok"], built
        body = built["bodies"][0]["id"]
        session.execute("parameter.set", node=body, name="body_base_size", value="1.5 [mm]")
        session.execute("mesh.edit_add", kind="place", body=body, step=[0, 0, "38 [mm]"])
    oil = session.execute("material.create", name="oil", kind="fluid", template="liquid")
    for name, value in (("density", f"{DENSITY} [kg/m^3]"), ("viscosity", f"{VISCOSITY} [Pa*s]")):
        session.execute("parameter.set", node=f"{oil['path']}/{name}", name="value", value=value)
    session.execute("region.create", name="flow", kind="fluid", bodies=[tunnel], material="oil")
    for tag, kind, given in (
        ("inlet", "velocity_inlet", {"velocity": f"{SPEED} [m/s]"}),
        ("outlet", "pressure_outlet", {"pressure": "0 [Pa]"}),
        ("far", "symmetry", {}),
        ("ball", "wall", {}),
    ):
        session.execute("boundary.assign", target=tag, kind=kind, values=given)
    session.execute("mesh.configure", mesher="cfmesh", values=values)
    if not placed:
        session.execute(
            "mesh.refine_add",
            shape="box",
            centre=[0, 0, "50 [mm]"],
            size=["24 [mm]"] * 3,
            cell_size="1.5 [mm]",
        )
    wall = next(
        n for n in session.require_project().nodes() if n.type == "boundary" and n.name == "ball"
    )
    session.execute("parameter.set", node=wall.id, name="mesh_size", value="0.75 [mm]")
    session.execute("parameter.set", node=wall.id, name="layers", value=4)
    return session


def _drag(session: Any, tmp_path: Path) -> tuple[float, dict[str, Any], str]:
    """The ball's drag coefficient, the mesh's quality and what the mesh job said."""
    session.execute("mesh.generate", wait=True)
    status = session.execute("mesh.status")
    if "cannot put a body" in str(status):
        pytest.skip("this install's StokesMesh cannot put a body into a mesh")
    assert status["state"] == "done", (status, session.execute("mesh.log", lines=40))
    node = session.require_project().find(status["path"])
    assert node.params["ok"] is True, node.params["quality"]
    job = tmp_path / "agent" / "jobs" / str(node.params["job"])
    said = "".join(p.read_text(errors="replace") for p in job.glob("log*"))
    session.execute("solve.configure", values={"iterations": 2000, "residual_target": 1e-6})
    session.execute("run.start", wait=True)
    assert session.execute("run.status")["state"] == "done", session.execute("run.status")
    force = session.execute("results.forces", walls=["ball"], wait=True)["total"]["total"][2]
    area = math.pi * 0.005**2
    drag = float(force) / (0.5 * DENSITY * SPEED**2 * area)
    return drag, dict(node.params["quality"]) | {"cells": node.params["cells"]}, said


def test_a_placed_body_has_the_drag_of_one_cut_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from stokes.errors import StokesError

    cut = _tunnel(tmp_path / "cut", monkeypatch, placed=False)
    whole, quality, _ = _drag(cut, tmp_path / "cut")
    print(f"cut out: {whole:.3f}, {quality['cells']} cells")

    session = _tunnel(tmp_path, monkeypatch, placed=True)
    try:
        drag, quality, said = _drag(session, tmp_path)
    except StokesError as exc:
        if "cannot put a body" in str(exc):
            pytest.skip("this install's StokesMesh cannot put a body into a mesh")
        raise
    print(f"placed: {drag:.3f}, {quality['cells']} cells, {quality['max_non_ortho']:.1f} degrees")
    assert quality["total_volume"] == pytest.approx(60 * 60 * 120 * MM3 - BALL, rel=2e-4)
    assert drag == pytest.approx(whole, rel=0.03)
    assert "is the one job" not in said

    # Somewhere else and turned: its own mesh is not made again, and the drag is the same
    edit = next(n for n in session.require_project().nodes() if n.type == "mesh_edit")
    session.execute("parameter.set", node=edit.id, name="step.y", value="7 [mm]")
    session.execute("parameter.set", node=edit.id, name="angle", value="25 [deg]")
    moved, quality, said = _drag(session, tmp_path)
    print(f"moved: {moved:.3f}, {quality['cells']} cells, {quality['max_non_ortho']:.1f} degrees")
    assert "is the one job" in said
    assert moved == pytest.approx(drag, rel=0.05)
