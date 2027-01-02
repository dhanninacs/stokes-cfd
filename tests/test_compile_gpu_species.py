"""The gpu.species engine (ADR-0062 M4b): the species engine's inert ideal-gas case for
gpuSpeciesFoam, with the corrector count and pressure solver that program reads, and a refusal by
name for everything outside its support matrix. One such case was run against foamRun by hand
(ADR-0062, the M4b addendum): the program refused the CPU engine's `fvConstraints` and its second
outer corrector, and nothing else."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.of14 import gpu_species
from stokes.compile.of14 import species as species_writer
from stokes.compile.snapshot import (
    InitialFields,
    MonitorSpec,
    PatchCondition,
    SolveSnapshot,
    SpeciesCase,
    TimeProfile,
)
from stokes.engines.catalogue import GPU_SPECIES_KINDS, engine, solves_energy, solves_species
from stokes.run.executors import case_for, executor_for

SPECIES = ("H2", "O2", "N2")
AIR = (("O2", 0.233), ("N2", 0.767))
FUEL = (("H2", 0.05), ("N2", 0.95))
_CASE_FIELDS = {f.name for f in dataclasses.fields(SpeciesCase)}


def mixing(**changes: Any) -> SolveSnapshot:
    """A 2D channel: a lean hydrogen stream enters air at rest, between warm walls. Inert."""
    case = SpeciesCase(
        mechanism="h2o2",
        species=SPECIES,
        molar_masses=(0.002016, 0.031998, 0.028014),
        chemkin="ELEMENTS\nH O N\nEND\n",
        thermo="THERMO ALL\n",
        transport='"H2"\n{\n}\n',
        digest="0" * 64,
        inert="N2",
        reactions=False,
        combustion_model="laminar",
        initial=AIR,
        initial_temperature=300.0,
        temperature_range=(250.0, 3500.0),
    )
    case = dataclasses.replace(case, **{k: v for k, v in changes.items() if k in _CASE_FIELDS})
    snap = SolveSnapshot(
        settings_id="mixing",
        engine=gpu_species.ENGINE,
        turbulence="laminar",
        iterations=100,
        write_interval=1,
        residual_target=1e-4,
        nu=1.5e-5,
        rho=1.16,
        patches=(
            PatchCondition(
                "fuel",
                "patch",
                "velocity_inlet",
                velocity=(0.5, 0.0, 0.0),
                thermal="fixedValue",
                temperature=320.0,
                composition=FUEL,
            ),
            PatchCondition(
                "outlet",
                "patch",
                "pressure_outlet",
                pressure=0.0,
                thermal="inletOutlet",
                temperature=300.0,
                composition=AIR,
            ),
            PatchCondition("walls", "wall", "wall", thermal="fixedValue", temperature=350.0),
            PatchCondition("frontAndBack", "empty", "empty"),
        ),
        energy=True,
        mu=1.8e-5,
        cp=1005.0,
        kappa=0.026,
        T_ref=300.0,
        density_model="ideal_gas",
        molar_mass=0.02897,
        transient=True,
        delta_t=2e-4,
        end_time=0.04,
        orthogonal=True,
        species=case,
    )
    return dataclasses.replace(snap, **{k: v for k, v in changes.items() if k not in _CASE_FIELDS})


def with_patch(patch: PatchCondition) -> SolveSnapshot:
    base = mixing()
    return dataclasses.replace(base, patches=(*base.patches[:3], patch))


def test_it_runs_gpu_species_foam_after_the_mechanism_step() -> None:
    files, steps = case_for(mixing())
    mechanism, solve = steps
    assert mechanism["argv"] == ["chemkinToFoam", *species_writer.CHEMKIN_ARGV]
    assert solve["argv"] == ["gpuSpeciesFoam"] and solve["parse"] == "foamRun"
    assert solve["parse_params"]["species"] == list(SPECIES)
    assert "ranks" not in solve
    assert "solver          multicomponentFluid;" in files["system/controlDict"]
    assert executor_for(gpu_species.ENGINE) is executor_for(species_writer.ENGINE)


def test_the_case_differs_from_the_cpu_engine_s_only_where_the_program_refuses() -> None:
    """The run-through's diff: no `fvConstraints`, one outer corrector, `gpuAMG` in `p`."""
    gpu = case_for(mixing())[0]
    cpu = case_for(mixing(engine=species_writer.ENGINE))[0]
    assert set(cpu) - set(gpu) == {"system/fvConstraints"} and set(gpu) <= set(cpu)
    different = {name for name in gpu if gpu[name] != cpu[name]}
    assert different == {"system/fvSolution"}
    solution = gpu["system/fvSolution"]
    assert "nOuterCorrectors 1;" in solution and "nCorrectors     2;" in solution
    assert "nOuterCorrectors 2;" in cpu["system/fvSolution"]
    assert "relaxationFactors" not in solution
    # the mixture is the CPU engine's: the program's ideal-gas path
    thermo = gpu["constant/physicalProperties"]
    for word in ("hePsiThermo", "multicomponentMixture", "sutherland", "janaf", "perfectGas"):
        assert word in thermo
    assert "reactionModel   none;" in gpu["constant/reactionProperties"]
    assert "div(phi,Yi_h)   Gauss limitedLinear 1;" in gpu["system/fvSchemes"]


def test_the_pressure_solver_is_always_said() -> None:
    plain = case_for(mixing())[0]["system/fvSolution"]
    assert plain.count("gpuAMG          yes;") == 2 and "AmgX" not in plain
    amgx = case_for(mixing(pressure_solver="gpu"))[0]["system/fvSolution"]
    assert amgx.count("gpuAMG          no;") == 2 and "gpuAMG          yes;" not in amgx


def test_a_volume_flow_inlet_is_written_as_its_velocity() -> None:
    """gpuSpeciesFoam refuses `flowRateInletVelocity`; a snapshot built for the CPU engine (as
    a GPU twin is checked against) still carries the exact flow."""
    inlet = dataclasses.replace(mixing().patches[0], volume_flow=1e-5)
    snap = mixing()
    snap = dataclasses.replace(snap, patches=(inlet, *snap.patches[1:]))
    velocity = case_for(snap)[0]["0/U"]
    assert "flowRateInletVelocity" not in velocity and "uniform (0.5 0.0 0.0)" in velocity
    cpu = case_for(dataclasses.replace(snap, engine=species_writer.ENGINE))[0]["0/U"]
    assert "flowRateInletVelocity" in cpu


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"reactions": True}, "inert species only"),
        ({"transient": False}, "transient only"),
        ({"cores": 4}, "one process"),
        ({"turbulence": "kEpsilon"}, "laminar flow only"),
        ({"average": True}, "time average"),
        ({"non_orthogonal": True}, "non-orthogonality"),
    ],
)
def test_what_it_does_not_implement_is_refused(change: dict[str, Any], words: str) -> None:
    with pytest.raises(CompileUnsupported, match=words) as caught:
        case_for(mixing(**change))
    assert str(caught.value).startswith("gpuSpeciesFoam ")
    assert caught.value.details["engine"] == "gpu.species"
    assert "of14.multicomponentFluid" in str(caught.value)


def test_a_snapshot_without_species_is_refused() -> None:
    with pytest.raises(CompileInvalid, match="species block"):
        case_for(dataclasses.replace(mixing(), species=None))


def test_a_potential_start_is_refused() -> None:
    with pytest.raises(CompileUnsupported, match="potential flow"):
        case_for(dataclasses.replace(mixing(), initial=InitialFields(potential=True)))


@pytest.mark.parametrize(
    ("patch", "words"),
    [
        (
            PatchCondition(
                "inlet2",
                "patch",
                "pressure_inlet",
                total_pressure=10.0,
                thermal="fixedValue",
                temperature=300.0,
                composition=AIR,
            ),
            "pressure inlet",
        ),
        (
            PatchCondition(
                "inlet2",
                "patch",
                "mass_flow_inlet",
                mass_flow=1e-4,
                velocity=(0.1, 0.0, 0.0),
                thermal="fixedValue",
                temperature=300.0,
                composition=AIR,
            ),
            "mass flow inlet",
        ),
        (PatchCondition("frontAndBack", "symmetryPlane", "symmetry"), "symmetry"),
        (PatchCondition("frontAndBack", "wall", "slip_wall", thermal="zeroGradient"), "slip"),
        (
            PatchCondition("frontAndBack", "wall", "wall", thermal="heatFlux", heat_flux=50.0),
            "heatFlux",
        ),
        (
            PatchCondition(
                "frontAndBack",
                "wall",
                "wall",
                thermal="zeroGradient",
                wall_velocity=(1.0, 0.0, 0.0),
            ),
            "moving wall",
        ),
        (PatchCondition("frontAndBack", "cyclic", "wall", thermal="zeroGradient"), "cyclic"),
    ],
)
def test_a_boundary_outside_its_matrix_is_refused_by_name(
    patch: PatchCondition, words: str
) -> None:
    with pytest.raises(CompileUnsupported, match=words) as caught:
        case_for(with_patch(patch))
    assert patch.name in str(caught.value)


def test_a_value_that_varies_in_time_is_refused() -> None:
    profile = TimeProfile("table", rows=((0.0, 300.0), (1.0, 320.0)))
    wall = PatchCondition("frontAndBack", "wall", "wall", thermal="fixedValue", temperature=300.0)
    with pytest.raises(CompileUnsupported, match="varies in time"):
        case_for(with_patch(dataclasses.replace(wall, temperature_profile=profile)))


def test_monitors_are_read_after_the_run() -> None:
    probe = MonitorSpec(name="t_mid", kind="point", field="T", position=(0.05, 0.01, 0.0005))
    files, steps = case_for(mixing(user_monitors=(probe,)))
    assert "mon_t_mid" not in files["system/controlDict"]
    assert "system/user_monitors" in files
    assert [step["name"] for step in steps] == ["mechanism", "solve", "user_monitors"]


def test_the_agent_takes_the_case_and_reads_it_as_the_species_engine() -> None:
    from stokes_agent.extract import SPECIES_ENGINE, discovers, engine_of_steps
    from stokes_agent.flags import ALLOWED_FLAGS
    from stokes_agent.gpu_lock import GPU_PROGRAMS
    from stokes_agent.jobs import ALLOWED_UTILITIES
    from stokes_agent.lint import lint_text

    files, steps = case_for(mixing())
    for name, text in files.items():
        assert not lint_text(name, text), name
    assert "gpuSpeciesFoam" in ALLOWED_UTILITIES and ALLOWED_FLAGS["gpuSpeciesFoam"] == {}
    assert "gpuSpeciesFoam" in GPU_PROGRAMS
    assert engine_of_steps(steps) == SPECIES_ENGINE and discovers(engine_of_steps(steps))


def test_the_log_s_species_fold_into_one_residual() -> None:
    """Lines as gpuSpeciesFoam printed them in the run-through (two-word solver names)."""
    from stokes_agent.parsers.foamrun import FoamRunParser

    parser = FoamRunParser(species=("H2", "O2", "N2"))
    parser.feed(
        [
            "Time = 0.0002s",
            "GPU Jacobi:  Solving for Ux, Initial residual = 0.5, Final residual = 1e-08, "
            "No Iterations 6",
            "GPU Jacobi:  Solving for H2, Initial residual = 0.25, Final residual = 1e-08, "
            "No Iterations 5",
            "GPU Jacobi:  Solving for O2, Initial residual = 0.125, Final residual = 1e-08, "
            "No Iterations 5",
            "GPU Jacobi:  Solving for h, Initial residual = 0.1, Final residual = 1e-08, "
            "No Iterations 5",
            "GPU gpuAMG:  Solving for p, Initial residual = 0.2, Final residual = 1e-07, "
            "No Iterations 4",
            "ExecutionTime = 0.1 s  ClockTime = 0 s",
        ]
    )
    residuals = parser.report()["last_residuals"]
    assert set(residuals) == {"Ux", "Yi", "h", "p"}


def test_the_catalogue_offers_what_the_writer_takes() -> None:
    spec = engine("gpu.species")
    assert spec.built and spec.turbulence == gpu_species.TURBULENCE == ("laminar",)
    assert spec.kinds == GPU_SPECIES_KINDS == gpu_species.KINDS
    assert "experimental" in spec.label and "one small case only" in spec.why
    assert solves_energy("gpu.species") and solves_species("gpu.species")
