"""The coupled.gpu engine (ADR-0049): coupledSimpleFoam with its linear algebra on one NVIDIA GPU.

The writer is the coupled writer with AmgX as the backend of the coupled system and of the
temperature, one rank whatever the cores, and the AmgX build of the solver; the agent runs that
build (FoamWin's `bin/amgx`, with the CUDA toolkit's `bin` on the run's PATH).
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from stokes.compile.coupled import simple as coupled
from stokes.compile.errors import CompileUnsupported
from stokes.engines.catalogue import (
    COUPLED_ENGINES,
    ENGINES,
    GPU_ENGINE,
    engine,
    solves_energy,
)
from tests.test_compile_coupled import duct, store  # noqa: F401 - the agent fixture


def gpu(**over: Any) -> Any:
    return dataclasses.replace(duct(), engine=GPU_ENGINE, **over)


def test_the_engine_is_listed_with_the_coupled_engines_models() -> None:
    spec = engine(GPU_ENGINE)
    assert spec.built and "GPU" in spec.label and "AmgX" in spec.why
    assert spec.turbulence == engine("coupled.simple").turbulence
    assert solves_energy(GPU_ENGINE)
    assert GPU_ENGINE in COUPLED_ENGINES and GPU_ENGINE in [s.id for s in ENGINES]


def test_the_case_runs_the_coupled_system_and_the_temperature_on_the_gpu() -> None:
    files = coupled.write(gpu())
    fv = " ".join(files["system/fvSolution"].split())  # the renderer aligns values in columns
    # gpuSimpleFoam's coupled mode (ADR-0055) picks gpuAMG itself, with AmgX as its fallback: the
    # case names no backend. The old build's AmgX keys are not written (win.18 ignores them).
    for key in ("linearSolver", "amgxReuse", "relTolReduction", "pcReuseInterval", "petscOptions"):
        assert key not in fv, key
    assert "T { solver AmgX;" in fv  # the temperature on the GPU too
    assert "solveEnergy yes;" in fv
    # Nothing decomposes: one process drives the one GPU, whatever the cores.
    assert not any(path.endswith("decomposeParDict") for path in coupled.write(gpu(cores=6)))


def test_the_steps_run_gpusimplefoam_on_one_rank() -> None:
    steps = coupled.steps(gpu(cores=6))
    assert [s["name"] for s in steps] == ["solve", "monitors"]
    assert steps[0]["argv"] == ["gpuSimpleFoam"] and "ranks" not in steps[0]
    assert steps[1]["argv"] == ["foamPostProcess", "-latestTime"]


def test_the_direct_solvers_cell_limit_does_not_apply() -> None:
    three_d = tuple(p for p in duct().patches if p.patch_type != "empty")
    big = coupled.DIRECT_MAX_CELLS_3D * 30
    assert "COUPLED" in coupled.write(gpu(cells=big, patches=three_d))["system/fvSolution"]


def test_the_coupled_limits_still_hold() -> None:
    with pytest.raises(CompileUnsupported):
        coupled.write(gpu(transient=True))
    with pytest.raises(CompileUnsupported):
        coupled.write(gpu(gravity=(0.0, -9.81, 0.0)))


def test_the_gpu_step_passes_the_agent_boundary(store: Any) -> None:  # noqa: F811
    from stokes_agent.engine_env import UTILITIES
    from stokes_agent.jobs import JobBadParams, Step

    jobstore, env = store
    for step in coupled.steps(gpu()):
        jobstore._check_argv(Step(step["name"], tuple(step["argv"])), env)
        assert step["argv"][0] in UTILITIES
    with pytest.raises(JobBadParams):
        jobstore._check_argv(Step("x", ("coupledSimpleFoamAmgX", "-parallel")), env)


def test_foamwin_finds_the_gpu_build_and_cudas_bin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`bin/amgx/coupledSimpleFoam.exe` is the GPU build; the CUDA toolkit's `bin` joins the run's
    PATH only when it exists, and nothing is taken from elsewhere."""
    from stokes_agent.native_env import _gpu_build

    tools: dict[str, str] = {}
    assert _gpu_build(tmp_path, tools) == [] and tools == {}
    (tmp_path / "amgx").mkdir()
    exe = tmp_path / "amgx" / "coupledSimpleFoam.exe"
    exe.write_bytes(b"")
    cuda = tmp_path / "cuda"
    (cuda / "bin").mkdir(parents=True)
    monkeypatch.setenv("CUDA_PATH", str(cuda))
    monkeypatch.delenv("FOAMWIN_CUDA_BIN", raising=False)
    # A bin without the CUDA runtime is not the toolkit's.
    assert _gpu_build(tmp_path, tools) == [str(tmp_path / "amgx")]
    for name in ("cublas64_12.dll", "cusparse64_12.dll"):
        (cuda / "bin" / name).write_bytes(b"")
    # cuSOLVER missing: not usable.
    assert _gpu_build(tmp_path, tools) == [str(tmp_path / "amgx")]
    (cuda / "bin" / "cusolver64_11.dll").write_bytes(b"")
    search = _gpu_build(tmp_path, tools)
    assert tools == {"coupledSimpleFoamAmgX": str(exe)}
    assert search == [str(tmp_path / "amgx"), str((cuda / "bin").resolve())]
    # Some machines set CUDA_PATH to the bin folder itself.
    monkeypatch.setenv("CUDA_PATH", str(cuda / "bin"))
    assert _gpu_build(tmp_path, {}) == [str(tmp_path / "amgx"), str((cuda / "bin").resolve())]
    monkeypatch.setenv("CUDA_PATH", str(tmp_path / "nowhere"))
    assert _gpu_build(tmp_path, {}) == [str(tmp_path / "amgx")]


def test_the_cuda_runtime_may_be_spread_over_several_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FoamWin #5: the nvidia-*-cu12 pip wheels put each library in its own folder, listed in
    FOAMWIN_CUDA_BIN or in the handshake's gpu.cudaBin; usable once every required DLL is found."""
    from stokes_agent.native_env import cuda_folders

    monkeypatch.delenv("CUDA_PATH", raising=False)
    wheels = {}
    for lib, dlls in {
        "cublas": ("cublas64_12.dll", "cublasLt64_12.dll"),
        "cusparse": ("cusparse64_12.dll", "nvJitLink_120_0.dll"),
        "cusolver": ("cusolver64_11.dll",),
    }.items():
        folder = tmp_path / lib / "bin"
        folder.mkdir(parents=True)
        for dll in dlls:
            (folder / dll).write_bytes(b"")
        wheels[lib] = str(folder.resolve())
    monkeypatch.setenv("FOAMWIN_CUDA_BIN", f"{wheels['cublas']};{wheels['cusparse']}")
    assert cuda_folders() == []  # cuSOLVER missing
    monkeypatch.setenv("FOAMWIN_CUDA_BIN", ";".join(wheels.values()))
    assert cuda_folders() == list(wheels.values())
    monkeypatch.delenv("FOAMWIN_CUDA_BIN")
    assert cuda_folders({"cudaBin": list(wheels.values())}) == list(wheels.values())
    # Relative or missing folders and non-strings in the handshake are ignored.
    assert cuda_folders({"cudaBin": ["relative", str(tmp_path / "none"), 3]}) == []


def test_a_host_without_the_gpu_build_says_how_to_get_it() -> None:
    from stokes_agent.engine_env import EngineEnv, missing_utility_reason

    linux = EngineEnv("b", {"PATH": ""}, "OpenFOAM", "14", "org", 0.0)
    assert "GPU-AMGX" in missing_utility_reason(linux, "coupledSimpleFoamAmgX")
    windows = dataclasses.replace(linux, native_tools={"foamRun": "C:/foamRun.exe"})
    assert "bin/amgx" in missing_utility_reason(windows, "coupledSimpleFoamAmgX")
