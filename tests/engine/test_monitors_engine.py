"""Monitors on the real solver (ADR-0023 addendum 2026-12-15): a laminar duct whose walls carry the
pressure drop.

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 pytest -q <this file>

A 100 x 10 x 10 mm duct of air at 1 mm cells, 0.02 m/s. The momentum balance along it says the shear
on the walls is the pressure drop times the area, less the momentum the profile gains on its way to
its developed shape and plus the small viscous force on the inlet plane. The run has a residual
target it cannot reach, so only the monitor can end it.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import tools.e2e_support as support
from stokes.api import Session

pytestmark = pytest.mark.engine

AREA = 1e-4
SPEED = 0.02


def duct(folder: Path, monkeypatch: pytest.MonkeyPatch, **settings: Any) -> Session:
    monkeypatch.setattr(support, "LENGTH_MM", 100)
    monkeypatch.setattr(support, "SIDE_MM", 10)
    monkeypatch.setattr(support, "BASE_MM", 1)
    monkeypatch.setattr(support, "INFLOW", f"{SPEED} [m/s]")
    monkeypatch.setenv("STOKES_AGENT_HOME", str(folder / "agent"))
    session = Session()
    ids = support.duct_project(session, folder / "duct")
    material = session.execute("material.create", name="air", kind="fluid", template="gas")
    session.execute("region.assign", target=ids["part"], material=material["id"], name="fluid")
    session.execute("solve.configure", values={"iterations": 1000, **settings})
    return session


def watch(session: Session, **stop: Any) -> None:
    make = session.execute
    make(
        "monitor.create",
        kind="surface",
        operation="difference",
        field="p",
        boundaries=["inlet"],
        against=["outlet"],
        name="drop",
        **stop,
    )
    make("monitor.create", kind="force", boundaries=["walls"], part="viscous", name="shear")
    make(
        "monitor.create",
        kind="surface",
        operation="mass_average",
        field="U_mag",
        boundaries=["outlet"],
        name="outflow",
    )


def check_balance(session: Session) -> None:
    status = session.execute("run.status")
    value = {m["name"]: m["value"] for m in status["user_monitors"]}
    density = status["fluids"][""]["density"]
    gained = density * SPEED * AREA * (value["outflow"] - SPEED)
    expected = value["drop"] * AREA - gained
    assert value["shear"] == pytest.approx(expected, rel=0.01)
    # The same force, summed by the agent from the fields the run wrote.
    forces = session.execute("results.forces", wait=True)
    assert forces["total"]["viscous"][0] == pytest.approx(value["shear"], rel=1e-3)


def test_the_run_ends_on_the_monitor_and_the_wall_carries_the_drop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = duct(tmp_path, monkeypatch, residual_target=1e-12)
    watch(session, stop=True, tolerance=1e-5, window=30)
    session.execute("mesh.generate", wait=True)
    session.execute("run.start", wait=True)
    status = session.execute("run.status")
    assert (status["state"], status["converged_on"]) == ("done", ["drop"])
    assert status["iterations"] < 500
    check_balance(session)


def test_the_coupled_engine_reads_them_after_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = duct(tmp_path, monkeypatch, engine="coupled.simple", cores=2)
    watch(session)
    session.execute("mesh.generate", wait=True)
    session.execute("run.start", wait=True)
    assert session.execute("run.status")["state"] == "done"
    assert all(m["after_run"] for m in session.execute("run.status")["user_monitors"])
    check_balance(session)


def test_settle_ends_a_run_that_never_meets_its_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One command on a set-up with no monitors: the run ends on the drop, far short of its limit,
    with the value the long run has."""
    session = duct(tmp_path, monkeypatch, residual_target=1e-12, iterations=600)
    assert session.execute("monitor.settle")["made"] == ["pressure_drop"]
    session.execute("mesh.generate", wait=True)
    early = session.execute("run.start", wait=True)["run"]
    told = session.execute("run.status", run=early)
    assert told["converged_on"] == ["pressure_drop"] and told["limit"] == 600
    assert 100 <= told["iterations"] < 450, "the residuals reach their floor first"
    session.execute("monitor.settle", on=False)
    long = session.execute("run.start", wait=True)["run"]
    full = session.execute("run.status", run=long)
    assert full["iterations"] > told["iterations"]
    values = [r["user_monitors"][0]["value"] for r in (told, full)]
    assert values[0] == pytest.approx(values[1], rel=2e-3)
