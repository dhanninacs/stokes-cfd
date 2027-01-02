"""The automatic start, solved: natural convection that blew up from rest (issue 97).

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 \\
        python -m pytest -q -s tests/engine/test_start_up_engine.py
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

pytestmark = [pytest.mark.engine, pytest.mark.slow]


PR, CP, BETA, RAYLEIGH = 0.71, 1000.0, 1e-3, 1e5
NUSSELT = 4.519
"""de Vahl Davis (1983), the mean over the hot wall."""


def solved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **more: Any
) -> tuple[Any, dict[str, Any], float]:
    """The box, one metre and one kelvin across on 40 x 40 cells: `(session, run, conductivity)`."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    viscosity = math.sqrt(9.81 * BETA * PR / RAYLEIGH)
    conductivity = viscosity * CP / PR
    session = Session()
    session.execute("project.new", name="box")
    size = {"width": "1 [m]", "height": "1 [m]", "depth": "0.025 [m]"}
    made = session.execute("cad.build", features=[{"name": "box", "type": "box", "params": size}])
    part = made["bodies"][-1]["id"]
    air = session.execute(
        "material.create",
        name="air",
        kind="fluid",
        template="liquid",
        properties={
            "density": "1 [kg/m^3]",
            "viscosity": f"{viscosity!r} [Pa*s]",
            "specific_heat": f"{CP} [J/(kg*K)]",
            "thermal_conductivity": f"{conductivity!r} [W/(m*K)]",
        },
    )["id"]
    node = next(n.id for n in session.require_project().nodes() if n.type == "material")
    expansion = {"value": 1.0, "expansion_coefficient": f"{BETA} [1/K]"}
    session.execute(
        "material.set_method",
        material=node,
        property="density",
        method="boussinesq",
        params=expansion,
    )
    session.execute("region.create", name="flow", kind="fluid", bodies=[part], material=air)
    for name, at, values in (
        ("hot", "x_min", {"thermal": "temperature", "temperature": "300.5 [K]"}),
        ("cold", "x_max", {"thermal": "temperature", "temperature": "299.5 [K]"}),
        ("floor", "y_min", {}),
        ("roof", "y_max", {}),
    ):
        faces = session.execute("geometry.faces", part=part, where={"at": at})["members"]
        session.execute(
            "boundary.assign", target=faces, kind="wall", name=name, region="flow", values=values
        )
    cells = {"base_size": "0.025 [m]", "surface_size": "0.025 [m]", "two_d": "planar"}
    session.execute("mesh.configure", mesher="blockmesh", values={**cells, "domain_part": part})
    session.execute("mesh.generate", wait=True)
    settings = {
        "turbulence": "laminar",
        "energy": True,
        "density_model": "Boussinesq",
        "gravity": [0, -9.81, 0],
        "initial_temperature": "300 [K]",
        "iterations": 3000,
        "residual_target": 1e-6,
        **more,
    }
    session.execute("solve.configure", engine="of14.fluid", values=settings)
    return session, session.execute("run.start", wait=True), conductivity


@pytest.mark.parametrize("cores", [1, 2])
def test_a_box_heated_at_its_side_settles_without_being_told_how_to_start(
    cores: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two cores: the start is made before the case is split between them."""
    session, run, conductivity = solved(tmp_path, monkeypatch, cores=cores)
    job = tmp_path / "agent" / "jobs" / str(run["job"])
    assert (job / "log.startUp").is_file()
    status = session.execute("run.status", run=run["run"])
    assert status["state"] == "done", status
    flux = session.execute(
        "results.surface_integrals", run=run["run"], surfaces=["hot"], field="wallHeatFlux"
    )["net"]["area_avg"]
    print(f"{cores} cores: Nusselt number {flux / conductivity:.3f} ({NUSSELT})")
    assert flux / conductivity == pytest.approx(NUSSELT, rel=0.05)


@pytest.mark.parametrize("cores", [1, 2])
def test_from_rest_it_blows_up_and_is_stopped_there(
    cores: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its numbers are `nan` within a few hundred iterations of 3,000; the solver would go on."""
    session, run, _ = solved(tmp_path, monkeypatch, cores=cores, initial_fields="rest")
    status = session.execute("run.status", run=run["run"])
    print(status["state"], status["error"])
    assert status["state"] == "failed"
    assert status["error"].startswith("agent.diverged: the residual of ")
    log = (tmp_path / "agent" / "jobs" / str(run["job"]) / "log.solve").read_text()
    assert log.count("\nTime = ") < 3000
    found = session.execute("run.diagnose", run=run["run"])
    assert found["diverged"] and "blew up after" in found["message"], found
