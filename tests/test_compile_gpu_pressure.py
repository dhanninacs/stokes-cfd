"""The GPU pressure solver of the foamRun writers (ADR-0051): `solver AmgX;` for the pressure, one
process, no cyclic patches, and a CPU case written exactly as before."""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

import pytest

from stokes.compile.errors import CompileUnsupported
from stokes.compile.of14 import fluid, pressure, write
from stokes.compile.snapshot import PatchCondition
from tests.test_compile_of14 import duct
from tests.test_compile_of14_fluid import elbow


def _p_block(text: str, name: str) -> str:
    start = text.index(f"\n    {name}\n")
    return text[start : text.index("}", start)]


def test_a_steady_run_solves_its_pressure_on_amgx() -> None:
    fv = write(dataclasses.replace(duct(), pressure_solver="gpu"))["system/fvSolution"]
    block = _p_block(fv, "p")
    assert "solver          AmgX;" in block or "solver AmgX;" in block
    assert "GAMG" not in fv and "smoother        GaussSeidel" not in block
    assert (
        "libs"
        not in write(dataclasses.replace(duct(), pressure_solver="gpu"))["system/controlDict"]
    )


def test_a_transient_run_solves_p_and_p_final_on_amgx() -> None:
    snap = dataclasses.replace(
        duct(), pressure_solver="gpu", transient=True, delta_t=1e-3, end_time=0.1
    )
    fv = write(snap)["system/fvSolution"]
    assert fv.count("AmgX") == 2 and "GAMG" not in fv


def test_the_cpu_case_is_unchanged() -> None:
    assert write(dataclasses.replace(duct(), pressure_solver=None)) == write(duct())
    assert "GAMG" in write(duct())["system/fvSolution"]


def test_the_energy_writer_solves_p_rgh_on_amgx() -> None:
    fv = fluid.write(dataclasses.replace(elbow(), pressure_solver="gpu"))["system/fvSolution"]
    assert "AmgX" in fv and "GAMG" not in fv


def test_more_than_one_core_is_written_for_the_agent_to_judge() -> None:
    """From FoamWin win.17 both GPU solvers run under -parallel (ADR-0051 addendum 2026-12-11):
    the writer decomposes the case, and the agent refuses an older install."""
    tree = write(dataclasses.replace(duct(), pressure_solver="gpu", cores=4))
    assert "system/decomposeParDict" in tree and "AmgX" in tree["system/fvSolution"]


def test_a_cyclic_patch_is_written_and_cyclic_ami_is_refused() -> None:
    snap = duct()
    cyclic = (*snap.patches, PatchCondition("periodic", "cyclic", "wall"))
    # The GPU check lets a cyclic patch through; the mesh-type checks are the writer's own.
    pressure.validate(dataclasses.replace(snap, pressure_solver="gpu_amg", patches=cyclic))
    ami = (*snap.patches, PatchCondition("periodic", "cyclicAMI", "wall"))
    with pytest.raises(CompileUnsupported, match="cyclicAMI"):
        write(dataclasses.replace(snap, pressure_solver="gpu", patches=ami))


def test_gpu_amg_names_its_solver_steady_and_transient() -> None:
    fv = write(dataclasses.replace(duct(), pressure_solver="gpu_amg"))["system/fvSolution"]
    assert "gpuAMG" in fv and "GAMG" not in fv and "AmgX" not in fv
    snap = dataclasses.replace(
        duct(), pressure_solver="gpu_amg", transient=True, delta_t=1e-3, end_time=0.1
    )
    assert write(snap)["system/fvSolution"].count("gpuAMG") == 2
    energy = fluid.write(dataclasses.replace(elbow(), pressure_solver="gpu_amg"))
    assert "gpuAMG" in energy["system/fvSolution"]


_WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32",
    reason="FoamWin's GPU libraries are native Windows files; the test fakes os.name, "
    "which the Linux path code does not survive",
)


def _cuda(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cuda = tmp_path / "cuda" / "bin"
    cuda.mkdir(parents=True)
    for name in ("cublas64_12.dll", "cusparse64_12.dll", "cusolver64_11.dll"):
        (cuda / name).write_bytes(b"")
    monkeypatch.setenv("CUDA_PATH", str(cuda))
    monkeypatch.delenv("FOAMWIN_CUDA_BIN", raising=False)


def test_foamwin_names_the_amgx_library_only_with_the_cuda_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FoamWin win.9+'s `bin/amgx/libamgxSolvers.dll` is a tool once the CUDA runtime is found,
    with or without the coupled solver's GPU build beside it."""
    from stokes_agent.native_env import _gpu_build

    monkeypatch.delenv("CUDA_PATH", raising=False)
    monkeypatch.delenv("FOAMWIN_CUDA_BIN", raising=False)
    (tmp_path / "amgx").mkdir()
    library = tmp_path / "amgx" / "libamgxSolvers.dll"
    library.write_bytes(b"")
    tools: dict[str, str] = {}
    assert _gpu_build(tmp_path, tools) == [] and tools == {}  # no CUDA: not offered
    _cuda(tmp_path, monkeypatch)
    search = _gpu_build(tmp_path, tools)
    assert tools == {"libamgxSolvers": str(library)}
    assert search[0] == str(tmp_path / "amgx") and len(search) == 2


@_WINDOWS_ONLY
def test_a_serial_foamrun_on_amgx_loads_the_library_and_a_parallel_one_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from stokes_agent import jobs
    from stokes_agent.engine_env import EngineEnv

    case = tmp_path / "job"
    (case / "system").mkdir(parents=True)
    fv = case / "system" / "fvSolution"
    fv.write_text("solvers { p { solver GAMG; } }")
    assert not jobs.wants_amgx("foamRun", case)
    fv.write_text("solvers { p { solver AmgX; tolerance 1e-6; relTol 0.1; } }")
    assert jobs.wants_amgx("foamRun", case)
    assert not jobs.wants_amgx("blockMesh", case)
    # Only around the library name: os.name is the one `os` module, and on Linux "nt" makes
    # pathlib build Windows paths, so the install's library below would never be found.
    with monkeypatch.context() as windows:
        windows.setattr(jobs.os, "name", "nt")
        assert jobs._launch_libs("foamRun", case) == ["-libs", '("libamgxSolvers.dll")']
    library = tmp_path / "libamgxSolvers.dll"
    library.write_bytes(b"")
    env = EngineEnv(
        "b",
        {"PATH": ""},
        "OpenFOAM",
        "14",
        "org",
        0.0,
        native_tools={"libamgxSolvers": str(library)},
    )
    assert jobs._amgx_refusal(env, "foamRun", 1, case) is None
    refused = jobs._amgx_refusal(env, "foamRun", 4, case)
    assert refused is not None and "one process" in refused["message"]  # an install before win.17
    bare = dataclasses.replace(env, native_tools={"foamRun": "C:/foamRun.exe"})
    missing = jobs._amgx_refusal(bare, "foamRun", 1, case)
    assert missing is not None and "win.9" in missing["message"]


def test_foamwin_win17_names_gpu_amg_and_gpu_simple_foam(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """win.17's `libgpuAMGSolvers.dll` and win.13's `gpuSimpleFoam.exe` (beside its gpuSimple.dll)
    are tools with the CUDA runtime found, as AmgX's library is (ADR-0051 addendum, ADR-0054)."""
    from stokes_agent.native_env import _gpu_build

    _cuda(tmp_path, monkeypatch)
    folder = tmp_path / "amgx"
    folder.mkdir()
    for name in ("libgpuAMGSolvers.dll", "gpuSimpleFoam.exe"):
        (folder / name).write_bytes(b"")
    tools: dict[str, str] = {}
    _gpu_build(tmp_path, tools)
    assert tools == {"libgpuAMGSolvers": str(folder / "libgpuAMGSolvers.dll")}
    (folder / "gpuSimple.dll").write_bytes(b"")  # the program needs its library beside it
    _gpu_build(tmp_path, tools)
    assert tools["gpuSimpleFoam"] == str(folder / "gpuSimpleFoam.exe")


@_WINDOWS_ONLY
def test_gpu_pimple_foam_is_named_beside_its_library_with_cuda(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """gpuPimpleFoam.exe (ADR-0061) is a tool only beside gpuSimple.dll and with the CUDA runtime
    found, as gpuSimpleFoam is; a bin/amgx holding only it still goes on the run's PATH."""
    from stokes_agent.native_env import _gpu_build

    _cuda(tmp_path, monkeypatch)
    folder = tmp_path / "amgx"
    folder.mkdir()
    (folder / "gpuPimpleFoam.exe").write_bytes(b"")
    tools: dict[str, str] = {}
    _gpu_build(tmp_path, tools)
    assert "gpuPimpleFoam" not in tools
    (folder / "gpuSimple.dll").write_bytes(b"")  # the program needs its library beside it
    found = _gpu_build(tmp_path, tools)
    assert tools == {"gpuPimpleFoam": str(folder / "gpuPimpleFoam.exe")}
    assert str(folder) in found


def test_gpu_pimple_foam_is_a_known_program_with_no_arguments() -> None:
    from stokes_agent import flags, jobs
    from stokes_agent.engine_env import UTILITIES

    assert "gpuPimpleFoam" in UTILITIES
    assert "gpuPimpleFoam" in jobs.ALLOWED_UTILITIES
    assert flags.ALLOWED_FLAGS["gpuPimpleFoam"] == {}


@_WINDOWS_ONLY
def test_a_parallel_gpu_pressure_runs_on_win17_and_loads_bare_library_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With win.17 (marked by libgpuAMGSolvers.dll) both GPU solvers run under -parallel; the
    libraries go through mpiexec as bare words, which it cannot strip quotes from."""
    from stokes_agent import jobs
    from stokes_agent.engine_env import EngineEnv

    case = tmp_path / "job"
    (case / "system").mkdir(parents=True)
    (case / "system" / "fvSolution").write_text("solvers { p { solver gpuAMG; } }")
    assert jobs.wants_gpu_amg("foamRun", case) and not jobs.wants_amgx("foamRun", case)
    with monkeypatch.context() as windows:  # only here: see the test above
        windows.setattr(jobs.os, "name", "nt")
        libs = jobs._launch_libs("foamRun", case)
    assert libs == ["-libs", '("libgpuAMGSolvers.dll")']
    assert jobs._mpi_libs(libs) == ["-libs", "(libgpuAMGSolvers.dll)"]
    assert jobs._mpi_libs([]) == []
    amgx, gpu_amg = tmp_path / "libamgxSolvers.dll", tmp_path / "libgpuAMGSolvers.dll"
    amgx.write_bytes(b"")
    gpu_amg.write_bytes(b"")
    old = EngineEnv(
        "b",
        {"PATH": ""},
        "OpenFOAM",
        "14",
        "org",
        0.0,
        native_tools={"libamgxSolvers": str(amgx)},
    )
    missing = jobs._amgx_refusal(old, "foamRun", 1, case)
    assert missing is not None and "win.17" in missing["message"]
    new = dataclasses.replace(
        old, native_tools={"libamgxSolvers": str(amgx), "libgpuAMGSolvers": str(gpu_amg)}
    )
    assert jobs._amgx_refusal(new, "foamRun", 4, case) is None
    (case / "system" / "fvSolution").write_text("solvers { p { solver AmgX; } }")
    assert jobs._amgx_refusal(new, "foamRun", 4, case) is None
    refused = jobs._amgx_refusal(old, "foamRun", 4, case)
    assert refused is not None and "win.17" in refused["message"]
