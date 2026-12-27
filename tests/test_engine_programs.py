"""The programs each engine runs (`stokes.engines.catalogue.ENGINE_PROGRAMS`).

The engine list, the host check and the estimate all ask a host about these names, so they must be
the programs the writers' cases are run with: `coupled.gpu` was checked against coupledSimpleFoam's
AmgX build for a week after it moved to gpuSimpleFoam's coupled mode.
"""

from __future__ import annotations

from stokes.api import Session
from stokes.compile.coupled import regions as coupled_regions
from stokes.compile.coupled import simple as coupled_simple
from stokes.compile.of14 import (
    adjoint,
    gpu_adjoint,
    gpu_fluid,
    gpu_pimple,
    gpu_simple,
    gpu_species,
    gpu_vof,
)
from stokes.engines.catalogue import ENGINE_PROGRAMS, ENGINES, engine_needs, engine_solver_program


def test_every_engine_names_its_programs() -> None:
    assert {spec.id for spec in ENGINES} == set(ENGINE_PROGRAMS)
    assert all(ENGINE_PROGRAMS.values())


def test_the_programs_are_the_writers_own() -> None:
    assert engine_solver_program("of14.adjoint") == adjoint.APPLICATION
    assert engine_solver_program("coupled.simple") == coupled_simple.APPLICATION
    assert engine_solver_program("coupled.gpu") == coupled_simple.GPU_APPLICATION
    assert coupled_regions.GPU_APPLICATION == coupled_simple.GPU_APPLICATION
    assert engine_solver_program("gpu.simple") == gpu_simple.APPLICATION
    assert engine_solver_program("gpu.pimple") == gpu_pimple.APPLICATION
    assert engine_solver_program("gpu.fluid") == gpu_fluid.APPLICATION
    assert engine_solver_program("gpu.vof") == gpu_vof.APPLICATION
    assert engine_solver_program("gpu.species") == gpu_species.APPLICATION
    assert engine_solver_program("gpu.adjoint") == gpu_adjoint.APPLICATION


def test_the_species_engines_convert_their_mechanism_first() -> None:
    assert engine_needs("of14.multicomponentFluid")[0] == "chemkinToFoam"
    assert engine_needs("gpu.species")[0] == "chemkinToFoam"


def test_an_unknown_engine_needs_nothing() -> None:
    assert engine_needs("no.such") == ()
    assert engine_solver_program("no.such") is None


def test_the_host_check_and_the_estimate_read_the_catalogue() -> None:
    from stokes.api.commands import estimate
    from stokes.run import host_check

    assert host_check.ENGINE_PROGRAMS["coupled.gpu"] == "gpuSimpleFoam"
    assert estimate._ENGINE_PROGRAMS == host_check.ENGINE_PROGRAMS
    assert "coupledSimpleFoamAmgX" not in host_check.ENGINE_PROGRAMS.values()


def test_solve_engines_reports_the_programs(session: Session) -> None:
    reply = session.execute("solve.engines")
    needs = {row["id"]: row["needs"] for row in reply["engines"]}
    assert needs["gpu.pimple"] == ["gpuPimpleFoam"]
    assert needs["coupled.gpu"] == ["gpuSimpleFoam"]
    assert needs["of14.incompressibleFluid"] == ["foamRun"]


class _Probed:
    """A host registry that probed this computer in this session, and contacts nothing."""

    def cached_record(self, name: str) -> dict[str, object] | None:
        if name != "local":
            return None
        utilities = {"foamRun": "C:/of/foamRun.exe", "gpuSimpleFoam": None}
        install = {"id": "of14", "utilities": utilities}
        return {"default_install_id": "of14", "installs": [install]}


def test_the_engine_list_says_what_this_computer_lacks(session: Session) -> None:
    """An assistant picks an engine the host can run without starting a job to find out."""
    session.extensions.pop("hosts", None)
    unprobed = {row["id"]: row for row in session.execute("solve.engines")["engines"]}
    assert unprobed["gpu.simple"]["missing"] is None, "no probe in this session: unknown"
    session.extensions["hosts"] = _Probed()
    rows = {row["id"]: row for row in session.execute("solve.engines")["engines"]}
    assert rows["of14.incompressibleFluid"]["missing"] == []
    assert rows["gpu.simple"]["missing"] == ["gpuSimpleFoam"]
    # A program the probe was not asked about is not reported missing.
    assert rows["gpu.fluid"]["missing"] == []
