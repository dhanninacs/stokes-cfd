"""The mesh independence study end to end, against the analytic pressure drop of a square duct.

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 \\
        python -m pytest -q -s tests/engine/test_mesh_study_engine.py

Fully developed laminar flow in a square duct of side a has (R. K. Shah, A. L. London, *Laminar
Flow Forced Convection in Ducts*, 1978) a Fanning f Re of 14.227, so

    dp/dx = 2 (f Re) mu U / a**2 = 28.454 mu U / a**2

The duct is 5 x 5 x 40 mm at a Reynolds number of 1, where the flow is developed within a side's
length of the inlet. The pressure on the plane halfway along, with the outlet at zero, is therefore
the developed drop over half the length, with no entrance loss in it.

The whole inlet-to-outlet drop is not compared: a uniform inlet meets a no-slip wall in a corner
where the pressure is singular, so that number converges at about first order (measured: 1.02).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytestmark = [pytest.mark.engine, pytest.mark.slow]

SIDE, LENGTH, SPEED = 0.005, 0.040, 0.003
F_RE = 28.454


def _duct(session: Any, folder: Path) -> None:
    from tests.engine.ducts import make_duct

    part = make_duct(session, folder, LENGTH, SIDE)
    air = session.execute("material.create", name="air", kind="fluid", template="gas")
    session.execute("region.assign", target=part, material=air["id"], name="fluid")
    conditions: dict[str, dict[str, Any]] = {
        "inlet": {"kind": "velocity_inlet", "values": {"velocity": SPEED}},
        "outlet": {"kind": "pressure_outlet", "values": {"pressure": "0 [Pa]"}},
        "walls": {"kind": "wall"},
    }
    tags = {n.name: n.id for n in session.require_project().nodes() if n.type == "tag"}
    for name, given in conditions.items():
        session.execute("boundary.assign", target=tags[name], **given)
    session.execute("mesh.configure", mesher="blockmesh", values={"base_size": SIDE / 12})
    # Tight enough that what is left between the meshes is theirs, not the solver's.
    session.execute("solve.configure", values={"residual_target": 1e-5})
    session.execute("project.save")


def test_the_study_finds_the_analytic_pressure_drop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session
    from stokes.run.snapshot import _domain_part, _evaluate

    session = Session()
    _duct(session, tmp_path / "duct.stokes")
    project = session.require_project()
    before = project.to_json()
    middle = f"{LENGTH / 2},{SIDE / 2},{SIDE / 2},1,0,0"
    made = session.execute(
        "mesh.study_create",
        ratio=1.5,
        wait=True,
        surfaces=[{"surface": "slice", "field": "p", "quantity": "area_avg", "plane": middle}],
    )
    assert made["state"] == "done", made["error"]
    assert project.to_json() == before, "the study works on copies"
    assert [level["cells"] for level in made["levels"]] == [4096, 13824, 46656]

    found = session.execute("mesh.study_result", outputs=["surface_1", "pressure_drop"])
    assert found["cautions"] == []
    half, whole = found["outputs"]
    print(half, whole, sep="\n")
    rho, mu = _evaluate(session, project, _domain_part(project))
    exact = F_RE * (mu / rho) * SPEED * 0.5 * LENGTH / SIDE**2
    errors = [value / exact - 1.0 for value in half["values"]]
    print("exact", exact, "errors", errors, "extrapolated", half["extrapolated"] / exact - 1.0)
    assert abs(errors[0]) > abs(errors[1]) > abs(errors[2])
    assert half["order"] == pytest.approx(2.0, abs=0.35)
    assert half["extrapolated"] == pytest.approx(exact, rel=0.005)
    assert abs(errors[2]) < half["gci"], "the index covers the true error"
    assert whole["units"] == "Pa" and whole["verdict"] == "converging"

    jobs = tmp_path / "agent" / "jobs"
    names = [level[key] for level in made["levels"] for key in ("mesh_job", "run_job")]
    assert all((jobs / name).is_dir() for name in names)
    assert session.execute("mesh.study_remove", study=made["id"])["jobs_left"] == []
    assert not any((jobs / name).exists() for name in names)
    assert session.execute("mesh.study_list")["studies"] == []
