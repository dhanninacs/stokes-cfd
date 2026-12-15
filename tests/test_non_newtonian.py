"""The strain-rate viscosity laws: evaluation, the case written (golden files), the refusals and the
run basis. The solved comparison is `tests/engine/test_non_newtonian_channel_engine.py`."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.of14 import viscosity
from stokes.compile.snapshot import RegionCase, SolveSnapshot, ViscosityLaw
from stokes.run.executors import case_for
from stokes.run.snapshot import solve_basis
from stokes.run.viscosity import law_of, viscosity_law
from tests.selection_support import new_session
from tests.test_compile_of14 import duct

GOLDEN = Path(__file__).parent / "golden" / "compile" / "of14" / "non_newtonian"
#: Laws of a fluid of 1000 kg/m3, SI.
LAWS: dict[str, dict[str, float]] = {
    "shear_power_law": {
        "consistency": 2.0,
        "exponent": 0.5,
        "viscosity_min": 1e-3,
        "viscosity_max": 100.0,
    },
    "carreau": {
        "value": 0.056,
        "viscosity_infinite": 0.00345,
        "time_constant": 3.313,
        "exponent": 0.3568,
        "transition_exponent": 2.0,
    },
    "cross": {"value": 0.1, "viscosity_infinite": 1e-3, "time_constant": 0.2, "exponent": 0.8},
    "herschel_bulkley": {"value": 50.0, "yield_stress": 5.0, "consistency": 1.0, "exponent": 0.6},
    "casson": {
        "consistency": 0.004,
        "yield_stress": 0.005,
        "viscosity_min": 1e-3,
        "viscosity_max": 1.0,
    },
}


def snap(law: str = "carreau", **changes: Any) -> SolveSnapshot:
    held = law_of(law, LAWS[law], 1000.0)
    return dataclasses.replace(duct(), viscosity_law=held, **changes)


@pytest.fixture
def session(tmp_path: Path) -> Session:
    made = new_session(tmp_path)
    made.execute("material.create", name="blood")
    return made


def _choose(session: Session, law: str, **changes: float) -> None:
    session.execute(
        "material.set_method",
        material="blood",
        property="viscosity",
        method=law,
        params={**LAWS[law], **changes},
    )


def _at(session: Session, *rates: float) -> list[float]:
    """The viscosity at two strain rates (a sweep's ends)."""
    found = session.execute(
        "material.evaluate",
        material="blood",
        properties=["viscosity"],
        sweep="strain_rate",
        sweep_min=rates[0],
        sweep_max=rates[1],
        count=2,
    )
    values: list[float] = found["properties"]["viscosity"]["method"]
    return values


@pytest.mark.parametrize(
    ("law", "rates", "expected"),
    [
        # 2 g^-0.5: at 1 and 100 1/s.
        ("shear_power_law", (1.0, 100.0), (2.0, 0.2)),
        # mu_inf + (mu0 - mu_inf) (1 + (3.313 g)^2)^(-0.3216): the blood of Cho and Kensey (1991).
        ("carreau", (1.0, 100.0), (0.027098, 0.0047077)),
        # 1e-3 + 0.099 / (1 + (0.2 g)^0.8): at 5 1/s the bracket is 2.
        ("cross", (5.0, 500.0), (0.0505, 0.001 + 0.099 / (1 + 100**0.8))),
        # min(50, 5 / g + g^-0.4).
        ("herschel_bulkley", (0.01, 1.0), (50.0, 6.0)),
        # (sqrt(0.005 / g) + sqrt(0.004))^2.
        ("casson", (1.0, 100.0), (0.0179443, 0.00494427)),
    ],
)
def test_the_laws_against_hand_calculations(
    session: Session, law: str, rates: tuple[float, float], expected: tuple[float, float]
) -> None:
    _choose(session, law)
    assert _at(session, *rates) == pytest.approx(expected, rel=2e-3)


def test_a_fluid_at_rest_has_its_zero_shear_viscosity(session: Session) -> None:
    for law, rest in (
        ("carreau", 0.056),
        ("cross", 0.1),
        ("herschel_bulkley", 50.0),
        ("shear_power_law", 100.0),
        ("casson", 1.0),
    ):
        _choose(session, law)
        found = session.execute("material.evaluate", material="blood", T=[300.0])
        assert found["properties"]["viscosity"]["method"] == pytest.approx([rest])
        assert session.execute("material.check", material="blood")["ok"] is True


@pytest.mark.parametrize(
    ("law", "changes", "words"),
    [
        ("shear_power_law", {"viscosity_min": 200.0}, "must not exceed"),
        ("shear_power_law", {"viscosity_min": 0.0, "exponent": 1.5}, "needs a viscosity_min"),
        ("herschel_bulkley", {"yield_stress": 0.0, "exponent": 1.5}, "use the power law"),
        ("carreau", {"viscosity_infinite": 1.0}, "below value"),
        ("cross", {"time_constant": 0.0}, "must be positive"),
    ],
)
def test_laws_that_make_no_sense_are_refused(
    session: Session, law: str, changes: dict[str, float], words: str
) -> None:
    with pytest.raises(Exception, match=words):
        _choose(session, law, **changes)


# ---------------------------------------------------------------- the case


@pytest.mark.parametrize("law", list(LAWS))
def test_the_momentum_transport_golden(law: str) -> None:
    """Each was solved in a channel by FoamWin 14 in this form (the engine test)."""
    files, _ = case_for(snap(law))
    assert files["constant/momentumTransport"] == (GOLDEN / f"momentumTransport.{law}").read_text()


def test_only_the_momentum_transport_changes() -> None:
    plain, law = case_for(duct())[0], case_for(snap())[0]
    assert [name for name in plain if plain[name] != law[name]] == ["constant/momentumTransport"]


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"engine": "gpu.simple"}, "gpu.simple would solve a constant viscosity"),
        ({"engine": "coupled.simple"}, "coupled.simple would solve a constant viscosity"),
        ({"engine": "of14.adjoint"}, "of14.adjoint would solve a constant viscosity"),
        ({"turbulence": "kOmegaSST"}, "cannot be combined with kOmegaSST"),
        ({"density_model": "ideal_gas", "engine": "of14.fluid"}, "not an ideal gas"),
    ],
)
def test_a_combination_the_solver_would_ignore_is_refused(
    changes: dict[str, Any], words: str
) -> None:
    with pytest.raises(CompileUnsupported, match=words):
        case_for(snap(**changes))


def test_a_coupled_region_is_refused_by_name() -> None:
    region = RegionCase(name="slurry", kind="fluid", fluid=snap(engine="of14.fluid"))
    with pytest.raises(CompileUnsupported, match="'slurry'"):
        viscosity.validate(dataclasses.replace(duct(), engine="coupled.simple", regions=(region,)))


def test_a_law_without_its_numbers_is_refused() -> None:
    broken = dataclasses.replace(duct(), viscosity_law=ViscosityLaw("cross", (("exponent", 1.0),)))
    with pytest.raises(CompileInvalid, match="viscosity infinite"):
        viscosity.validate(broken)


def test_the_law_is_in_the_basis_only_when_there_is_one() -> None:
    import stokes.run.snapshot as module

    def basis(value: SolveSnapshot) -> str:
        return solve_basis(value, "mesh", "job", "engine")

    assert basis(snap()) != basis(duct())
    assert basis(snap("cross")) != basis(snap())
    body: dict[str, Any] = {}
    original = module.json.dumps
    try:
        module.json.dumps = lambda data, **kw: body.update(data) or original(data, **kw)  # type: ignore[assignment]
        basis(duct())
    finally:
        module.json.dumps = original
    assert "viscosity_law" not in body["snapshot"]


# ---------------------------------------------------------------- the set-up


def test_the_material_gives_the_law_per_unit_density(session: Session) -> None:
    project = session.require_project()
    node = project.find("/physics/materials/blood")
    assert viscosity_law(node, 1000.0) is None
    _choose(session, "carreau")
    law = viscosity_law(node, 1000.0)
    assert law is not None and law.name == "carreau"
    assert law.values["value"] == pytest.approx(5.6e-5)
    assert law.values["time_constant"] == pytest.approx(3.313)


def test_the_check_names_the_engine_before_there_is_a_mesh(session: Session) -> None:
    from stokes.llm.bench import add_duct

    part = add_duct(session)
    _choose(session, "carreau")
    session.execute("region.assign", target=part, material="blood", name="fluid")
    session.execute("solve.configure", values={"turbulence": "kOmegaSST"})

    def codes() -> list[str]:
        return [f["code"] for f in session.execute("solve.check")["findings"]]

    assert "solve.non_newtonian" in codes()
    session.execute("solve.configure", values={"turbulence": "laminar"})
    assert "solve.non_newtonian" not in codes()
    session.execute("solve.configure", values={"engine": "coupled.simple"})
    assert "solve.non_newtonian" in codes()


def test_fast_mode_refuses_a_viscosity_it_would_hold_constant(
    session: Session,
) -> None:
    from stokes.api import fast_inputs
    from stokes.llm.bench import add_duct

    part = add_duct(session)
    _choose(session, "carreau")
    session.execute("region.assign", target=part, material="blood", name="fluid")
    for name, face in (("velocity_inlet", 0), ("pressure_outlet", 1)):
        session.execute("boundary.assign", target=[{"part": "duct", "faces": [face]}], kind=name)
    with pytest.raises(Exception, match="follows the strain rate"):
        fast_inputs.case_from_session(session)
