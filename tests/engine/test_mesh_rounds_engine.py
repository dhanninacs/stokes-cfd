"""Refining in rounds until the answer stands still, for real (ADR-0070): a duct whose width
doubles in a step, 10 x 10 mm into 20 x 10 mm, Re 50. Needs StokesMesh on the host."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.engine

#: The pressure drop (Pa) of a quarter of the duct in regular cubes of 1, 0.5 and 0.25 mm is 13.918,
#: 14.083 and 14.138 with the same solver; this is where they go (Richardson, observed order 1.6).
FINE = 14.165


def _stepped_duct(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    session.execute("project.new", name="step")
    small = {"width": "10 [mm]", "height": "10 [mm]", "depth": "20 [mm]"}
    large = {"width": "20 [mm]", "height": "10 [mm]", "depth": "40 [mm]"}
    built = session.execute(
        "cad.build",
        features=[
            {"name": "small", "type": "box", "params": small},
            {
                "name": "large",
                "type": "box",
                "params": {**large, "combine": "join", "origin": [0, 0, 0.02]},
            },
        ],
        tags={"inlet": {"at": "z_min"}, "outlet": {"at": "z_max"}, "walls": "rest"},
    )
    assert built["ok"], built
    part = built["bodies"][0]["id"]
    session.execute("boundary.assign", target="walls", kind="wall")
    session.execute("boundary.assign", target="outlet", kind="pressure_outlet")
    # A uniform speed would make the pressure at the inlet's edge grow without end as cells shrink
    session.execute(
        "boundary.assign",
        target="inlet",
        kind="velocity_inlet",
        values={"velocity": "0.1 [m/s]", "inlet_profile": "developed"},
    )
    oil = session.execute("material.create", name="oil", kind="fluid", template="liquid")
    for key, value in (("density", "1000 [kg/m^3]"), ("viscosity", "0.02 [Pa*s]")):
        session.execute("parameter.set", node=f"{oil['path']}/{key}", name="value", value=value)
    session.execute("region.assign", target=part, material=oil["id"], name="fluid")
    session.execute(
        "mesh.configure",
        mesher="cfmesh",
        values={
            "domain_part": part,
            "base_size": "2 [mm]",
            "surface_size": "2 [mm]",
            "cores": 2,
            "mark_edges": True,
        },
    )
    session.execute(
        "solve.configure",
        engine="of14.incompressibleFluid",
        values={"iterations": 2000, "cores": 2, "residual_target": 1e-6},
    )
    session.execute("project.save", path=str(tmp_path / "step.stokes"))
    return session


def test_one_command_reaches_a_fine_meshs_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _stepped_duct(tmp_path, monkeypatch)
    said = session.execute("mesh.adapt_rounds", field="wakes", wait=True)
    if "StokesMesh" in str(said):
        pytest.skip("this install has no StokesMesh")
    assert said["state"] == "done" and said["settled"], said
    cells = [level["cells"] for level in said["levels"]]
    drops = [level["values"]["pressure_drop"]["value"] for level in said["levels"]]
    print(f"cells {cells}, pressure drops {[round(d, 2) for d in drops]} Pa")
    assert drops[-1] == pytest.approx(FINE, rel=0.02)
    assert cells[-1] < 60_000
    used = session.execute("mesh.adapt_use")
    session.execute("mesh.generate", wait=True, force=True)
    assert session.execute("mesh.status")["cells"] == cells[-1], "the same mesh in the project"
    assert used["run"] in {run["id"] for run in session.execute("run.list")["runs"]}
