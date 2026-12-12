"""The GPU solvers through Stokes: gpuSimpleFoam and the GPU pressure solvers (ADR-0054, ADR-0051).

    STOKES_ENGINE_TESTS=1 STOKES_GPU_HOST=local STOKES_FOAMWIN_ENV=<of14-env.ps1> \\
        python -m pytest -q tests/engine/test_gpu_solvers_engine.py

A laminar square duct (2 m x 0.2 m x 0.2 m, 20 mm cells, 10,000 cells; nu = 1e-3 m2/s, 0.1 m/s,
Re 20) is set up through Stokes' own commands and solved to 1e-5 by the CPU engine on one core, then
by each GPU path; every GPU answer must be the CPU's. Native Windows needs FoamWin
v14.0.0-win.17 (gpuAMG, and the GPU pressure on two cores) and the CUDA 12 runtime; a WSL host
needs gpuSimpleFoam and the libraries on its OpenFOAM's paths. Skips without `STOKES_GPU_HOST`.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytestmark = [pytest.mark.engine, pytest.mark.slow]

HOST = os.environ.get("STOKES_GPU_HOST", "")
#: (engine, pressure solver, cores, residual target, relative tolerance on U and p against the CPU
#: run). The pressure solvers change only the linear solver: the CPU's answer to 1e-4. gpuSimpleFoam
#: writes SIMPLE with explicit 0.3/0.7 relaxation (ADR-0054), and OpenFOAM's converged answer itself
#: depends on those on a mesh this coarse (10 cells across): measured 2026-12-11, foamRun with
#: gpuSimpleFoam's settings sat 6.0e-3 from foamRun's default and 2.8e-5 from gpuSimpleFoam. So it
#: is held to 1e-2 here, and its two pressure solvers to each other in the test below.
CASES = [
    ("gpu.simple", "gpu", 1, 2e-6, 1e-2),
    ("gpu.simple", "gpu_amg", 1, 2e-6, 1e-2),
    ("of14.incompressibleFluid", "gpu", 2, 1e-5, 1e-4),
    ("of14.incompressibleFluid", "gpu_amg", 2, 1e-5, 1e-4),
]


def _internal(path: Path) -> np.ndarray:
    """An ASCII field's internal values: scalars or vectors."""
    text = path.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"internalField\s+nonuniform\s+List<(\w+)>\s*(\d+)\s*\(", text)
    assert match, f"no nonuniform internalField in {path}"
    count = int(match.group(2))
    body = text[match.end() :]
    numbers = np.array(
        re.findall(r"[-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?", body[: body.index("\n)")]), float
    )
    width = 3 if match.group(1) == "vector" else 1
    return numbers[: count * width].reshape(count, width)


def _latest(job: Path) -> Path:
    times = [d for d in job.iterdir() if d.is_dir() and re.fullmatch(r"[0-9.eE+-]+", d.name)]
    return max(times, key=lambda d: float(d.name))


def _duct(session: Any) -> None:
    from tests.engine.test_coupled_heated_duct_engine import _faces, _property
    from tools.e2e_support import _output_part, _ranges

    created = session.execute(
        "operation.create",
        type="primitive",
        params={
            "shape": "box",
            "size": ["2000 [mm]", "200 [mm]", "200 [mm]"],
            "position": ["0 [mm]", "0 [mm]", "0 [mm]"],
        },
        wait=True,
    )
    part = _output_part(session, created)
    faces = _faces(session, part)
    for name, kind, values, members in (
        ("inlet", "velocity_inlet", {"velocity": "0.1 [m/s]"}, faces["inlet"]),
        ("outlet", "pressure_outlet", {"pressure": "0 [Pa]"}, faces["outlet"]),
        ("walls", "wall", {}, faces["walls"] + faces["z"]),
    ):
        tag = session.execute(
            "tag.create",
            name=name,
            members=[{"part": part, "faces": _ranges(members)}],
            kind="boundary",
        )["id"]
        session.execute("boundary.assign", target=tag, kind=kind, values=values)
    material = session.execute(
        "material.create", name="duct_fluid", kind="fluid", template="liquid"
    )
    _property(session, material["path"], "density", "1 [kg/m^3]")
    _property(session, material["path"], "viscosity", "0.001 [Pa*s]")
    session.execute("region.assign", target=part, material=material["id"], name="fluid")
    session.execute(
        "mesh.configure",
        mesher="blockmesh",
        values={"domain": "part", "domain_part": part, "base_size": "20 [mm]", "host": HOST},
    )
    session.execute("mesh.generate", wait=True)
    assert session.execute("mesh.status")["state"] == "done"


def _solve(session: Any, jobs: Path, engine: str, pressure: str, cores: int, target: float) -> Path:
    from stokes.run.store import RunStore

    session.execute(
        "solve.configure",
        engine=engine,
        values={
            "turbulence": "laminar",
            "pressure_solver": pressure,
            "cores": cores,
            "iterations": 2000,
            "residual_target": target,
            "host": HOST,
        },
    )
    started = session.execute("run.start", wait=True)
    record = RunStore.of(session).status(started["run"])
    assert record["state"] == "done", record
    assert record.get("converged") is True, record
    return _latest(jobs / str(record["job"]))


@pytest.mark.skipif(HOST != "local", reason="set STOKES_GPU_HOST=local (native FoamWin win.17)")
def test_every_gpu_path_gives_the_cpu_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    from stokes.api import Session

    session = Session()
    session.execute("project.new", path=str(tmp_path / "duct"), name="duct")
    _duct(session)
    jobs = tmp_path / "agent" / "jobs"
    reference = _solve(session, jobs, "of14.incompressibleFluid", "cpu", 1, 1e-5)
    u_ref, p_ref = _internal(reference / "U"), _internal(reference / "p")
    failures = []
    answers: dict[tuple[str, str], np.ndarray] = {}
    for engine, pressure, cores, target, tolerance in CASES:
        latest = _solve(session, jobs, engine, pressure, cores, target)
        answers[engine, pressure] = _internal(latest / "U")
        du = float(np.abs(_internal(latest / "U") - u_ref).max() / np.abs(u_ref).max())
        dp = float(np.abs(_internal(latest / "p") - p_ref).max() / np.ptp(p_ref))
        line = f"{engine} {pressure} x{cores}: U {du:.1e}, p {dp:.1e} (tolerance {tolerance:.0e})"
        print(line)
        if max(du, dp) > tolerance:
            failures.append(line)
    assert not failures, failures
    # gpuSimpleFoam's two pressure solvers converge to one answer.
    amgx, gpu_amg = answers["gpu.simple", "gpu"], answers["gpu.simple", "gpu_amg"]
    assert np.abs(amgx - gpu_amg).max() / np.abs(amgx).max() < 1e-4
