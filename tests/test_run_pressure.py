"""An incompressible run's pressure in Pa, from its own density (`stokes.run.pressure`).

The hand-calculable case: `p/rho = 9 m2/s2` with `rho = 1000 kg/m3` is `9000 Pa`.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from stokes.api import Session
from stokes.api.commands import results_streams
from stokes.run import pressure
from stokes.run.records import RunRecord
from tests.test_results_routes import TOKEN, FakeRunner, client_of, collected, read_payload
from tests.test_run_iso import IsoRunner

RHO = 1000.0


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setattr("stokes.run.pressure.density_used", lambda _snap: RHO)
    made = Session()
    made.execute("project.new", name="duct")
    return made


def field(session: Session, run: str, name: str) -> dict[str, Any]:
    return next(f for f in session.execute("run.fields", run=run)["fields"] if f["name"] == name)


def test_the_density_is_the_run_s_own_and_survives_a_material_edit(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = str(collected(session, FakeRunner(), monkeypatch)["run"])
    before = field(session, run, "p")
    assert before["units"] == "Pa" and before["max"] == pytest.approx(9.0 * RHO)
    assert before["kinematic"] == {"units": "m2/s2", "min": 0.0, "max": pytest.approx(9.0)}
    # What the material would say now plays no part: the number is on the record.
    monkeypatch.setattr("stokes.run.snapshot._evaluate", lambda *_a: (1.2, 1.8e-5))
    assert field(session, run, "p") == before
    assert session.execute("run.fields", run=run)["density"] == RHO
    assert session.execute("run.status", run=run)["density"] == RHO


def test_the_route_serves_the_values_the_legend_s_range_describes(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = str(collected(session, FakeRunner(), monkeypatch)["run"])
    answer = client_of(session).get(
        f"/api/results/field/{run}/slice", params={"field": "p", "token": TOKEN}
    )
    head, values = read_payload(answer.content)
    assert head["units"] == "Pa" and head["max"] == pytest.approx(9.0 * RHO)
    assert float(values.max()) <= head["max"] * (1 + 1e-6)
    assert float(np.abs(values).max()) > 100.0, "the array is scaled, not only its header"


def test_the_speed_is_not_touched(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    run = str(collected(session, FakeRunner(), monkeypatch)["run"])
    speed = field(session, run, "U_mag")
    assert speed["units"] == "m/s" and "kinematic" not in speed


def test_an_iso_value_in_pascals_is_cut_at_the_solver_s_number(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = IsoRunner()
    run = str(collected(session, fake, monkeypatch)["run"])
    in_pa = session.execute("run.iso_surface", run=run, field="p", value="4500 [Pa]", wait=True)
    assert in_pa["units"] == "Pa" and in_pa["value"] == pytest.approx(4500.0)
    cut = fake.cuts[0]
    assert cut["value"] == pytest.approx(4.5)
    # An older script's kinematic value names the same surface, from the cache.
    old = session.execute("run.iso_surface", run=run, field="p", value="4.5 [m^2/s^2]", wait=True)
    assert old["value"] == pytest.approx(4500.0) and old["key"] == in_pa["key"]
    assert len(fake.cuts) == 1


def test_an_energy_run_s_pressure_is_already_in_pascals() -> None:
    assert pressure.pressure_density(RunRecord(id="r", engine="of14.fluid", density=RHO)) is None
    assert pressure.pressure_density(RunRecord(id="r", engine="coupled.simple", density=RHO)) == RHO
    assert pressure.pressure_density(RunRecord(id="r", engine="coupled.simple")) is None


def test_several_fluids_have_no_single_density() -> None:
    assert pressure.density_used(SimpleNamespace(rho=998.0, regions=())) == 998.0
    assert pressure.density_used(SimpleNamespace(rho=998.0, regions=("hot", "cold"))) == 0.0
    assert pressure.density_used(SimpleNamespace(rho=float("nan"), regions=())) == 0.0


def test_only_pressures_are_scaled_though_k_has_the_same_units() -> None:
    assert pressure.scale_of("p", "m2/s2", RHO) == RHO
    assert pressure.scale_of("k", "m2/s2", RHO) is None
    assert pressure.scale_of("p", "Pa", RHO) is None
    assert pressure.scale_of("p", "m2/s2", None) is None


def test_the_header_is_copied_and_converting_twice_changes_nothing() -> None:
    entry = {"components": 1, "offset": 0, "min": 1.0, "max": 2.0, "p01": 1.1, "p99": 1.9}
    header = {
        "units": {"p": "m2/s2"},
        "patches": [{"points": 1, "fields": {"p": entry}}],
        "volume": {"p": {"min": 0.0, "max": 3.0}},
    }
    once = pressure.in_pascals(header, RHO)
    assert once["patches"][0]["fields"]["p"]["p99"] == pytest.approx(1900.0)
    assert once["volume"]["p"]["max"] == pytest.approx(3000.0)
    assert header["units"] == {"p": "m2/s2"} and "scale" not in entry
    assert pressure.in_pascals(once, RHO) is once


def test_monitors_carry_the_pascals_beside_what_the_solver_said() -> None:
    raw = {"inlet": {"flow_rate": -1e-3, "p_mean": 2.5}, "outlet": {"flow_rate": 1e-3}}
    out = pressure.monitors_in_pascals(raw, RHO)
    assert out["inlet"] == {"flow_rate": -1e-3, "p_mean": 2.5, "p_mean_pa": 2500.0}
    assert out["outlet"] == raw["outlet"] and "p_mean_pa" not in raw["inlet"]
    columns, units = pressure.table_in_pascals(
        {"Time": [1.0], "areaAverage(p)": [2.0], "areaAverage(T)": [300.0]}, RHO
    )
    assert columns["areaAverage(p)"] == [2000.0] and columns["areaAverage(T)"] == [300.0]
    assert units == {"areaAverage(p)": "Pa"}


def test_a_coupled_stream_s_heat_uses_the_mass_flow() -> None:
    """1e-3 m3/s of water (1000 kg/m3, 4180 J/kg/K) warmed by 10 K takes 41.8 kW; before, the
    volume flow was read as a mass flow and the answer was 41.8 W."""
    stream = {"p_in": 2.0, "p_out": 0.5, "pressure_drop": 1.5, "heat": 4180.0 * 1e-3 * 10.0}
    out = results_streams._of_volume_flow(stream, RHO)
    assert out["heat"] == pytest.approx(41_800.0)
    assert out["pressure_drop"] == pytest.approx(1500.0)
    assert out["kinematic"]["pressure_drop"] == 1.5
    assert results_streams._of_volume_flow(stream, None)["heat"] is None


def test_the_record_keeps_the_density_through_its_json() -> None:
    record = RunRecord(id="r", engine="gpu.simple", density=998.2)
    assert RunRecord.from_dict(record.to_dict()).density == 998.2
    assert RunRecord.from_dict({"id": "r"}).density == 0.0
