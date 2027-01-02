"""The gpu.adjoint engine (ADR-0062 M4b): the adjoint writer's pressure-loss case for
gpuAdjointFoam, with the outlet velocity and pressure solvers that program reads, and a refusal by
name for everything outside its support matrix. One such case was run against
adjointShapeOptimisationFoam by hand (ADR-0062, the M4b addendum): the program refused the CPU
engine's `pressureInletOutletVelocity` and nothing else."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from stokes.compile.errors import CompileUnsupported
from stokes.compile.of14 import adjoint, gpu_adjoint
from stokes.compile.snapshot import MonitorSpec, PatchCondition, SolveSnapshot
from stokes.engines.catalogue import GPU_ADJOINT_KINDS, engine
from stokes.run.executors import case_for, executor_for


def step(**changes: Any) -> SolveSnapshot:
    """A 2D channel over a backward-facing step, its inlet named `inlet` (the run-through case)."""
    snap = SolveSnapshot(
        settings_id="step",
        engine=gpu_adjoint.ENGINE,
        turbulence="laminar",
        iterations=200,
        write_interval=100,
        residual_target=1e-6,
        nu=1e-5,
        rho=1.0,
        patches=(
            PatchCondition("inlet", "patch", "velocity_inlet", velocity=(0.1, 0.0, 0.0)),
            PatchCondition("outlet", "patch", "pressure_outlet", pressure=0.0),
            PatchCondition("walls", "wall", "wall"),
            PatchCondition("frontAndBack", "empty", "empty"),
        ),
        orthogonal=True,
    )
    return dataclasses.replace(snap, **changes)


def test_it_runs_gpu_adjoint_foam_on_the_adjoint_case() -> None:
    files, steps = case_for(step())
    (solve,) = steps
    assert solve["argv"] == ["gpuAdjointFoam"] and solve["parse"] == "foamRun"
    assert solve["parse_params"] == {"end_time": 200}
    assert "application     gpuAdjointFoam;" in files["system/controlDict"]
    assert executor_for(gpu_adjoint.ENGINE) is executor_for(adjoint.ENGINE)


def test_the_case_differs_from_the_cpu_engine_s_only_where_the_program_refuses() -> None:
    """The run-through's diff: the application, the outlet's U, `gpuAMG` in `p` and `pa`."""
    gpu = case_for(step())[0]
    cpu = case_for(step(engine=adjoint.ENGINE))[0]
    assert set(gpu) == set(cpu)
    different = {name for name in gpu if gpu[name] != cpu[name]}
    assert different == {"0/U", "system/controlDict", "system/fvSolution"}
    assert "pressureInletOutletVelocity" in cpu["0/U"]
    velocity = gpu["0/U"]
    assert "pressureInletOutletVelocity" not in velocity
    assert "inletOutlet" in velocity and "inletValue      uniform (0 0 0);" in velocity
    assert "uniform (0.1 0.0 0.0)" in velocity and "noSlip" in velocity
    assert (
        gpu["system/controlDict"].replace("gpuAdjointFoam", "adjointShapeOptimisationFoam")
        == (cpu["system/controlDict"])
    )
    assert (
        gpu["system/fvSolution"].replace("        gpuAMG          yes;\n", "")
        == (cpu["system/fvSolution"])
    )
    # the adjoint's own fields and the porosity switched off are the CPU engine's
    assert gpu["0/Ua"] == cpu["0/Ua"] and gpu["0/pa"] == cpu["0/pa"]
    assert "lambda          0;" in gpu["constant/physicalProperties"]


def test_the_pressure_solvers_are_always_said() -> None:
    plain = case_for(step())[0]["system/fvSolution"]
    assert plain.count("gpuAMG          yes;") == 2  # p and pa
    amgx = case_for(step(pressure_solver="gpu"))[0]["system/fvSolution"]
    assert amgx.count("gpuAMG          no;") == 2 and "AmgX" not in amgx
    assert case_for(step(pressure_solver="gpu_amg"))[0]["system/fvSolution"] == plain


@pytest.mark.parametrize(
    ("change", "error", "words"),
    [
        # the adjoint writer's own refusals come first
        ({"turbulence": "kEpsilon"}, CompileUnsupported, "laminar flow only"),
        ({"transient": True}, CompileUnsupported, "steady"),
        ({"cores": 2}, CompileUnsupported, "one core"),
        # then the program's
        ({"adjoint_objective": "flow_split"}, CompileUnsupported, "pressure-loss objective only"),
        ({"non_orthogonal": True}, CompileUnsupported, "non-orthogonality"),
    ],
)
def test_what_it_does_not_implement_is_refused(
    change: dict[str, Any], error: type[Exception], words: str
) -> None:
    with pytest.raises(error, match=words):
        case_for(step(**change))


def test_a_mesh_without_a_patch_named_inlet_is_refused_by_name() -> None:
    renamed = dataclasses.replace(step().patches[0], name="entry")
    with pytest.raises(CompileUnsupported, match="named 'inlet'") as caught:
        case_for(step(patches=(renamed, *step().patches[1:])))
    assert str(caught.value).startswith("gpuAdjointFoam ")
    assert caught.value.details["engine"] == "gpu.adjoint"


@pytest.mark.parametrize(
    "patch",
    [
        PatchCondition("frontAndBack", "symmetryPlane", "symmetry"),
        PatchCondition("frontAndBack", "wedge", "wedge"),
    ],
)
def test_symmetry_and_wedge_are_refused_by_name(patch: PatchCondition) -> None:
    with pytest.raises(CompileUnsupported, match=patch.kind) as caught:
        case_for(step(patches=(*step().patches[:3], patch)))
    assert "frontAndBack" in str(caught.value) and "gpuAdjointFoam" in str(caught.value)


def test_no_monitors_are_written() -> None:
    probe = MonitorSpec(name="p_mid", kind="point", field="p", position=(0.05, 0.01, 0.0005))
    files, steps = case_for(step(user_monitors=(probe,)))
    assert "mon_p_mid" not in files["system/controlDict"] and len(steps) == 1


def test_the_agent_takes_the_case_and_reads_it_as_the_reference_solver_s() -> None:
    """Like adjointShapeOptimisationFoam it names no solver, so the agent reads the incompressible
    fields; the wall sensitivity is reconstructed from U and Ua (`stokes_agent.sensitivity`)."""
    from stokes_agent.extract import engine_of_steps, units_for
    from stokes_agent.flags import ALLOWED_FLAGS
    from stokes_agent.gpu_lock import GPU_PROGRAMS
    from stokes_agent.jobs import ALLOWED_UTILITIES
    from stokes_agent.lint import lint_text

    files, steps = case_for(step())
    for name, text in files.items():
        assert not lint_text(name, text), name
    assert "gpuAdjointFoam" in ALLOWED_UTILITIES and ALLOWED_FLAGS["gpuAdjointFoam"] == {}
    assert "gpuAdjointFoam" in GPU_PROGRAMS
    cpu_steps = case_for(step(engine=adjoint.ENGINE))[1]
    assert engine_of_steps(steps) is None and engine_of_steps(cpu_steps) is None
    assert units_for(engine_of_steps(steps))["p"] == "m2/s2"


def test_the_log_is_read_with_both_passes() -> None:
    """Lines as gpuAdjointFoam printed them in the run-through."""
    from stokes_agent.parsers.foamrun import FoamRunParser

    parser = FoamRunParser(end_time=200)
    parser.feed(
        [
            "Time = 1",
            "GPUJacobi:  Solving for Ux, Initial residual = 1, Final residual = 0.02, "
            "No Iterations 7",
            "gpuAMG:  Solving for p, Initial residual = 1, Final residual = 0.03, No Iterations 6",
            "GPUJacobi:  Solving for Uax, Initial residual = 0.5, Final residual = 0.01, "
            "No Iterations 7",
            "gpuAMG:  Solving for pa, Initial residual = 0.4, Final residual = 0.002, "
            "No Iterations 8",
            "gpuAdjoint timing: primal 0.0026 s (gpuAMG 0.0016 s), adjoint 0.0024 s "
            "(gpuAMG 0.0014 s)",
            "ExecutionTime = 1.3 s  ClockTime = 2 s  LoopTime = 1.2 s",
        ]
    )
    assert set(parser.report()["last_residuals"]) == {"Ux", "p", "Uax", "pa"}


def test_the_catalogue_offers_what_the_writer_takes() -> None:
    spec = engine("gpu.adjoint")
    assert spec.built and spec.turbulence == ("laminar",)
    assert spec.kinds == GPU_ADJOINT_KINDS == gpu_adjoint.KINDS
    assert "experimental" in spec.label and "one small case only" in spec.why
