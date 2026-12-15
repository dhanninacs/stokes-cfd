"""Device boundaries (ADR-0022 addendum 2026-12-13): a server rack, fan coil or in-row cooler as a
pair of boundaries that moves air through itself and heats it.

The intake draws the airflow out of the region (`flowRateOutletVelocity`), the exhaust blows it
back in (`flowRateInletVelocity`) at the intake's mean temperature (`outletMappedUniformInlet`),
and the device's heat is a `heatSource` over the cells beside the exhaust (`constant/fvModels`).
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from stokes.compile.errors import CompileInvalid
from stokes.compile.of14 import fluid
from stokes.compile.snapshot import PatchCondition
from stokes.physics.conditions import catalogue
from stokes.physics.conditions.checks import DEVICE_PARTNERS
from tests.test_of14_compressible import gas_duct


def room() -> object:
    """The constant-density duct with one device: intake and exhaust on two of its walls."""
    duct = replace(gas_duct(), density_model="constant", rho=1.2)
    device = (
        PatchCondition(
            "rack_front",
            "patch",
            "device_intake",
            thermal="zeroGradient",
            volume_flow=0.5,
            partner_patch="rack_back",
        ),
        PatchCondition(
            "rack_back",
            "patch",
            "device_exhaust",
            thermal="deviceExhaust",
            volume_flow=0.5,
            partner_patch="rack_front",
            heat=6000.0,
        ),
    )
    return replace(duct, patches=(*duct.patches, *device))


def flat(text: str) -> str:
    return " ".join(text.split())


def test_the_catalogue_has_the_pair() -> None:
    intake, exhaust = catalogue.kind("device_intake"), catalogue.kind("device_exhaust")
    assert intake.family == "outlet" and exhaust.family == "inlet"
    assert [u.name for u in exhaust.uses({})] == ["volume_flow", "heat", "partner"]
    assert dict(exhaust.needs) == {"energy": ("heat",)}
    assert DEVICE_PARTNERS == {"device_intake": "device_exhaust", "device_exhaust": "device_intake"}


def test_the_velocity_draws_and_returns_the_same_airflow() -> None:
    u = flat(fluid.write(room())["0/U"])
    assert "rack_front { type flowRateOutletVelocity; volumetricFlowRate constant 0.5;" in u
    assert "rack_back { type flowRateInletVelocity; volumetricFlowRate constant 0.5;" in u


def test_the_exhaust_takes_the_intakes_mean_temperature() -> None:
    temperature = flat(fluid.write(room())["0/T"])
    assert "rack_back { type outletMappedUniformInlet; outletPatch rack_front;" in temperature
    assert "rack_front { type zeroGradient; }" in temperature


def test_the_heat_is_a_source_beside_the_exhaust() -> None:
    models = flat(fluid.write(room())["constant/fvModels"])
    assert "rack_back_heat { type heatSource;" in models
    assert "cellZone { type patchCells; patch rack_back; }" in models
    assert "Q 6000" in models


def test_no_heat_writes_no_models() -> None:
    snap = room()
    patches = tuple(
        replace(p, heat=0.0) if p.kind == "device_exhaust" else p
        for p in snap.patches  # type: ignore[attr-defined]
    )
    assert "constant/fvModels" not in fluid.write(replace(snap, patches=patches))  # type: ignore[type-var]


def test_the_pressure_balances_on_both_halves() -> None:
    p_rgh = flat(fluid.write(room())["0/p_rgh"])
    for patch in ("rack_front", "rack_back"):
        assert f"{patch} {{ type fixedFluxPressure;" in p_rgh


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("partner_patch", None, "no partner"),
        ("volume_flow", 0.0, "airflow above zero"),
        ("volume_flow", None, "airflow above zero"),
    ],
)
def test_an_incomplete_device_is_refused(field: str, value: object, message: str) -> None:
    snap = room()
    patches = tuple(
        replace(p, **{field: value}) if p.kind == "device_exhaust" else p
        for p in snap.patches  # type: ignore[attr-defined]
    )
    with pytest.raises(CompileInvalid, match=message):
        fluid.write(replace(snap, patches=patches))  # type: ignore[type-var]


def test_no_turbulent_diffusion_through_the_device() -> None:
    """With the interior's eddy diffusivity at the exhaust, the heat put beside it diffused back
    out through it (measured: 35 % of a 10 kW device reached the outlet; 99.4 % with this)."""
    files = fluid.write(replace(room(), turbulence="kEpsilon", initial_velocity=1.0))  # type: ignore[type-var]
    for name in ("0/nut", "0/alphat"):
        text = flat(files[name])
        for patch in ("rack_front", "rack_back"):
            assert f"{patch} {{ type fixedValue; value uniform 0" in text, (name, patch)
