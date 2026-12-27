"""The `coupled.simple` engine (ADR-0044): catalogue, writer, steps, agent boundary, refusals.

The real solve is `tests/engine/test_coupled_heated_duct_engine.py` (heatedDuct, Nu = 7.54).
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from stokes.compile.coupled import simple as coupled
from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.snapshot import PatchCondition, SolveSnapshot
from stokes.engines.catalogue import COUPLED_ENGINE, ENGINES, solves_energy


def duct(**over: Any) -> SolveSnapshot:
    """The heated duct of coupledSimpleFoam's tutorial: Re 20, Pr 7, 300 K in, 350 K walls."""
    values: dict[str, Any] = {
        "settings_id": "n_duct",
        "engine": COUPLED_ENGINE,
        "turbulence": "laminar",
        "iterations": 100,
        "write_interval": 100,
        "residual_target": 1e-6,
        "nu": 0.1,
        "rho": 1.0,
        "patches": (
            PatchCondition(
                "inlet",
                "patch",
                "velocity_inlet",
                velocity=(1.0, 0.0, 0.0),
                thermal="fixedValue",
                temperature=300.0,
            ),
            PatchCondition(
                "outlet",
                "patch",
                "pressure_outlet",
                pressure=0.0,
                thermal="inletOutlet",
                temperature=300.0,
            ),
            PatchCondition("walls", "wall", "wall", thermal="fixedValue", temperature=350.0),
            PatchCondition("frontAndBack", "empty", "empty"),
        ),
        "monitor_patches": ("inlet", "outlet"),
        "energy": True,
        "mu": 0.1,
        "cp": 1000.0,
        "kappa": 0.1 * 1000.0 / 7.0,
        "T_ref": 300.0,
    }
    values.update(over)
    return SolveSnapshot(**values)


# ------------------------------------------------------------------ the catalogue


def test_the_engine_is_listed_with_its_models_and_its_limits() -> None:
    spec = next(e for e in ENGINES if e.id == COUPLED_ENGINE)
    assert spec.built and spec.turbulence == ("laminar", "kEpsilon", "kOmegaSST")
    assert "Linux or WSL host" in spec.why and "transient with a fixed time step" in spec.why
    assert solves_energy(COUPLED_ENGINE) and solves_energy("of14.fluid")
    assert not solves_energy("of14.incompressibleFluid")


# ------------------------------------------------------------------ the writer


def test_the_case_is_the_incompressible_case_plus_coupled() -> None:
    files = coupled.write(duct())
    assert {"system/fvSolution", "system/fvSchemes", "0/U", "0/p", "0/T"} <= set(files)
    solution = files["system/fvSolution"]
    assert "SIMPLE" in solution  # one directory still drives foamRun for a comparison
    coupled_block = solution[solution.index("COUPLED") :]
    for line in (
        "nOuterIterations 100;",
        "linearSolver    SparseLU;",
        "solveEnergy     yes;",
        "Pr              7",
    ):
        assert " ".join(line.split()) in " ".join(coupled_block.split()), line
    assert "T               1e-06;" in coupled_block or "T 1e-06" in " ".join(coupled_block.split())
    schemes = files["system/fvSchemes"]
    assert "div(devTauCorrFlux)" in schemes and "div((nu*dev2(T(grad(U)))))" in schemes
    assert "div(phi,T)" in schemes and "steadyState" in schemes


def test_the_temperature_boundaries() -> None:
    text = " ".join(coupled.write(duct())["0/T"].split())
    assert "walls { type fixedValue; value uniform 350.0; }" in text
    assert "inlet { type fixedValue; value uniform 300.0; }" in text
    assert "frontAndBack { type empty; }" in text
    heated = duct(
        patches=(
            *duct().patches[:2],
            PatchCondition("walls", "wall", "wall", thermal="heatFlux", heat_flux=1000.0),
        )
    )
    text = " ".join(coupled.write(heated)["0/T"].split())
    gradient = 1000.0 / heated.kappa  # positive: heat into the fluid
    assert f"type fixedGradient; gradient uniform {gradient!r};" in text


def test_without_energy_there_is_no_temperature() -> None:
    files = coupled.write(duct(energy=False))
    assert "0/T" not in files
    assert "solveEnergy" not in files["system/fvSolution"]
    assert "div(phi,T)" not in files["system/fvSchemes"]


def test_the_steps_solve_then_evaluate_the_monitors() -> None:
    steps = coupled.steps(duct())
    assert [s["argv"] for s in steps] == [["coupledSimpleFoam"], ["foamPostProcess", "-latestTime"]]
    assert steps[0]["parse"] == "foamRun" and steps[0]["parse_params"] == {"end_time": 100}
    assert coupled.basis(duct()).startswith(f"{coupled.WRITER_VERSION}:coupled.simple:laminar")


@pytest.mark.parametrize(
    ("change", "error", "words"),
    [
        (
            {"transient": True, "delta_t": 0.01, "end_time": 1.0, "max_courant": 2.0},
            CompileUnsupported,
            "fixed time step",
        ),
        (
            {"transient": True, "delta_t": 0.01, "end_time": 1.0, "engine": "coupled.gpu"},
            CompileUnsupported,
            "steady-state only",
        ),
        ({"cores": 0}, CompileInvalid, "cores"),
        (
            {
                "cells": coupled.DIRECT_MAX_CELLS_3D + 1,
                "patches": tuple(p for p in duct().patches if p.patch_type != "empty"),
            },
            CompileUnsupported,
            "offered up to",
        ),
        ({"turbulence": "realizableKE"}, CompileUnsupported, "exercised with"),
        ({"gravity": (0.0, -9.81, 0.0)}, CompileUnsupported, "no buoyancy"),
        ({"kappa": 0.0}, CompileInvalid, "conductivity"),
    ],
)
def test_what_the_solver_cannot_do_is_refused(
    change: dict[str, Any], error: type[Exception], words: str
) -> None:
    with pytest.raises(error, match=words):
        coupled.write(dataclasses.replace(duct(), **change))


def test_a_transient_run_writes_the_time_loop() -> None:
    """coupledSimpleFoam's transient mode (its USAGE.md 4.9): `transient yes` with correctors a
    step in `COUPLED`, the of14 case's Euler scheme and time controls, and no steady loop."""
    snap = dataclasses.replace(duct(), transient=True, delta_t=0.01, end_time=2.0)
    files = coupled.write(snap)
    solution = files["system/fvSolution"]
    coupled_block = solution[solution.index("COUPLED") :]
    assert "transient       yes;" in coupled_block or "transient yes;" in coupled_block
    assert "nOuterCorrectors" in coupled_block and "ddtCorr" in coupled_block
    assert "nOuterIterations" not in coupled_block and "residualControl" not in coupled_block
    assert "pseudoTransient" not in coupled_block
    assert "solveEnergy" in coupled_block
    assert "Euler" in files["system/fvSchemes"]
    assert "steadyState" not in files["system/fvSchemes"]
    control = files["system/controlDict"]
    assert "endTime         2" in control or "endTime 2" in control
    steps = coupled.steps(snap)
    assert steps[0]["parse_params"] == {"end_time": 2.0}


# ------------------------------------------------------------------ the agent boundary


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    from stokes_agent import jobs
    from stokes_agent.engine_env import EngineEnv

    engine = EngineEnv(
        bashrc=str(tmp_path / "bashrc"),
        env={"PATH": str(tmp_path)},
        project="OpenFOAM",
        version="14",
        flavour="org",
        seconds=0.0,
    )
    monkeypatch.setattr(jobs, "resolve_utility", lambda env, name: f"/bin/{name}")
    return jobs.JobStore(tmp_path / "jobs"), engine


def test_the_steps_pass_the_agent_boundary_and_nothing_wider_does(store: Any) -> None:
    from stokes_agent.engine_env import UTILITIES
    from stokes_agent.jobs import JobBadParams, Step

    jobstore, engine = store
    for step in coupled.steps(duct()):
        jobstore._check_argv(Step(step["name"], tuple(step["argv"])), engine)
        assert step["argv"][0] in UTILITIES
    for argv in (
        ("coupledSimpleFoam", "-parallel"),
        ("coupledSimpleFoam", "-case", "/tmp"),
        ("foamPostProcess", "-func", "anything"),
        ("foamPostProcess", "-latestTime", "-libs", "x"),
    ):
        with pytest.raises(JobBadParams):
            jobstore._check_argv(Step("x", argv), engine)


@pytest.mark.parametrize("install", ["posix", "foamwin_serial", "foamwin_petsc"])
def test_an_mpi_coupled_step_runs_where_petsc_is_built(
    store: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, install: str
) -> None:
    """The MPI solve passes on a POSIX host and on a FoamWin whose coupledSimpleFoam is the PETSc
    build in `bin/msmpi`; with only the serial build in `bin` it is refused before anything
    starts, naming what to do instead (ADR-0044 decision 10)."""
    from stokes_agent import jobs
    from stokes_agent.jobs import JobBadParams, Step

    jobstore, engine = store
    monkeypatch.setattr(jobs, "mpi_launcher", lambda env: "/bin/mpirun")
    if install != "posix":
        folder = tmp_path / "bin" / ("msmpi" if install == "foamwin_petsc" else "")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "coupledSimpleFoam.exe").write_bytes(b"")
        tools = {
            "foamRun": "C:/foamRun.exe",
            "coupledSimpleFoam": str(folder / "coupledSimpleFoam.exe"),
        }
        engine = dataclasses.replace(engine, native_tools=tools)
    solve = Step("solve", ("coupledSimpleFoam",), ranks=6)
    if install == "foamwin_serial":
        with pytest.raises(JobBadParams, match="WSL or Linux host") as refused:
            jobstore._check_argv(solve, engine)
        assert refused.value.details["code"] == "agent.coupled_mpi_unavailable"
    else:
        jobstore._check_argv(solve, engine)
    # Only the solver itself goes over MPI; its post-processing stays serial.
    with pytest.raises(JobBadParams, match="does not support an MPI step"):
        jobstore._check_argv(Step("monitors", ("foamPostProcess", "-latestTime"), ranks=6), engine)


def test_foamwin_with_mpi_uses_the_petsc_build(tmp_path: Path) -> None:
    """`bin/msmpi/coupledSimpleFoam.exe` replaces the serial build while Microsoft MPI is present;
    a file elsewhere (or a link out of the folder) is not taken."""
    from stokes_agent.native_env import _mpi_builds

    assert _mpi_builds(tmp_path) == {}
    (tmp_path / "msmpi").mkdir()
    exe = tmp_path / "msmpi" / "coupledSimpleFoam.exe"
    exe.write_bytes(b"")
    assert _mpi_builds(tmp_path) == {"coupledSimpleFoam": str(exe)}


def test_a_host_without_the_solver_says_where_it_runs() -> None:
    from stokes_agent.engine_env import EngineEnv, missing_utility_reason

    linux = EngineEnv("b", {}, "OpenFOAM", "14", "org", 0.0)
    windows = dataclasses.replace(linux, native_tools={"foamRun": "C:/foamRun.exe"})
    assert "build-coupled.sh" in missing_utility_reason(windows, "coupledSimpleFoam")
    assert "WSL or Linux host" in missing_utility_reason(windows, "coupledSimpleFoam")
    assert "Allwmake" in missing_utility_reason(linux, "coupledSimpleFoam")


def test_an_agent_without_msgpack_stops_before_its_address(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import builtins

    from stokes_agent import __main__ as agent_main

    real_import = builtins.__import__

    def no_msgpack(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "msgpack":
            raise ImportError("No module named 'msgpack'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_msgpack)
    with pytest.raises(SystemExit) as stopped:
        agent_main.main(["--serve"])
    assert stopped.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == "", "no address may be printed"
    assert "python3-msgpack" in captured.err


# ------------------------------------------------------------------ the API


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    return tmp_path


def test_energy_is_allowed_on_the_coupled_engine_only_among_incompressible_ones(home: Path) -> None:
    from stokes.api import Session
    from stokes.errors import StokesError

    session = Session()
    session.execute("project.new", name="demo")
    session.execute("solve.configure", engine=COUPLED_ENGINE, values={"energy": True})
    node = session.require_project().find("/solver/settings")
    assert node is not None and node.params["energy"] is True
    with pytest.raises(StokesError, match=r"needs the of14\.fluid engine"):
        session.execute(
            "solve.configure", engine="of14.incompressibleFluid", values={"energy": True}
        )


def test_the_cell_limit_is_3d_only_and_unknown_size_passes() -> None:
    big = coupled.DIRECT_MAX_CELLS_3D * 10
    # The duct is 2D (an `empty` patch): the direct solver's fill-in is small, so no limit.
    assert "COUPLED" in coupled.write(dataclasses.replace(duct(), cells=big))["system/fvSolution"]
    # 3D at the limit, and 3D of unknown size (0), are written.
    three_d = tuple(p for p in duct().patches if p.patch_type != "empty")
    for cells in (coupled.DIRECT_MAX_CELLS_3D, 0):
        coupled.write(dataclasses.replace(duct(), cells=cells, patches=three_d))


def test_more_than_one_core_runs_petsc_over_mpi() -> None:
    """Above one core: the PETSc backend with the measured settings, decomposed and reconstructed,
    and no 3D cell limit (that limit is the serial direct solver's)."""
    three_d = tuple(p for p in duct().patches if p.patch_type != "empty")
    snap = dataclasses.replace(
        duct(), cores=6, cells=coupled.DIRECT_MAX_CELLS_3D * 25, patches=three_d
    )
    files = coupled.write(snap)
    assert "numberOfSubdomains 6;" in " ".join(files["system/decomposeParDict"].split())
    block = " ".join(files["system/fvSolution"].split("COUPLED", 1)[1].split())
    for item in (
        "linearSolver PETSc;",
        "pseudoTransient yes;",
        "pseudoCo 50;",
        "adaptiveTolerance yes;",
        "pcReuseInterval 8;",
        f'petscOptions "{coupled.PETSC_OPTIONS}";',
    ):
        assert item in block, item
    assert "SparseLU" not in block
    steps = coupled.steps(snap)
    assert [s["name"] for s in steps] == ["decomposePar", "solve", "reconstructPar", "monitors"]
    assert steps[1]["argv"] == ["coupledSimpleFoam"] and steps[1]["ranks"] == 6
    # One core keeps the serial direct solver and its limit.
    with pytest.raises(CompileUnsupported, match="cores to 2 or more"):
        coupled.write(dataclasses.replace(snap, cores=1))


def test_the_temperature_is_not_relaxed() -> None:
    """`T 1` comes before the SIMPLE case's `".*" 0.9`, which would otherwise catch `T` (the
    solver calls `TEqn.relax()`): relaxed, a heated duct took 267 outer iterations instead of 16."""
    solution = " ".join(coupled.write(duct())["system/fvSolution"].split())
    relax = solution[solution.index("relaxationFactors") :]
    assert relax.index("T 1;") < relax.index('".*" 0.9;')
    without = " ".join(coupled.write(duct(energy=False))["system/fvSolution"].split())
    assert "T 1;" not in without[without.index("relaxationFactors") :]


def test_the_petsc_options_use_selfp_and_hypre() -> None:
    """`selfp`, not the solver's `a11` large-case option, which stalled on a snappy-style mesh."""
    opts = coupled.PETSC_OPTIONS
    assert "-pc_fieldsplit_schur_precondition selfp" in opts and "a11" not in opts
    assert "-fieldsplit_1_pc_hypre_type boomeramg" in opts and "-ksp_type fbcgs" in opts


def test_the_cell_count_does_not_move_the_run_basis() -> None:
    from stokes.run.snapshot import solve_basis

    a = solve_basis(duct(), "mesh", "j_1", "e")
    assert solve_basis(dataclasses.replace(duct(), cells=12345), "mesh", "j_1", "e") == a
