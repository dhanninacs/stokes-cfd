"""The `coupled.gpu` conjugate writer: one fluid region and its solids as one case (ADR-0049).

coupledSimpleFoam's conjugate mode (`COUPLED/solidRegions`, run with `-region <fluid>`) solves the
fluid's velocity and pressure as one coupled system and the temperature of the fluid **and every
solid** as one more system, the interfaces written into its matrix; both on the GPU with AmgX. It
reads the multi-region layout `splitMeshRegions` writes (ADR-0042), so this writer is the
multi-region case with the fluid region written by the coupled writer instead of `of14.fluid`:

* `<fluid>`'s files are the coupled writer's case for the fluid region's own snapshot, moved under
  `0/<fluid>/`, `constant/<fluid>/` and `system/<fluid>/`, and its `COUPLED` gains `solidRegions`,
  the fluid's `rhoCp` and the conjugate solve on AmgX. The interface walls (`thermal == "coupled"`)
  are `fixedValue`: the solve sets them to the interface temperature after each solve.
* each solid gets its temperature (interfaces `fixedValue` too, outer faces adiabatic) and its
  `physicalProperties` with `kappa`, which the solver reads.
* one `controlDict` (the AmgX build, steady iterations, the fluid's monitors with `region=`), then
  the steps: the solver on the fluid region, its monitors on the final fields, and the merge of the
  regions' fields onto the whole mesh (`stokes_agent.regions`), as the multi-region writer does.

Refused by name: more or fewer than one fluid region, no solid, a solid sharing a wall with
another solid (the conjugate solve couples fluid-solid interfaces only), a transient run, and
everything the coupled writer refuses for the fluid (gravity with energy, among others).
"""

from __future__ import annotations

import dataclasses
from typing import Any

from stokes.compile.coupled import simple as coupled_writer
from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.foam import Dict, Entry, FuncInclude, Raw, Word, render_file
from stokes.compile.of14 import fluid as fluid_writer
from stokes.compile.of14 import multi_region
from stokes.compile.of14.control import stop_function
from stokes.compile.snapshot import RegionCase, SolveSnapshot

ENGINE = coupled_writer.GPU_ENGINE
#: Enters the run basis: a change to the case this writes marks earlier conjugate runs stale.
WRITER_VERSION = "coupled-conjugate/1"
#: The merge step's name, shared with the multi-region writer (the agent action is the same).
MERGE_STEP = multi_region.MERGE_STEP


def write(snap: SolveSnapshot) -> dict[str, str]:
    """Every file of the case, by path."""
    fluid, solids = _validate(snap)
    assert fluid.fluid is not None  # _validate
    own = _fluid_snapshot(fluid)
    files: dict[str, str] = {
        "system/controlDict": render_file(
            "controlDict", _control_dict(snap, fluid), location="system"
        ),
    }
    for path, text in coupled_writer.write(own).items():
        if path in ("system/controlDict", "system/decomposeParDict"):
            continue
        folder, rest = path.split("/", 1)
        files[f"{folder}/{fluid.name}/{rest}"] = (
            render_file("fvSolution", _fv_solution(own, solids), location="system")
            if path == "system/fvSolution"
            else text
        )
    # The case-level dictionaries a multi-region case carries (no solver reads them here).
    files["system/fvSchemes"] = render_file(
        "fvSchemes", multi_region._solid_schemes(), location="system"
    )
    files["system/fvSolution"] = render_file("fvSolution", Dict(()), location="system")
    for solid in solids:
        files.update(_solid_files(solid))
    return files


def steps(snap: SolveSnapshot, region_order: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """The solver on the fluid region, its monitors, then the merge onto the whole mesh."""
    fluid, _ = _validate(snap)
    run: list[dict[str, Any]] = [
        {
            "name": "solve",
            "argv": [coupled_writer.GPU_APPLICATION, "-region", fluid.name],
            "timeout_s": 7200,
            "parse": "foamRun",
            "parse_params": {"end_time": snap.iterations},
        },
        {
            "name": "monitors",
            "argv": ["foamPostProcess", "-latestTime", "-region", fluid.name],
            "timeout_s": 1800,
        },
    ]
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


# ------------------------------------------------------------------------------- checks


def _validate(snap: SolveSnapshot) -> tuple[RegionCase, list[RegionCase]]:
    if snap.engine != ENGINE:
        raise CompileUnsupported(
            f"engine {snap.engine!r} is not written by the coupled conjugate writer",
            details={"code": "compile.unsupported", "engine": snap.engine},
        )
    if snap.transient:
        raise CompileUnsupported(
            "the coupled solver is steady-state only; turn Transient off",
            details={"code": "compile.unsupported", "engine": ENGINE, "transient": True},
        )
    fluids = [r for r in snap.regions if r.fluid is not None]
    solids = [r for r in snap.regions if r.fluid is None]
    if len(fluids) != 1:
        raise CompileUnsupported(
            f"the GPU solver's conjugate heat transfer takes one fluid region and its solids; this "
            f"mesh has {len(fluids)} fluid regions. Use the of14.multiRegion engine (foamMultiRun) "
            "for several fluid streams",
            details={"code": "compile.unsupported", "engine": ENGINE, "fluids": len(fluids)},
        )
    if not solids:
        raise CompileInvalid(
            "a conjugate case needs at least one solid region", details={"code": "compile.invalid"}
        )
    solid_names = {s.name for s in solids}
    for solid in solids:
        fluid_writer._word_or_refuse(solid.name, "region name")
        if not (solid.rho > 0 and solid.cp > 0 and solid.kappa > 0):
            raise CompileInvalid(
                f"the solid region {solid.name!r} needs a positive density, specific heat and "
                "conductivity",
                details={"code": "compile.invalid", "region": solid.name},
            )
        touching = sorted(set(solid.neighbours) & solid_names)
        if touching:
            raise CompileUnsupported(
                f"the solid {solid.name!r} shares a wall with the solid {touching[0]!r}; the GPU "
                "solver couples fluid-solid walls only. Use the of14.multiRegion engine",
                details={"code": "compile.unsupported", "engine": ENGINE, "region": solid.name},
            )
    fluid_writer._word_or_refuse(fluids[0].name, "region name")
    return fluids[0], solids


def _fluid_snapshot(fluid: RegionCase) -> SolveSnapshot:
    """The fluid region's own case for the coupled writer: the GPU engine, one rank, and the
    interface walls fixed (the conjugate solve sets them)."""
    assert fluid.fluid is not None
    own = fluid.fluid
    patches = tuple(
        dataclasses.replace(p, thermal="fixedValue", temperature=own.T_ref)
        if p.thermal == "coupled"
        else p
        for p in own.patches
    )
    snap = dataclasses.replace(own, engine=ENGINE, cores=1, patches=patches, energy=True)
    coupled_writer.validate(snap)
    return snap


# ------------------------------------------------------------------------------- dictionaries


def _fv_solution(own: SolveSnapshot, solids: list[RegionCase]) -> Dict:
    """The coupled writer's `fvSolution` with the conjugate keys added to `COUPLED`."""
    base = coupled_writer.fv_solution(own)
    items: list[Any] = []
    for entry in base.items:
        if isinstance(entry, Entry) and entry.key == "COUPLED" and isinstance(entry.value, Dict):
            extra = (
                Entry("solidRegions", Raw("(" + " ".join(s.name for s in solids) + ")")),
                Entry("rhoCp", own.rho * own.cp),
                Entry("conjugateSolver", Word("AmgX")),
                Entry("conjugateTolerance", 1e-9),
                Entry("conjugateMaxIter", 2000),
            )
            items.append(Entry("COUPLED", Dict(tuple(entry.value.items) + extra)))
            continue
        items.append(entry)
    return Dict(tuple(items))


def _control_dict(snap: SolveSnapshot, fluid: RegionCase) -> Dict:
    """One `controlDict`: steady iterations and the fluid's monitors on its region."""
    assert fluid.fluid is not None
    monitors: list[Any] = []
    for patch in fluid.fluid.monitor_patches:
        monitors.append(
            FuncInclude(
                f"patchFlowRate(patch={patch}, region={fluid.name})",
                f"mass flow rate through {patch}",
            )
        )
        monitors.append(
            FuncInclude(
                f"patchAverage(patch={patch}, fields=(p T), region={fluid.name})",
                f"area-averaged p and T on {patch}",
            )
        )
    return Dict(
        (
            Entry("application", Word(coupled_writer.APPLICATION)),
            Entry("startFrom", Word("startTime")),
            Entry("startTime", 0),
            Entry("stopAt", Word("endTime")),
            Entry("endTime", snap.iterations),
            Entry("deltaT", 1),
            Entry("writeControl", Word("timeStep")),
            Entry("writeInterval", snap.write_interval),
            Entry("purgeWrite", 2),
            Entry("writeFormat", Word("ascii")),
            Entry("writePrecision", 8),
            Entry("writeCompression", Word("off")),
            Entry("timeFormat", Word("general")),
            Entry("timePrecision", 6),
            Entry("runTimeModifiable", False),
            Entry("functions", Dict((stop_function(), *monitors))),
        )
    )


def _solid_files(region: RegionCase) -> dict[str, str]:
    """The multi-region writer's solid, its interfaces `fixedValue` (the conjugate solve sets them)
    rather than `coupledTemperature`, which only foamMultiRun's region coupling evaluates."""
    files = multi_region._solid_files(region)
    path = f"0/{region.name}/T"
    files[path] = files[path].replace("coupledTemperature;", "fixedValue;")
    return files
