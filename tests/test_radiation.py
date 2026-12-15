"""Thermal radiation (ADR-0058) without an engine: the formulas, the case, the snapshot, what is
refused and by what name, the agent's library, the folded residuals and the heat balance."""

from __future__ import annotations

from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import pytest

from stokes.api.commands import radiation_advice, results_heat
from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.of14 import fluid, multi_region, radiation
from stokes.compile.snapshot import PatchCondition, RadiationCase, SolveSnapshot
from stokes.compile.zone_case import ZoneCase
from stokes.errors import ValidationError
from stokes.model.schema import validate_absorption, validate_emissivity
from stokes.physics import radiation_numbers as rn
from stokes.run.errors import SolveInvalid
from stokes.run.executors import case_for
from stokes.run.radiation import SAFETY, with_radiation_regions
from stokes.run.snapshot import solve_basis
from stokes_agent import derived, jobs, regions
from stokes_agent.lint import lint_text
from stokes_agent.parsers.foamrun import FoamRunParser
from tests.test_multi_region_case import case as two_streams
from tests.test_solve_snapshot_energy import by_name, energy_on, set_up, set_wall, snapshot

FVDOM = RadiationCase("fvDOM")
P1 = RadiationCase("P1", absorption=2.0)


def duct(case: RadiationCase | None, **changes: Any) -> SolveSnapshot:
    hot = two_streams().regions[0].fluid
    assert hot is not None
    inlet, outlet, _ = hot.patches
    walls = (
        PatchCondition("held", "wall", "wall", thermal="fixedValue", temperature=600.0),
        PatchCondition("adiabatic", "wall", "wall", thermal="zeroGradient"),
        PatchCondition("heated", "wall", "wall", thermal="heatFlux", heat_flux=500.0),
        PatchCondition(
            "cooled",
            "wall",
            "wall",
            thermal="convection",
            heat_transfer_coefficient=8.0,
            ambient_temperature=290.0,
            emissivity=0.3,
        ),
    )
    given = {"patches": (inlet, outlet, *walls), "radiation": case, **changes}
    return replace(hot, **given)


# ---------------------------------------------------------------- the formulas


def test_the_formulas_against_hand_calculations() -> None:
    """A black plate at 1000 K facing one at 500 K: 5.670374e-8 (1e12 - 6.25e10) = 53159.76."""
    assert rn.plate_exchange(1000.0, 500.0) == pytest.approx(53159.76, abs=0.01)
    assert rn.plate_exchange(1000.0, 500.0, 0.8, 0.5) == pytest.approx(53159.76 / 2.25, abs=0.01)
    assert rn.p1_slab(1000.0, 500.0, 0.0) == pytest.approx(53159.76, abs=0.01)
    assert rn.p1_slab(1000.0, 500.0, 4.0) == pytest.approx(53159.76 / 4.0, abs=0.01)
    # Incropera's order of magnitude: about 6 W/(m2 K) for a black surface at room temperature.
    assert rn.radiation_coefficient(1.0, 300.0, 300.0) == pytest.approx(6.124, abs=0.001)
    # The coefficient times the difference is the exchange itself.
    h = rn.radiation_coefficient(1.0, 1000.0, 500.0)
    assert h * 500.0 == pytest.approx(rn.plate_exchange(1000.0, 500.0))
    at = rn.radiative_wall_temperature(300.0, 1000.0, 0.5)
    assert 0.5 * rn.STEFAN_BOLTZMANN * (at**4 - 300.0**4) == pytest.approx(1000.0)
    assert rn.wall_gain(1.0, 600.0, 0.026 / 0.025) == pytest.approx(47.1, abs=0.1)


# ---------------------------------------------------------------- the case


def test_fvdom_writes_its_properties_rays_and_grey_walls() -> None:
    files = fluid.write(duct(FVDOM))
    properties = files["constant/radiationProperties"]
    for line in ("radiationModel  fvDOM;", "nPhi", "nTheta", "absorptivity", "solverFreq"):
        assert line in properties
    field = files["0/IDefault"]
    assert field.count("greyDiffusiveRadiation") == 6 and "0/G" not in files
    assert "uniform 0.3" in field and field.count("uniform 0.9") == 3  # its own, and the default
    assert field.count("uniform 1.0") == 2  # the openings are black
    models = files["constant/fvModels"]
    assert "type            radiation;" in models and "libs" not in models
    assert "div(Ji,Ii_h)" in files["system/fvSchemes"]
    assert '"Ii.*"' in files["system/fvSolution"] and '"ILambda.*"' in files["system/fvSolution"]


def test_p1_writes_the_incident_radiation() -> None:
    files = fluid.write(duct(P1))
    assert files["0/G"].count("MarshakRadiation;") == 6 and "0/IDefault" not in files
    assert "fvDOM" not in files["constant/radiationProperties"]
    assert "div(Ji,Ii_h)" not in files["system/fvSchemes"]


def test_every_free_wall_reads_the_radiative_flux() -> None:
    """**The classic mistake**: a `zeroGradient` wall drops the radiation it takes in."""
    temperature = fluid.write(duct(FVDOM))["0/T"]
    assert temperature.count("externalTemperature") == 3
    assert temperature.count("qr              qr;") == 3
    assert "zeroGradient" not in temperature
    assert temperature.count("fixedValue") == 2  # the inlet and the held wall are as they were


def test_an_opening_can_radiate_at_a_temperature_of_its_own() -> None:
    snap = duct(P1)
    inlet = replace(snap.patches[0], radiation_temperature=900.0)
    given = replace(snap, patches=(inlet, *snap.patches[1:]))
    field = fluid.write(given)["0/G"]
    assert "MarshakRadiationFixedTemperature" in field and "uniform 900.0" in field
    files = fluid.write(replace(given, radiation=FVDOM))
    assert f"T               {radiation.OPENING_FIELD}hot_in;" in files["0/IDefault"]
    control = files["system/controlDict"]
    assert "type            uniform;" in control and "900.0;" in control
    # The function that loads the library `uniform` lives in has to come before it.
    assert control.index("wallHeatFlux(") < control.index("type            uniform;")


def test_the_agents_lint_takes_every_file() -> None:
    for snap in (duct(FVDOM), duct(P1)):
        files, _ = case_for(snap)
        assert not [f for rel, text in files.items() for f in lint_text(rel, text)]


def test_without_radiation_the_case_and_its_basis_are_unchanged() -> None:
    plain = duct(None)
    files = fluid.write(plain)
    assert "constant/fvModels" not in files and "heat_" not in files["system/controlDict"]
    assert "zeroGradient" in files["0/T"] and "qr" not in files["0/T"]
    assert radiation.basis(plain) == ""
    before = solve_basis(plain, "mb", "mj", "e")
    assert solve_basis(replace(plain, radiation=FVDOM), "mb", "mj", "e") != before


# ---------------------------------------------------------------- what is refused


def refused(snap: SolveSnapshot) -> str:
    with pytest.raises((CompileUnsupported, CompileInvalid)) as caught:
        case_for(snap)
    return str(caught.value)


def test_p1_refuses_a_transparent_gas_and_points_to_fvdom() -> None:
    said = refused(duct(replace(P1, absorption=0.0)))
    assert "transparent" in said and "fvDOM" in said


@pytest.mark.parametrize("polar", [1, 5, 0])
def test_fvdom_wants_an_even_number_of_polar_angles(polar: int) -> None:
    assert "even number of polar angles" in refused(duct(replace(FVDOM, polar=polar)))


def test_fvdom_refuses_symmetry_and_a_wedge_by_name() -> None:
    for kind, patch_type in (("symmetry", "symmetryPlane"), ("wedge", "wedge")):
        snap = duct(FVDOM)
        snap = replace(snap, patches=(*snap.patches, PatchCondition("half", patch_type, kind)))
        said = refused(snap)
        assert "'half'" in said and "P1" in said
        fluid.write(replace(snap, radiation=P1))  # a diffusion equation takes both


@pytest.mark.parametrize(
    "engine",
    [
        *("of14.incompressibleFluid", "of14.multicomponentFluid", "of14.adjoint"),
        *("coupled.simple", "coupled.gpu", "gpu.simple"),
    ],
)
def test_every_other_engine_refuses_radiation_by_its_name(engine: str) -> None:
    assert engine in refused(replace(duct(FVDOM), engine=engine))


def test_a_coupled_multi_region_case_refuses_a_radiating_region() -> None:
    snap = two_streams()
    hot = snap.regions[0]
    assert hot.fluid is not None
    lit = replace(hot, fluid=replace(hot.fluid, radiation=FVDOM))
    given = replace(snap, engine="coupled.gpu", regions=(lit, *snap.regions[1:]))
    assert "coupled.gpu" in refused(given)


def test_an_emissivity_is_above_zero_and_at_most_one() -> None:
    for bad in (0.0, 1.2):
        with pytest.raises(ValidationError, match="emissivity"):
            validate_emissivity(None, bad)
        assert "emissivity" in refused(duct(replace(FVDOM, emissivity=bad)))
    assert validate_emissivity(None, 1.0) == 1.0 and validate_emissivity(None, None) is None
    with pytest.raises(ValidationError, match="absorption"):
        validate_absorption(None, -1.0)


# ---------------------------------------------------------------- several regions


class _Project:
    """A project with nothing in it but what `with_radiation_regions` looks for."""

    def __init__(self, **nodes: dict[str, Any]) -> None:
        self.nodes = nodes
        self.root = self

    def walk(self) -> list[Any]:
        return []

    def find(self, _path: str) -> None:
        return None


def lit_streams(
    monkeypatch: pytest.MonkeyPatch, **nodes: dict[str, Any]
) -> tuple[SolveSnapshot, dict[str, str]]:
    """The two streams and their wall, with fvDOM on and these region parameters."""
    from types import SimpleNamespace

    from stokes.run import snapshot as module

    def region_of(project: _Project, part: str) -> Any:
        return SimpleNamespace(params=project.nodes[part]) if part in project.nodes else None

    monkeypatch.setattr(module, "_material_of", region_of)
    snap = two_streams()
    held = [
        {"name": "hot", "part": "hot", "patches": ["hot_in", "hot_out"]},
        {"name": "cold", "part": "cold", "patches": ["cold_in", "cold_out"]},
        {"name": "wall", "part": "wall", "patches": []},
    ]
    params = {"engine": "of14.fluid", "radiation": "fvDOM"}
    project: Any = _Project(**nodes)
    cases = with_radiation_regions(project, params, held, list(snap.regions))
    out = replace(snap, regions=tuple(cases))
    return out, multi_region.write(out)


def test_both_sides_of_a_conjugate_wall_read_the_flux(monkeypatch: pytest.MonkeyPatch) -> None:
    _, files = lit_streams(monkeypatch, wall={"emissivity": 0.4})
    assert "qr              qr;" in files["0/hot/T"] and "qrNbr" not in files["0/hot/T"]
    assert files["0/wall/T"].count("qrNbr           qr;") == 2
    assert "uniform 0.4" in files["0/hot/IDefault"]  # the solid's own surface
    control = files["system/controlDict"]
    assert "wallHeatFlux(executeControl=timeStep, writeControl=none, region=cold)" in control
    assert "patchIntegrate(funcName=heat_hot_to_wall, patch=hot_to_wall" in control
    assert not [f for rel, text in files.items() for f in lint_text(rel, text)]


def test_a_liquid_can_be_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    snap, files = lit_streams(monkeypatch, cold={"radiates": False})
    assert "0/cold/IDefault" not in files and "0/hot/IDefault" in files
    wall = files["0/wall/T"]
    assert wall.count("qrNbr") == 1 and wall.index("qrNbr") > wall.index("wall_to_hot")
    assert "qr" not in files["0/cold/T"]
    assert radiation.basis(snap) == "+" + radiation.WRITER_VERSION


def test_radiation_with_every_fluid_left_out_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    off = {"radiates": False}
    with pytest.raises(SolveInvalid, match="every fluid region"):
        lit_streams(monkeypatch, hot=off, cold=off)


# ---------------------------------------------------------------- the model to the snapshot


def test_the_snapshot_takes_the_settings_and_the_boundaries(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    energy_on(session, radiation="fvDOM", absorption_coefficient="0.2 [1/m]", wall_emissivity=0.7)
    set_wall(session, "emissivity", 0.25)
    inlet = session.require_project().get("/regions/fluid/boundaries/inlet")
    session.execute("boundary.set", boundary=inlet.id, values={"radiation_temperature": "700 [K]"})
    snap = snapshot(session)
    assert snap.radiation == RadiationCase("fvDOM", absorption=0.2, emissivity=0.7)
    patches = by_name(snap)
    assert patches["wall"].emissivity == 0.25 and patches["inlet"].radiation_temperature == 700.0
    assert patches["outlet"].radiation_temperature is None
    # The relaxation at the hottest temperature set, 700 K, with the settings' 5 mm cell.
    gain = rn.wall_gain(0.25, 700.0, 2 * snap.kappa / 0.005)
    assert patches["wall"].radiation_relaxation == pytest.approx(SAFETY / (1 + gain), rel=1e-2)
    files, _ = case_for(snap)
    assert "constant/radiationProperties" in files


def test_radiation_off_leaves_no_trace_in_the_snapshot(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    energy_on(session)
    before = snapshot(session)
    set_wall(session, "emissivity", 0.25)
    assert asdict(snapshot(session)) == asdict(before)


def test_the_users_relaxation_is_taken_as_it_is(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    energy_on(session, radiation="fvDOM", relax_radiation=0.02)
    assert by_name(snapshot(session))["wall"].radiation_relaxation == 0.02


def test_configure_turns_radiation_off_with_its_engine_or_energy(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    settings = "/solver/settings"

    def model() -> Any:
        return session.require_project().get(settings).params["radiation"]

    energy_on(session, radiation="fvDOM")
    session.execute("solve.configure", values={"energy": False})
    assert model() == "none"
    energy_on(session, radiation="fvDOM")
    session.execute("solve.configure", engine="coupled.simple", values={"energy": True})
    assert model() == "none"
    with pytest.raises(SolveInvalid, match=r"coupled\.simple does not solve radiation"):
        session.execute("solve.configure", values={"radiation": "P1"})
    assert model() == "none"


def test_the_check_says_what_is_wrong_before_there_is_a_mesh(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    energy_on(session, radiation="P1")
    found = [
        f for f in session.execute("solve.check")["findings"] if f["code"] == "solve.radiation"
    ]
    assert len(found) == 1 and "fvDOM" in found[0]["message"]
    energy_on(session, radiation="fvDOM")
    codes = [f["code"] for f in session.execute("solve.check")["findings"]]
    assert "solve.radiation" not in codes


# ---------------------------------------------------------------- the advice


def test_the_advice_compares_radiation_with_convection() -> None:
    hot = radiation_advice.advice(900.0, 300.0, 0.9, driven=False)
    h = 0.9 * rn.STEFAN_BOLTZMANN * 1200.0 * 900000.0
    assert hot["radiation_coefficient"] == pytest.approx(h)
    assert hot["ratio"] == pytest.approx([h / 25.0, h / 2.0])
    assert hot["verdict"] == "matters"
    assert radiation_advice.advice(310.0, 300.0, 0.9, driven=True)["verdict"] == "may_matter"
    assert radiation_advice.advice(310.0, 300.0, 0.05, driven=True)["verdict"] == "small"


def test_the_advice_command_reads_the_set_up(tmp_path: Path) -> None:
    session = set_up(tmp_path)  # water
    assert "liquid" in session.execute("solve.radiation_advice")["suggestion"]
    air = session.execute("material.create", name="air", kind="fluid", template="gas")
    session.execute("region.set", region="/regions/fluid", material=air["id"])
    assert session.execute("solve.radiation_advice")["verdict"] == "unknown"  # one temperature
    set_wall(session, "thermal", "temperature")
    set_wall(session, "temperature", "900 [K]")
    found = session.execute("solve.radiation_advice")
    assert (found["hot"], found["cold"], found["verdict"]) == (900.0, 320.0, "matters")
    assert found["convection_coefficient"] == [25.0, 250.0]  # an inlet drives it


# ---------------------------------------------------------------- the agent


def test_the_agent_loads_the_radiation_library(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "constant").mkdir()
    (tmp_path / "constant" / "fvModels").write_text("radiation { type radiation; }\n", "utf-8")
    for system, suffix in (("nt", ".dll"), ("posix", ".so")):
        monkeypatch.setattr(jobs.os, "name", system)
        libs = jobs._launch_libs("foamRun", tmp_path)
        assert libs[0] == "-libs" and f'"libradiationModels{suffix}"' in libs[1]
        assert f'"libcoupledThermophysicalTransportModels{suffix}"' in libs[1]
        assert jobs._launch_libs("blockMesh", tmp_path) == []
    (tmp_path / "constant" / "fvModels").write_text("rack { type heatSource; }\n", "utf-8")
    assert jobs._launch_libs("foamRun", tmp_path) == []
    (tmp_path / "constant" / "hot").mkdir()
    (tmp_path / "constant" / "hot" / "fvModels").write_text("r { type radiation; }\n", "utf-8")
    assert "libradiationModels" in jobs._launch_libs("foamMultiRun", tmp_path)[1]


def test_the_rays_residuals_fold_into_one() -> None:
    def solve(field: str, value: float) -> str:
        return (
            f"DILUPBiCGStab:  Solving for {field}, Initial residual = {value}, "
            "Final residual = 1e-9, No Iterations 1"
        )

    parser = FoamRunParser()
    lines = ["Time = 1s", solve("ILambda_0_0", 0.1), solve("ILambda_13_0", 0.4)]
    lines += [solve("ILambda_0_0", 0.01), "hot " + solve("ILambda_2_0", 0.2), solve("e", 0.3)]
    parser.feed([*lines, "ExecutionTime = 1 s  ClockTime = 1 s"])
    report = parser.report()
    assert report["last_residuals"] == {"ILambda": 0.4, "hot.ILambda": 0.2, "e": 0.3}
    assert report["labels"]["ILambda"] == "Radiation (max)"


def test_the_flux_is_turned_into_the_fluid() -> None:
    import numpy as np

    found = {derived.RADIATIVE_SOURCE: np.array([5.0, -2.0])}
    derived.radiative_flux(found)
    assert list(found) == ["radiativeHeatFlux"]
    assert found["radiativeHeatFlux"].tolist() == [-5.0, 2.0]
    assert "G" in [field[0] for field in regions.FIELDS]


# ---------------------------------------------------------------- the heat balance


TABLE = """# Selection     : patch(hot)
# Time          \tareaIntegrate(wallHeatFlux)\tareaIntegrate(qr)
1               \t5.0e+01\t-4.0e+01
2               \t8.0e+01\t-6.5e+01
"""


def test_a_walls_heat_is_split_and_an_openings_is_radiation() -> None:
    rows = results_heat.rows_of(TABLE)
    assert rows == [(1.0, 50.0, -40.0), (2.0, 80.0, -65.0)]
    assert results_heat.row_at(rows, None)[0] == 2.0 and results_heat.row_at(rows, 1.2)[0] == 1.0
    wall = results_heat.surface("hot", "", "", rows[-1])
    assert (wall["convective"], wall["radiative"], wall["total"]) == (15.0, 65.0, 80.0)
    inlet = results_heat.surface("in", "", "inlet", (2.0, 0.0, 27.0))
    assert (inlet["radiative"], inlet["convective"], inlet["total"]) == (-27.0, None, None)
    found = results_heat.balance([wall, inlet], 52.5)
    assert found["given"] == 53.0 and found["imbalance"] == pytest.approx(0.5 / 80.0)
    assert results_heat.balance([wall], None)["imbalance"] is None


def test_a_heat_source_and_the_radiation_share_one_file() -> None:
    """Both are entries of `constant/fvModels` (ADR-0057, ADR-0058): neither replaces the other."""
    case = RadiationCase(model="P1", absorption=1.0)
    chip = ZoneCase("chip", "heat_source", power=5.0)
    text = case_for(duct(case, zones=(chip,)))[0]["constant/fvModels"]
    assert "zone_chip" in text and "type            heatSource;" in text
    assert "type            radiation;" in text
    assert "radiation;" not in case_for(duct(None, zones=(chip,)))[0]["constant/fvModels"]


def test_the_free_surface_engine_refuses_a_zone_by_name() -> None:
    from stokes.physics.zones.support import refusal

    why = refusal("porous_zone", "of14.incompressibleVoF", energy=False)
    assert why is not None and why.startswith("The free-surface engine has no porous zone")
