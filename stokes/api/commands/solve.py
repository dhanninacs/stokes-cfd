"""The ``solve.*`` commands: the engine list, the settings, and the set-up check (ADR-0011, T-214a).

Three commands, and a deliberate absence:

* ``solve.engines`` — what this build can write and run.
* ``solve.configure`` — create or edit ``/solver/settings``. **One `Composite`**, like
  ``mesh.configure``, so a refusal anywhere leaves the tree untouched: the commands are built
  first and
  pushed as one undo step, and a validation failure while building pushes nothing.
* ``solve.check`` — is this set-up ready to run? The findings `run.start` would raise on, reported
  instead, so a user sees them before pressing Run.

**There is no ``solve.run``.** Starting a run is `run.start` (T-214b), which owns the record; a
``solve.*`` command that started one would be a second entry point to the same machinery.
"""

from __future__ import annotations

from typing import Any

from stokes.api.commands.local_probe import local_programs, local_record
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.engines.catalogue import (
    ENERGY_ENGINE,
    ENGINES,
    GPU_FLUID_ENGINE,
    GPU_SPECIES_ENGINE,
    SPECIES_ENGINES,
    THERMAL_ENGINES,
    engine_needs,
    solves_energy,
)
from stokes.engines.catalogue import engine as find_engine
from stokes.engines.free_surface import FREE_SURFACE_ENGINES, with_free_surface_settings
from stokes.engines.model import SETTINGS_PATH, SOLVER_PATH
from stokes.errors import ValidationError
from stokes.model.ids import stable_id
from stokes.run.errors import SolveInvalid


def _settings(project: Any) -> Any:
    """The solver settings node, or a refusal naming the command that makes one."""
    found = project.find(SETTINGS_PATH)
    if found is None:
        raise SolveInvalid(
            "there are no solver settings; run solve.configure first",
            details={"code": "solve.invalid"},
        )
    return found


@command("solve.engines", params=(), mutates=False)
def solve_engines(ctx: CommandContext) -> dict[str, Any]:
    """Every engine this build knows, with whether it can run and why not.

    **The unbuilt ones are listed**, so a client shows what is coming rather than a shorter
    menu with no
    explanation.

    **`missing` is what this computer's probe found absent** among `needs`, so an assistant
    picks an engine the host can run without starting a job to find out. It is None when no
    probe ran in this session (nothing is contacted here), and says nothing about other hosts:
    `host.check` asks one of those.
    """
    programs = local_programs(record) if (record := local_record(ctx)) is not None else None

    def missing(engine_id: str) -> list[str] | None:
        if programs is None:
            return None
        return [p for p in engine_needs(engine_id) if p in programs and not programs[p]]

    return {
        "engines": [
            {
                "id": spec.id,
                "label": spec.label,
                "built": spec.built,
                "turbulence": list(spec.turbulence),
                "why": spec.why,
                # The programs a host must have to run it: a client marks the engine unavailable
                # on a host that reports one of them missing, as the Mesh card does for meshers.
                "needs": list(engine_needs(spec.id)),
                "missing": missing(spec.id),
            }
            for spec in ENGINES
        ]
    }


# : The settings' own parameters, and the coercions a command applies. `mesh_settings` is the
# pattern.
_VALUES_HELP = "Settings to set, by name; only the ones given change."


def _params(values: dict[str, Any] | None, engine: str | None) -> dict[str, Any]:
    """The name → value map a `Composite` will set, with the checks the schema cannot express.

    **The schema states kinds and defaults; a range is a rule about the model**, so
    `iterations >= 1`,
    `residual_target > 0` and integer `cores` in 1..256 are checked here
    where a message can say why.
    """
    out: dict[str, Any] = {}
    if engine is not None:
        out["engine"] = engine
    out.update(values or {})
    if "engine" in out:
        out["engine"] = find_engine(str(out["engine"])).id
        if "energy" not in out:
            out["energy"] = out["engine"] in (*THERMAL_ENGINES, *SPECIES_ENGINES)
        if out["engine"] == GPU_FLUID_ENGINE:
            # the one density law gpuFluidFoam's engine takes (`compile.of14.gpu_fluid`)
            out.setdefault("density_model", "Boussinesq")
        elif out["engine"] != ENERGY_ENGINE and "density_model" not in out:
            out["density_model"] = "constant"
        find_engine(str(out["engine"]))  # raises SolveInvalid for an unknown id
    if "iterations" in out and int(out["iterations"]) < 1:
        raise ValidationError(
            f"iterations must be at least 1; got {out['iterations']}",
            details={"code": "solve.invalid", "iterations": out["iterations"]},
        )
    if "write_interval" in out and int(out["write_interval"]) < 1:
        raise ValidationError(
            f"write_interval must be at least 1; got {out['write_interval']}",
            details={"code": "solve.invalid", "write_interval": out["write_interval"]},
        )
    if "residual_target" in out and float(out["residual_target"]) <= 0.0:
        raise ValidationError(
            f"residual_target must be positive; got {out['residual_target']}",
            details={"code": "solve.invalid", "residual_target": out["residual_target"]},
        )
    if "cores" in out:
        from stokes.cores import core_count

        out["cores"] = core_count(out["cores"])
    return out


#: The thermal settings that only mean something with the energy equation on (ADR-0027 step a).
THERMAL_ONLY: tuple[str, ...] = ("gravity", "operating_pressure")


def _refuse_thermal_without_energy(wanted: dict[str, Any], current: dict[str, Any]) -> None:
    """Refuse a gravity or operating-pressure value when the energy equation is off.

    **The flow alone does not read them**, so writing them would be a setting that silently does
    nothing; refusing names the switch that makes them count.
    """
    energy_on = bool(wanted.get("energy", current.get("energy", False)))
    named = [name for name in THERMAL_ONLY if name in wanted]
    if wanted.get("engine", current.get("engine")) in FREE_SURFACE_ENGINES:
        named = [name for name in named if name != "gravity"]  # it shapes the surface (ADR-0059)
    if named and not energy_on:
        raise SolveInvalid(
            f"{' and '.join(named)} only apply with the energy equation on; turn energy on first",
            details={"code": "solve.invalid", "settings": named, "energy": False},
        )


def _refuse_energy_on_another_engine(wanted: dict[str, Any], current: dict[str, Any]) -> None:
    """Refuse an energy equation on an engine that does not solve it (ADR-0027 decision 2).

    **The effective values decide**: a configure that sets `energy` alone is judged against the
    engine the node already has, and one that switches the engine away from `of14.fluid` is judged
    against the energy the node already has. Refusing before the push keeps the tree unchanged.
    """
    engine_id = str(wanted.get("engine", current.get("engine", "of14.incompressibleFluid")))
    energy_on = bool(wanted.get("energy", current.get("energy", False)))
    if energy_on and not solves_energy(engine_id):
        raise SolveInvalid(
            f"the energy equation needs the {ENERGY_ENGINE} engine (or coupled.simple's passive "
            f"temperature); this set-up uses {engine_id!r}",
            details={"code": "solve.invalid", "engine": engine_id, "energy": True},
        )


#: The settings whose change can move a transient run's write interval or break its time rules.
_TIME_SETTINGS: tuple[str, ...] = ("transient", "delta_t", "end_time", "write_time")


def _time_value(project: Any, value: Any) -> float | None:  # Any: Project, a wanted value
    """A wanted time in seconds: a number, or quantity text or an expression read as a time; None
    for what does not read (the model's own refusal then names it)."""
    from stokes.errors import StokesError
    from stokes.run.write_cadence import seconds

    found = seconds(value)
    if found is not None or not isinstance(value, str):
        return found
    from stokes.api.commands.boundary_profile import evaluator

    try:
        return evaluator(project)(value, "time")[0]
    except (StokesError, ValueError, ArithmeticError):
        return None


def run_times(project: Any, wanted: dict[str, Any], current: Any) -> None:  # Any: params
    """A transient run's time rules and its write interval (`stokes.run.write_cadence`).

    Refused here, so a client shows the message under the field: a time step longer than the end
    time, and a write interval shorter than one step or longer than the run. And while the write
    interval is still the suggestion (or unset), a change of the run's times moves it to the new
    suggestion; a value the user typed is theirs and is kept.
    """
    from stokes.run.write_cadence import profile_periods, same, seconds, suggest_write_time

    if not any(name in wanted for name in _TIME_SETTINGS):
        return
    transient = bool(wanted.get("transient", current.get("transient", False)))
    if not transient:
        return

    def effective(name: str, default: float) -> float | None:
        if name in wanted:
            return _time_value(project, wanted[name])
        held = seconds(current.get(name))
        return default if held is None else held

    delta_t = effective("delta_t", 0.001)
    end_time = effective("end_time", 1.0)
    if delta_t is None or end_time is None or delta_t <= 0 or end_time <= 0:
        return
    if delta_t > end_time * (1 + 1e-9):
        raise SolveInvalid(
            f"the time step ({delta_t:g} s) is longer than the end time ({end_time:g} s): "
            "shorten the step or run for longer",
            details={"code": "solve.invalid", "delta_t": delta_t, "end_time": end_time},
        )
    if "write_time" in wanted:
        write = _time_value(project, wanted["write_time"])
        if write is not None and write > 0:
            if write < delta_t * (1 - 1e-9):
                raise SolveInvalid(
                    f"save every {write:g} s is shorter than one time step ({delta_t:g} s)",
                    details={"code": "solve.invalid", "write_time": write},
                )
            if write > end_time * (1 + 1e-9):
                raise SolveInvalid(
                    f"save every {write:g} s is longer than the run ({end_time:g} s)",
                    details={"code": "solve.invalid", "write_time": write},
                )
        return
    if "write_interval" in wanted:
        return
    periods = profile_periods(project)
    held = seconds(current.get("write_time")) or 0.0
    old_delta = seconds(current.get("delta_t")) or 0.001
    old_end = seconds(current.get("end_time")) or 1.0
    before = suggest_write_time(old_end, old_delta, periods)
    if held > 0 and not same(held, before):
        return  # the user's own interval
    suggestion = suggest_write_time(end_time, delta_t, periods)
    if suggestion > 0 and not same(suggestion, held):
        wanted["write_time"] = suggestion


def settings_commands(project: Any) -> tuple[str, list[Any]]:  # Any: Project, model commands
    """The settings node's id, and the commands that make it when the project has none."""
    from stokes.model.commands import AddNode

    existing = project.find(SETTINGS_PATH)
    if existing is not None:
        return str(existing.id), []
    target_id = stable_id("n", SETTINGS_PATH)
    commands: list[Any] = []
    if project.find(SOLVER_PATH) is None:
        commands.append(
            AddNode(
                parent="/",
                type="group",
                node_name="solver",
                node_id=stable_id("g", SOLVER_PATH),
            )
        )
    commands.append(
        AddNode(
            parent=SOLVER_PATH,
            type="solver_settings",
            node_name="settings",
            params={},
            node_id=target_id,
        )
    )
    return target_id, commands


@command(
    "solve.configure",
    params=(
        ParamDef("engine", "string", required=False, description="The engine id."),
        ParamDef("values", "object", required=False, description=_VALUES_HELP),
    ),
)
def solve_configure(
    ctx: CommandContext, engine: str | None = None, values: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Create or edit ``/solver/settings``, as one undo step.

    **A refusal anywhere leaves the tree unchanged** — every command is built before any is
    pushed, so
    the settings node cannot end up half-edited.

    **`kOmegaSST` is accepted here and refused by `solve.check` unless the energy equation is on.**
    The brief is explicit about where that
    refusal lives, and the placement is right: the model's enum is the set of models a user may
    *choose*, while "the writer for this one is not built" is a fact about the build that a
    **check**
    reports, next to the other findings that stop a run. A configure-time refusal would also make a
    project saved with `kOmegaSST` impossible to open.
    """
    from stokes.errors import ValidationError
    from stokes.model.commands import Composite, SetParam
    from stokes.run.radiation import settle_engine as settle_radiation

    project = ctx.session.require_project()
    wanted = _params(values, engine)
    existing = project.find(SETTINGS_PATH)
    current = existing.params if existing is not None else {}
    with_free_surface_settings(wanted, current)
    _refuse_energy_on_another_engine(wanted, current)
    _refuse_thermal_without_energy(wanted, current)
    settle_radiation(wanted, current)
    run_times(project, wanted, current)
    target_id, commands = settings_commands(project)
    for name, value in sorted(wanted.items()):
        commands.append(SetParam(node=target_id, param=name, value=value))

    if commands:
        try:
            ctx.session.undo.push(
                Composite(label="solve.configure", commands=list(commands)), project
            )
        except ValidationError as exc:
            # **The model refused a value the catalogue allowed** (a pattern, a range).
            # Surface it as a
            # solve error with the model's own message, so a client sees one error family here —
            # the same shape `mesh.configure` uses.
            raise SolveInvalid(str(exc)) from exc
    ctx.record(engine=wanted.get("engine"), values=wanted, node_id=target_id)

    node = project.find(SETTINGS_PATH)
    if node is None:  # pragma: no cover - the push above either created it or raised
        raise SolveInvalid("the settings node was not created")
    ctx.session.emit("node.changed", node_id=node.id, path=SETTINGS_PATH, param="engine")
    return {"settings": node.id, "path": SETTINGS_PATH, "created": existing is None}


@command("solve.write_suggestion", params=(), mutates=False)
def solve_write_suggestion(ctx: CommandContext) -> dict[str, Any]:
    """How often a transient run should write its fields (`stokes.run.write_cadence`).

    `{write_time, frames, period, current: {write_time, frames}}`: the suggested interval in
    seconds and the frames it gives, the shortest profile period (null without a periodic
    profile), and what the settings write now (`write_time`, or `write_interval` steps of
    `delta_t` when that is zero).
    """
    from stokes.run.write_cadence import frames, profile_periods, seconds, suggest_write_time

    project = ctx.session.require_project()
    settings = project.find(SETTINGS_PATH)
    params = settings.params if settings is not None else {}
    delta_t = seconds(params.get("delta_t")) or 0.001
    end_time = seconds(params.get("end_time")) or 1.0
    periods = [p for p in profile_periods(project) if p > 0]
    suggestion = suggest_write_time(end_time, delta_t, periods)
    held = seconds(params.get("write_time")) or 0.0
    steps = int(params.get("write_interval") or 50)
    now = held if held > 0 else steps * delta_t
    return {
        "write_time": suggestion,
        "frames": frames(end_time, suggestion),
        "period": min(periods) if periods else None,
        "current": {"write_time": now, "frames": frames(end_time, now), "steps": held <= 0},
    }


@command("solve.check", params=(), mutates=False)
def solve_check(ctx: CommandContext) -> dict[str, Any]:
    """Whether the set-up can become a case, with the findings that stop it.

    **Reports rather than raises**, because a check is what a user runs to find out what is
    missing: the
    same conditions that make the snapshot raise are returned as findings naming the node to fix.
    """
    from stokes.mesh.service import MeshService

    project = ctx.session.require_project()
    findings: list[dict[str, Any]] = []
    settings = project.find(SETTINGS_PATH)
    if settings is None:
        findings.append(
            {
                "code": "solve.invalid",
                "severity": "error",
                "message": "there are no solver settings",
                "suggestion": "run solve.configure",
                "nodes": [],
            }
        )
    # **The snapshot's own material rules**, so a set-up that would be refused at solve time is
    # not ready now. The reason is the refusal's, with its code, so a client branches on one family.
    from stokes.run.snapshot import _mesh_tetrahedral, material_problem

    problem = material_problem(ctx.session)
    if problem is not None:
        findings.append(
            {
                "code": problem.code,
                "severity": "error",
                "message": str(problem),
                "suggestion": "give the domain's region a material with a density and a viscosity",
                "nodes": [],
            }
        )
    status = MeshService.of(ctx.session).status()
    if not status.get("result"):
        findings.append(
            {
                "code": "solve.no_mesh",
                "severity": "error",
                "message": "there is no mesh result",
                "suggestion": "Generate the mesh first",
                "nodes": [],
            }
        )
    elif status.get("state") != "done":
        findings.append(
            {
                "code": "solve.no_mesh",
                "severity": "error",
                "message": f"the mesh is {status.get('state')!r}",
                "suggestion": "wait for the mesh, or run it again",
                "nodes": [str(status.get("result"))],
            }
        )
    elif status.get("stale"):
        findings.append(
            {
                "code": "solve.mesh_stale",
                "severity": "warning",
                "message": "the mesh is stale: its settings changed since it was made",
                "suggestion": "mesh again, or run anyway",
                "nodes": [str(status.get("result"))],
            }
        )
    if status.get("state") == "done" and _mesh_tetrahedral(status):
        findings.append(
            {
                "code": "solve.tetrahedra",
                "severity": "warning",
                "message": "this mesh has tetrahedra, on which wall friction and pressure loss "
                "read high at every cell size: up to 4 % in a slow pipe flow, and 6 to 9 % with "
                "the energy equation on",
                "suggestion": "use polyhedra or hexahedra where these figures matter",
                "nodes": [str(status.get("result"))],
            }
        )
    # **The energy equation needs a specific heat and a conductivity** (ADR-0027 decision 3). Asked
    # only with energy on, so a flow-only set-up with a material that lacks them stays ready.
    if settings is not None and bool(settings.params.get("energy")):
        from stokes.run.snapshot import thermal_problem

        thermal = thermal_problem(ctx.session)
        if thermal is not None:
            findings.append(
                {
                    "code": "solve.no_thermal_material",
                    "severity": "error",
                    "message": str(thermal),
                    "suggestion": "give the domain's material a specific heat and a conductivity",
                    "nodes": [],
                }
            )
    # **Energy is refused on an engine that is not built**, and the finding says so rather than
    # letting a run fail at the solver. The engine id decides; the fluid engine is built since
    # ADR-0027 step 5, so this guards a catalogue entry that is listed but not yet runnable.
    if settings is not None and bool(settings.params.get("energy")):
        energy_engine = str(settings.params.get("engine") or "")
        built = any(spec.id == energy_engine and spec.built for spec in ENGINES)
        if not built:
            findings.append(
                {
                    "code": "solve.energy_not_built",
                    "severity": "error",
                    "message": f"the energy equation needs the {ENERGY_ENGINE} writer, "
                    "which is not built yet",
                    "suggestion": "turn the energy equation off to run the flow alone",
                    "nodes": [settings.id],
                }
            )
    if settings is not None:
        findings.extend(_model_findings(settings))
        findings.extend(_viscosity_findings(project, settings))
        findings.extend(_radiation_findings(settings))
    case_basis = ""
    if settings is not None and not any(f["severity"] == "error" for f in findings):
        from stokes.errors import StokesError
        from stokes.run.executors import case_for
        from stokes.run.snapshot import build_solve_snapshot, solve_basis

        try:
            snap = build_solve_snapshot(ctx.session, settings, status)
            case_for(snap)
            case_basis = solve_basis(
                snap,
                str(status.get("basis") or ""),
                str(status.get("job") or ""),
                str(settings.params.get("engine") or ""),
            )
        except StokesError as exc:
            findings.append(
                {
                    "code": exc.code,
                    "severity": "error",
                    "message": str(exc),
                    "suggestion": str(exc),
                    "nodes": [settings.id],
                }
            )
    errors = [finding for finding in findings if finding["severity"] == "error"]
    # **Which finished runs no longer solve this case**, the same comparison `run.start` makes to
    # reuse one; the store keeps it so `run.list` and `run.status` say it too.
    from stokes.run.store import RunStore

    stale = RunStore.of(ctx.session).note_case(str(settings.id) if settings else "", case_basis)
    return {
        "state": "not_ready" if errors else "ready",
        "findings": findings,
        "next": errors[0]["suggestion"] if errors else "run.start",
        "stale_runs": stale,
    }


def _species_message(params: Any, family: str) -> str:  # Any: node params
    """What the species settings cannot be before a mesh exists (ADR-0052), or empty."""
    edc = params.get("combustion_model") == "EDC"
    if params.get("reactions", True) and edc and family != "RAS":
        return "The EDC combustion model needs a RAS turbulence model; choose one or use laminar"
    if params.get("mechanism") == "file" and not str(params.get("mechanism_file") or "").strip():
        return "Name the Cantera YAML mechanism file, or choose a built-in mechanism"
    return ""


def _viscosity_findings(project: Any, settings: Any) -> list[dict[str, Any]]:  # Any: model nodes
    """A non-Newtonian fluid with an engine or a model that cannot take it, before a mesh exists
    (the writer's own rule, `stokes.compile.of14.viscosity.validate`, says it again at compile)."""
    from stokes.api.commands.setup_plan import region_nodes
    from stokes.compile.of14.viscosity import ENGINES as TAKES_LAW
    from stokes.run.viscosity import viscosity_law

    engine = str(settings.params.get("engine") or "of14.incompressibleFluid")
    model = str(settings.params.get("turbulence") or "laminar")
    gas = settings.params.get("density_model") == "perfectGas"
    if engine in TAKES_LAW and model == "laminar" and not gas:
        return []
    why = (
        f"the engine {engine} solves a constant viscosity; use the laminar incompressible or "
        "fluid engine"
        if engine not in TAKES_LAW
        else f"it is a laminar model and {model} is on; choose Laminar"
        if model != "laminar"
        else "it needs a constant or Boussinesq density, not a perfect gas"
    )
    found = []
    for region in region_nodes(project):
        material = project.find(str(region.params.get("material") or ""))
        if material is None or viscosity_law(material, 1.0) is None:
            continue
        message = f"the viscosity of {material.name} follows the strain rate: {why}"
        found.append(
            {
                "code": "solve.non_newtonian",
                "severity": "error",
                "message": message,
                "suggestion": message,
                "nodes": [settings.id, material.id],
            }
        )
    return found


def _radiation_findings(settings: Any) -> list[dict[str, Any]]:  # Any: model node
    """Radiation settings the engine cannot run (ADR-0058), before a mesh exists."""
    from stokes.run.radiation import problem

    message = problem(settings.params)
    if not message:
        return []
    return [
        {
            "code": "solve.radiation",
            "severity": "error",
            "message": message,
            "suggestion": message,
            "nodes": [settings.id],
        }
    ]


def _model_findings(settings: Any) -> list[dict[str, Any]]:  # Any: model node
    """Check the same engine/model contract even before a mesh exists."""
    from stokes.engines.turbulence import model

    params = settings.params
    engine_id = str(params.get("engine") or "of14.incompressibleFluid")
    try:
        spec = find_engine(engine_id)
        turbulence = model(str(params.get("turbulence") or "laminar"))
    except (SolveInvalid, ValueError) as exc:
        message = str(exc)
    else:
        if spec.id not in turbulence.engines:
            message = f"{turbulence.name} is not registered for {spec.id} in Foundation 14"
        elif turbulence.transient_required and not params.get("transient", False):
            message = (
                f"{turbulence.name} requires a transient simulation; "
                "enable Transient simulation and set time step and end time"
            )
        elif params.get("density_model", "constant") == "perfectGas" and (
            spec.id != ENERGY_ENGINE or not params.get("energy")
        ):
            message = "Perfect-gas compressible flow requires the fluid engine and energy equation"
        elif params.get("density_model", "constant") == "Boussinesq" and (
            spec.id not in THERMAL_ENGINES or not params.get("energy")
        ):
            message = "Boussinesq buoyancy requires the fluid engine and energy equation"
        elif spec.id in THERMAL_ENGINES and not params.get("energy"):
            message = (
                "This solver needs heat transfer: switch it on, or choose a solver for flow only "
                "(OpenFOAM 14 · Incompressible flow)"
            )
        elif spec.id in FREE_SURFACE_ENGINES and not params.get("transient", False):
            message = "A free surface needs a transient simulation; enable Transient simulation"
        elif spec.id == GPU_FLUID_ENGINE and not params.get("transient", False):
            message = (
                "gpuFluidFoam's engine runs transient cases only; enable Transient simulation, "
                "or choose the OpenFOAM 14 thermal engine"
            )
        elif spec.id in SPECIES_ENGINES and _species_message(params, turbulence.family):
            message = _species_message(params, turbulence.family)
        elif spec.id == GPU_SPECIES_ENGINE and not params.get("transient", False):
            message = (
                "gpuSpeciesFoam's engine runs transient cases only; enable Transient simulation, "
                "or choose the OpenFOAM 14 species engine"
            )
        else:
            return []
    return [
        {
            "code": "solve.model_configuration",
            "severity": "error",
            "message": message,
            "suggestion": message,
            "nodes": [settings.id],
        }
    ]


@command("solve.turbulence_models", params=(), mutates=False)
def solve_turbulence_models(ctx: CommandContext) -> dict[str, Any]:
    """Foundation 14 registered models and their engine, field and time requirements."""
    from dataclasses import asdict

    from stokes.engines.turbulence import MODELS

    del ctx
    return {"models": [asdict(spec) for spec in MODELS]}
