"""`stokes.compile.relaxation` against what each writer really writes, and `solve.relaxation`."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any

import pytest

from stokes.compile.coupled import simple as coupled
from stokes.compile.of14 import fluid
from stokes.compile.of14 import write as incompressible_write
from stokes.compile.relaxation import defaults
from tests.test_compile_coupled import duct
from tests.test_compile_of14_fluid import elbow
from tests.test_solver_relaxation import relaxation


def number(block: str, key: str) -> float | None:
    r"""`key 0.7;` in a `relaxationFactors` block, the first match as OpenFOAM reads it."""
    found = re.search(rf"(?<![\w]){re.escape(key)} ([0-9.]+) ?;", block)
    return None if found is None else float(found.group(1))


def test_the_incompressible_writer() -> None:
    snap = dataclasses.replace(duct(), engine="of14.incompressibleFluid", energy=False)
    block = relaxation(incompressible_write(snap)["system/fvSolution"])
    own = defaults("of14.incompressibleFluid", turbulent=True)
    assert "fields" not in block and own["relax_pressure"] == 1.0
    assert number(block, "U") == own["relax_velocity"]
    assert number(block, '".*"') == own["relax_turbulence"]


@pytest.mark.parametrize("bad_mesh", [False, True])
def test_the_thermal_writer(bad_mesh: bool) -> None:
    snap = dataclasses.replace(elbow(), transient=False, non_orthogonal=bad_mesh)
    block = relaxation(fluid.write(snap)["system/fvSolution"])
    own = defaults("of14.fluid", turbulent=True, energy=True, non_orthogonal=bad_mesh)
    assert own["relax_pressure"] in (number(block, "p"), number(block, "p_rgh"))
    assert number(block, "U") == own["relax_velocity"]
    assert number(block, '".*"') == own["relax_turbulence"]
    assert own["relax_energy"] in (number(block, "h"), number(block, "e"))


def test_the_coupled_writer_relaxes_neither_pressure_nor_velocity() -> None:
    block = relaxation(coupled.write(duct())["system/fvSolution"])
    own = defaults("coupled.simple", turbulent=True, energy=True)
    assert set(own) == {"relax_turbulence", "relax_energy"}
    assert number(block, "T") == own["relax_energy"]
    assert number(block, '".*"') == own["relax_turbulence"]


def test_the_gpu_simple_writer() -> None:
    snap = dataclasses.replace(
        duct(),
        engine="gpu.simple",
        energy=False,
        pressure_solver="gpu",
        patches=tuple(p for p in duct().patches if p.kind != "empty"),
    )
    block = relaxation(incompressible_write(snap)["system/fvSolution"])
    own = defaults("gpu.simple", turbulent=True)
    assert "fields" not in block and own["relax_pressure"] == 1.0
    assert number(block, "U") == own["relax_velocity"]


def test_a_transient_run_relaxes_nothing() -> None:
    assert defaults("of14.fluid", turbulent=True, energy=True, transient=True) == {}


def test_the_command_gives_the_default_and_the_user_s_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from stokes.api import Session

    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    session = Session()
    session.execute("project.new", name="demo")
    session.execute(
        "solve.configure", engine="of14.incompressibleFluid", values={"relax_velocity": 0.5}
    )
    factors: dict[str, Any] = {f["name"]: f for f in session.execute("solve.relaxation")["factors"]}
    assert factors["relax_velocity"] == {"name": "relax_velocity", "default": 0.9, "value": 0.5}
    assert factors["relax_pressure"]["value"] is None
    assert "relax_energy" not in factors and "relax_turbulence" not in factors
    session.execute("solve.configure", values={"transient": True})
    assert session.execute("solve.relaxation")["factors"] == []
