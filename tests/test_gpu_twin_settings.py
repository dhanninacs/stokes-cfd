"""Choosing gpu.fluid or gpu.vof in the settings (ADR-0062 M4): what the choice sets, what the
checks say, and that the snapshot those engines get is the one their CPU engines get."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from stokes.api import Session
from stokes.compile.errors import CompileUnsupported
from stokes.run.errors import SolveInvalid
from stokes.run.executors import case_for
from tests.test_free_surface import settings, two_fluids
from tests.test_solve_snapshot_energy import set_up, snapshot


def findings(session: Session) -> list[str]:
    return [
        item["message"]
        for item in session.execute("solve.check")["findings"]
        if item["code"] == "solve.model_configuration"
    ]


def test_choosing_gpu_fluid_turns_energy_and_boussinesq_on(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    session.execute("solve.configure", engine="gpu.fluid")
    params = settings(session)
    assert params["engine"] == "gpu.fluid" and params["energy"] is True
    assert params["density_model"] == "Boussinesq"
    # it runs transient cases only, and the check says so before a run does
    assert any("transient cases only" in message for message in findings(session))
    session.execute(
        "solve.configure", values={"transient": True, "delta_t": "0.01 [s]", "end_time": "1 [s]"}
    )
    assert not findings(session)
    # the thermal settings count: gravity is not refused as "energy is off"
    session.execute("solve.configure", values={"gravity": [0.0, -9.81, 0.0]})


TRANSIENT = {"transient": True, "delta_t": "0.01 [s]", "end_time": "1 [s]"}


def test_a_case_with_an_inlet_cannot_be_built_for_gpu_fluid(tmp_path: Path) -> None:
    """The snapshot refuses a kind the engine's catalogue entry lacks, before any writer."""
    session = set_up(tmp_path)
    session.execute("solve.configure", engine="gpu.fluid", values=TRANSIENT)
    with pytest.raises(SolveInvalid, match="velocity_inlet") as caught:
        snapshot(session)
    assert caught.value.code == "solve.unsupported_kind"


def test_the_cpu_engines_snapshot_gets_gpu_fluids_own_refusal(tmp_path: Path) -> None:
    """The twin's writer, given the CPU engine's own snapshot, refuses in its own words."""
    session = set_up(tmp_path)
    session.execute("solve.configure", engine="of14.fluid", values={"energy": True, **TRANSIENT})
    twin = dataclasses.replace(snapshot(session), engine="gpu.fluid", cores=1)
    # the water here has a constant density: that is named first
    with pytest.raises(CompileUnsupported, match="reads a Boussinesq fluid") as caught:
        case_for(twin)
    assert str(caught.value).startswith("gpuFluidFoam ")
    # and as a Boussinesq fluid it is the inlet
    buoyant = dataclasses.replace(twin, density_model="boussinesq", thermal_expansion=2e-4)
    with pytest.raises(CompileUnsupported, match="closed volume"):
        case_for(buoyant)


def test_energy_cannot_be_turned_off_on_gpu_fluid(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    session.execute("solve.configure", engine="gpu.fluid")
    session.execute("solve.configure", values={"energy": False})
    assert any("energy equation" in message for message in findings(session))


def test_a_free_surface_moves_to_the_gpu_engine_and_stays_one(tmp_path: Path) -> None:
    session = two_fluids(tmp_path)
    before = dict(settings(session))
    session.execute("solve.configure", engine="gpu.vof")
    params = settings(session)
    assert params["engine"] == "gpu.vof"
    # nothing else moved: the two engines take the same settings
    for name in ("transient", "adjustable_time_step", "turbulence", "energy", "density_model"):
        assert params[name] == before[name], name
    assert list(params["gravity"]) == list(before["gravity"])
    status = session.execute("fluids.status")
    assert status["on"] is True and status["heavier"]["name"] == "water"
    assert not findings(session)
    # gravity shapes the surface: still settable with energy off
    session.execute("solve.configure", values={"gravity": [0.0, 0.0, -9.81]})


def test_the_cpu_engines_snapshot_gets_gpu_vofs_own_refusal(tmp_path: Path) -> None:
    session = two_fluids(tmp_path)
    snap = snapshot(session)
    assert snap.engine == "of14.incompressibleVoF" and snap.two_phase is not None
    twin = dataclasses.replace(snap, engine="gpu.vof", cores=1)
    # the cube's mesh record has no measured orthogonality: refused by name, in its own words
    with pytest.raises(CompileUnsupported, match="measured orthogonal") as caught:
        case_for(twin)
    assert str(caught.value).startswith("gpuVoFFoam ")
    # and on an orthogonal mesh it is the inlet
    with pytest.raises(CompileUnsupported, match="velocity inlet"):
        case_for(dataclasses.replace(twin, orthogonal=True))


def test_setting_the_free_surface_again_keeps_the_gpu_engine(tmp_path: Path) -> None:
    session = two_fluids(tmp_path)
    session.execute("solve.configure", engine="gpu.vof")
    session.execute("fluids.free_surface", surface_tension="0.05 [N/m]")
    assert settings(session)["engine"] == "gpu.vof"
    session.execute("fluids.free_surface", on=False)
    assert settings(session)["engine"] == "of14.incompressibleFluid"
    assert session.execute("fluids.status")["on"] is False
