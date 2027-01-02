"""gpuFluidFoam, gpuVoFFoam, gpuSpeciesFoam and gpuAdjointFoam are programs the agent knows
(ADR-0062, M2, M4b).

The same repository builds them beside gpuSimpleFoam; they take no argument. What is pinned is
that the agent's lists agree: the probe reports them, a job may name them, they take no flags,
and `agent.info`'s solver report names only programs the probe also looks for.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from stokes_agent import flags, jobs, solvers
from stokes_agent.engine_env import _MISSING, UTILITIES

SIBLINGS = ("gpuFluidFoam", "gpuVoFFoam", "gpuSpeciesFoam", "gpuAdjointFoam")


@pytest.mark.parametrize("program", SIBLINGS)
def test_the_program_is_known_allowed_and_takes_no_arguments(program: str) -> None:
    assert program in UTILITIES
    assert program in jobs.ALLOWED_UTILITIES
    assert flags.ALLOWED_FLAGS[program] == {}
    assert program in solvers.PROGRAMS


@pytest.mark.parametrize("program", SIBLINGS)
def test_a_host_without_it_says_how_to_get_it(program: str) -> None:
    native, posix = _MISSING[program]
    assert program in native and "FoamWin" in native
    assert program in posix and "Allwmake" in posix


def test_every_program_the_solver_report_names_is_one_the_probe_looks_for() -> None:
    """Two lists of the same programs must not drift: a name only in `solvers.PROGRAMS` would be
    reported by `agent.info` and missing from `host.probe`'s utilities."""
    assert set(solvers.PROGRAMS) <= set(UTILITIES)


def test_on_windows_they_are_tools_only_beside_the_gpu_library_with_cuda(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from stokes_agent import native_env

    monkeypatch.setattr(native_env, "cuda_folders", lambda listed=None: [str(tmp_path / "cuda")])
    folder = tmp_path / "amgx"
    folder.mkdir()
    for program in SIBLINGS:
        (folder / f"{program}.exe").write_bytes(b"")
    tools: dict[str, str] = {}
    assert native_env._gpu_build(tmp_path, tools) == []
    assert tools == {}, "without gpuSimple.dll beside them they are not runnable"
    (folder / "gpuSimple.dll").write_bytes(b"")
    found = native_env._gpu_build(tmp_path, tools)
    assert tools == {program: str(folder / f"{program}.exe") for program in SIBLINGS}
    assert str(folder) in found

    monkeypatch.setattr(native_env, "cuda_folders", lambda listed=None: [])
    without_cuda: dict[str, str] = {}
    native_env._gpu_build(tmp_path, without_cuda)
    assert without_cuda == {}
