"""The flow conditions of ADR-0022's 2026-12-15 addendum, from the model to the case files: walls
that move, turn or are rough, developed and swirling inlets, pressure inlets, outlets that take a
given flow, and the fields a solve starts from. What OpenFOAM makes of the files is
``tests/engine/test_flow_conditions_engine.py``.

Synthetic cubes (10 mm, water), no OpenFOAM and no OCP. ``STOKES_UPDATE_GOLDEN=1`` writes the
goldens after a review of the diff.
"""

from __future__ import annotations

import dataclasses
import math
import os
import re
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.snapshot import InitialFields, PatchCondition, SolveSnapshot
from stokes.run.errors import SolveInvalid
from stokes.run.executors import case_for
from stokes.run.flow_conditions import with_automatic_start
from stokes.run.snapshot import solve_basis
from stokes.run.start_from import without_start
from tests.test_compile_of14 import duct
from tests.test_compile_of14_fluid import elbow
from tests.test_solve_snapshot_energy import BOUNDARIES, MESH, energy_on, set_up, snapshot

GOLDEN = Path(__file__).parent / "golden" / "compile" / "of14" / "flow_conditions"
AREA = 1e-4
"""The cube's face, m²."""


def set_bc(session: Session, name: str, kind: str | None = None, **values: Any) -> None:
    session.execute("boundary.set", boundary=f"{BOUNDARIES}/{name}", kind=kind, values=values)


def configure(session: Session, **values: Any) -> None:
    session.execute("solve.configure", values=values)


def codes(session: Session) -> dict[str, str]:
    found = session.execute("setup.check")["findings"]
    return {one["code"]: one["severity"] for one in found}


# ---------------------------------------------------------------- walls


def test_a_moving_wall_carries_its_velocity_and_a_plain_one_nothing(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    plain = snapshot(session)
    assert plain.patch("wall") == PatchCondition("wall", "wall", "wall")
    before = solve_basis(plain, "m", "j", "e")
    set_bc(session, "wall", shear="moving", velocity_x="0.1 [m/s]")
    moving = snapshot(session)
    assert moving.patch("wall").wall_velocity == (0.1, 0.0, 0.0)
    assert solve_basis(moving, "m", "j", "e") != before
    files, _ = case_for(moving)
    assert "translatingWallVelocity" in files["0/U"] and "constant (0.1 0.0 0.0)" in files["0/U"]


def test_a_moving_wall_without_a_velocity_is_refused_and_reported(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    set_bc(session, "wall", shear="moving")
    with pytest.raises(SolveInvalid, match="moving wall 'wall' has no velocity"):
        snapshot(session)
    assert codes(session)["setup.value_invalid"] == "error"


def test_a_rotating_wall_takes_rpm_and_writes_rad_per_second(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    set_bc(
        session,
        "wall",
        shear="rotating",
        rotation_speed="60 [rpm]",
        rotation_axis=[0, 1, 0],
        rotation_origin=[0.005, 0, 0.005],
    )
    snap = snapshot(session)
    wall = snap.patch("wall")
    assert wall.rotation_speed == pytest.approx(2 * math.pi)
    assert (wall.rotation_axis, wall.rotation_origin) == ((0, 1, 0), (0.005, 0, 0.005))
    text = case_for(snap)[0]["0/U"]
    assert "rotatingWallVelocity" in text and "[rad/s]" in text


def test_a_moving_wall_needs_no_openings(tmp_path: Path) -> None:
    """A shaft in a closed housing: no inlet, no outlet, the pressure pinned at one cell."""
    session = set_up(tmp_path)
    set_bc(session, "wall", shear="moving", velocity_x="0.1 [m/s]")
    for name in ("inlet", "outlet"):
        set_bc(session, name, "wall")
    assert not {"setup.no_inlet", "setup.no_outlet", "setup.no_pressure"} & set(codes(session))
    files, _ = case_for(snapshot(session))
    assert "pRefCell" in files["system/fvSolution"]
    assert "pRefCell" not in case_for(duct())[0]["system/fvSolution"]
    set_bc(session, "wall", shear="no_slip")
    assert {"setup.no_inlet", "setup.no_outlet"} <= set(codes(session))


def test_roughness_goes_with_a_wall_function_model_only(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    set_bc(session, "wall", roughness_height="50 [um]")
    assert snapshot(session).patch("wall").roughness_height is None  # laminar: not in use
    configure(session, turbulence="kEpsilon")
    snap = snapshot(session)
    assert snap.patch("wall").roughness_height == pytest.approx(5e-5)
    nut = case_for(snap)[0]["0/nut"]
    assert "nutkRoughWallFunction" in nut and "Ks" in nut and "Cs" in nut
    assert "setup.roughness_model" not in codes(session)
    configure(session, turbulence="kOmegaSST")
    assert codes(session)["setup.roughness_model"] == "warning"
    configure(session, turbulence="SpalartAllmaras")
    with pytest.raises(CompileUnsupported, match=r"SpalartAllmaras .* no rough wall function"):
        case_for(snapshot(session))


def test_a_convection_wall_is_written_for_openfoam_and_refused_elsewhere(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    set_bc(
        session,
        "wall",
        thermal="convection",
        heat_transfer_coefficient="25 [W/(m**2*K)]",
        ambient_temperature="20 [degC]",
    )
    energy_on(session)
    text = case_for(snapshot(session))[0]["0/T"]
    wall = text.split("wall", 1)[1].split("}", 1)[0]
    assert "externalTemperature" in wall and "uniform 25.0" in wall and "constant 293.15" in wall
    session.execute("solve.configure", engine="coupled.simple", values={"energy": True})
    assert codes(session)["setup.condition_unsupported"] == "error"
    with pytest.raises(CompileUnsupported, match=r"coupledSimpleFoam .* a wall with convection"):
        case_for(snapshot(session))


# ---------------------------------------------------------------- inlets


@pytest.mark.parametrize(
    ("turbulence", "shape"), [("laminar", "laminarBL"), ("kOmegaSST", "turbulentBL")]
)
def test_a_developed_inlet_keeps_its_mean_speed(
    turbulence: str, shape: str, tmp_path: Path
) -> None:
    session = set_up(tmp_path)
    set_bc(session, "inlet", inlet_profile="developed")
    configure(session, turbulence=turbulence)
    text = case_for(snapshot(session))[0]["0/U"]
    assert "flowRateInletVelocity" in text and "constant 2.0" in text
    assert "meanVelocity" in text and shape in text


def test_a_developed_profile_is_for_an_inlet_normal_to_its_faces(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    set_bc(session, "inlet", inlet_profile="developed")
    set_bc(session, "inlet", direction="components", velocity_x="2 [m/s]")
    assert snapshot(session).patch("inlet").inlet_profile is None


def test_a_mass_flow_inlet_gives_turbulence_its_mean_speed(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    set_bc(session, "inlet", "mass_flow_inlet", mass_flow="0.1 [kg/s]")
    configure(session, turbulence="kOmegaSST")
    snap = snapshot(session)
    speed = 0.1 / (snap.rho * AREA)
    assert snap.patch("inlet").reference_speed == pytest.approx(speed, rel=1e-4)
    k = case_for(snap)[0]["0/k"].split("inlet", 1)[1].split("uniform", 1)[1].split(";", 1)[0]
    assert float(k) == pytest.approx(1.5 * (0.05 * speed) ** 2, rel=1e-3)
    assert snap.monitor_patches == ("inlet", "outlet")


def test_a_swirl_turns_a_flow_rate_inlet(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    set_bc(session, "inlet", "volume_flow_inlet", volume_flow="0.2 [L/s]", swirl_speed="300 [rpm]")
    text = case_for(snapshot(session))[0]["0/U"]
    assert "swirlFlowRateInletVelocity" in text and "volumetricFlowRate" in text
    set_bc(session, "inlet", inlet_profile="developed")
    assert codes(session)["setup.value_invalid"] == "error"
    with pytest.raises(CompileUnsupported, match="both a developed profile and a swirl"):
        case_for(snapshot(session))


def test_a_volume_flow_varies_in_time(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    set_bc(session, "inlet", "volume_flow_inlet", volume_flow="0.2 [L/s]")
    rows = [["0 [s]", "0.1 [L/s]"], ["1 [s]", "0.5 [L/s]"]]
    session.execute(
        "boundary.set_profile",
        boundary=f"{BOUNDARIES}/inlet",
        parameter="volume_flow",
        profile={"form": "table", "rows": rows},
    )
    steady = snapshot(session).patch("inlet")
    assert steady.volume_flow == pytest.approx(3e-4) and steady.volume_flow_profile is None
    assert steady.velocity is not None
    assert math.hypot(*steady.velocity) == pytest.approx(3.0, rel=1e-4)
    configure(session, transient=True, delta_t="1 [ms]", end_time="1 [s]")
    moving = snapshot(session)
    assert moving.patch("inlet").volume_flow_profile is not None
    text = case_for(moving)[0]["0/U"].split("volumetricFlowRate", 1)[1]
    assert "table" in text and "(1.0 0.0005)" in text


def test_a_pressure_inlet_is_a_total_pressure_started_from_bernoulli(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    set_bc(session, "inlet", "pressure_inlet", total_pressure="500 [Pa]")
    set_bc(session, "outlet", pressure="100 [Pa]")
    snap = snapshot(session)
    inlet = snap.patch("inlet")
    speed = math.sqrt(2 * 400 / snap.rho)
    assert inlet.reference_speed == pytest.approx(speed)
    assert inlet.velocity == pytest.approx((speed / 2, 0.0, 0.0), abs=1e-9)
    files = case_for(snap)[0]
    assert "totalPressure" in files["0/p"]
    assert f"uniform {500 / snap.rho}" in files["0/p"]  # p/rho in the incompressible solver
    energy_on(session)
    files = case_for(snapshot(session))[0]
    assert "totalPressure" in files["0/p_rgh"] and "uniform 500.0" in files["0/p_rgh"]
    assert "consistent" in files["system/fvSolution"]  # SIMPLEC, without which it diverged


# ---------------------------------------------------------------- outlets


def _two_outlets(tmp_path: Path, **values: Any) -> Session:
    """The cube with its wall on four faces split: the top becomes a mass-flow outlet."""
    session = set_up(tmp_path)
    body = session.require_project().find("/geometry/parts/a") or next(
        n for n in session.require_project().nodes() if n.type == "part"
    )
    session.execute(
        "boundary.set",
        boundary=f"{BOUNDARIES}/wall",
        members=[{"part": body.id, "faces": [2, 3, 4]}],
    )
    session.execute(
        "boundary.assign",
        target=[{"part": body.id, "faces": [5]}],
        kind="mass_flow_outlet",
        region="fluid",
        name="top",
        values=values,
    )
    return session


MESH_TOP = {**MESH, "patch_types": {**MESH["patch_types"], "top": "patch"}}


def _snap(session: Session) -> SolveSnapshot:
    from stokes.run.snapshot import build_solve_snapshot

    settings = session.require_project().find("/solver/settings")
    if settings is None:
        session.execute("solve.configure")
        settings = session.require_project().get("/solver/settings")
    return build_solve_snapshot(session, settings, MESH_TOP)


def test_an_outlet_takes_a_mass_flow_or_a_fraction(tmp_path: Path) -> None:
    session = _two_outlets(tmp_path, mass_flow="0.05 [kg/s]")
    snap = _snap(session)
    assert snap.patch("top").mass_flow == pytest.approx(0.05)
    text = case_for(snap)[0]["0/U"]
    assert "flowRateOutletVelocity" in text and "rhoOutlet" in text
    set_bc(session, "top", outlet_flow="fraction", flow_fraction=0.25)
    snap = _snap(session)
    assert snap.patch("top").mass_flow == pytest.approx(0.25 * snap.rho * 2.0 * AREA, rel=1e-4)
    assert "top" in snap.monitor_patches


def test_a_fraction_needs_a_known_inflow(tmp_path: Path) -> None:
    session = _two_outlets(tmp_path, outlet_flow="fraction", flow_fraction=0.25)
    set_bc(session, "inlet", "pressure_inlet", total_pressure="100 [Pa]")
    with pytest.raises(SolveInvalid, match="inflow through inlet is a result") as caught:
        _snap(session)
    assert caught.value.code == "solve.outlet_fraction"


def test_a_given_outflow_needs_a_pressure_opening(tmp_path: Path) -> None:
    session = _two_outlets(tmp_path, mass_flow="0.05 [kg/s]")
    set_bc(session, "outlet", "wall")
    assert codes(session)["setup.no_pressure"] == "error"
    with pytest.raises(CompileInvalid, match="another opening must fix the pressure"):
        case_for(_snap(session))


# ---------------------------------------------------------------- what the solve starts from


def test_a_start_at_rest_is_the_case_it_always_was(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    configure(session, initial_fields="rest", start_velocity_x="3 [m/s]")
    assert snapshot(session).initial is None


def test_an_automatic_start_is_potential_flow_where_that_was_measured(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    assert snapshot(session).initial == InitialFields(potential=True)
    configure(session, transient=True)
    assert snapshot(session).initial is None  # a run in time starts from what is asked: rest
    configure(session, transient=False)
    energy_on(session)
    assert snapshot(session).initial is None  # the energy solver reads another flux
    given = snapshot(session)
    plain = dataclasses.replace(given, engine="of14.incompressibleFluid")
    assert with_automatic_start(plain, {}).initial == InitialFields(potential=True)
    assert with_automatic_start(plain, {"initial_fields": "rest"}).initial is None
    pressed = tuple(
        dataclasses.replace(p, kind="pressure_inlet") if p.kind == "velocity_inlet" else p
        for p in plain.patches
    )
    assert with_automatic_start(dataclasses.replace(plain, patches=pressed), {}).initial is None


def _heated_box() -> SolveSnapshot:
    """A closed box with a hot and a cold wall."""
    return dataclasses.replace(
        duct(),
        engine="of14.fluid",
        energy=True,
        density_model="boussinesq",
        thermal_expansion=3e-3,
        gravity=(0.0, -9.81, 0.0),
        rho=1.0,
        nu=2e-5,
        mu=2e-5,
        cp=1005.0,
        kappa=0.028,
        T_ref=300.0,
        turbulence="laminar",
        monitor_patches=(),
        patches=(
            PatchCondition("hot", "wall", kind="wall", thermal="fixedValue", temperature=310.0),
            PatchCondition("cold", "wall", kind="wall", thermal="fixedValue", temperature=290.0),
        ),
    )


def test_natural_convection_in_a_box_starts_from_a_thicker_fluid() -> None:
    box = _heated_box()
    snap = with_automatic_start(box, {})
    assert snap.initial == InitialFields(start_up=True)
    files, steps = case_for(dataclasses.replace(snap, cores=2))
    assert [s["name"] for s in steps][:5] == [
        "thickFluid",
        "startUp",
        "startFields",
        "decomposePar",
        "solve",
    ]
    real, thick = (files[f"constant/physicalProperties{end}"] for end in ("", ".startUp"))

    def value(text: str, key: str) -> float:
        found = re.search(rf"\b{key}\s+([\d.e+-]+);", text)
        assert found is not None
        return float(found.group(1))

    assert value(thick, "mu") == pytest.approx(100 * value(real, "mu"))
    assert value(thick, "Pr") == pytest.approx(value(real, "Pr"))
    assert re.search(r"endTime\s+50;", files["system/controlDict.startUp"])
    assert re.search(r"\bU\s+0\.3;", files["system/fvSolution"])
    # At rest it is the same case without them; open, driven or in time it needs no such start.
    assert not any("startUp" in name for name in case_for(box)[0])
    opened = (
        *box.patches,
        PatchCondition("top", "patch", kind="pressure_outlet", temperature=300.0),
    )
    for other in (
        dataclasses.replace(box, patches=opened),
        dataclasses.replace(box, gravity=(0.0, 0.0, 0.0)),
        dataclasses.replace(box, transient=True),
    ):
        assert with_automatic_start(other, {}).initial is None
    assert without_start(snap).initial == InitialFields()


def test_a_start_from_the_inlets(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    set_bc(session, "outlet", pressure="50 [Pa]")
    energy_on(session)
    configure(session, initial_fields="inlets")
    start = snapshot(session).initial
    assert start is not None
    assert start.velocity == pytest.approx((2.0, 0.0, 0.0), abs=1e-9)
    assert start.pressure == pytest.approx(50.0) and start.temperature == pytest.approx(320.0)
    files = case_for(snapshot(session))[0]
    assert "internalField   uniform (2.0 0.0 0.0);" in files["0/U"]
    assert "internalField   uniform 50.0;" in files["0/p_rgh"]
    assert "internalField   uniform 320.0;" in files["0/T"]


def test_a_start_from_values_and_a_region_s_own_temperature(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    energy_on(session)
    configure(
        session,
        initial_fields="values",
        start_velocity_z="-1 [m/s]",
        start_pressure="1 [kPa]",
        initial_temperature="350 [K]",
    )
    start = snapshot(session).initial
    assert start == InitialFields((0.0, 0.0, -1.0), 1000.0, 350.0)
    session.execute(
        "parameter.set", node="/regions/fluid", name="start_temperature", value="60 [degC]"
    )
    warm = snapshot(session).initial
    assert warm is not None and warm.temperature == pytest.approx(333.15)


def test_the_potential_start_runs_first_and_only_where_it_can(tmp_path: Path) -> None:
    session = set_up(tmp_path)
    configure(session, initial_fields="potential", cores=2)
    files, steps = case_for(snapshot(session))
    assert [s["name"] for s in steps][:2] == ["potentialFlow", "decomposePar"]
    assert steps[0]["argv"] == ["potentialFoam", "-initialiseUBCs"]
    assert "potentialFlow" in files["system/fvSolution"] and "Phi" in files["system/fvSolution"]
    energy_on(session)
    with pytest.raises(CompileUnsupported, match="does not start from potential flow"):
        case_for(snapshot(session))


# ---------------------------------------------------------------- the solvers that cannot


@pytest.mark.parametrize("engine", ["gpu.simple", "coupled.simple", "coupled.gpu", "of14.adjoint"])
@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"wall_velocity": (1.0, 0.0, 0.0)}, "a moving wall"),
        ({"rotation_speed": 1.0}, "a rotating wall"),
        ({"roughness_height": 1e-4}, "a rough wall"),
    ],
)
def test_the_other_solvers_refuse_by_name(engine: str, change: dict[str, Any], words: str) -> None:
    base = duct()
    walls = dataclasses.replace(base.patches[-1], **change)
    snap = dataclasses.replace(base, engine=engine, patches=(*base.patches[:-1], walls))
    with pytest.raises(CompileUnsupported, match=f"no condition for {words} \\('walls'\\)"):
        case_for(snap)


def test_the_other_solvers_refuse_a_potential_start() -> None:
    snap = dataclasses.replace(duct(), engine="gpu.simple", initial=InitialFields(potential=True))
    with pytest.raises(CompileUnsupported, match="does not start from potential flow"):
        case_for(snap)


# ---------------------------------------------------------------- the goldens


def _every_condition(base: SolveSnapshot, *, energy: bool) -> SolveSnapshot:
    """One case with each condition once: not a flow to solve, a text to review."""
    hot = {"thermal": "inletOutlet", "temperature": 320.0} if energy else {}
    flux = {"thermal": "zeroGradient"} if energy else {}
    still = {
        "thermal": "convection",
        "heat_transfer_coefficient": 25.0,
        "ambient_temperature": 293.15,
    }
    group = {"turbulence_mode": "intensity_ratio", "intensity": 0.05, "viscosity_ratio": 10.0}
    inflow = {"thermal": "fixedValue", "temperature": 320.0} if energy else {}
    patches = (
        PatchCondition(
            "duct_in",
            "patch",
            "velocity_inlet",
            velocity=(2.0, 0.0, 0.0),
            inlet_profile="turbulent",
            **group,
            **inflow,
        ),
        PatchCondition(
            "swirl_in",
            "patch",
            "mass_flow_inlet",
            mass_flow=0.2,
            swirl=30.0,
            reference_speed=1.5,
            **group,
            **inflow,
        ),
        PatchCondition(
            "tank",
            "patch",
            "pressure_inlet",
            total_pressure=500.0,
            velocity=(0.5, 0.0, 0.0),
            reference_speed=1.0,
            centroid=(0.0, 0.1, 0.0),
            **group,
            **hot,
        ),
        PatchCondition("bleed", "patch", "mass_flow_outlet", mass_flow=0.05, **flux),
        PatchCondition(
            "outlet", "patch", "pressure_outlet", pressure=0.0, centroid=(1.0, 0.0, 0.0), **hot
        ),
        PatchCondition("belt", "wall", "wall", wall_velocity=(1.0, 0.0, 0.0), **flux),
        PatchCondition(
            "shaft",
            "wall",
            "wall",
            rotation_speed=100.0,
            rotation_axis=(0.0, 0.0, 1.0),
            rotation_origin=(0.5, 0.0, 0.0),
            **flux,
        ),
        PatchCondition(
            "rough",
            "wall",
            "wall",
            roughness_height=1e-4,
            roughness_constant=0.5,
            **(still if energy else {}),
        ),
    )
    return dataclasses.replace(
        base,
        turbulence="kEpsilon",
        patches=patches,
        monitor_patches=("duct_in", "outlet"),
        initial=InitialFields((1.0, 0.0, 0.0), 10.0, 310.0 if energy else None),
    )


@pytest.mark.parametrize(
    ("case", "name"),
    [
        *(("incompressible", n) for n in ("0/U", "0/p", "0/k", "0/nut")),
        *(("fluid", n) for n in ("0/U", "0/p_rgh", "0/ph_rgh", "0/T", "system/fvSolution")),
    ],
)
def test_the_goldens(case: str, name: str) -> None:
    snap = _every_condition(duct() if case == "incompressible" else elbow(), energy=case == "fluid")
    text = case_for(snap)[0][name]
    path = GOLDEN / case / name
    if os.environ.get("STOKES_UPDATE_GOLDEN") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, newline="\n")
    assert text == path.read_text(), f"{case}/{name} changed; review the diff before updating it"
