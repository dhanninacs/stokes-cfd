"""The four whole-GPU engines through the job runner (ADR-0062, the M4c addendum).

    STOKES_ENGINE_TESTS=1 STOKES_GPU_ENGINES_HOST=wsl:Ubuntu-24.04 \\
        python -m pytest -q tests/engine/test_gpu_engines_runner_engine.py

`gpu.fluid`, `gpu.vof`, `gpu.species` and `gpu.adjoint` were each run once by a script against
their reference program (the M4 and M4b addenda). This runs each one's case **the way a run does**:
the case written by `case_for`, staged on the host's agent by `staging.stage` through the host's
runner (`HostRegistry`), started with `job.start`, and its results read back by the readers a
finished run uses: the agent's report in `job.status` (`solver_report`), the residual history and
monitors (`stokes.run.executors`), `extract.surfaces` and `extract.fields`, and for the adjoint
`job.sensitivity`. Only the mesh is the test's own, a `blockMesh` box as the job's first step, so
the engines are tested without the geometry kernel.

`STOKES_GPU_ENGINES_HOST` is a host name as Stokes knows it: `wsl:<distro>`, `local` on a Linux
machine, or a host from `hosts.json`. For the last, `STOKES_GPU_ENGINES_HOSTS` names the Stokes
folder holding that `hosts.json` and the `known_hosts` that trusts the host (default `~/.stokes`);
the suite runs in a temporary Stokes folder, so both are copied into it. The host's OpenFOAM must
have the four GPU programs on its PATH; a program built in its own user directory is reached by an
environment script that sources OpenFOAM's `etc/bashrc` with that `WM_PROJECT_USER_DIR`, named by
`STOKES_OPENFOAM_BASHRC` (for WSL, passed in with `WSLENV=STOKES_OPENFOAM_BASHRC/u`; from Git Bash
also `MSYS2_ENV_CONV_EXCL=STOKES_OPENFOAM_BASHRC`, or the Linux path reaches Python rewritten as a
Windows one and the agent falls back to its default install; over SSH, in the host's environment,
such as the `python` wrapper `host.agent_not_installed` describes). A program the host lacks fails
its case at `job.create` ("... is not installed on this host"), so `-k` picks the engines one
build has. Skips without the variable.

Run 2026-12-20 against WSL on an RTX 4000 Ada: `gpu.fluid`, `gpu.vof` and `gpu.adjoint` with the
solver's adjoint-branch build, `gpu.species` (and again `gpu.fluid` and `gpu.vof`) with its
species-branch build; all passed, 4 to 7 s each. Run 2026-12-21 over SSH to the same distribution
(a loopback `sshd`, a `hosts.json` host) with one build of all six programs: all four passed, 3 to
6 s each (ADR-0062, the SSH addendum).
"""

from __future__ import annotations

import dataclasses
import math
import os
import time
from pathlib import Path
from typing import Any

import pytest

pytestmark = [pytest.mark.engine, pytest.mark.slow]

HOST = os.environ.get("STOKES_GPU_ENGINES_HOST", "")
needs_host = pytest.mark.skipif(
    not HOST, reason="set STOKES_GPU_ENGINES_HOST=wsl:<distro>, local or a host name"
)

#: Where a `hosts.json` host's record and our `known_hosts` are read from: the Stokes folder that
#: `host.add` and `host.trust` wrote (`~/.stokes` unless named). Its own variable, because the
#: suite's conftest points `STOKES_HOME` at a temporary folder for every test.
HOSTS_FROM = Path(
    os.environ.get("STOKES_GPU_ENGINES_HOSTS") or Path.home() / ".stokes"
).expanduser()

FINAL = ("done", "failed", "cancelled", "interrupted")


def _block(
    cells: tuple[int, int, int], size: tuple[float, float, float], patches: dict[str, Any]
) -> str:
    """A one-block `blockMeshDict`: ``patches`` maps a name to its type and box sides."""
    faces = {
        "x-": "(0 4 7 3)",
        "x+": "(1 2 6 5)",
        "y-": "(0 1 5 4)",
        "y+": "(3 7 6 2)",
        "z-": "(0 3 2 1)",
        "z+": "(4 5 6 7)",
    }
    lx, ly, lz = size
    body = "".join(
        f"    {name}\n    {{\n        type {kind};\n"
        f"        faces ({' '.join(faces[side] for side in sides)});\n    }}\n"
        for name, (kind, sides) in patches.items()
    )
    return (
        "FoamFile\n{\n    format ascii;\n    class dictionary;\n    object blockMeshDict;\n}\n"
        "convertToMeters 1;\nvertices\n(\n"
        f"(0 0 0) ({lx} 0 0) ({lx} {ly} 0) (0 {ly} 0)\n"
        f"(0 0 {lz}) ({lx} 0 {lz}) ({lx} {ly} {lz}) (0 {ly} {lz})\n);\n"
        f"blocks ( hex (0 1 2 3 4 5 6 7) ({cells[0]} {cells[1]} {cells[2]}) "
        "simpleGrading (1 1 1) );\n"
        f"boundary\n(\n{body});\n"
    )


def _fluid() -> tuple[Any, str]:
    """The M4 run-through's cavity: closed, a warm and a cool wall, 8,000 cells, 20 steps."""
    from tests.test_compile_gpu_fluid import cavity

    snap = cavity(delta_t=0.005, end_time=0.1, write_interval=10)
    snap = dataclasses.replace(
        snap, patches=tuple(dataclasses.replace(p, patch_type="wall") for p in snap.patches)
    )
    walls = {"hot": ("wall", ["x-"]), "cold": ("wall", ["x+"])}
    walls["sides"] = ("wall", ["y-", "y+", "z-", "z+"])
    return snap, _block((20, 20, 20), (0.1, 0.1, 0.1), walls)


def _vof() -> tuple[Any, str]:
    """The M4 run-through's water column in an open tank, 16,000 cells, to 0.05 s."""
    from stokes.compile.two_phase import Fill
    from tests.test_compile_gpu_vof import dam

    snap = dam(end_time=0.05)
    fill = Fill("box", low=(0.0, 0.0, 0.0), high=(0.06, 0.05, 0.12))
    assert snap.two_phase is not None
    snap = dataclasses.replace(snap, two_phase=dataclasses.replace(snap.two_phase, fill=fill))
    patches = {"top": ("patch", ["z+"]), "walls": ("wall", ["x-", "x+", "y-", "y+", "z-"])}
    return snap, _block((40, 10, 40), (0.2, 0.05, 0.2), patches)


def _species() -> tuple[Any, str]:
    """An inert lean-hydrogen stream into air in a 3D channel between warm walls: the public
    Cantera `h2o2` mechanism's ten species, 4,320 cells, 20 steps (ADR-0062, the M4c timings)."""
    from stokes.compile.snapshot import PatchCondition, SpeciesCase
    from stokes.physics.species import composition, mechanism
    from tests.test_compile_gpu_species import mixing

    mech = mechanism.load("h2o2", "", None)
    molar = mech.molar_mass()
    air = composition.normalised("O2: 0.233, N2: 0.767", mech.species, molar, "mass")
    fuel = composition.normalised("H2: 0.05, N2: 0.95", mech.species, molar, "mass")
    case = SpeciesCase(
        mechanism=mech.source,
        species=mech.species,
        molar_masses=mech.molar_masses,
        chemkin=mech.chemkin,
        thermo=mech.thermo,
        transport=mech.transport,
        digest=mech.digest,
        inert="N2",
        reactions=False,
        combustion_model="laminar",
        initial=air,
        initial_temperature=300.0,
        temperature_range=mech.temperature_range,
    )
    patches = (
        PatchCondition(
            "fuel",
            "patch",
            "velocity_inlet",
            velocity=(0.5, 0.0, 0.0),
            thermal="fixedValue",
            temperature=320.0,
            composition=fuel,
        ),
        PatchCondition(
            "outlet",
            "patch",
            "pressure_outlet",
            pressure=0.0,
            thermal="inletOutlet",
            temperature=300.0,
            composition=air,
        ),
        PatchCondition("walls", "wall", "wall", thermal="fixedValue", temperature=350.0),
    )
    snap = dataclasses.replace(
        mixing(), species=case, patches=patches, delta_t=0.002, end_time=0.04, write_interval=10
    )
    sides = {
        "fuel": ("patch", ["x-"]),
        "outlet": ("patch", ["x+"]),
        "walls": ("wall", ["y-", "y+", "z-", "z+"]),
    }
    return snap, _block((60, 12, 6), (0.1, 0.02, 0.01), sides)


def _adjoint() -> tuple[Any, str]:
    """A laminar duct whose inflow patch is named `inlet`, 4,000 cells, 50 iterations."""
    from stokes.compile.snapshot import PatchCondition
    from tests.test_compile_gpu_adjoint import step

    patches = (
        PatchCondition("inlet", "patch", "velocity_inlet", velocity=(0.1, 0.0, 0.0)),
        PatchCondition("outlet", "patch", "pressure_outlet", pressure=0.0),
        PatchCondition("walls", "wall", "wall"),
    )
    snap = dataclasses.replace(step(), patches=patches, iterations=50, write_interval=50)
    sides = {
        "inlet": ("patch", ["x-"]),
        "outlet": ("patch", ["x+"]),
        "walls": ("wall", ["y-", "y+", "z-", "z+"]),
    }
    return snap, _block((40, 10, 10), (0.04, 0.01, 0.01), sides)


#: engine: (the case, the program its solve step runs, fields the results must hold)
CASES = {
    "gpu.fluid": (_fluid, "gpuFluidFoam", {"U", "T", "p"}),
    "gpu.vof": (_vof, "gpuVoFFoam", {"U", "p", "alpha.heavy"}),
    "gpu.species": (_species, "gpuSpeciesFoam", {"U", "T", "p", "H2", "O2", "N2"}),
    # the adjoint's results are the incompressible fields, as adjointShapeOptimisationFoam's are;
    # Ua and pa reach a user through `job.sensitivity`, checked below
    "gpu.adjoint": (_adjoint, "gpuAdjointFoam", {"U", "p"}),
}


def _settle(runner: Any, job: str, timeout: float) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status: dict[str, Any] = runner.call("job.status", job=job, timeout=60.0)
        if status.get("state") in FINAL:
            return status
        time.sleep(1.0)
    raise AssertionError(f"job {job} did not finish in {timeout:.0f} s")


@needs_host
@pytest.mark.parametrize("engine", list(CASES))
def test_a_gpu_engine_runs_and_its_results_are_read(
    engine: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    if HOST != "local" and not HOST.startswith("wsl:"):
        # **A host from `hosts.json` brings its record and its trusted key** (ADR-0062, the SSH
        # run): the suite's temporary home has neither, so the host was "unknown" before anything
        # was sent. Both files are copied from `HOSTS_FROM`, which is only read; the key they name
        # stays where it is.
        home = tmp_path / "home"
        home.mkdir(parents=True, exist_ok=True)
        for name in ("hosts.json", "known_hosts"):
            source = HOSTS_FROM / name
            assert source.is_file(), f"{source} is missing; set STOKES_GPU_ENGINES_HOSTS"
            (home / name).write_bytes(source.read_bytes())
    if HOST == "local":
        monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    from stokes.api import Session
    from stokes.run import staging
    from stokes.run.executors import (
        _read_history,
        _read_monitors,
        case_for,
        read_user_monitors,
        solver_report,
    )
    from stokes.run.hosts import HostRegistry
    from stokes.run.monitors import monitor_records

    build, program, wanted = CASES[engine]
    snap, mesh = build()
    assert snap.engine == engine
    files, steps = case_for(snap)
    assert [s["argv"] for s in steps if s.get("parse") == "foamRun"] == [[program]]
    files["system/blockMeshDict"] = mesh
    steps = [{"name": "mesh", "argv": ["blockMesh"], "timeout_s": 600}, *steps]

    session = Session()
    runner = HostRegistry.of(session).runner(HOST)
    created = staging.stage(
        runner.call, files, steps=steps, install=None, label=f"m4c-{engine}", timeout=300.0
    )
    job = str(created["job"])
    try:
        runner.call("job.start", job=job)
        status = _settle(runner, job, timeout=1800.0)
        assert status["state"] == "done", status.get("error")

        # The agent's parser read the GPU program's log as a foamRun log.
        report = solver_report(status)
        assert report.get("ended") is True and not report.get("fatal"), report
        assert int(report.get("iterations") or 0) > 0, report
        history = _read_history(runner, job)
        assert history, "no residual history"
        seen = {name for block in history for name in (block.get("residuals") or {})}
        assert seen, history[-1]
        if engine == "gpu.species":
            assert "Yi" in seen, sorted(seen)  # the species folded into one series
        if engine == "gpu.adjoint":
            assert {"Uax", "pa"} <= seen, sorted(seen)  # the adjoint fields as their own series

        # Monitors, as a finished run reads them.
        if snap.monitor_patches:
            found = _read_monitors(runner, job, snap)
            assert found, "no monitor values"
            for values in found.values():
                assert all(math.isfinite(float(v)) for v in values.values()), found
        records = monitor_records(snap)
        if records:
            measured = read_user_monitors(runner, job, records)
            assert len(measured) == len(records)

        # The results: the boundary, then the fields on it.
        runner.call("extract.surfaces", job=job, timeout=600.0)
        summary = runner.call("extract.fields", job=job, surfaces_job=job, timeout=600.0)
        names = {str(name) for patch in summary["patches"] for name in patch["fields"]}
        assert wanted <= names, sorted(names)

        if engine == "gpu.adjoint":
            # The wall sensitivity reconstructed from U and Ua, as the shape cycle asks for it.
            found = runner.call("job.sensitivity", job=job, nu=snap.nu, timeout=600.0)
            assert found["source"] == "reconstructed", found["source"]
            assert found["patches"] == ["walls"] and len(found["values"]) > 0
            assert all(math.isfinite(v) for v in found["values"])
            assert math.isfinite(float(found["objective"]))
    finally:
        runner.call("job.delete", job=job, timeout=120.0)
