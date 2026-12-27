"""The wall heat flux in Results against OpenFOAM's own, in a heated pipe.

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 \\
        python -m pytest -q -s tests/engine/test_wall_heat_flux_engine.py
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

pytestmark = [pytest.mark.engine, pytest.mark.slow]


def openfoam_says(job: Path) -> float:
    """The mean heat flux at the wall in W/m2 by OpenFOAM's `wallHeatFlux`, into the fluid."""
    from stokes_agent.engine_env import resolve_engine, resolve_utility

    env = resolve_engine()
    program = resolve_utility(env, "foamPostProcess")
    assert program is not None
    argv = [program, "-solver", "fluid", "-func", "wallHeatFlux", "-latestTime"]
    # The tool does not load the library of the temperature's limits, which play no part here
    limits = job / "system" / "fvConstraints"
    aside = limits.rename(limits.with_suffix(".aside"))
    done = subprocess.run(
        argv, cwd=job, env=dict(env.env), capture_output=True, text=True, check=False
    )
    aside.rename(limits)
    said = done.stdout + done.stderr
    row = re.search(r"min, max, Q \[W\], q \[W/m\^2\] for patch hot = (.*)", said)
    assert row is not None, said[-2500:]
    return float(row[1].split(",")[3])


@pytest.mark.parametrize(
    ("mesher", "speed", "model", "layers"),
    [
        ("cfmesh", "0.02 [m/s]", "laminar", 0),
        ("filled", "0.02 [m/s]", "laminar", 4),
        ("cfmesh", "1 [m/s]", "kEpsilon", 2),
        ("filled", "1 [m/s]", "kOmegaSST", 6),
    ],
)
def test_the_heat_flux_is_the_solvers_own(
    mesher: str,
    speed: str,
    model: str,
    layers: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Water at 300 K in a pipe of 20 mm with its wall at 320 K, Re = 400 and 20,000."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    session.execute("project.new", name="pipe")
    size = {"radius": "10 [mm]", "depth": "80 [mm]"}
    pipe = [{"name": "pipe", "type": "cylinder", "params": size}]
    part = str(session.execute("cad.build", features=pipe)["bodies"][0]["id"])
    water = session.execute("material.create", name="water", kind="fluid", template="liquid")
    for name, value in (("density", "1000 [kg/m^3]"), ("viscosity", "0.001 [Pa*s]")):
        node = f"{water['path']}/{name}"
        session.execute("parameter.set", node=node, name="value", value=value)
    session.execute("region.assign", target=part, material=water["id"], name="fluid")
    taken: set[Any] = set()
    cold = "300 [K]"
    for name, at, kind, values in (
        ("inlet", "z_min", "velocity_inlet", {"velocity": speed, "temperature": cold}),
        ("outlet", "z_max", "pressure_outlet", {"backflow_temperature": cold}),
    ):
        found = session.execute("geometry.faces", part=part, where={"at": at})["members"]
        taken |= {f for m in found for f in m["faces"]}
        session.execute("boundary.assign", target=found, kind=kind, name=name, values=values)
    faces = [f["id"] for f in session.execute("geometry.faces", part=part)["faces"]]
    session.execute(
        "boundary.assign",
        target=[{"part": part, "faces": [f for f in faces if f not in taken]}],
        kind="wall",
        name="hot",
        values={"thermal": "temperature", "temperature": "320 [K]"},
    )
    mesh = {"domain_part": part, "base_size": "2 [mm]", "cores": 4, "layers": layers}
    if layers:
        mesh |= {"layer_mode": "first_height", "expansion_ratio": 1.3}
        mesh["first_layer_height"] = {2: "0.4 [mm]", 4: "0.2 [mm]", 6: "0.02 [mm]"}[layers]
    session.execute("mesh.configure", mesher=mesher, values=mesh)
    session.execute("mesh.generate", wait=True, force=True)
    settings = {"energy": True, "turbulence": model, "iterations": 500, "cores": 4}
    session.execute("solve.configure", engine="of14.fluid", values=settings)
    run = session.execute("run.start", wait=True)
    assert "job" in run, run
    theirs = openfoam_says(tmp_path / "agent" / "jobs" / str(run["job"]))
    report = session.execute("results.surface_integrals", surfaces=["hot"], field="wallHeatFlux")
    ours = float(report["rows"][0]["area_avg"])
    print(f"{mesher} {model}: {ours:.1f} W/m2, OpenFOAM's {theirs:.1f}, {ours / theirs - 1:+.2%}")
    assert ours == pytest.approx(theirs, rel=0.03)
