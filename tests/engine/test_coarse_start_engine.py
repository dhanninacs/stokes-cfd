"""A run that starts from a quick coarse one, on the real mesher and solver
(`stokes.api.coarse_start`)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from stokes.api import Session
from stokes.run.store import RunStore
from tools.e2e_support import duct_project

pytestmark = [pytest.mark.engine, pytest.mark.slow]


def test_a_run_makes_its_own_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api.coarse_start import CoarseStarts

    session = Session()
    ids = duct_project(session, tmp_path / "duct")
    session.execute("mesh.configure", values={"base_size": "3 [mm]"})
    session.execute("mesh.generate", wait=True)
    material = session.execute("material.create", name="air", kind="fluid", template="gas")
    session.execute("region.assign", target=ids["part"], material=material["id"], name="fluid")
    values = {"iterations": 1000, "residual_target": 1e-3, "initial_fields": "coarse"}
    session.execute("solve.configure", values=values)
    reply = session.execute("run.start", wait=True)
    assert CoarseStarts.of(session).wait(30)
    record = RunStore.of(session).record(reply["run"])
    assert record is not None and record.successful and record.converged, record
    coarse, cells = record.coarse, session.execute("mesh.status")["cells"]
    print(f"{coarse['cells']} coarse cells for {cells}; {coarse['iterations']} iterations first")
    assert not coarse.get("error") and 0.05 < coarse["cells"] / cells < 0.4
    job = tmp_path / "agent" / "jobs" / record.job
    assert (job / "log.mapFields").is_file() and not (job / "log.potentialFlow").exists()
    assert "nonuniform List<vector>" in (job / "0/U").read_text()
    drops = [
        float(m["inlet"]["p_mean"]) - float(m["outlet"]["p_mean"])
        for m in (coarse["monitors"], record.monitors)
    ]
    print(f"pressure drop {drops[0]:.5f} on the coarse mesh, {drops[1]:.5f} on this one")
    assert drops[0] == pytest.approx(drops[1], rel=0.3)
    left = [p.name for p in (tmp_path / "agent/jobs").glob("j_*")]
    assert len(left) == 2, f"the mesh and the run are left, and nothing of the coarse one: {left}"
    assert not list((tmp_path / "duct").glob("coarse-start/*"))
