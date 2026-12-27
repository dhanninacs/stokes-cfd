"""Multi-region conjugate cases on the coupled engines (ADR-0055).

From FoamWin v14.0.0-win.18 coupledSimpleFoam and gpuSimpleFoam both run a case set up for
`foamMultiRun` with no file changed: a `regionSolvers` dictionary in `controlDict`, any number of
fluid regions and solids. Each fluid's flow is solved by the coupled method in turn (on the CPU, or
on the GPU with gpuSimpleFoam), then the temperature of every region, fluids and solids, as one
system with the `coupledTemperature` interfaces written into its matrix.

So this writer is the multi-region writer's case (ADR-0042) with these changes for each fluid:
its `fvSolution` gains a `COUPLED` dictionary with the run's outer iterations and residual target;
its `fvConstraints` (the energy writer's temperature limits) and `0/alphat` (compressible wall
functions) are left out, both needing OpenFOAM's thermo, which the coupled solvers do not build;
its `fvSchemes` gains `div(phi,T)`. The solver chooses the rest from the case (its backend, damping
and the fluid's `rhoCp`, `Pr` and `Prt` from the region's own files). Without `COUPLED` it would
stop at its default 100 outer iterations with no residual target.

The steps:

* `coupled.simple`: `coupledSimpleFoam`, decomposed per region and run over MPI with two or more
  cores (`decomposePar -allRegions`, `reconstructPar -allRegions`; PETSc with hypre);
* `coupled.gpu`: `gpuSimpleFoam`, one process on the GPU;

then each fluid region's monitors on the final fields (`foamPostProcess -region <fluid> -dict
system/<fluid>/monitors`: the solvers solve one stream's flow to the end before the next, so a
monitor of the second stream cannot run during the solve), then the merge of the regions' fields
onto the whole mesh, as the multi-region writer does.

Refused by name: a transient run (the multi-region case is written steady for now, though
coupledSimpleFoam runs several fluids in time from FoamWin win.20), an ideal-gas fluid (the
coupled solvers take constant-density fluids), and everything the multi-region writer refuses. The
agent refuses an install without the solver it needs: win.19 for coupledSimpleFoam's regions,
win.18 for gpuSimpleFoam's (`stokes_agent.jobs.required_release`).
"""

from __future__ import annotations

import dataclasses
from typing import Any

from stokes.compile.coupled import simple as coupled_writer
from stokes.compile.errors import CompileUnsupported
from stokes.compile.foam import Dict, Entry, FuncInclude, Raw, render_file
from stokes.compile.of14 import fluid as fluid_writer
from stokes.compile.of14 import fluid_thermo, multi_region
from stokes.compile.of14.control import stop_function
from stokes.compile.of14.features import refuse_openfoam_only
from stokes.compile.of14.gpu_simple import validate_patches
from stokes.compile.parallel import decompose_par_dict
from stokes.compile.snapshot import MULTI_REGION_ENGINE, SolveSnapshot

ENGINES: tuple[str, ...] = coupled_writer.ENGINES
#: Enters the run basis: a change to the case this writes marks earlier runs stale.
WRITER_VERSION = "coupled-multi-region/1"
#: The CPU solver; its PETSc build runs the regions over MPI.
APPLICATION = coupled_writer.APPLICATION
#: The GPU solver: gpuSimpleFoam's coupled mode (FoamWin win.18, `bin/amgx`).
GPU_APPLICATION = "gpuSimpleFoam"
MERGE_STEP = multi_region.MERGE_STEP
#: The momentum models both solvers implement for a fluid region.
TURBULENCE: tuple[str, ...] = ("laminar", "kEpsilon", "kOmegaSST")


def write(snap: SolveSnapshot) -> dict[str, str]:
    """Every file of the case, by path."""
    _validate(snap)
    files = multi_region.write(dataclasses.replace(snap, engine=MULTI_REGION_ENGINE))
    files["system/controlDict"] = render_file("controlDict", control_dict(snap), location="system")
    for region in snap.regions:
        if region.fluid is None:
            continue
        files[f"system/{region.name}/fvSolution"] = render_file(
            "fvSolution", fv_solution(snap, region.fluid), location="system"
        )
        # `of14.fluid`'s temperature limits (`limitTemperature`) look up OpenFOAM's thermo object,
        # which the coupled solvers do not build: gpuSimpleFoam stopped at start-up with it
        # (measured, win.18). Their temperature is the passive equation's and needs no clamp.
        files[f"system/{region.name}/fvSchemes"] = render_file(
            "fvSchemes", fv_schemes(region.fluid), location="system"
        )
        files.pop(f"system/{region.name}/fvConstraints", None)
        # `alphat` is written with OpenFOAM's compressible wall functions, which the coupled
        # solvers do not load: gpuSimpleFoam stopped reading it (measured, win.18). Both compute
        # alphat from nut and Prt and write it themselves, for OpenFOAM's `wallHeatFlux`.
        files.pop(f"0/{region.name}/alphat", None)
        if region.fluid.monitor_patches:
            files[f"system/{region.name}/monitors"] = render_file(
                "monitors", monitors(region.name, region.fluid), location=f"system/{region.name}"
            )
    if _cores(snap) > 1:
        # One dictionary for the case: `decomposePar -allRegions` reads it for every region.
        files["system/decomposeParDict"] = decompose_par_dict(_cores(snap))
    return files


def control_dict(snap: SolveSnapshot) -> Dict:
    """The multi-region `controlDict` with only the stop function in `functions`.

    Both coupled solvers solve each fluid's flow to the end before the next fluid's, then the
    temperature: a monitor of the second stream run during the first one's solve stopped them
    ("Field phi not found", measured on win.18 with both). So the monitors are evaluated after the
    solve instead, one fluid region at a time (`monitors`, `monitor_steps`).
    """
    base = multi_region._control_dict(dataclasses.replace(snap, engine=MULTI_REGION_ENGINE))
    items: list[Any] = []
    for entry in base.items:
        if isinstance(entry, Entry) and entry.key == "functions":
            items.append(Entry("functions", Dict((stop_function(),))))
            continue
        items.append(entry)
    return Dict(tuple(items))


def monitors(region: str, own: SolveSnapshot) -> Dict:
    """`system/<region>/monitors`: the fluid region's monitors, as `foamPostProcess -dict` reads
    them (the multi-region writer's functions, with `region=`)."""
    functions: list[Any] = []
    for patch in own.monitor_patches:
        functions += [
            FuncInclude(
                f"patchFlowRate(patch={patch}, region={region})",
                f"mass flow rate through {patch}",
            ),
            FuncInclude(
                f"patchAverage(patch={patch}, fields=(p T), region={region})",
                f"area-averaged p and T on {patch}",
            ),
            fluid_writer.bulk_temperature_function(patch, region),
        ]
    # The file IS the functions dictionary: `-dict` reads its entries as the function objects
    # (a `functions { }` wrapper was read as one function without a type; measured).
    return Dict(tuple(functions))


def monitor_steps(snap: SolveSnapshot) -> list[dict[str, Any]]:
    """`foamPostProcess` on the final fields of each fluid region with monitors."""
    return [
        {
            "name": f"monitors_{region.name}",
            "argv": [
                "foamPostProcess",
                "-latestTime",
                "-region",
                region.name,
                "-dict",
                f"system/{region.name}/monitors",
            ],
            "timeout_s": 1800,
        }
        for region in snap.regions
        if region.fluid is not None and region.fluid.monitor_patches
    ]


def fv_schemes(own: SolveSnapshot) -> Dict:
    """A fluid region's `fvSchemes` (the `of14.fluid` one) with `div(phi,T)`: the coupled
    temperature equation's convection, which the energy writer (solving `e`) does not name. The
    coupled single-region writer's scheme. Without it the temperature solve stopped (measured)."""
    base = fluid_writer._fv_schemes(own)
    items: list[Any] = []
    for entry in base.items:
        if isinstance(entry, Entry) and entry.key == "divSchemes" and isinstance(entry.value, Dict):
            kept = tuple(
                i for i in entry.value.items if not (isinstance(i, Entry) and i.key == "div(phi,T)")
            )
            scheme = Entry("div(phi,T)", Raw("Gauss linearUpwind grad(T)"))
            items.append(Entry("divSchemes", Dict((*kept, scheme))))
            continue
        items.append(entry)
    return Dict(tuple(items))


def fv_solution(snap: SolveSnapshot, own: SolveSnapshot) -> Dict:
    """A fluid region's `fvSolution` (the `of14.fluid` one) with `COUPLED` appended."""
    base = fluid_writer._fv_solution(own)
    return Dict((*base.items, Entry("COUPLED", coupled_dict(snap))))


def coupled_dict(snap: SolveSnapshot) -> Dict:
    """`COUPLED`: the outer iterations and the residual target; the solver picks the rest."""
    target = snap.residual_target
    return Dict(
        (
            Entry("nOuterIterations", int(snap.iterations)),
            Entry(
                "residualControl",
                Dict((Entry("U", target), Entry("p", target), Entry("T", target))),
            ),
        )
    )


def steps(snap: SolveSnapshot, region_order: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """Solve (decomposed by region above one core on the CPU), then merge the regions."""
    _validate(snap)
    cores = _cores(snap)
    gpu = coupled_writer.is_gpu(snap)
    run: list[dict[str, Any]] = []
    if cores > 1:
        run.append(
            {"name": "decomposePar", "argv": ["decomposePar", "-allRegions"], "timeout_s": 900}
        )
    run.append(
        {
            "name": "solve",
            "argv": [GPU_APPLICATION if gpu else APPLICATION],
            **({"ranks": cores} if cores > 1 else {}),
            "timeout_s": 7200,
            "parse": "foamRun",
            "parse_params": {"end_time": snap.iterations},
        }
    )
    if cores > 1:
        run.append(
            {
                "name": "reconstructPar",
                "argv": ["reconstructPar", "-allRegions"],
                "timeout_s": 1800,
            }
        )
    run += monitor_steps(snap)
    if region_order:
        run.append(
            {
                "name": MERGE_STEP,
                "argv": [],
                "timeout_s": 900,
                "action": {"op": "merge_regions", "regions": list(region_order)},
            }
        )
    return run


def basis(snap: SolveSnapshot) -> str:
    """This writer's part of the run basis."""
    return f"{WRITER_VERSION}:{snap.engine}:{snap.turbulence}"


def _cores(snap: SolveSnapshot) -> int:
    """The ranks the run uses: one process drives the GPU."""
    return 1 if coupled_writer.is_gpu(snap) else max(1, int(snap.cores))


def _validate(snap: SolveSnapshot) -> None:
    if snap.engine not in ENGINES:
        raise CompileUnsupported(
            f"engine {snap.engine!r} is not written by the coupled multi-region writer",
            details={"code": "compile.unsupported", "engine": snap.engine},
        )
    if snap.transient:
        raise CompileUnsupported(
            "a multi-region case is written steady for now, on every engine; turn Transient off "
            "(a single-region case runs in time on coupled.simple)",
            details={"code": "compile.unsupported", "engine": snap.engine, "transient": True},
        )
    for region in snap.regions:
        own = region.fluid
        if own is None:
            unheld = next((w for w in region.walls if w.thermal != "fixedValue"), None)
            if unheld is not None:
                raise CompileUnsupported(
                    f"the coupled solvers keep a solid's outer wall at a temperature or adiabatic; "
                    f"{unheld.name!r} has a heat flux or convection. Use the fluid engine",
                    details={"code": "compile.unsupported", "patch": unheld.name},
                )
            continue
        if fluid_thermo.is_gas(own):
            raise CompileUnsupported(
                f"the fluid region {region.name!r} is an ideal gas; the coupled solvers take "
                "constant-density fluids. Use the of14.multiRegion engine (foamMultiRun)",
                details={
                    "code": "compile.unsupported",
                    "engine": snap.engine,
                    "region": region.name,
                },
            )
        refuse_openfoam_only(
            own.patches,
            own.initial,
            "the coupled solver",
            "use the of14.fluid engine for this case",
            snap.engine,
        )
        if coupled_writer.is_gpu(snap):
            validate_patches(own.patches, coupled_writer.GPU_ALTERNATIVE, snap.engine, coupled=True)
        if own.turbulence not in TURBULENCE:
            raise CompileUnsupported(
                f"the coupled solvers implement {', '.join(TURBULENCE)}; the fluid region "
                f"{region.name!r} uses {own.turbulence!r}",
                details={"code": "compile.unsupported", "turbulence": own.turbulence},
            )
