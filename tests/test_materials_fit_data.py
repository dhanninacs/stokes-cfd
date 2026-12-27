"""Fitting a person's own measurements (ADR-0066): laws are recovered from scattered points, a form
is judged on points it was not shown, units are converted, and the commands keep the points, undo
in one step and replay. Every law here is synthetic: the truth is the formula in the test."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from stokes.api import Session, replay
from stokes.errors import StokesError, ValidationError
from stokes.physics.materials.evaluate import State
from stokes.physics.materials.fit_data import Points, compare, forms_for, points

FLUID = State(kind="fluid", T_ref=313.15, T_min=293.15, T_max=373.15, molar_mass=0.0289647)
SOLID = State(kind="solid")
T = np.linspace(283.15, 373.15, 10)
RATES = np.geomspace(0.1, 1000.0, 16)


def scatter(values: Any, by: float, seed: int = 1) -> Any:  # Any: arrays
    return values * (1.0 + by * np.random.default_rng(seed).standard_normal(len(values)))


def flow_curve(values: Any) -> Points:  # Any: an array
    return points("viscosity", RATES, scatter(values, 0.015), FLUID, "strain_rate")


# ---------------------------------------------------------------- the numerics


def test_an_oil_is_recovered_as_an_exponential_in_one_over_t() -> None:
    truth = np.exp(-9.9 + 1000.0 / (T - 150.0))
    found = compare(points("viscosity", T, scatter(truth, 0.01), FLUID))
    assert found.chosen.method == "andrade" and found.within_tolerance
    assert found.chosen.rms_rel_err < 0.01
    assert found.chosen.params["valid_min"] == pytest.approx(T[0])


def test_a_gas_is_recovered_as_sutherland() -> None:
    t = np.linspace(250.0, 900.0, 12)
    truth = 1.458e-6 * t**1.5 / (t + 110.4)
    found = compare(points("viscosity", t, scatter(truth, 0.004), FLUID)).chosen
    assert found.method == "sutherland"
    assert found.params["sutherland_coefficient"] == pytest.approx(1.458e-6, rel=0.02)
    assert found.params["sutherland_temperature"] == pytest.approx(110.4, rel=0.1)


@pytest.mark.parametrize(
    ("law", "values", "expected"),
    [
        ("shear_power_law", 3.0 * RATES**-0.6, {"consistency": 3.0, "exponent": 0.4}),
        (
            "herschel_bulkley",
            (5.0 + 2.0 * RATES**0.5) / RATES,
            {"yield_stress": 5.0, "consistency": 2.0, "exponent": 0.5},
        ),
        (
            "casson",
            (np.sqrt(4.0 / RATES) + 0.1) ** 2,
            {"yield_stress": 4.0, "consistency": 0.01},
        ),
        (
            "carreau",
            0.0035 + 0.0525 * (1.0 + (3.313 * RATES) ** 2) ** ((0.3568 - 1.0) / 2.0),
            {"value": 0.056, "viscosity_infinite": 0.0035},
        ),
    ],
)
def test_each_flow_curve_is_recovered(law: str, values: Any, expected: dict[str, float]) -> None:
    found = compare(flow_curve(values)).chosen
    assert found.method == law
    for name, value in expected.items():
        assert found.params[name] == pytest.approx(value, rel=0.08), name


def test_a_law_without_limits_is_held_at_the_measured_ends() -> None:
    found = compare(flow_curve(3.0 * RATES**-0.6), method="shear_power_law").chosen
    assert found.params["viscosity_max"] == pytest.approx(3.0 * 0.1**-0.6, rel=0.05)
    assert found.params["viscosity_min"] == pytest.approx(3.0 * 1000.0**-0.6, rel=0.05)


def test_scatter_does_not_earn_a_longer_polynomial() -> None:
    """A straight line with 1 % scatter: a quartic passes closer to the points and is not chosen,
    because it does worse on the points it was not shown."""
    line = 400.0 + 0.5 * T
    found = compare(points("specific_heat", T, scatter(line, 0.01, seed=4), SOLID))
    quartic = next(f for f in found.fits if (f.method, f.degree) == ("polynomial", 4))
    assert found.chosen.free <= 2
    assert quartic.rms_rel_err < found.chosen.rms_rel_err
    assert quartic.cross_rel_err is not None and found.chosen.cross_rel_err is not None
    assert quartic.cross_rel_err > found.chosen.cross_rel_err


def test_points_no_form_follows_are_reported_not_refused() -> None:
    jagged = np.where(np.arange(10) % 2 == 0, 10.0, 20.0)
    found = compare(points("thermal_conductivity", T, jagged, SOLID))
    assert not found.within_tolerance


def test_two_points_make_a_line_and_one_a_constant() -> None:
    line = compare(points("thermal_conductivity", [300.0, 500.0], [20.0, 25.0], SOLID)).chosen
    assert (line.method, line.degree) == ("polynomial", 1)
    assert compare(points("thermal_conductivity", [300.0], [20.0], SOLID)).chosen.method == (
        "constant"
    )


def test_a_table_averages_repeats_and_is_never_chosen_unasked() -> None:
    data = points("thermal_conductivity", [400.0, 300.0, 300.0], [30.0, 19.0, 21.0], SOLID)
    asked = compare(data, method="piecewise_linear").chosen
    assert asked.params["table_temperatures"] == [300.0, 400.0]
    assert asked.params["table_values"] == [20.0, 30.0]
    assert compare(data).chosen.method != "piecewise_linear"


def test_a_solids_density_is_one_number() -> None:
    assert forms_for("density", "solid", "temperature") == ("constant",)


@pytest.mark.parametrize(
    ("x", "y", "said"),
    [
        ([300.0, 400.0], [1.0], "one value for each"),
        ([300.0, -5.0], [1.0, 2.0], "row 2"),
        ([300.0, 400.0], [1.0, float("nan")], "row 2"),
        ([], [], "1 to"),
    ],
)
def test_bad_points_are_refused_by_row(x: list[float], y: list[float], said: str) -> None:
    with pytest.raises(ValidationError, match=said):
        points("thermal_conductivity", x, y, SOLID)


def test_a_degree_asked_for_is_the_one_used() -> None:
    data = points("specific_heat", T, 400.0 + 0.5 * T, SOLID)
    assert compare(data, method="polynomial", degree=3).chosen.degree == 3
    with pytest.raises(ValidationError, match="degree goes with"):
        compare(data, method="power", degree=2)


def test_an_unsuitable_form_is_refused_with_the_ones_there_are() -> None:
    with pytest.raises(ValidationError, match="choose one of"):
        compare(points("density", T, 1000.0 - T, FLUID), method="carreau")


# ---------------------------------------------------------------- the commands


@pytest.fixture
def session() -> Session:
    s = Session()
    s.execute("project.new", name="fits")
    s.execute("material.create", name="oil", properties={"density": "870 [kg/m**3]"})
    return s


CELSIUS = [20.0, 40.0, 60.0, 80.0, 100.0]
CENTIPOISE = [85.0, 38.0, 19.5, 11.2, 7.1]
SHEET = {"x": CELSIUS, "values": CENTIPOISE, "units": {"x": "degC", "values": "mPa*s"}}


def viscosity_at(s: Session, t: float, **more: Any) -> dict[str, Any]:  # Any: JSON
    found = s.execute("material.evaluate", material="oil", properties=["viscosity"], T=[t], **more)
    held: dict[str, Any] = found["properties"]["viscosity"]  # Any: JSON
    return held


def test_comparing_changes_nothing(session: Session) -> None:
    before = session.execute("node.get", node="/physics/materials/oil/viscosity")
    reply = session.execute("material.compare_fits", material="oil", property="viscosity", **SHEET)
    assert session.execute("node.get", node="/physics/materials/oil/viscosity") == before
    assert sum(f["chosen"] for f in reply["fits"]) == 1
    assert all(len(f["curve"]["x"]) == len(f["curve"]["values"]) for f in reply["fits"])
    assert reply["data"]["x"][0] == pytest.approx(293.15)


def test_a_data_sheet_becomes_the_property_in_one_undo_step(session: Session) -> None:
    before = session.execute("node.get", node="/physics/materials/oil/viscosity")
    reply = session.execute(
        "material.fit_data", material="oil", property="viscosity", source="data sheet", **SHEET
    )
    assert reply["fit"]["chosen"]["rms_rel_err"] < 0.02
    found = viscosity_at(session, 313.15)
    assert found["method"][0] == pytest.approx(0.038, rel=0.03)
    assert found["data"]["source"] == "data sheet"
    assert found["data"]["max_rel_err"] < 0.05
    session.execute("history.undo")
    assert session.execute("node.get", node="/physics/materials/oil/viscosity") == before


def test_the_points_deviation_follows_a_later_edit(session: Session) -> None:
    session.execute("material.fit_data", material="oil", property="viscosity", **SHEET)
    session.execute(
        "material.set_method",
        material="oil",
        property="viscosity",
        method="constant",
        params={"value": 0.038},
    )
    assert viscosity_at(session, 313.15)["data"]["max_rel_err"] > 0.5


def test_a_kinematic_viscosity_takes_the_materials_density(session: Session) -> None:
    session.execute(
        "material.fit_data",
        material="oil",
        property="viscosity",
        x=CELSIUS,
        values=[v / 0.87 for v in CENTIPOISE],
        units={"x": "degC", "values": "mm**2/s"},
    )
    assert viscosity_at(session, 333.15)["method"][0] == pytest.approx(0.0195, rel=0.03)


def test_a_flow_curve_may_be_shear_stresses(session: Session) -> None:
    rates = [0.1, 1.0, 10.0, 100.0, 1000.0]
    reply = session.execute(
        "material.fit_data",
        material="oil",
        property="viscosity",
        x=rates,
        values=[3.0 * g**0.4 for g in rates],
        units={"x": "1/s", "values": "Pa"},
        sweep="strain_rate",
    )
    assert reply["params"]["method"] == "shear_power_law"
    found = session.execute(
        "material.evaluate", material="oil", properties=["viscosity"], sweep="strain_rate"
    )
    assert found["properties"]["viscosity"]["data"]["values"][0] == pytest.approx(3 * 0.1**-0.6)
    assert viscosity_at(session, 300.0)["data"] is None


def test_a_material_is_made_from_values_laws_and_points_at_once(session: Session) -> None:
    session.execute(
        "material.create",
        name="coolant",
        T_ref="50 [degC]",
        T_min="10 [degC]",
        T_max="110 [degC]",
        properties={
            "density": {"method": "polynomial", "params": {"coefficients": [1300.0, -0.8]}},
            "specific_heat": "3.4 [kJ/(kg*K)]",
            "viscosity": {
                "x": CELSIUS,
                "values": [4.0, 2.2, 1.4, 0.95, 0.7],
                "units": {"x": "degC", "values": "mm**2/s"},
                "source": "maker's sheet",
            },
        },
    )
    found = session.execute("material.evaluate", material="coolant", T=[333.15])["properties"]
    density = 1300.0 - 0.8 * 333.15
    assert found["density"]["method"][0] == pytest.approx(density)
    assert found["specific_heat"]["method"][0] == pytest.approx(3400.0)
    assert found["viscosity"]["method"][0] == pytest.approx(1.4e-6 * density, rel=0.03)
    assert found["viscosity"]["data"]["source"] == "maker's sheet"
    session.execute("history.undo")
    names = [m["name"] for m in session.execute("material.list")]
    assert names == ["oil"]


@pytest.mark.parametrize(
    "properties",
    [
        {"colour": 3},
        {"density": {"value": 3}},
        {"density": {"method": "constant", "params": {"slope": 1}}},
        {"molar_mass": {"x": [300.0], "values": [0.02]}},
        {"density": "3 [m]"},
    ],
)
def test_a_wrong_property_leaves_no_material(session: Session, properties: Any) -> None:
    with pytest.raises(StokesError):
        session.execute("material.create", name="bad", properties=properties)
    assert [m["name"] for m in session.execute("material.list")] == ["oil"]


def test_the_journal_replays_to_the_same_material(session: Session) -> None:
    session.execute("material.fit_data", material="oil", property="viscosity", **SHEET)
    again = Session()
    again.execute("project.new", name="again")
    replay(again, list(session.journal.records)[1:])
    path = "/physics/materials/oil/viscosity"
    first, second = (s.execute("node.get", node=path) for s in (session, again))
    assert first["params"] == second["params"] and first["meta"] == second["meta"]
