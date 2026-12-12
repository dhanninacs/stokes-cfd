"""The species engine's GPU chemistry (ADR-0053): the setting, the case, the agent's launch.

The case names only `type gpu;` in `constant/chemistryProperties`; the agent loads
coupledSimpleFoam's `libgpuChemistry.dll` from FoamWin's `bin/amgx` itself, one process only.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from stokes.compile.errors import CompileInvalid
from stokes.compile.of14 import fluid
from tests.test_species import flame


def test_the_gpu_chemistry_case_names_the_model_and_keeps_the_tolerances() -> None:
    props = fluid.write(flame(chemistry_solver="gpu"))["constant/chemistryProperties"]
    assert "type            gpu;" in props
    assert "chemistry       on;" in props
    assert "absTol          1e-08;" in props and "relTol          0.1;" in props


def test_the_cpu_case_is_unchanged() -> None:
    """Unset is OpenFOAM's own seulex: no `type` line, the case as before the setting existed."""
    assert fluid.write(flame()) == fluid.write(flame(chemistry_solver=None))
    assert "type" not in fluid.write(flame())["constant/chemistryProperties"]


def test_inert_mixing_integrates_nothing_on_either() -> None:
    props = fluid.write(flame(chemistry_solver="gpu", reactions=False))
    assert "type" not in props["constant/chemistryProperties"]


def test_more_than_one_core_is_refused() -> None:
    with pytest.raises(CompileInvalid, match="one process"):
        fluid.write(flame(chemistry_solver="gpu", cores=4))


def test_the_setting_reaches_the_case_only_with_reactions() -> None:
    from stokes.engines.model import CHEMISTRY_SOLVERS, SPECIES_PARAMS

    assert CHEMISTRY_SOLVERS == ("cpu", "gpu")
    assert "chemistry_solver" in SPECIES_PARAMS


def test_foamwin_names_the_library_when_both_dlls_are_in_bin_amgx(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """gpuchem.dll links the CUDA runtime statically: no CUDA_PATH is needed for it."""
    from stokes_agent.native_env import _gpu_build

    monkeypatch.delenv("CUDA_PATH", raising=False)
    monkeypatch.delenv("FOAMWIN_CUDA_BIN", raising=False)
    folder = tmp_path / "amgx"
    folder.mkdir()
    library = folder / "libgpuChemistry.dll"
    library.write_bytes(b"")
    tools: dict[str, str] = {}
    assert _gpu_build(tmp_path, tools) == [] and tools == {}  # gpuchem.dll missing
    (folder / "gpuchem.dll").write_bytes(b"")
    assert _gpu_build(tmp_path, tools) == [str(folder)]
    assert tools == {"libgpuChemistry": str(library)}


def _case(tmp_path: Path, chemistry: str, solution: str = "solver GAMG;") -> Path:
    case = tmp_path / "job"
    (case / "constant").mkdir(parents=True, exist_ok=True)
    (case / "system").mkdir(parents=True, exist_ok=True)
    (case / "constant" / "chemistryProperties").write_text(chemistry, encoding="utf-8")
    (case / "system" / "fvSolution").write_text(f"solvers {{ p {{ {solution} }} }}")
    return case


def test_a_serial_gpu_chemistry_run_loads_the_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from stokes_agent import jobs

    cpu = _case(tmp_path, "chemistry on;\node { solver seulex; }\n")
    assert not jobs.wants_gpu_chemistry("foamRun", cpu)
    gpu = _case(tmp_path, "type            gpu;\nchemistry on;\n")
    assert jobs.wants_gpu_chemistry("foamRun", gpu)
    assert not jobs.wants_gpu_chemistry("chemkinToFoam", gpu)
    monkeypatch.setattr(jobs.os, "name", "nt")
    assert jobs._launch_libs("foamRun", gpu) == ["-libs", '("libgpuChemistry.dll")']
    both = _case(tmp_path, "type gpu;\n", "solver AmgX;")
    assert jobs._launch_libs("foamRun", both) == [
        "-libs",
        '("libamgxSolvers.dll" "libgpuChemistry.dll")',
    ]
    monkeypatch.setattr(jobs.os, "name", "posix")
    assert jobs._launch_libs("foamRun", gpu) == []


def test_a_parallel_or_uninstalled_gpu_chemistry_run_is_refused(tmp_path: Path) -> None:
    from stokes_agent import jobs
    from stokes_agent.engine_env import EngineEnv

    case = _case(tmp_path, "type gpu;\nchemistry on;\n")
    library = tmp_path / "libgpuChemistry.dll"
    library.write_bytes(b"")
    env = EngineEnv(
        "b",
        {"PATH": ""},
        "OpenFOAM",
        "14",
        "org",
        0.0,
        native_tools={"libgpuChemistry": str(library)},
    )
    assert jobs._gpu_chemistry_refusal(env, "foamRun", 1, case) is None
    refused = jobs._gpu_chemistry_refusal(env, "foamRun", 4, case)
    assert refused is not None and "one process" in refused["message"]
    bare = dataclasses.replace(env, native_tools={"foamRun": "C:/foamRun.exe"})
    missing = jobs._gpu_chemistry_refusal(bare, "foamRun", 1, case)
    assert missing is not None and "libgpuChemistry.dll" in missing["message"]
