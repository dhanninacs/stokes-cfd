"""A run started from another run's solution (``run.start``'s ``start_from``), through the API and
the real agent: a changed inlet speed, a changed flow model, and a changed mesh.

    STOKES_ENGINE_TESTS=1 STOKES_FOAMWIN_ENV=<of14-env.ps1> \\
        python -m pytest -q -s tests/engine/test_start_from_engine.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from stokes.api import Session
from stokes.run.errors import SolveInvalid
from stokes.run.store import RunStore
from tools.e2e_support import duct_project

pytestmark = [pytest.mark.engine, pytest.mark.slow]


def _solve(session: Session, **params: Any) -> tuple[Any, str]:
    """Run and wait; the record, and the start step's log when there is one."""
    from stokes.run.hosts import HostRegistry

    reply = session.execute("run.start", wait=True, **params)
    record = RunStore.of(session).record(reply["run"])
    assert record is not None and record.state == "done", record
    log = ""
    if record.started_from:
        runner = HostRegistry.of(session).runner(record.host or "local")
        log = str(runner.call("job.read", job=record.job, path="log.startFields")["text"])
    return record, log


def _start(session: Session, record: Any) -> str:
    """The head of the velocity field the solver started from."""
    from stokes.run.hosts import HostRegistry

    runner = HostRegistry.of(session).runner(record.host or "local")
    return str(runner.call("job.read", job=record.job, path="0/U", max_bytes=2000)["text"])


def _drop(record: Any) -> float:
    return float(record.monitors["inlet"]["p_mean"]) - float(record.monitors["outlet"]["p_mean"])


def test_a_run_starts_from_another(tmp_path: Path) -> None:
    session = Session()
    ids = duct_project(session, tmp_path / "duct")
    session.execute("mesh.configure", values={"base_size": "4 [mm]"})
    session.execute("mesh.generate", wait=True)
    material = session.execute("material.create", name="air", kind="fluid", template="gas")
    session.execute("region.assign", target=ids["part"], material=material["id"], name="fluid")
    # The default target. Below about 2e-4 this duct's cross-stream velocities, which tend to zero,
    # hold their own normalised residual up in a warm start (970 iterations to 1e-5 against 74 from
    # rest, for the same pressure drop to seven digits).
    values = {"iterations": 1000, "residual_target": 1e-3, "initial_fields": "rest"}
    session.execute("solve.configure", values=values)
    first, _ = _solve(session)

    inlet = "/regions/fluid/boundaries/inlet"
    session.execute("boundary.set", boundary=inlet, values={"velocity": "0.09 [m/s]"})
    fresh, _ = _solve(session)
    warm, log = _solve(session, start_from=first.id)
    print(
        f"from rest {fresh.iterations} iterations, from the last run {warm.iterations}; "
        f"pressure drop {_drop(fresh):.6f} and {_drop(warm):.6f} m2/s2"
    )
    assert warm.id != fresh.id and "U" in log and "p" in log
    assert _drop(warm) == pytest.approx(_drop(fresh), rel=0.01)
    assert warm.iterations < fresh.iterations

    session.execute("solve.configure", values={"turbulence": "kEpsilon", "iterations": 60})
    turbulent = session.execute("run.start", wait=True, start_from=warm.id)
    found = RunStore.of(session).record(turbulent["run"])
    assert found is not None and found.successful, found

    session.execute("solve.configure", values={"turbulence": "laminar", "iterations": 1000})
    session.execute("mesh.configure", values={"base_size": "3.3 [mm]"})
    session.execute("mesh.generate", wait=True)
    reply = session.execute("run.start", wait=True)
    coarse = RunStore.of(session).record(reply["run"])
    mapped, log = _solve(session, start_from=warm.id)
    assert coarse is not None
    print(
        f"another mesh: from rest {coarse.iterations} iterations, mapped {mapped.iterations}; "
        f"pressure drop {_drop(coarse):.6f} and {_drop(mapped):.6f} m2/s2"
    )
    assert _drop(mapped) == pytest.approx(_drop(coarse), rel=0.01)
    # A straight laminar duct gains nothing from it (the cross-stream velocities again), so what is
    # checked is that the solver started from the mapped field, under its own conditions.
    assert "nonuniform List<vector>" in _start(session, mapped)
    assert "nonuniform" not in _start(session, coarse)

    with pytest.raises(SolveInvalid) as caught:
        session.execute("run.start", start_from="r_nothing")
    assert caught.value.code == "run.no_start"
