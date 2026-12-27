"""User-defined monitors as OpenFOAM function objects (ADR-0023 addendum 2026-12-15).

A monitor is one number of interest followed through a run: a field at a point, a surface average,
minimum, maximum, integral, flow rate or drop between two surfaces, a volume average, minimum or
maximum, or the force or moment on walls. `stokes.run.monitor_specs` builds the `MonitorSpec`
records from the model; this module turns them into

* `functions`: the `#includeFunc` calls the solver evaluates **every iteration** (the foamRun
  engines, one region or several);
* `finish_case`: for the engines that cannot evaluate them while solving (coupledSimpleFoam never
  calls the functions, gpuSimpleFoam would copy its fields off the GPU every iteration,
  gpuFluidFoam, gpuVoFFoam and gpuSpeciesFoam copy theirs only when they write), the file
  `system/user_monitors` and a `foamPostProcess` step on the final fields;
* `reading`: where the value is in the file a function writes, as columns and weights, so the
  agent's convergence test and the desktop's plots read the same number from the same file;
* `stop_params`: the criterion for the agent (`stokes_agent.convergence`).

**Every function is one of Foundation 14's own**, read from the install's
`etc/caseDicts/functions` (FoamWin win.19) and each run on a plane channel there (2026-12-15):

* `probes/probes`: `points=((x y z))`, `fields=(p)`; writes `<name>/0/<field>`, one row a step. A
  point in no cell reads `-1.797e+307`, which `NOT_FOUND` recognises.
* `surfaceFieldValue/patchAverage` with `operation=` `areaAverage`, `min`, `max`, or `average` with
  `weightField=phi` (the mass-flow average); `patchIntegrate`; `patchFlowRate`. `patch` takes a
  quoted regular expression, `patch="(inlet|outlet)"`, which is how one function covers several
  boundaries (`patches=(a b)` is refused: "Essential value for keyword 'patch' not set").
* `surfaceFieldValue/patchDifference`: the first average minus the second.
* `volFieldValue/volAverage`, `cellMin`, `cellMax`, `volIntegrate`.
* `probes/interfaceHeight` (two fluids, ADR-0059): the length of the heavier fluid on the line
  through a point along gravity; `height.dat` has two columns a point, the height above the lowest
  boundary on that line and above the point itself (read in `interfaceHeight.C`).
* `fields/mag` with `result=`: `maxMag` is "not available for values of type vector" on a surface,
  so a speed is averaged from its own scalar field. Its template runs at write times only, so the
  call sets `executeControl=timeStep` and `writeControl=none` (nothing extra in the results).
* `forces/forcesIncompressible` (kinematic pressure times `rhoInf`) and `forcesCompressible`: the
  pressure and viscous parts of the force and the moment, 12 numbers a row.

The folder a function writes is `mon_<name>` (`funcName=`): the call's own text as a folder passed
Windows' 260-character path limit for the bulk temperature (`of14.fluid`).

Pure functions of the snapshot; standard library only.
"""

from __future__ import annotations

import dataclasses
import math
import re
from typing import Any

from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.foam import WORD_RE, Dict, FuncInclude, render_file
from stokes.compile.snapshot import MonitorSpec, SolveSnapshot
from stokes.compile.two_phase import ALPHA

#: The folder under `postProcessing/` (and the function's name) of a monitor.
PREFIX = "mon_"
#: The engines whose monitors are read on the final fields instead of during the run.
#: gpuFluidFoam and gpuVoFFoam (ADR-0062 M4) copy their fields off the GPU only when they write
#: them, so a function evaluated every step would read the last written time.
#: gpuSpeciesFoam (ADR-0062 M4b) is built the same way and copies its fields the same way.
GPU_WRITE_ONLY_ENGINES: tuple[str, ...] = ("gpu.fluid", "gpu.vof", "gpu.species")
AFTER_RUN_ENGINES: tuple[str, ...] = (
    "coupled.simple",
    "coupled.gpu",
    "gpu.simple",
    *GPU_WRITE_ONLY_ENGINES,
)
ADJOINT_ENGINE = "of14.adjoint"
#: The adjoint engines (gpuAdjointFoam, ADR-0062 M4b, is the same case on the GPU).
ADJOINT_ENGINES: tuple[str, ...] = (ADJOINT_ENGINE, "gpu.adjoint")
#: The files the after-run evaluation reads, in `system/` or a region's folder there (which
#: already has a `monitors` of its openings, `coupled.regions`), and the steps' name.
MONITORS_FILE = "user_monitors"
FORCES_FILE = "user_forces"
FLUX_NAME = "monitorFlux"
AFTER_RUN_STEP = "user_monitors"
#: A probe in no cell writes about -1.8e307 (`Foam::probes`, measured); anything past this is it.
NOT_FOUND = 1e300
#: Written as `residualControl` when the run must also wait for its monitors (`stop_rule` all):
#: the solver would otherwise end at the residual target whatever they say. The agent then
#: compares the residuals with the user's target itself.
HELD_RESIDUAL_TARGET = 1e-30

SURFACE_OPERATIONS: tuple[str, ...] = (
    "area_average",
    "mass_average",
    "min",
    "max",
    "integral",
    "flow_rate",
    "difference",
)
VOLUME_OPERATIONS: tuple[str, ...] = ("average", "min", "max")
#: What a person may ask for is above; `integral` is the writer's own (a fluid's volume), because
#: the integral of a pressure or a speed over a volume is no number anyone reads.
_VOLUME_FUNCTIONS = {
    "average": "volAverage",
    "min": "cellMin",
    "max": "cellMax",
    "integral": "volIntegrate",
}
#: A point monitor's field that is no field: the depth of the heavier of two fluids there
#: (`probes/interfaceHeight`, ADR-0059).
LIQUID_LEVEL = "liquid_level"
_COMPONENTS = {"U_x": 0, "U_y": 1, "U_z": 2}
_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$")
_NUMBER_OF_FORCES_COLUMNS = 12


@dataclasses.dataclass(frozen=True)
class Reading:
    """Where a monitor's value is: ``postProcessing/<folder>/<time>/<file>``, whose rows are the
    time and then numbers (a vector's brackets dropped). The value is ``sum(weight * column)`` less
    ``offset``, the columns counted after the time, or the length of those columns when
    ``norm``."""

    folder: str
    file: str
    columns: tuple[int, ...]
    weights: tuple[float, ...]
    norm: bool = False
    #: Subtracted from the sum, in the solver's units.
    offset: float = 0.0

    def to_json(self) -> dict[str, Any]:
        return {
            "folder": self.folder,
            "file": self.file,
            "columns": list(self.columns),
            "weights": list(self.weights),
            "norm": self.norm,
            "offset": self.offset,
        }


def after_run(snap: SolveSnapshot) -> bool:
    """Whether this engine's monitors are evaluated on the final fields, not during the run."""
    return snap.engine in AFTER_RUN_ENGINES


def stops_run(snap: SolveSnapshot) -> tuple[MonitorSpec, ...]:
    """The monitors that carry a convergence criterion."""
    return tuple(m for m in snap.user_monitors if m.tolerance > 0 and m.window > 0)


# ---------------------------------------------------------------------- what a case can carry


def validate(snap: SolveSnapshot) -> None:
    """Refuse what the case cannot evaluate, naming the monitor."""
    names: set[str] = set()
    regions = {r.name for r in snap.regions}
    for m in snap.user_monitors:
        if not _NAME_RE.match(m.name):
            raise _invalid(m, "its name is a letter then letters, digits or _ (at most 40)")
        if m.name in names:
            raise _invalid(m, "two monitors have this name")
        names.add(m.name)
        if m.region and m.region not in regions:
            raise _invalid(m, f"the case has no region {m.region!r}")
        _validate_kind(m)
        if m.kind == "force" and snap.engine in GPU_WRITE_ONLY_ENGINES:
            # The after-run forces step builds the incompressible solver's models
            # (`_after_run_case`), which is not this case's solver.
            raise CompileUnsupported(
                f"the monitor {m.name!r} is a force, which {snap.engine} cannot evaluate; remove "
                "it and read the forces in Results after the run, or use an OpenFOAM 14 engine",
                details={"code": "compile.unsupported", "monitor": m.name, "engine": snap.engine},
            )
        if m.kind == "force" and after_run(snap) and snap.regions:
            raise CompileUnsupported(
                f"the monitor {m.name!r} is a force, which {snap.engine} cannot evaluate on a "
                "case with several regions; remove it and read the forces in Results after the "
                "run, or use the of14.fluid engine",
                details={"code": "compile.unsupported", "monitor": m.name, "engine": snap.engine},
            )
    stopping = stops_run(snap)
    if stopping and after_run(snap):
        raise CompileUnsupported(
            f"the monitor {stopping[0].name!r} should end the run, but {snap.engine} reads "
            "monitors only after it has finished; turn its stop off, or use an OpenFOAM 14 engine",
            details={
                "code": "compile.unsupported",
                "monitor": stopping[0].name,
                "engine": snap.engine,
            },
        )
    if stopping and snap.transient:
        raise CompileUnsupported(
            f"the monitor {stopping[0].name!r} should end the run, but a transient run ends at its "
            "end time; turn its stop off, or turn Transient off",
            details={"code": "compile.unsupported", "monitor": stopping[0].name},
        )
    for m in stopping:
        if m.tolerance >= 1 or m.window < 2:
            raise _invalid(m, "its stop needs a tolerance below 1 over 2 iterations or more")


def _validate_kind(m: MonitorSpec) -> None:
    for patch in (*m.patches, *m.against):
        if not WORD_RE.match(patch):
            raise _invalid(m, f"the boundary {patch!r} is not an OpenFOAM word")
    if m.kind == "point":
        if m.position is None or not all(math.isfinite(v) for v in m.position):
            raise _invalid(m, "it needs a position")
    elif m.kind == "surface":
        if m.operation not in SURFACE_OPERATIONS:
            raise _invalid(m, f"{m.operation!r} is not one of {', '.join(SURFACE_OPERATIONS)}")
        if not m.patches or (m.operation == "difference" and not m.against):
            raise _invalid(m, "it needs boundaries (two sets for a difference)")
    elif m.kind == "volume":
        if m.operation not in _VOLUME_FUNCTIONS:
            raise _invalid(m, f"{m.operation!r} is not one of {', '.join(VOLUME_OPERATIONS)}")
    elif m.kind == "force":
        length = math.sqrt(sum(v * v for v in m.direction))
        if not m.patches or not math.isfinite(length) or abs(length - 1) > 1e-6:
            raise _invalid(m, "it needs walls and a direction")
    else:
        raise _invalid(m, f"{m.kind!r} is not a kind of monitor")
    if m.kind != "force" and m.operation != "flow_rate" and not WORD_RE.match(m.field):
        raise _invalid(m, f"{m.field!r} is not a field")


def _invalid(m: MonitorSpec, why: str) -> CompileInvalid:
    return CompileInvalid(
        f"the monitor {m.name!r}: {why}", details={"code": "compile.invalid", "monitor": m.name}
    )


# ---------------------------------------------------------------------- the functions


def functions(snap: SolveSnapshot, region: str | None = None) -> tuple[FuncInclude, ...]:
    """The `#includeFunc` items of the monitors, in order; only ``region``'s when it is given."""
    items: list[FuncInclude] = []
    speeds: set[str] = set()
    for m in snap.user_monitors:
        if region is not None and m.region != region:
            continue
        if _needs_speed(m) and m.region not in speeds:
            speeds.add(m.region)
            # Before the functions that read it: OpenFOAM runs them in the order written.
            items.append(
                FuncInclude(
                    f"mag(funcName={_speed_field(m)}, U, result={_speed_field(m)}, "
                    f"executeControl=timeStep, writeControl=none{_region(m)})",
                    "the speed, for the monitors below",
                )
            )
        items.append(FuncInclude(_call(snap, m), f"monitor {m.name}"))
    return tuple(items)


def _region(m: MonitorSpec) -> str:
    return f", region={m.region}" if m.region else ""


def _needs_speed(m: MonitorSpec) -> bool:
    return m.field == "U_mag" and m.kind in ("surface", "volume") and m.operation != "flow_rate"


def _speed_field(m: MonitorSpec) -> str:
    return f"monitorSpeed_{m.region}" if m.region else "monitorSpeed"


def _base_field(m: MonitorSpec) -> str:
    """The solver's field a monitor reads: `U` for a component, the speed for `U_mag`."""
    if _needs_speed(m):
        return _speed_field(m)
    return "U" if m.field in ("U_mag", *_COMPONENTS) else m.field


def _patch(names: tuple[str, ...]) -> str:
    """`patch=`'s value: the name, or the quoted expression that matches several."""
    return names[0] if len(names) == 1 else '"(' + "|".join(names) + ')"'


def _vector(values: tuple[float, float, float]) -> str:
    return "(" + " ".join(repr(float(v)) for v in values) + ")"


def _call(snap: SolveSnapshot, m: MonitorSpec) -> str:  # noqa: PLR0911 - one return per function
    name, tail = f"{PREFIX}{m.name}", _region(m)
    field = _base_field(m)
    if m.kind == "point":
        assert m.position is not None  # `validate`
        if m.field == LIQUID_LEVEL:
            return (
                f"interfaceHeight(funcName={name}, points=({_vector(m.position)}), alpha={ALPHA})"
            )
        return f"probes(funcName={name}, points=({_vector(m.position)}), fields=({field}){tail})"
    if m.kind == "volume":
        return f"{_VOLUME_FUNCTIONS[m.operation]}(funcName={name}, fields=({field}){tail})"
    if m.kind == "force":
        # `pitchAxis` is a required argument of the template and only enters a moment
        # coefficient, which is not read here.
        shared = f"patches=({' '.join(m.patches)}), CofR={_vector(m.centre)}, pitchAxis=(0 0 1)"
        if m.density > 0:
            return (
                f"forcesIncompressible(funcName={name}, {shared}, rhoInf={float(m.density)!r}"
                f"{tail})"
            )
        # The energy engines' p is absolute: the operating pressure pushes on no net area of a
        # closed body, but would swamp the force on a duct's walls, so it is taken off.
        return f"forcesCompressible(funcName={name}, {shared}, pRef={float(snap.p_ref)!r}{tail})"
    patch = _patch(m.patches)
    if m.operation == "flow_rate":
        # `phi` is the template's own; with two fluids, one fluid's share of it (ADR-0059).
        flux = f", fields=({m.field})" if m.field else ""
        return f"patchFlowRate(funcName={name}, patch={patch}{flux}{tail})"
    if m.operation == "difference":
        return (
            f"patchDifference(funcName={name}, patch1={patch}, patch2={_patch(m.against)}, "
            f"fields=({field}){tail})"
        )
    if m.operation == "integral":
        return f"patchIntegrate(funcName={name}, patch={patch}, fields=({field}){tail})"
    own = {
        "area_average": "",
        "mass_average": ", operation=average, weightField=phi",
        "min": ", operation=min",
        "max": ", operation=max",
    }[m.operation]
    return f"patchAverage(funcName={name}, patch={patch}, fields=({field}){own}{tail})"


# ---------------------------------------------------------------------- where the value is


def reading(m: MonitorSpec) -> Reading:
    """The file and columns of a monitor's value, in the solver's own units."""
    folder = f"{m.region}/{PREFIX}{m.name}" if m.region else f"{PREFIX}{m.name}"
    if m.kind == "force":
        return Reading(folder, "forces.dat", *_force_columns(m))
    columns: tuple[int, ...] = (0,)
    norm = False
    if m.operation != "flow_rate" or m.kind == "point":
        if m.field in _COMPONENTS:
            columns = (_COMPONENTS[m.field],)
        elif m.field == "U_mag" and not _needs_speed(m):
            columns, norm = (0, 1, 2), True
    point = "height.dat" if m.field == LIQUID_LEVEL else _base_field(m)
    file = {"point": point, "volume": "volFieldValue.dat"}.get(
        m.kind, "fieldValueDelta.dat" if m.operation == "difference" else "surfaceFieldValue.dat"
    )
    return Reading(folder, file, columns, (1.0,) * len(columns), norm, m.offset)


def _force_columns(m: MonitorSpec) -> tuple[tuple[int, ...], tuple[float, ...]]:
    """`forces.dat`'s rows are force(pressure viscous) then moment(pressure viscous), each a
    vector (measured on FoamWin 14): columns 0-2, 3-5, 6-8 and 9-11."""
    start = 6 if m.quantity == "moment" else 0
    parts = {"total": (0, 3), "pressure": (0,), "viscous": (3,)}[m.part]
    columns = [start + offset + axis for offset in parts for axis in range(3)]
    weights = [float(m.direction[axis]) for _ in parts for axis in range(3)]
    assert max(columns) < _NUMBER_OF_FORCES_COLUMNS
    return tuple(columns), tuple(weights)


# ---------------------------------------------------------------------- the whole case


def for_writer(snap: SolveSnapshot) -> SolveSnapshot:
    """The snapshot an engine's writer gets: the monitors checked, those read after the run taken
    out of the solver's own functions, and the solver's residual stop held back when the run must
    wait for both (`HELD_RESIDUAL_TARGET`)."""
    if not snap.user_monitors:
        return snap
    if snap.engine in ADJOINT_ENGINES:
        # One primal solve and its adjoint, read by the optimiser: nothing here is for watching.
        return dataclasses.replace(snap, user_monitors=())
    validate(snap)
    if after_run(snap):
        return dataclasses.replace(snap, user_monitors=())
    if snap.stop_rule == "all" and stops_run(snap):
        return _with_residual_target(snap, HELD_RESIDUAL_TARGET)
    return snap


def _with_residual_target(snap: SolveSnapshot, target: float) -> SolveSnapshot:
    regions = tuple(
        dataclasses.replace(r, fluid=dataclasses.replace(r.fluid, residual_target=target))
        if r.fluid is not None
        else r
        for r in snap.regions
    )
    return dataclasses.replace(snap, residual_target=target, regions=regions)


def finish_case(
    snap: SolveSnapshot, files: dict[str, str], steps: list[dict[str, Any]]
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """The case with the monitors' after-run step, or with the solve step told when to stop."""
    if not snap.user_monitors or snap.engine in ADJOINT_ENGINES:
        return files, steps
    if after_run(snap):
        return _after_run_case(snap, files, steps)
    if stops_run(snap):
        steps = [
            {**step, "parse_params": {**step.get("parse_params", {}), "stop": stop_params(snap)}}
            if step["name"] == "solve"
            else step
            for step in steps
        ]
    return files, steps


def stop_params(snap: SolveSnapshot) -> dict[str, Any]:
    """The criterion the agent's solver-log parser applies each iteration."""
    from stokes.compile.of14.multi_region import heat_target

    # A flow with solids goes on until the heat has settled, as its own `residualControl` says
    own = {"heat_target": heat_target(snap.residual_target)} if snap.regions else {}
    return {
        "rule": snap.stop_rule,
        "residual_target": snap.residual_target,
        **own,
        "monitors": [
            {
                "name": m.name,
                "tolerance": m.tolerance,
                "window": m.window,
                **reading(m).to_json(),
            }
            for m in stops_run(snap)
        ],
    }


def _after_run_case(
    snap: SolveSnapshot, files: dict[str, str], steps: list[dict[str, Any]]
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """The monitors' own function files (per region in a multi-region case) and the steps that
    evaluate them on the final fields, before the merge of the regions' fields when there is one.

    **The forces have a file and a step of their own**: they need the viscous stress, so the
    solver's models (without `-solver`, "No valid model for viscous stress calculation"), while
    with `-solver incompressibleFluid` a temperature monitor wrote nothing, because that solver
    has no T (both measured)."""
    files = dict(files)
    added: list[dict[str, Any]] = []
    for region in dict.fromkeys(m.region for m in snap.user_monitors):
        own = tuple(m for m in snap.user_monitors if m.region == region)
        for forces, file in ((False, MONITORS_FILE), (True, FORCES_FILE)):
            chosen = tuple(m for m in own if (m.kind == "force") == forces)
            if not chosen:
                continue
            folder = f"system/{region}" if region else "system"
            path = f"{folder}/{file}"
            items = functions(dataclasses.replace(snap, user_monitors=chosen))
            weighted = [m for m in chosen if m.operation == "mass_average"]
            if weighted:
                # foamPostProcess reads only the fields its functions name in `fields`, and a
                # weight is not one: the average stopped for want of `phi` (measured). A flow
                # rate names it.
                items += (
                    FuncInclude(
                        f"patchFlowRate(funcName={FLUX_NAME}, patch={_patch(weighted[0].patches)}"
                        f"{_region(weighted[0])})",
                        "reads phi, the weight of the averages above",
                    ),
                )
            files[path] = render_file(file, Dict(items), location=folder)
            argv = [
                "foamPostProcess",
                *(["-solver", "incompressibleFluid"] if forces else []),
                "-latestTime",
                *(["-region", region] if region else []),
                "-dict",
                path,
            ]
            name = AFTER_RUN_STEP + ("_forces" if forces else "") + (f"_{region}" if region else "")
            added.append({"name": name, "argv": argv, "timeout_s": 1800})
    merge = next((i for i, s in enumerate(steps) if s.get("action")), len(steps))
    return files, [*steps[:merge], *added, *steps[merge:]]
