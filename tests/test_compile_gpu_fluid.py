"""The gpu.fluid engine (ADR-0062 M4): the fluid writer's closed Boussinesq case for gpuFluidFoam,
with the schemes and correctors that program reads, and a refusal by name for everything outside
its support matrix. The case is checked against what the program's start-up refuses; one such
case was run against foamRun by hand (ADR-0062, the M4 addendum)."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from stokes.compile.errors import CompileUnsupported
from stokes.compile.of14 import gpu_fluid
from stokes.compile.snapshot import InitialFields, MonitorSpec, PatchCondition, SolveSnapshot
from stokes.engines.catalogue import GPU_FLUID_KINDS, engine, solves_energy
from stokes.run.executors import case_for, executor_for


def cavity(**changes: Any) -> SolveSnapshot:
    """A closed air cavity with a warm and a cool wall: natural convection."""
    snap = SolveSnapshot(
        settings_id="n_cavity",
        engine=gpu_fluid.ENGINE,
        turbulence="laminar",
        iterations=500,
        write_interval=50,
        residual_target=1e-4,
        nu=1.8e-5 / 1.2,
        rho=1.2,
        patches=(
            PatchCondition("hot", "wall", "wall", thermal="fixedValue", temperature=310.0),
            PatchCondition("cold", "wall", "wall", thermal="fixedValue", temperature=290.0),
            PatchCondition("sides", "patch", "wall", thermal="zeroGradient"),
        ),
        energy=True,
        mu=1.8e-5,
        cp=1005.0,
        kappa=0.026,
        T_ref=300.0,
        gravity=(0.0, -9.81, 0.0),
        density_model="boussinesq",
        thermal_expansion=1 / 300.0,
        transient=True,
        delta_t=0.01,
        end_time=10.0,
    )
    return dataclasses.replace(snap, **changes)


def with_patch(patch: PatchCondition) -> SolveSnapshot:
    base = cavity()
    return dataclasses.replace(base, patches=(*base.patches[:2], patch))


def test_it_runs_gpu_fluid_foam_on_the_fluid_solvers_case() -> None:
    files, steps = case_for(cavity())
    (solve,) = steps
    assert solve["argv"] == ["gpuFluidFoam"] and solve["parse"] == "foamRun"
    assert "ranks" not in solve and solve["parse_params"] == {"end_time": 10.0}
    assert "solver          fluid;" in files["system/controlDict"]
    assert executor_for(gpu_fluid.ENGINE) is executor_for("of14.fluid")


def test_the_schemes_are_the_ones_the_program_reads() -> None:
    schemes = case_for(cavity())[0]["system/fvSchemes"]
    assert "div(phi,U)      Gauss linearUpwind grad(U);" in schemes
    assert "div(phi,e)      Gauss upwind;" in schemes
    assert "div(phi,K)      Gauss linear;" in schemes
    assert "div(phi,(p|rho)) Gauss linear;" in schemes
    assert "linearUpwind grad(e)" not in schemes and "bounded" not in schemes
    assert "cellLimited" not in schemes and "Euler" in schemes
    # the CPU engine's own case keeps its second-order schemes
    own = case_for(cavity(engine="of14.fluid"))[0]["system/fvSchemes"]
    assert "linearUpwind grad(U)" in own and "div(phi,(p|rho)) Gauss upwind;" in own


def test_an_adaptive_step_and_a_slip_wall_are_written_as_foamrun_reads_them() -> None:
    """gpuFluidFoam reads foamRun's adjustTimeStep and maxCo, and a slip wall (its README)."""
    snap = cavity(max_courant=0.8)
    snap = dataclasses.replace(
        snap,
        patches=(
            *snap.patches,
            PatchCondition("lid", "wall", "slip_wall", thermal="zeroGradient"),
        ),
    )
    files = case_for(snap)[0]
    control = files["system/controlDict"]
    assert "adjustTimeStep  yes;" in control and "maxCo           0.8;" in control
    assert "slip" in files["0/U"]
    assert "fixedFluxPressure" in files["0/p_rgh"]


def test_one_outer_corrector_and_no_relaxation() -> None:
    solution = case_for(cavity())[0]["system/fvSolution"]
    assert "nOuterCorrectors 1;" in solution and "nCorrectors     2;" in solution
    assert "momentumPredictor yes;" in solution
    assert "relaxationFactors" not in solution and "residualControl" not in solution
    assert "consistent" not in solution and "hydrostaticInitialisation" not in solution
    # a closed volume: the pressure level is pinned
    assert "pRefCell        0;" in solution
    assert "nOuterCorrectors 2;" in case_for(cavity(engine="of14.fluid"))[0]["system/fvSolution"]


def test_the_thermo_is_boussinesq_internal_energy() -> None:
    thermo = case_for(cavity())[0]["constant/physicalProperties"]
    for word in ("heRhoThermo", "pureMixture", "eConst", "Boussinesq", "sensibleInternalEnergy"):
        assert word in thermo
    assert "kappa" not in thermo and "Pr " in thermo


def test_no_constraints_file_and_no_models_file() -> None:
    """gpuFluidFoam refuses `fvConstraints` and `fvModels` with entries."""
    files = case_for(cavity())[0]
    assert "system/fvConstraints" not in files and "constant/fvModels" not in files
    assert "system/fvConstraints" in case_for(cavity(engine="of14.fluid"))[0]


def test_the_pressure_solver_is_always_said() -> None:
    """gpuAMG by default, as the program's own transient default; `gpu` asks for AmgX."""
    plain = case_for(cavity())[0]["system/fvSolution"]
    assert plain.count("gpuAMG          yes;") == 2 and "AmgX" not in plain and "GAMG" in plain
    assert case_for(cavity(pressure_solver="gpu_amg"))[0]["system/fvSolution"] == plain
    amgx = case_for(cavity(pressure_solver="gpu"))[0]["system/fvSolution"]
    assert amgx.count("gpuAMG          no;") == 2 and "gpuAMG          yes;" not in amgx


def test_the_walls_are_the_conditions_it_reads() -> None:
    files = case_for(cavity())[0]
    assert files["0/U"].count("noSlip") == 3
    assert files["0/p_rgh"].count("fixedFluxPressure") == 3
    assert files["0/T"].count("fixedValue") == 2 and "zeroGradient" in files["0/T"]


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"transient": False}, "transient runs only"),
        ({"cores": 4}, "one process"),
        ({"density_model": "constant"}, "rhoConst"),
        ({"density_model": "ideal_gas", "gravity": (0.0, 0.0, 0.0)}, "hePsiThermo"),
        ({"turbulence": "kEpsilon"}, "laminar flow only"),
        ({"average": True}, "time average"),
        ({"non_orthogonal": True}, "non-orthogonality"),
        ({"initial": InitialFields(potential=True)}, "potential flow"),
    ],
)
def test_what_it_does_not_implement_is_refused(change: dict[str, Any], words: str) -> None:
    with pytest.raises(CompileUnsupported, match=words) as caught:
        case_for(cavity(**change))
    assert str(caught.value).startswith("gpuFluidFoam ")
    assert caught.value.details["engine"] == "gpu.fluid"


@pytest.mark.parametrize(
    ("patch", "words"),
    [
        (
            PatchCondition(
                "in",
                "patch",
                "velocity_inlet",
                velocity=(1.0, 0.0, 0.0),
                thermal="fixedValue",
                temperature=300.0,
            ),
            "closed volume",
        ),
        (
            PatchCondition(
                "out",
                "patch",
                "pressure_outlet",
                pressure=0.0,
                thermal="inletOutlet",
                temperature=300.0,
                centroid=(0.0, 0.0, 0.0),
            ),
            "closed volume",
        ),
        (PatchCondition("mid", "symmetry", "symmetry"), "closed volume"),
        (PatchCondition("lid", "wall", "wall", thermal="heatFlux", heat_flux=50.0), "heatFlux"),
        (
            PatchCondition(
                "lid",
                "wall",
                "wall",
                thermal="convection",
                heat_transfer_coefficient=5.0,
                ambient_temperature=290.0,
            ),
            "convection",
        ),
        (
            PatchCondition(
                "lid",
                "wall",
                "wall",
                thermal="zeroGradient",
                wall_velocity=(1.0, 0.0, 0.0),
            ),
            "moving wall",
        ),
        (PatchCondition("lid", "cyclic", "wall", thermal="zeroGradient"), "cyclic"),
    ],
)
def test_a_boundary_outside_its_matrix_is_refused_by_name(
    patch: PatchCondition, words: str
) -> None:
    with pytest.raises(CompileUnsupported, match=words) as caught:
        case_for(with_patch(patch))
    assert patch.name in str(caught.value)


def test_monitors_are_read_after_the_run_and_cannot_stop_it() -> None:
    probe = MonitorSpec(name="t_mid", kind="point", field="T", position=(0.0, 0.0, 0.0))
    files, steps = case_for(cavity(user_monitors=(probe,)))
    assert "mon_t_mid" not in files["system/controlDict"]
    assert "system/user_monitors" in files
    assert [step["name"] for step in steps] == ["solve", "user_monitors"]
    force = MonitorSpec(name="drag", kind="force", patches=("hot",))
    with pytest.raises(CompileUnsupported, match="force"):
        case_for(cavity(user_monitors=(force,)))


def test_the_agent_takes_the_case_and_reads_it_as_the_thermal_engines() -> None:
    from stokes_agent.extract import ENERGY_ENGINE, engine_of_steps, units_for
    from stokes_agent.flags import ALLOWED_FLAGS
    from stokes_agent.jobs import ALLOWED_UTILITIES
    from stokes_agent.lint import lint_text

    files, steps = case_for(cavity())
    for name, text in files.items():
        assert not lint_text(name, text), name
    assert "gpuFluidFoam" in ALLOWED_UTILITIES and ALLOWED_FLAGS["gpuFluidFoam"] == {}
    assert engine_of_steps(steps) == ENERGY_ENGINE
    assert units_for(engine_of_steps(steps))["T"] == "K"


def test_the_catalogue_offers_what_the_writer_takes() -> None:
    spec = engine("gpu.fluid")
    assert spec.built and spec.turbulence == gpu_fluid.TURBULENCE == ("laminar",)
    assert spec.kinds == GPU_FLUID_KINDS == gpu_fluid.KINDS
    assert "experimental" in spec.label and "one small case only" in spec.why
    assert solves_energy("gpu.fluid")
