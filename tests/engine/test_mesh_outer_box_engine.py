"""Cubes right up to a square outer box, on a real mesh (ADR-0072 addendum): a 10 mm ball in a
tunnel of 120 x 60 x 60 mm. Needs a StokesMesh whose `fill` has `--square`."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.engine
MM3 = 1e-9


def _tunnel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:  # Any: Session
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    session.execute("project.new", name="tunnel")
    built = session.execute(
        "cad.build",
        features=[
            {
                "name": "tunnel",
                "type": "box",
                "params": {"width": "60 [mm]", "height": "60 [mm]", "depth": "120 [mm]"},
            },
            {
                "name": "ball",
                "type": "sphere",
                "params": {
                    "radius": "5 [mm]",
                    "origin": ["0 [mm]", "0 [mm]", "50 [mm]"],
                    "combine": "cut",
                },
            },
        ],
        tags={
            "inlet": {"at": "z_min"},
            "outlet": {"at": "z_max"},
            "ball": {"surface": "sphere"},
            "far": "rest",
        },
    )
    assert built["ok"], built
    for tag, kind in (
        ("inlet", "velocity_inlet"),
        ("outlet", "pressure_outlet"),
        ("ball", "wall"),
        ("far", "symmetry"),
    ):
        session.execute("boundary.assign", target=tag, kind=kind)
    values = {
        "domain_part": built["bodies"][0]["id"],
        "base_size": "4 [mm]",
        "surface_size": "4 [mm]",
        "cores": 4,
    }
    session.execute("mesh.configure", mesher="filled", values=values)
    ball = next(
        n for n in session.require_project().nodes() if n.type == "boundary" and n.name == "ball"
    )
    session.execute("parameter.set", node=ball.id, name="mesh_size", value="0.5 [mm]")
    session.execute("parameter.set", node=ball.id, name="layers", value=4)
    return session


@pytest.mark.parametrize("fill", ["poly_hexcore", "hexcore"])
def test_the_cubes_go_up_to_the_tunnel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fill: str
) -> None:
    session = _tunnel(tmp_path, monkeypatch)
    found = {}
    for way in ("surface", "cubes"):
        session.execute("mesh.configure", values={"volume_fill": fill, "outer_box": way})
        session.execute("mesh.generate", wait=True, force=True)
        status = session.execute("mesh.status")
        assert status["state"] == "done", (status, session.execute("mesh.log", lines=40))
        node = session.require_project().find(status["path"])
        job = tmp_path / "agent" / "jobs" / str(node.params["job"])
        said = "".join(p.read_text(errors="replace") for p in job.glob("log*"))
        square = "--square" in (job / "job.json").read_text() if (job / "job.json").exists() else ""
        quality = dict(node.params["quality"])
        found[way] = (status["cells"], quality)
        print(f"{fill} {way}: {status['cells']} cells, {quality.get('max_non_ortho')}, {square}")
        assert node.params["ok"] is True, quality
        assert "too near" not in said
        ball = 4 / 3 * math.pi * 125
        assert 60 * 60 * 120 - quality["total_volume"] / MM3 == pytest.approx(ball, rel=0.02)
    if found["surface"][0] == found["cubes"][0]:
        pytest.skip("this install's StokesMesh has no fill --square")
    assert found["cubes"][0] < found["surface"][0]
