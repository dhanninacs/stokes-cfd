"""The `coupled.gpu` conjugate writer (ADR-0049): one fluid and its solids as one case."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from stokes.compile.coupled import conjugate
from stokes.compile.coupled import simple as coupled_writer
from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.snapshot import RegionCase, SolveSnapshot
from stokes.run.executors import case_for
from tests.test_compile_coupled import store  # noqa: F401 - the agent fixture
from tests.test_multi_region_case import fluid


def case(*, solids: int = 1, fluids: int = 1) -> SolveSnapshot:
    """A heated stream through a solid block; `solids`/`fluids` add more of either."""
    regions: list[RegionCase] = []
    for index in range(fluids):
        name = "water" if index == 0 else f"water{index}"
        own = fluid(name, f"{name}_in", f"{name}_out", 300.0)
        # The fixture's interface patch is called `<fluid>_to_wall`; name it for the solid.
        own = replace(
            own,
            patches=tuple(
                replace(p, name=f"{name}_to_block") if p.thermal == "coupled" else p
                for p in own.patches
            ),
        )
        regions.append(RegionCase(name, "fluid", fluid=own, neighbours=("block",)))
    for index in range(solids):
        name = "block" if index == 0 else f"block{index}"
        regions.append(
            RegionCase(
                name,
                "solid",
                rho=2700.0,
                cp=900.0,
                kappa=200.0,
                T_init=320.0,
                patches=("heater", "water_in", "water_out"),
                neighbours=tuple(r.name for r in regions if r.fluid is not None),
            )
        )
    lead = regions[0].fluid
    assert lead is not None
    return replace(
        lead,
        engine=coupled_writer.GPU_ENGINE,
        regions=tuple(regions),
        region_order=tuple(r.name for r in regions),
        cores=1,
    )


def test_writes_the_fluid_under_its_region_with_the_conjugate_keys() -> None:
    files = conjugate.write(case())
    solution = files["system/water/fvSolution"]
    assert "solidRegions" in solution and "(block)" in solution
    assert "conjugateSolver" in solution and "AmgX" in solution
    assert f"rhoCp           {998.0 * 4182.0}" in solution or "rhoCp" in solution
    assert "linearSolver" in solution
    for path in ("0/water/U", "0/water/p", "0/water/T", "system/water/fvSchemes"):
        assert path in files
    assert "system/controlDict" in files
    assert "system/water/controlDict" not in files
    # The fluid's interface is fixed; the solve sets it to the interface temperature.
    temperature = files["0/water/T"]
    block = temperature.split("water_to_block", 1)[1].split("}", 1)[0]
    assert "fixedValue" in block


def test_solid_interfaces_are_fixed_and_carry_kappa() -> None:
    files = conjugate.write(case())
    temperature = files["0/block/T"]
    assert "coupledTemperature" not in temperature
    assert "block_to_water" in temperature
    assert "fixedValue" in temperature
    assert "kappa" in files["constant/block/physicalProperties"]


def test_control_dict_runs_the_gpu_build_and_monitors_the_fluid() -> None:
    control = conjugate.write(case())["system/controlDict"]
    assert "coupledSimpleFoam" in control
    assert "region=water" in control


def test_steps_solve_the_fluid_region_then_merge() -> None:
    steps = conjugate.steps(case(), ("water", "block"))
    assert steps[0]["argv"] == ["coupledSimpleFoamAmgX", "-region", "water"]
    assert steps[1]["argv"] == ["foamPostProcess", "-latestTime", "-region", "water"]
    assert steps[2]["action"] == {"op": "merge_regions", "regions": ["water", "block"]}


def test_executor_routes_regions_on_the_gpu_engine_to_the_conjugate_writer() -> None:
    files, steps = case_for(case())
    assert "system/water/fvSolution" in files
    assert steps[0]["argv"][0] == "coupledSimpleFoamAmgX"


def test_two_solids_are_written() -> None:
    snap = case(solids=2)
    files = conjugate.write(snap)
    assert "0/block1/T" in files
    assert "(block block1)" in files["system/water/fvSolution"]


def test_refuses_two_fluids() -> None:
    with pytest.raises(CompileUnsupported, match="one fluid region"):
        conjugate.write(case(fluids=2))


def test_refuses_no_solid() -> None:
    with pytest.raises(CompileInvalid, match="solid"):
        conjugate.write(case(solids=0))


def test_refuses_solid_touching_solid() -> None:
    snap = case(solids=2)
    regions = tuple(
        replace(r, neighbours=(*r.neighbours, "block1")) if r.name == "block" else r
        for r in snap.regions
    )
    with pytest.raises(CompileUnsupported, match="fluid-solid walls only"):
        conjugate.write(replace(snap, regions=regions))


def test_refuses_transient() -> None:
    with pytest.raises(CompileUnsupported, match="steady"):
        conjugate.write(replace(case(), transient=True))


def test_basis_names_the_writer() -> None:
    assert conjugate.basis(case()).startswith(conjugate.WRITER_VERSION)


def test_the_conjugate_steps_pass_the_agent_boundary(store: Any) -> None:  # noqa: F811
    from stokes_agent.jobs import JobBadParams, Step

    jobstore, env = store
    for step in conjugate.steps(case()):
        jobstore._check_argv(Step(step["name"], tuple(step["argv"])), env)
    for bad in (
        ("coupledSimpleFoamAmgX", "-region", "../etc"),
        ("coupledSimpleFoamAmgX", "-region"),
        ("foamPostProcess", "-region", "a/b", "-latestTime"),
    ):
        with pytest.raises(JobBadParams):
            jobstore._check_argv(Step("x", bad), env)
