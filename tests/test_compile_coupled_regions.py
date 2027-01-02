"""Multi-region cases on the coupled engines (ADR-0055): the foamMultiRun case, run by
coupledSimpleFoam (several cores, FoamWin win.19) or gpuSimpleFoam (one GPU, win.18)."""

from __future__ import annotations

import dataclasses
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from stokes.compile.coupled import regions
from stokes.compile.coupled import simple as coupled_writer
from stokes.compile.errors import CompileUnsupported
from stokes.compile.of14 import multi_region
from stokes.compile.snapshot import MULTI_REGION_ENGINE
from stokes.run.executors import case_for
from tests.test_compile_coupled import store  # noqa: F401 - the agent fixture
from tests.test_multi_region_case import case as two_streams


def case(engine: str = coupled_writer.ENGINE, cores: int = 1) -> Any:
    """Two water streams and the wall between them (the multi-region writer's own fixture)."""
    return replace(two_streams(), engine=engine, cores=cores)


def test_the_case_is_foam_multi_runs_with_coupled_in_each_fluid() -> None:
    snap = case()
    files = regions.write(snap)
    reference = multi_region.write(replace(snap, engine=MULTI_REGION_ENGINE))
    # Left out for the coupled solvers: the energy writer's temperature limits (they need
    # OpenFOAM's thermo) and its alphat (compressible wall functions); both made them stop.
    dropped = {f"system/{f}/fvConstraints" for f in ("hot", "cold")} | {
        f"0/{f}/alphat" for f in ("hot", "cold")
    }
    assert set(reference) - set(files) <= dropped
    assert set(files) - set(reference) == {"system/hot/monitors", "system/cold/monitors"}
    changed = {"system/controlDict"} | {
        f"system/{f}/{name}" for f in ("hot", "cold") for name in ("fvSolution", "fvSchemes")
    }
    for path in set(reference) & set(files):
        if path not in changed:
            assert files[path] == reference[path], path
    for fluid in ("hot", "cold"):
        assert "div(phi,T)" in files[f"system/{fluid}/fvSchemes"]
        monitors = files[f"system/{fluid}/monitors"]
        assert f"region={fluid}" in monitors and "functions" not in monitors.split("}", 1)[1]
    # The monitors run after the solve, not during it (a second stream has no flux yet).
    functions = files["system/controlDict"].split("functions", 1)[1]
    assert "stopAtFile" in functions and "patchAverage" not in functions
    for fluid in ("hot", "cold"):
        solution = files[f"system/{fluid}/fvSolution"]
        coupled = solution.split("COUPLED", 1)[1]
        assert "nOuterIterations 100;" in coupled
        for field in ("U", "p", "T"):
            assert f"{field}               0.0001;" in coupled
        # The solver chooses the backend and the damping from the case.
        assert "linearSolver" not in coupled and "pseudoCo" not in coupled
    assert "COUPLED" not in files["system/wall/fvSolution"]
    assert "regionSolvers" in files["system/controlDict"]


@pytest.mark.parametrize(
    ("engine", "program"),
    [(coupled_writer.ENGINE, "coupledSimpleFoam"), (coupled_writer.GPU_ENGINE, "gpuSimpleFoam")],
)
def test_one_core_solves_then_merges(engine: str, program: str) -> None:
    run = regions.steps(case(engine), ("hot", "cold", "wall"))
    assert [step["name"] for step in run] == [
        "solve",
        "monitors_hot",
        "monitors_cold",
        regions.MERGE_STEP,
    ]
    assert run[0]["argv"] == [program] and "ranks" not in run[0]
    assert run[1]["argv"] == [
        "foamPostProcess",
        "-latestTime",
        "-region",
        "hot",
        "-dict",
        "system/hot/monitors",
    ]
    assert run[3]["action"] == {"op": "merge_regions", "regions": ["hot", "cold", "wall"]}


def test_several_cores_decompose_every_region() -> None:
    snap = case(cores=4)
    files = regions.write(snap)
    assert "numberOfSubdomains 4;" in files["system/decomposeParDict"]
    run = regions.steps(snap, ("hot", "cold", "wall"))
    assert [step["argv"] for step in run[:3]] == [
        ["decomposePar", "-allRegions"],
        ["coupledSimpleFoam"],
        ["reconstructPar", "-allRegions"],
    ]
    assert run[1]["ranks"] == 4


def test_the_gpu_runs_one_process_whatever_the_cores() -> None:
    snap = case(coupled_writer.GPU_ENGINE, cores=8)
    assert "system/decomposeParDict" not in regions.write(snap)
    run = regions.steps(snap)
    assert [step["argv"][0] for step in run] == [
        "gpuSimpleFoam",
        "foamPostProcess",
        "foamPostProcess",
    ]
    assert all("ranks" not in step for step in run)


@pytest.mark.parametrize("engine", coupled_writer.ENGINES)
def test_the_executor_routes_regions_on_a_coupled_engine_here(engine: str) -> None:
    files, run = case_for(case(engine))
    assert "COUPLED" in files["system/hot/fvSolution"]
    assert run[0]["argv"][0] in ("coupledSimpleFoam", "gpuSimpleFoam")


def test_refuses_a_transient_run_a_gas_and_a_model_the_solvers_lack() -> None:
    with pytest.raises(CompileUnsupported, match="steady"):
        regions.write(replace(case(), transient=True))
    snap = case()
    gas = tuple(
        replace(r, fluid=replace(r.fluid, density_model="ideal_gas")) if r.name == "hot" else r
        for r in snap.regions
    )
    with pytest.raises(CompileUnsupported, match="ideal gas"):
        regions.write(replace(snap, regions=gas))
    sas = tuple(
        replace(r, fluid=replace(r.fluid, turbulence="realizableKE")) if r.name == "cold" else r
        for r in snap.regions
    )
    with pytest.raises(CompileUnsupported, match="realizableKE"):
        regions.write(replace(snap, regions=sas))


def test_basis_names_the_writer() -> None:
    assert regions.basis(case()).startswith(regions.WRITER_VERSION)


def test_the_steps_pass_the_agent_boundary(store: Any) -> None:  # noqa: F811
    from stokes_agent.jobs import JobBadParams, Step

    jobstore, env = store
    for engine in coupled_writer.ENGINES:
        for step in regions.steps(case(engine), ("hot", "cold", "wall")):
            if step.get("argv") and step.get("ranks", 1) == 1:
                jobstore._check_argv(Step(step["name"], tuple(step["argv"])), env)
    for bad in (("decomposePar", "-allRegions", "-region"), ("reconstructPar", "-allRegions", "x")):
        with pytest.raises(JobBadParams):
            jobstore._check_argv(Step("x", bad), env)


def _executable(tmp_path: Path, text: bytes) -> str:
    path = tmp_path / "solver.exe"
    path.write_bytes(b"\0" * 3_000_000 + text + b"\0" * 10)
    return str(path)


def test_the_agent_refuses_a_coupled_case_on_an_install_before_win18(tmp_path: Path) -> None:
    from stokes_agent import jobs

    job = tmp_path / "job"
    files = regions.write(case(coupled_writer.GPU_ENGINE))
    for path, text in files.items():
        (job / path).parent.mkdir(parents=True, exist_ok=True)
        (job / path).write_text(text, encoding="utf-8")
    old = _executable(tmp_path, b"COUPLED: solidRegions")
    refusal = jobs._coupled_release_refusal("gpuSimpleFoam", old, job)
    assert refusal is not None and "win.18" in refusal["message"]
    assert "several regions" in refusal["message"]
    (tmp_path / "new").mkdir()
    new = _executable(tmp_path / "new", b"COUPLED: 2 fluid region(s), 1 solid")
    assert jobs._coupled_release_refusal("gpuSimpleFoam", new, job) is None
    # foamMultiRun itself, and a step that is not a coupled solver, are never held to it.
    assert jobs._coupled_release_refusal("foamMultiRun", old, job) is None


def test_coupledsimplefoam_regions_need_win19(tmp_path: Path) -> None:
    """win.18's coupledSimpleFoam stopped in the second fluid on one rank (PETSc finalised MPI)."""
    from stokes_agent import jobs

    job = tmp_path / "job"
    for path, text in regions.write(case()).items():
        (job / path).parent.mkdir(parents=True, exist_ok=True)
        (job / path).write_text(text, encoding="utf-8")
    win18 = _executable(tmp_path, b"COUPLED: 2 fluid region(s), 1 solid")
    refusal = jobs._coupled_release_refusal("coupledSimpleFoam", win18, job)
    assert refusal is not None and "win.19" in refusal["message"]
    (tmp_path / "new").mkdir()
    win19 = _executable(
        tmp_path / "new", b"fluid region(s) PETSc (when built in) held for every fluid region"
    )
    assert jobs._coupled_release_refusal("coupledSimpleFoam", win19, job) is None
    # gpuSimpleFoam's regions were right in win.18.
    assert jobs._coupled_release_refusal("gpuSimpleFoam", win18, job) is None


def test_the_agent_holds_single_region_gpu_coupled_mode_and_sst_to_win18(tmp_path: Path) -> None:
    from stokes_agent import jobs

    job = tmp_path / "job"
    (job / "system").mkdir(parents=True)
    (job / "constant").mkdir()
    (job / "system" / "controlDict").write_text("application gpuSimpleFoam;\n", encoding="utf-8")
    (job / "system" / "fvSolution").write_text("SIMPLE {}\n", encoding="utf-8")
    (job / "constant" / "momentumTransport").write_text("model kEpsilon;\n", encoding="utf-8")
    old = _executable(tmp_path, b"gpuSimpleFoam")
    assert not jobs.needs_coupled_release("gpuSimpleFoam", job)
    (job / "system" / "fvSolution").write_text("COUPLED\n{\n}\n", encoding="utf-8")
    assert jobs.needs_coupled_release("gpuSimpleFoam", job)
    refusal = jobs._coupled_release_refusal("gpuSimpleFoam", old, job)
    assert refusal is not None and "coupled method" in refusal["message"]
    (job / "system" / "fvSolution").write_text("SIMPLE {}\n", encoding="utf-8")
    (job / "constant" / "momentumTransport").write_text("model kOmegaSST;\n", encoding="utf-8")
    refusal = jobs._coupled_release_refusal("gpuSimpleFoam", old, job)
    assert refusal is not None and "k-omega SST" in refusal["message"]
    # coupledSimpleFoam's single-region case runs on any install.
    assert not jobs.needs_coupled_release("coupledSimpleFoam", job)


def test_a_transient_coupledsimplefoam_run_needs_its_transient_mode(tmp_path: Path) -> None:
    """coupledSimpleFoam ran in time from win.14 (one region) and win.20 (several fluids)."""
    from stokes_agent import jobs

    job = tmp_path / "job"
    (job / "system").mkdir(parents=True)
    (job / "system" / "controlDict").write_text("application foamRun;\n", encoding="utf-8")
    (job / "system" / "fvSolution").write_text(
        "COUPLED\n{\n    transient yes;\n}\n", encoding="utf-8"
    )
    old = _executable(tmp_path, b"coupledSimpleFoam")
    refusal = jobs._coupled_release_refusal("coupledSimpleFoam", old, job)
    assert refusal is not None and "win.14" in refusal["message"]
    assert "transient" in refusal["message"]
    (tmp_path / "new").mkdir()
    new = _executable(tmp_path / "new", b"COUPLED transient: ddt Euler")
    assert jobs._coupled_release_refusal("coupledSimpleFoam", new, job) is None

    # Several fluids in time: win.20's line.
    (job / "system" / "controlDict").write_text("regionSolvers { a fluid; }\n", encoding="utf-8")
    (job / "system" / "a").mkdir()
    (job / "system" / "a" / "fvSolution").write_text(
        "COUPLED\n{\n    transient yes;\n}\n", encoding="utf-8"
    )
    refusal = jobs._coupled_release_refusal("coupledSimpleFoam", new, job)
    assert refusal is not None and "win.20" in refusal["message"]
    (tmp_path / "win20").mkdir()
    win20 = _executable(tmp_path / "win20", b"Transient with several fluid regions: each")
    assert jobs._coupled_release_refusal("coupledSimpleFoam", win20, job) is None


def test_the_agent_holds_simplec_on_the_gpu_to_win22(tmp_path: Path) -> None:
    """Before it, gpuSimpleFoam stopped at "SIMPLE consistent yes (SIMPLEC)" after reading the mesh.
    What the writer writes is what the agent looks for."""
    from stokes.compile.of14 import write
    from stokes_agent import jobs
    from tests.test_compile_of14 import duct

    job = tmp_path / "job"
    for path, text in write(dataclasses.replace(duct(), engine="gpu.simple")).items():
        (job / path).parent.mkdir(parents=True, exist_ok=True)
        (job / path).write_text(text, encoding="utf-8")
    old = _executable(tmp_path, b"SIMPLE consistent yes (SIMPLEC) fluid region(s)")
    refusal = jobs._coupled_release_refusal("gpuSimpleFoam", old, job)
    assert refusal is not None and "win.22" in refusal["message"]
    assert "SIMPLEC" in refusal["message"] and refusal["code"] == "agent.engine_too_old"
    (tmp_path / "new").mkdir()
    new = _executable(tmp_path / "new", b"SIMPLE (steady), SIMPLEC (consistent)")
    assert jobs._coupled_release_refusal("gpuSimpleFoam", new, job) is None
    # the CPU solver has always had it, and plain SIMPLE runs on any build
    assert jobs._coupled_release_refusal("foamRun", old, job) is None
    solution = job / "system" / "fvSolution"
    plain = solution.read_text(encoding="utf-8").replace("consistent      yes;", "consistent no;")
    solution.write_text(plain, encoding="utf-8")
    assert not jobs.needs_coupled_release("gpuSimpleFoam", job)
