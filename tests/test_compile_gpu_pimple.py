"""The gpu.pimple engine (ADR-0061): the incompressible writer's transient case for gpuPimpleFoam,
with `inletOutlet` at outlets, gpuAMG on request, time-varying inlets and outlets, and a refusal by
name for what gpuPimpleFoam does not implement."""

from __future__ import annotations

import dataclasses

import pytest

from stokes.compile.errors import CompileUnsupported
from stokes.compile.of14 import steps, write
from stokes.compile.snapshot import PatchCondition
from stokes.engines.catalogue import engine
from tests.test_compile_of14 import _turbulent, duct
from tests.test_compile_time_profiles import incompressible as varying


def _transient(**overrides: object):  # type: ignore[no-untyped-def]
    fields: dict[str, object] = {
        "transient": True,
        "delta_t": 0.001,
        "end_time": 0.1,
        "write_interval": 20,
        **overrides,
    }
    return dataclasses.replace(duct(), **fields)


def _gpu(**overrides: object):  # type: ignore[no-untyped-def]
    return _transient(engine="gpu.pimple", **overrides)


def test_the_case_is_the_transient_writers() -> None:
    tree = write(_gpu())
    fv, schemes = tree["system/fvSolution"], tree["system/fvSchemes"]
    assert "PIMPLE" in fv and "nCorrectors     2;" in fv
    assert "pFinal" in fv and "UFinal" in fv
    assert "relaxationFactors" not in fv
    assert "Euler" in schemes
    # the incompressible engine's transient case is the same but for the outlet and the solver
    assert write(_transient())["system/fvSchemes"] == schemes


def test_the_pressure_solver_is_named_gamg_and_gpu_amg_is_asked_for() -> None:
    # in p and in pFinal, and always written: the program's own default is gpuAMG in newer builds
    for chosen, written in (("gpu", "no"), (None, "yes"), ("gpu_amg", "yes")):
        fv = write(_gpu(pressure_solver=chosen))["system/fvSolution"]
        assert "AmgX" not in fv and "solver          GAMG;" in fv
        assert fv.count("gpuAMG") == 2 and fv.count(f"gpuAMG          {written};") == 2
    # the incompressible engine's own GPU pressure is unchanged
    assert "AmgX" in write(_transient(pressure_solver="gpu"))["system/fvSolution"]


def test_an_outlet_is_inlet_outlet() -> None:
    u = write(_gpu())["0/U"]
    assert "inletOutlet" in u and "pressureInletOutletVelocity" not in u


def test_it_runs_gpu_pimple_foam_with_foam_runs_parser() -> None:
    (solve,) = steps(_gpu())
    assert solve["argv"] == ["gpuPimpleFoam"] and solve["parse"] == "foamRun"
    assert "ranks" not in solve and solve["parse_params"] == {"end_time": 0.1}


def test_values_that_vary_in_time_are_written_as_for_foam_run() -> None:
    snap = dataclasses.replace(varying(), engine="gpu.pimple")
    tree = write(snap)
    assert "uniformFixedValue" in tree["0/U"] and "uniformFixedValue" in tree["0/p"]
    with pytest.raises(CompileUnsupported, match="varies in time"):
        write(dataclasses.replace(varying(), engine="gpu.simple", transient=False))


@pytest.mark.parametrize("model", ["kEpsilon", "realizableKE", "kOmegaSST"])
def test_its_turbulence_models_write_final_solvers(model: str) -> None:
    snap = dataclasses.replace(
        _turbulent(engine="gpu.pimple", turbulence=model),
        transient=True,
        delta_t=0.001,
        end_time=0.1,
        write_interval=20,
    )
    tree = write(snap)
    assert "kqRWallFunction" in tree["0/k"] and "nutkWallFunction" in tree["0/nut"]
    assert "Final" in tree["system/fvSolution"].split("PIMPLE")[0].split('"(k|')[-1]
    # plain Gauss transport for k: gpuPimpleFoam takes it, bounded or not
    assert "div(phi,k)" in tree["system/fvSchemes"]
    assert "bounded" not in tree["system/fvSchemes"]


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"transient": False}, "transient runs only"),
        ({"cores": 2}, "one process"),
        ({"energy": True}, "energy"),
    ],
)
def test_what_it_does_not_implement_is_refused(change: dict[str, object], words: str) -> None:
    with pytest.raises(CompileUnsupported, match=words) as caught:
        write(_gpu(**change))
    assert str(caught.value).startswith("gpuPimpleFoam ")
    assert caught.value.details["engine"] == "gpu.pimple"


def test_other_models_and_inlets_are_refused() -> None:
    sa = dataclasses.replace(
        _turbulent(engine="gpu.pimple", turbulence="SpalartAllmaras"),
        transient=True,
        delta_t=0.001,
        end_time=0.1,
    )
    with pytest.raises(CompileUnsupported, match="SpalartAllmaras"):
        write(sa)
    snap = _gpu()
    mass = (
        PatchCondition("inlet", "patch", "mass_flow_inlet", mass_flow=0.01),
        *snap.patches[1:],
    )
    with pytest.raises(CompileUnsupported, match="gpuPimpleFoam has no condition"):
        write(dataclasses.replace(snap, patches=mass))
    cyclic = (*snap.patches, PatchCondition("periodic", "cyclic", "wall"))
    with pytest.raises(CompileUnsupported, match="cyclic"):
        write(dataclasses.replace(snap, patches=cyclic))


def test_the_catalogue_offers_what_the_writer_takes() -> None:
    spec = engine("gpu.pimple")
    assert spec.built and spec.turbulence == ("laminar", "kEpsilon", "realizableKE", "kOmegaSST")
    assert "mass_flow_inlet" not in spec.kinds and "empty" not in spec.kinds
