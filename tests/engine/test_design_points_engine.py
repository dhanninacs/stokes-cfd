"""A sweep of inlet speeds that runs CFD, against the analytic pressure gradient of a square duct.

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 \\
        python -m pytest -q -s tests/engine/test_design_points_engine.py

Fully developed laminar flow in a square duct of side a (R. K. Shah, A. L. London, *Laminar Flow
Forced Convection in Ducts*, 1978; Fanning f Re = 14.227):

    dp/dx = 2 (f Re) mu U / a**2 = 28.454 mu U / a**2

so between two points past the entrance the pressure falls in proportion to the speed. The duct is
5 x 5 x 40 mm; at the fastest speed the Reynolds number is about 50 and the entrance is about
0.05 Re a = 12 mm long, so the points are 18 mm and 36 mm along. The whole inlet-to-outlet drop has
the entrance in it and grows faster than the speed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytestmark = [pytest.mark.engine, pytest.mark.slow]

SIDE, LENGTH = 0.005, 0.040
SPEEDS = [0.05, 0.10, 0.15]
ACROSS = 12
CELL = SIDE / ACROSS
NEAR, FAR = 43.5 * CELL, 86.5 * CELL
"""Cell centres, because a probe reads the cell it is in: 18.1 mm and 36.0 mm along."""
F_RE = 28.454


def _duct(session: Any, folder: Path) -> None:
    from tests.engine.test_mesh_study_engine import _duct as make

    make(session, folder)
    session.execute("mesh.configure", values={"base_size": CELL})
    for name, x in (("near", NEAR), ("far", FAR)):
        session.execute(
            "monitor.create", kind="point", name=name, field="p", position=[x, SIDE / 2, SIDE / 2]
        )


def test_the_pressure_drop_follows_the_speed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session
    from stokes.run.snapshot import _domain_part, _evaluate

    session = Session()
    _duct(session, tmp_path / "duct.stokes")
    project = session.require_project()
    _rho, mu = _evaluate(session, project, _domain_part(project))
    session.execute("study.create", name="speeds", engine="run")
    session.execute(
        "study.add_variable",
        study="speeds",
        parameter="/regions/fluid/boundaries/inlet.velocity",
        values=SPEEDS,
        name="U",
    )
    session.execute("study.add_response", study="speeds", expression="run.pressure_drop", name="dp")
    session.execute(
        "study.add_response",
        study="speeds",
        expression="run.monitors.near - run.monitors.far",
        name="developed",
    )
    assert session.execute("study.generate", study="speeds")["points"] == 3
    steps: list[tuple[int, str]] = []
    session.events.subscribe("study.step", lambda _, d: steps.append((d["index"], d["step"])))
    done = session.execute("study.update", study="speeds")
    assert (done["done"], done["failed"]) == (3, 0), done
    rows = session.execute("study.results", study="speeds")
    found = [r["outputs"] for r in rows["points"]]
    exact = [F_RE * mu * u * (FAR - NEAR) / SIDE**2 for u in SPEEDS]
    errors = [f["developed"] / e - 1.0 for f, e in zip(found, exact, strict=True)]
    print("details", rows["details"], "whole", [f["dp"] for f in found])
    print("developed", [f["developed"] for f in found], "exact", exact, "errors", errors)
    # What is left is the mesh's: 2.6 % here, 0.9 % with 20 cells across (second order).
    assert all(abs(e) < 0.03 for e in errors)
    per_speed = [f["developed"] / u for f, u in zip(found, SPEEDS, strict=True)]
    assert max(per_speed) / min(per_speed) - 1.0 < 0.01, "linear in the developed part"
    whole = [f["dp"] / u for f, u in zip(found, SPEEDS, strict=True)]
    assert whole[0] < whole[1] < whole[2], "the entrance adds more the faster it goes"
    assert rows["stale"] == []

    # One mesh for the three: the jobs on the host are one mesh and three runs.
    assert len(list((tmp_path / "agent" / "jobs").glob("j_*"))) == 4
    # Nothing has changed, so nothing is solved; a new response is read from the runs there are.
    steps.clear()
    session.execute("study.add_response", study="speeds", expression="run.flow", name="Q")
    again = session.execute("study.update", study="speeds")
    assert again["done"] == 3 and {s for _, s in steps} == {"results"}
    flows = [r["outputs"]["Q"] for r in session.execute("study.results", study="speeds")["points"]]
    assert flows == pytest.approx([u * SIDE**2 for u in SPEEDS], rel=1e-4)


def test_a_longer_duct_gets_its_own_mesh_and_keeps_its_outlet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two lengths of a duct made with Create and two speeds: two meshes, four runs. The far end
    moves with the length, so its outlet has to be found again. A point of the second mesh is saved
    as a project that has that mesh and that run."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session
    from stokes.geometry.retag import faces_of
    from stokes.geometry.store import GeometryStore

    session = Session()
    session.execute("project.new", path=str(tmp_path / "duct.stokes"), name="duct")
    made = session.execute(
        "operation.create",
        type="implicit_primitive",
        params={"kind": "box", "size": [0.02, SIDE, SIDE], "position": [0, 0, 0]},
        wait=True,
    )
    op, part = made["id"], made["outputs"][0]
    mesh = GeometryStore.of(session).mesh(part)
    assert mesh is not None
    ends = {
        "inlet": next(i for i, f in faces_of(mesh)[0].items() if f.normal[0] < -0.99),
        "outlet": next(i for i, f in faces_of(mesh)[0].items() if f.normal[0] > 0.99),
    }
    tags = {
        name: session.execute(
            "tag.create", name=name, members=[{"part": part, "faces": [face]}], kind="boundary"
        )["id"]
        for name, face in ends.items()
    }
    air = session.execute("material.create", name="air", kind="fluid", template="gas")
    session.execute("region.assign", target=part, material=air["id"], name="fluid")
    session.execute(
        "boundary.assign", target=tags["inlet"], kind="velocity_inlet", values={"velocity": 0.02}
    )
    session.execute(
        "boundary.assign", target=tags["outlet"], kind="pressure_outlet", values={"pressure": 0}
    )
    session.execute(
        "mesh.configure",
        mesher="snappy",
        values={"domain": "part", "domain_part": part, "base_size": SIDE / 6},
    )
    session.execute("solve.configure", values={"residual_target": 1e-4})
    session.execute("project.save")

    session.execute("study.create", name="ducts", engine="run")
    inputs = {i["parameter"]: i for i in session.execute("study.inputs")["inputs"]}
    length = f"{session.require_project().get(op).path}.size.x"
    assert inputs[length]["group"] == "shape"
    session.execute(
        "study.add_variable", study="ducts", parameter=length, values=[0.02, 0.04], name="L"
    )
    inlet = next(p for p in inputs if p.endswith("inlet.velocity"))
    session.execute(
        "study.add_variable", study="ducts", parameter=inlet, values=[0.02, 0.04], name="U"
    )
    session.execute("study.add_response", study="ducts", expression="run.pressure_drop", name="dp")
    session.execute("study.generate", study="ducts")
    steps: list[str] = []
    session.events.subscribe("study.step", lambda _, d: steps.append(d["step"]))
    done = session.execute("study.update", study="ducts")
    assert (done["done"], done["failed"]) == (4, 0), done
    rows = session.execute("study.results", study="ducts")
    by = {(r["inputs"]["L"], r["inputs"]["U"]): r for r in rows["points"]}
    cells = {key: rows["details"][str(r["index"])]["cells"] for key, r in by.items()}
    print({key: r["outputs"]["dp"] for key, r in by.items()}, cells)
    assert cells[(0.04, 0.02)] == cells[(0.04, 0.04)] > cells[(0.02, 0.02)]
    assert steps.count("shape") == 2, "one rebuild for each length"
    jobs = tmp_path / "agent" / "jobs"
    assert len(list(jobs.glob("j_*"))) == 6, "two meshes, four runs"
    for speed in (0.02, 0.04):
        short, long = by[(0.02, speed)]["outputs"]["dp"], by[(0.04, speed)]["outputs"]["dp"]
        assert 1.6 < long / short < 2.05

    index = by[(0.04, 0.04)]["index"]
    assert session.execute("study.open_point", study="ducts", index=index)["shown"] is False
    saved = session.execute("study.point_project", study="ducts", index=index)["path"]
    second = Session()
    second.execute("project.open", path=saved)
    assert second.execute("mesh.list")["results"][0]["cells"] == cells[(0.04, 0.04)]
    drop = second.execute("results.streams")["streams"][0]["pressure_drop"]
    assert drop == pytest.approx(by[(0.04, 0.04)]["outputs"]["dp"])
    assert second.execute("run.fields")["surfaces"] == "ok"
    assert second.require_project().get(op).params["size.x"].value == pytest.approx(0.04)
