"""The check whether a steady flow is stable, on the real solver: a laminar duct's flow comes back.

    STOKES_ENGINE_TESTS=1 STOKES_FOAMWIN_ENV=<of14-env.ps1> pytest -q -s <this file>

The flow that does not come back is a widening duct on 61,472 cells, ten minutes of solving: its
numbers are in ADR-0023's addendum of 2027-01-02.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from stokes.run.store import RunStore
from tests.engine.test_monitors_engine import duct

pytestmark = [pytest.mark.engine, pytest.mark.slow]


def test_a_laminar_duct_holds_when_it_is_pushed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = duct(tmp_path, monkeypatch, residual_target=1e-4)
    session.execute("mesh.generate", wait=True)
    first = session.execute("run.start", wait=True)
    assert first["state"] == "done"
    asked = session.execute("run.stability")["next"]
    check = session.execute(asked["command"], wait=True, **asked["params"])
    record = RunStore.of(session).record(check["run"])
    assert record is not None and record.state == "done" and record.pushed
    found = session.execute("run.stability", run=first["run"])
    print(f"{record.iterations} iterations, velocity {found['whole']:.4%} away")
    assert found["state"] == "holds" and 0.0 < found["whole"] < 0.005
    assert record.iterations > 3  # it was pushed: the same fields again end at once
