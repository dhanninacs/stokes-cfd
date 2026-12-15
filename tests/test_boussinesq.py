"""Boussinesq buoyancy on the fluid engine (ADR-0027, addendum 2026-12-13).

The writer's equation of state, the settings' density names mapped to the snapshot's laws (which
also fixes perfectGas, whose name was passed through to a writer that did not know it), and beta
taken from the material's own density law.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

from stokes.compile.errors import CompileInvalid
from stokes.compile.of14 import fluid
from stokes.run import snapshot
from stokes.run.errors import SolveInvalid
from tests.test_of14_compressible import gas_duct


def hall() -> Any:
    """The gas duct as constant-density air with gravity and a Boussinesq law."""
    duct = gas_duct()
    # With gravity the outlet's p_rgh depends on its height, so it needs a position.
    outlet = replace(duct.patches[1], centroid=(1.0, 0.5, 0.0))
    return replace(
        duct,
        patches=(duct.patches[0], outlet, duct.patches[2]),
        density_model="boussinesq",
        rho=1.2,
        T_ref=295.0,
        thermal_expansion=1.0 / 295.0,
        gravity=(0.0, -9.81, 0.0),
    )


def test_the_writer_names_openfoams_boussinesq_law_with_its_three_coefficients() -> None:
    files = fluid.write(hall())
    props = files["constant/physicalProperties"]
    assert "equationOfState Boussinesq;" in " ".join(props.split())
    for coefficient in ("rho0 1.2", "T0 295", "beta 0.00338983"):
        assert coefficient in " ".join(props.split())
    assert "rhoConst" not in props and "perfectGas" not in props
    # The buoyant constant-density formulation: p_rgh, internal energy, gravity written.
    assert "0/p_rgh" in files and "sensibleInternalEnergy" in props
    assert "-9.81" in files["constant/g"]


def test_the_specific_heat_written_leaves_room_for_the_pressure_work() -> None:
    """e + p/rho has to change with temperature at the material's Cp: Cv = Cp - p beta / rho0."""
    from stokes.compile.of14.fluid_thermo import stored_heat

    air = replace(hall(), cp=1005.0, p_ref=101325.0)
    written = stored_heat(air)
    assert written == pytest.approx(1005.0 - 101325.0 / 295.0 / 1.2)
    assert written + air.p_ref * air.thermal_expansion / air.rho == pytest.approx(air.cp)
    assert stored_heat(replace(air, density_model="constant")) == air.cp
    props = " ".join(fluid.write(air)["constant/physicalProperties"].split())
    assert f"Cv {written:.6g}"[:8] in props
    with pytest.raises(CompileInvalid, match="specific heat"):
        fluid.write(replace(air, cp=200.0))


@pytest.mark.parametrize("beta", [0.0, -1e-3, float("nan"), float("inf")])
def test_a_boussinesq_fluid_needs_a_positive_expansion_coefficient(beta: float) -> None:
    with pytest.raises(CompileInvalid, match="expansion coefficient"):
        fluid.write(replace(hall(), thermal_expansion=beta))


@pytest.mark.parametrize(
    ("named", "law"),
    [
        ("constant", "constant"),
        ("perfectGas", "ideal_gas"),
        ("Boussinesq", "boussinesq"),
        (None, "constant"),
        ("peng_robinson", "peng_robinson"),
    ],
)
def test_the_settings_density_names_map_to_the_writers_laws(named: str | None, law: str) -> None:
    assert snapshot.density_law({"density_model": named}) == law


def test_perfect_gas_from_the_settings_compiles() -> None:
    """The bug the map fixes: `perfectGas` reached the writer, which refused it by name."""
    law = snapshot.density_law({"density_model": "perfectGas"})
    files = fluid.write(replace(gas_duct(), density_model=law))
    assert "perfectGas" in files["constant/physicalProperties"]


class FakeSession:
    """`material.evaluate` over a density law, the only command `_thermal_expansion` calls."""

    def __init__(self, density: Any) -> None:
        self.density = density
        self.asked: list[float] = []

    def execute(self, name: str, **params: Any) -> dict[str, Any]:
        assert name == "material.evaluate" and params["properties"] == ["density"]
        self.asked = list(params["T"])
        return {"properties": {"density": {"method": [self.density(t) for t in params["T"]]}}}


@pytest.fixture
def region(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        snapshot, "_material_of", lambda project, part: SimpleNamespace(params={"material": "m"})
    )


@pytest.mark.usefixtures("region")
def test_beta_of_an_ideal_gas_is_one_over_t() -> None:
    session = FakeSession(lambda t: 101325.0 * 0.02897 / (8.314462618 * t))
    beta = snapshot._thermal_expansion(session, None, "p", {"T_ref": 295.0})  # type: ignore[arg-type]
    assert session.asked == [294.0, 295.0, 296.0]
    assert beta == pytest.approx(1.0 / 295.0, rel=1e-4)


@pytest.mark.usefixtures("region")
def test_beta_of_a_boussinesq_material_is_its_own() -> None:
    session = FakeSession(lambda t: 998.0 * (1.0 - 2.1e-4 * (t - 293.0)))
    beta = snapshot._thermal_expansion(session, None, "p", {"T_ref": 293.0})  # type: ignore[arg-type]
    assert beta == pytest.approx(2.1e-4, rel=1e-9)


@pytest.mark.usefixtures("region")
def test_a_constant_density_material_is_refused_rather_than_run_without_buoyancy() -> None:
    session = FakeSession(lambda t: 1.2)
    with pytest.raises(SolveInvalid, match="no buoyancy"):
        snapshot._thermal_expansion(session, None, "p", {"T_ref": 300.0})  # type: ignore[arg-type]


def test_the_temperature_limit_keeps_the_boussinesq_density_positive() -> None:
    """Above T0 + 1/beta the density is negative and the pressure equation breaks (measured: NaN
    on the first p_rgh solve of a data hall); the limit stops at T0 + 0.5/beta."""
    files = fluid.write(hall())
    constraints = " ".join(files["system/fvConstraints"].split())
    assert "max 442.5" in constraints  # 295 K + 0.5 * 295 K
    assert "min 1" in constraints


def test_other_density_laws_keep_the_wide_limits() -> None:
    files = fluid.write(replace(hall(), density_model="constant"))
    assert "max 5000" in " ".join(files["system/fvConstraints"].split())
