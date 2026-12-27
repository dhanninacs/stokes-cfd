"""Flow around a part with a cfMesh type (ADR-0070): the air is a body of its own (`enclosure`), so
the mesher needs no word for an outer box."""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.engine


def test_the_air_around_a_cylinder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    session.execute("project.new", name="cylinder")
    built = session.execute(
        "cad.build",
        features=[
            {"name": "rod", "type": "cylinder", "params": {"radius": "5 [mm]", "depth": "20 [mm]"}},
            {"name": "air", "type": "enclosure"},
        ],
    )
    assert built["ok"], built
    air = built["bodies"][0]
    session.execute(
        "mesh.configure",
        mesher="cfmesh",
        values={
            "domain_part": air["id"],
            "base_size": f"{(air['volume'] ** (1 / 3)) / 25:.6f} [m]",
            "curvature_angle": 15.0,
            "layers": 3,
            "cores": 2,
            "mark_edges": True,
            "accept_unassigned": True,
        },
    )
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    assert status["state"] == "done", (status, session.execute("mesh.log", lines=40))
    node = session.require_project().find(status["path"])
    assert node is not None and node.params["ok"] is True, node.params["quality"]
    volume = float(node.params["quality"]["total_volume"])
    print(f"cells: {node.params['cells']}, volume {volume:.4e} of {air['volume']:.4e} m3")
    assert volume == pytest.approx(air["volume"], rel=0.002)
