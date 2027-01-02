"""First layers from a run's own wall shear (`mesh.fit_layers`), on a turbulent pipe.

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 \\
        python -m pytest -q -s tests/engine/test_mesh_fit_engine.py
"""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

pytestmark = [pytest.mark.engine, pytest.mark.slow]


def openfoam_says(job: Path) -> dict[str, float]:
    """The pipe wall's mean y+ and shear stress along the pipe, by OpenFOAM's own functions."""
    from stokes_agent.engine_env import resolve_engine, resolve_utility

    env = resolve_engine()
    program = resolve_utility(env, "foamPostProcess")
    assert program is not None
    out = {}
    for name in ("yPlus", "wallShearStress", "patchAverage(patch=unassigned,wallShearStress)"):
        solver = [] if "patch" in name else ["-solver", "incompressibleFluid"]
        argv = [program, *solver, "-func", name, "-latestTime"]
        done = subprocess.run(
            argv, cwd=job, env=dict(env.env), capture_output=True, text=True, check=False
        )
        out[name] = done.stdout + done.stderr
    y_plus = re.search(r"unassigned y\+ : .* average = (\S+)", out["yPlus"])
    stress = re.search(r"wallShearStress = \((.*?)\)", out[name])
    assert y_plus is not None and stress is not None, str(out)[-1500:]
    return {"y_plus": float(y_plus[1]), "stress": abs(float(stress[1].split()[2]))}


def mean_stress(session: Any) -> float:  # Any: a Session
    """The mean over the wall; the fields may still be on their way when the run has ended."""
    from stokes.errors import StokesError

    for left in range(60, -1, -1):
        try:
            found = session.execute(
                "results.surface_integrals", surfaces=["unassigned"], field="wallShearStress_mag"
            )
        except StokesError:
            if left == 0:
                raise
            time.sleep(1.0)
        else:
            return float(found["net"]["area_avg"])
    raise AssertionError


@pytest.mark.parametrize(("mesher", "target"), [("cfmesh", 40.0), ("filled", 2.0)])
def test_one_round_brings_y_plus_to_the_target(
    mesher: str, target: float, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Water at 3 m/s in a 20 mm pipe, Re = 60,000: u_tau is near 0.15 m/s, so y+ 1 is 6.7 um."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    session.execute("project.new", name="pipe")
    built = session.execute(
        "cad.build",
        features=[
            {
                "name": "pipe",
                "type": "cylinder",
                "params": {"radius": "10 [mm]", "depth": "80 [mm]"},
            }
        ],
    )
    part = built["features"][0]["bodies"][0]["id"]
    water = session.execute("material.create", name="water", kind="fluid", template="liquid")
    for name, value in (("density", "1000 [kg/m^3]"), ("viscosity", "0.001 [Pa*s]")):
        node = f"{water['path']}/{name}"
        session.execute("parameter.set", node=node, name="value", value=value)
    session.execute("region.assign", target=part, material=water["id"], name="fluid")
    ends = {}
    for name, where, kind, values in (
        ("inlet", "z_min", "velocity_inlet", {"velocity": "3 [m/s]"}),
        ("outlet", "z_max", "pressure_outlet", {"pressure": "0 [Pa]"}),
    ):
        found = session.execute("geometry.faces", part=part, where={"at": where})
        ends[name] = session.execute(
            "boundary.assign", target=found["members"], kind=kind, name=name, values=values
        )
    values: dict[str, Any] = {
        "domain_part": part,
        "base_size": "2 [mm]",
        "layers": 6 if target < 5 else 2,
        "layer_mode": "first_height",
        "first_layer_height": "0.3 [mm]" if target < 5 else "0.15 [mm]",
        "expansion_ratio": 1.3,
        "cores": 4,
        "accept_unassigned": True,
    }
    session.execute("mesh.configure", mesher=mesher, values=values)
    model = "kOmegaSST" if target < 5 else "kEpsilon"
    session.execute("solve.configure", values={"turbulence": model, "iterations": 600, "cores": 4})
    seen = []
    for _ in range(2):
        session.execute("mesh.generate", wait=True, force=True)
        run = session.execute("run.start", wait=True)
        fitted = session.execute("mesh.fit_layers", y_plus=target)
        (wall,) = fitted["walls"]
        seen.append(wall)
        theirs = openfoam_says(tmp_path / "agent" / "jobs" / str(run["job"]))
        stress = mean_stress(session)
        print(f"{mesher}: y+ mean {wall['y_plus_mean']}, high {wall['y_plus_high']}", end=" ")
        print(f"(OpenFOAM's mean {theirs['y_plus']:.2f}), stress {stress:.4f}", end=" ")
        print(f"(OpenFOAM's {theirs['stress']:.4f}), next {wall['first_height'] * 1e6:.1f} um")
        # OpenFOAM's y+ goes by the turbulence energy on a wall function, ours by the stress. The
        # mean, because ours is at the points and the highest face stands alone behind the inlet
        assert stress == pytest.approx(theirs["stress"], rel=0.05)
    key = "y_plus_high" if target < 5 else "y_plus_mean"
    first, second = (abs(w[key] / target - 1.0) for w in seen)
    assert first > 0.4 and second < 0.25, seen
