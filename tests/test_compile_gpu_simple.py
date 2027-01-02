"""The gpu.simple engine (ADR-0054): the incompressible case for gpuSimpleFoam, SIMPLEC as on the
CPU, with `inletOutlet` at outlets, gpuAMG unless AmgX is asked for, and a refusal by name for what
gpuSimpleFoam does not implement."""

from __future__ import annotations

import dataclasses

import pytest

from stokes.compile.errors import CompileUnsupported
from stokes.compile.of14 import steps, write
from stokes.compile.snapshot import PatchCondition
from stokes.engines.catalogue import engine
from tests.test_compile_of14 import _turbulent, duct
from tests.test_solver_relaxation import relaxation


def _gpu(**overrides: object):  # type: ignore[no-untyped-def]
    return dataclasses.replace(duct(), engine="gpu.simple", **overrides)


def test_the_case_is_the_cpu_engines_simplec() -> None:
    fv = write(_gpu())["system/fvSolution"]
    assert "consistent      yes;" in fv
    # the equations by 0.9 and the pressure not at all, as the CPU engine has it
    assert relaxation(fv) == relaxation(write(duct())["system/fvSolution"])
    assert "fields" not in relaxation(fv) and "0.9" in relaxation(fv)
    assert "solver          GAMG;" in fv and "AmgX" not in fv


def test_the_users_factors_replace_its_own() -> None:
    fv = write(_gpu(relax_pressure=0.2, relax_velocity=0.5))["system/fvSolution"]
    assert "p 0.2" in relaxation(fv) and "U 0.5" in relaxation(fv)


def test_an_outlet_is_inlet_outlet() -> None:
    u = write(_gpu())["0/U"]
    assert "inletOutlet" in u and "pressureInletOutletVelocity" not in u
    assert "pressureInletOutletVelocity" in write(duct())["0/U"]


@pytest.mark.parametrize(("chosen", "written"), [("gpu_amg", "yes"), ("gpu", "no"), (None, "yes")])
def test_the_p_dictionary_always_says_which_gpu_solver(chosen: str | None, written: str) -> None:
    """Never left to the program: its default is AmgX in some builds and gpuAMG in others."""
    fv = write(_gpu(pressure_solver=chosen))["system/fvSolution"]
    assert fv.count("gpuAMG") == 1 and f"gpuAMG          {written};" in fv
    assert "gpuAMG" not in write(duct())["system/fvSolution"]


def test_it_runs_gpu_simple_foam_with_foam_runs_parser() -> None:
    (solve,) = steps(_gpu())
    assert solve["argv"] == ["gpuSimpleFoam"] and solve["parse"] == "foamRun"
    assert "ranks" not in solve


@pytest.mark.parametrize("model", ["kEpsilon", "realizableKE", "kOmegaSST"])
def test_its_turbulence_models_write(model: str) -> None:
    tree = write(_turbulent(engine="gpu.simple", turbulence=model))
    assert "kqRWallFunction" in tree["0/k"] and "nutkWallFunction" in tree["0/nut"]
    if model == "kOmegaSST":  # win.18 (ADR-0055): the agent holds it to that release
        assert "omegaWallFunction" in tree["0/omega"]


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"transient": True, "delta_t": 1e-3, "end_time": 0.1}, "steady"),
        ({"cores": 2}, "one process"),
        ({"energy": True}, "energy"),
    ],
)
def test_what_it_does_not_implement_is_refused(change: dict[str, object], words: str) -> None:
    with pytest.raises(CompileUnsupported, match=words):
        write(_gpu(**change))


def test_other_models_and_inlets_are_refused() -> None:
    with pytest.raises(CompileUnsupported, match="SpalartAllmaras"):
        write(_turbulent(engine="gpu.simple", turbulence="SpalartAllmaras"))
    snap = _gpu()
    mass = (
        PatchCondition("inlet", "patch", "mass_flow_inlet", mass_flow=0.01),
        *snap.patches[1:],
    )
    with pytest.raises(CompileUnsupported, match="mass_flow_inlet"):
        write(dataclasses.replace(snap, patches=mass))
    cyclic = (*snap.patches, PatchCondition("periodic", "cyclic", "wall"))
    with pytest.raises(CompileUnsupported, match="cyclic"):
        write(dataclasses.replace(snap, patches=cyclic))


def test_the_catalogue_offers_what_the_writer_takes() -> None:
    spec = engine("gpu.simple")
    assert spec.built and spec.turbulence == ("laminar", "kEpsilon", "realizableKE", "kOmegaSST")
    assert "mass_flow_inlet" not in spec.kinds and "empty" not in spec.kinds
