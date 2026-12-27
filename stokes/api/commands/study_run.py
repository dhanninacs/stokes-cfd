"""``study.*`` for design points that run CFD (ADR-0016 addendum): what can vary, what a run
measures, pasted points, and a finished point's result in the viewer or as a project.

`study.update` itself is in ``study.py``; with the ``run`` engine it returns at once and
`stokes.api.design_runs` works through the points. :func:`run_engine` and :func:`run_details` are
what it and `study.results` use.

Import rule: as ``study.py``.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError, ValidationError

if TYPE_CHECKING:
    from collections.abc import Callable

    from stokes.api.session import Session
    from stokes.explore.definition import StudyDefinition
    from stokes.explore.study_table import StudyTable
    from stokes.model import Node, Project

STUDY = ParamDef("study", "string", description="Study: id, path (/studies/sweep) or name.")
INDEX = ParamDef("index", "integer", description="The point's index in the design table.")
MAX_PASTED = 1000


class PointHasNoResult(StokesError):
    """A design point that was not solved, or whose result is gone."""

    code = "study.no_result"


# ---------------------------------------------------------------- what can vary, what is measured

_PLACES = (
    ("/physics/parameters/", "parameter"),
    ("/regions/", "flow"),
    ("/physics/materials/", "material"),
    ("/geometry/operations/", "shape"),
    ("/mesh/settings", "mesh"),
    ("/mesh/refinements/", "mesh"),
    ("/geometry/parts/", "mesh"),
    ("/solver/settings", "solver"),
)
"""Path prefix -> the group its quantities are listed under; a quantity elsewhere (a view, a
monitor) does not change a case's answer and is not offered."""


@command("study.inputs", params=(), mutates=False)
def study_inputs(ctx: CommandContext) -> dict[str, Any]:
    """What a study can vary here: ``{inputs: [{parameter, label, group, dimension, unit, value,
    display, expression}]}``, the named parameters first, then every quantity of the case that has
    a value or an expression (a boundary's only those its kind uses; dimensions of bodies made with
    Create). ``parameter`` is what `study.add_variable` takes; ``group`` is parameter, flow,
    material, shape, mesh or solver."""
    project = ctx.session.require_project()
    unread = _unread(project)
    found = [
        entry
        for node in project.nodes()
        for entry in _quantities(project, node)
        if entry["parameter"] not in unread(node)
    ]
    order = [group for _, group in _PLACES]
    found.sort(key=lambda e: order.index(e["group"]))  # stable: tree order within a group
    return {"inputs": found}


def _quantities(project: Project, node: Node) -> list[dict[str, Any]]:  # Any: JSON
    from stokes.api.commands.parameter_table import modelling_units
    from stokes.explore.definition import quantity_dimension, si_quantity
    from stokes.geometry.model import is_rebuildable
    from stokes.geometry.solid_params import unread
    from stokes.model.nodes import QuantityValue
    from stokes.units import format_quantity

    group = next((g for prefix, g in _PLACES if f"{node.path}/".startswith(prefix)), None)
    if group is None or (group == "shape" and not is_rebuildable(node.type)):
        return []
    used = _used_by_kind(node)
    idle = unread(node.type, node.params) if group == "shape" else frozenset()
    out = []
    for name, value in node.params.items():
        if not isinstance(value, QuantityValue) or (used is not None and name not in used):
            continue
        if name.partition(".")[0] in idle:
            continue  # a circle reads no width: varying it changes nothing
        if used is None and not value.expr and value.value == 0.0 and group != "parameter":
            continue  # zero stands for "not set" in the mesh and the material nodes
        if group == "material" and not _material_input(node, name):
            continue
        spec = project.spec_of(node).param(name.split(".")[0])
        dim = quantity_dimension(project, node, name)
        shown = project.display_units
        if group in ("shape", "mesh", "parameter"):
            shown = modelling_units(project, dim.name)
        what = " ".join(filter(None, (str(spec.label or spec.name), name.partition(".")[2])))
        out.append(
            {
                "parameter": node.name if group == "parameter" else f"{node.path}.{name}",
                "label": node.name if group == "parameter" else _label(project, node, name, what),
                "group": group,
                "dimension": dim.name,
                "unit": dim.si_unit,
                "display_unit": dim.unit_for(shown),
                "value": float(value.value),
                "display": format_quantity(
                    si_quantity(float(value.value), dim),
                    dim.unit_for(shown) or None,
                ),
                "expression": value.expr or None,
            }
        )
    return out


def _unread(project: Project) -> Callable[[Node], set[str]]:
    """The quantities this case's solver settings leave unread, by node: a steady run reads no time
    step, a laminar one no starting turbulence, a run without energy no temperature at a boundary
    and, with a constant density, no molar mass or operating pressure. Offering them made a study
    that changes nothing."""
    from stokes.engines.model import SETTINGS_PATH

    settings = project.find(SETTINGS_PATH)
    params = settings.params if settings is not None else {}
    energy = bool(params.get("energy"))
    skip: set[str] = set()
    if not params.get("transient"):
        skip |= {"delta_t", "end_time", "write_time", "average_start"}
    if str(params.get("turbulence") or "laminar") == "laminar":
        skip |= {"initial_velocity", "initial_length_scale"}
    if not energy and str(params.get("density_model") or "constant") == "constant":
        skip |= {"molar_mass", "operating_pressure"}

    def unread(node: Node) -> set[str]:
        if settings is not None and node.id == settings.id:
            return {f"{node.path}.{name}" for name in skip}
        if node.type == "boundary" and not energy:
            return {f"{node.path}.{name}" for name in node.params if "temperature" in name}
        return set()

    return unread


#: A material's bookkeeping, not its behaviour: the temperatures its data is valid between.
#: Varying one changes no case, so a study is not offered it.
_MATERIAL_BOOKKEEPING = frozenset({"T_min", "T_max", "valid_min", "valid_max"})


def _material_input(node: Node, name: str) -> bool:
    """Whether a material's quantity changes the case it is in.

    A property's reference temperature is read only by a law that expands about it (an expansion
    coefficient set); for every other law it is the temperature the value was quoted at.
    """
    if name in _MATERIAL_BOOKKEEPING:
        return False
    if node.type == "property" and name == "reference_temperature":
        slope = node.params.get("expansion_coefficient")
        return bool(getattr(slope, "value", 0.0)) or bool(getattr(slope, "expr", ""))
    return True


def _label(project: Project, node: Node, name: str, what: str) -> str:
    """How a quantity is named in a list: ``inlet: Velocity``, and a material property by its
    material and its words, ``air: specific heat`` (its value) or ``air: density, Reference
    temperature``, not by the node's snake_case name."""
    if node.type != "property":
        return f"{node.name}: {what}"
    parent = project.find(node.path.rpartition("/")[0])
    owner = parent.name if parent is not None else ""
    words = str(node.params.get("kind") or node.name).replace("_", " ")
    return f"{owner}: {words}" if name == "value" else f"{owner}: {words}, {what}"


def _used_by_kind(node: Node) -> set[str] | None:
    """The parameters a boundary's kind reads; None for any other node."""
    from stokes.physics.conditions.catalogue import BY_ID

    if node.type != "boundary":
        return None
    kind = BY_ID.get(str(node.params.get("kind")))
    return set() if kind is None else {use.name for use in kind.uses(node.params)}


@command("study.measures", params=(), mutates=False)
def study_measures(ctx: CommandContext) -> dict[str, Any]:
    """What a run of this case measures, for a study whose engine is ``run``: ``{measures:
    [{expression, label, dimension, unit}]}``. `study.add_response` takes ``expression`` as it is
    or in a formula (``run.pressure_drop * run.flow``). The user's monitors are among them."""
    from stokes.api.design_outputs import measures

    return {"measures": [m.to_json() for m in measures(ctx.session)]}


# ---------------------------------------------------------------- the points


@command(
    "study.add_points",
    params=(
        STUDY,
        ParamDef(
            "points",
            "array",
            description="One object per point, as study.add_point's inputs: values by variable "
            "name, SI numbers or quantity text. At most 1000.",
        ),
    ),
)
def study_add_points(ctx: CommandContext, study: str, points: list[Any]) -> dict[str, Any]:
    """Add many points (a pasted table). All of them or, when one cannot be read, none; the message
    names the row."""
    from stokes.api.commands.study import add_rows

    if not points or len(points) > MAX_PASTED:
        raise ValidationError(f"give 1 to {MAX_PASTED} points; got {len(points)}")
    for number, row in enumerate(points, start=1):
        if not isinstance(row, dict):
            raise ValidationError(f"row {number} is not an object of values by variable name")
    return {"points": add_rows(ctx, study, points)}


def _solved(ctx: CommandContext, study: str, index: int) -> tuple[Path, Any, Any]:
    """``(the copy it was solved in, its note, its run's record)`` of a finished point."""
    import json

    from stokes.api.commands.study import study_folder
    from stokes.api.design_notes import PLACE_RE, notes_of
    from stokes.model.ids import is_id
    from stokes.run.records import RunRecord

    folder = study_folder(ctx, study)
    note = notes_of(folder).get(int(index)) if folder is not None else None
    # The two names become a path, and a project's files are not ours to trust.
    named = note is not None and is_id(note.run) and PLACE_RE.fullmatch(note.place) is not None
    if folder is None or note is None or not named:
        raise PointHasNoResult(f"point {index} has not been solved", details={"index": index})
    place = folder / note.place
    path = place / "runs" / note.run / "record.json"
    try:
        record = RunRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        raise PointHasNoResult(
            f"the result of point {index} is gone; run the point again", details={"index": index}
        ) from exc
    if record.id != note.run:
        raise PointHasNoResult(f"the result of point {index} is damaged; run the point again")
    return place, note, record


@command("study.open_point", params=(STUDY, INDEX), mutates=False)
def study_open_point(ctx: CommandContext, study: str, index: int) -> dict[str, Any]:
    """Put a solved point's run among the project's runs, so Results shows it: ``{run, name,
    shown: true}``. A point with another mesh than the project's (it changed a shape or a cell
    size) cannot be drawn on this one: ``{shown: false, reason}``, and `study.point_project` opens
    it as a project of its own. The project's model is not changed."""
    from stokes.geometry.shapes import cache_dir
    from stokes.mesh.service import MeshService
    from stokes.run.store import RunStore

    place, _note, record = _solved(ctx, study, index)
    store = RunStore.of(ctx.session)
    if store.running() is not None:
        raise ValidationError(
            "a run is going; a point's result can be shown when it has ended", code="run.busy"
        )
    if store.record(record.id) is not None:
        store.promote(record.id)
        return {"run": record.id, "name": record.name, "shown": True}
    mesh = MeshService.of(ctx.session).status()
    if mesh.get("state") != "done" or str(mesh.get("basis") or "") != record.mesh_basis:
        return {
            "run": None,
            "name": "",
            "shown": False,
            "reason": "this point has a mesh of its own, which this project does not have",
        }
    target = store.fields_path(record.id)
    source = cache_dir(place) / target.parent.name / target.name
    if source.is_file() and not source.is_symlink():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    record.name = f"{_name(ctx, study)} {index}"
    record.created = ""  # stamped by `add`: it comes first in the list, as a new run does
    record.origin = None
    store.add(record)
    ctx.session.emit("run.changed", run_id=record.id)
    return {"run": record.id, "name": record.name, "shown": True}


def _name(ctx: CommandContext, study: str) -> str:
    from stokes.explore.definition import find_study

    return find_study(ctx.session.require_project(), study).name


@command(
    "study.point_project",
    params=(
        STUDY,
        INDEX,
        ParamDef(
            "path",
            "string",
            required=False,
            description="The new project's folder; default: beside this one, named after the "
            "study and the point.",
        ),
    ),
    mutates=False,
)
def study_point_project(
    ctx: CommandContext, study: str, index: int, path: str | None = None
) -> dict[str, Any]:
    """Save a solved point as a project of its own: the case with the point's values, its mesh and
    its run. ``{path}``; open it with `project.open`. This project is not changed."""
    from stokes.api.commands.project import _remember
    from stokes.api.commands.study import store_of
    from stokes.explore.definition import find_study, members, resolve_target
    from stokes.model import project_copy as copier
    from stokes.model.folders import check as check_folder
    from stokes.model.persist import load_project, project_dir, save_project

    place, note, _record = _solved(ctx, study, index)
    node = find_study(ctx.session.require_project(), study)
    home = Path(str(ctx.session.project_path))
    name = f"{ctx.session.require_project().name}_{node.name}_{index}"
    target = check_folder(project_dir(Path(path) if path else home.with_name(name)))
    others = {
        f"runs/{p.name}" for p in (place / "runs").iterdir() if p.is_dir() and p.name != note.run
    }
    try:
        copier.copy_project(place, target, skip=others)
    except copier.CopyError as exc:
        raise ValidationError(str(exc), code="project.copy_failed") from exc
    made = load_project(target)
    inputs = store_of(ctx.session).snapshot(node.id).row(int(index)).inputs
    for variable in members(node, "variables", "variable"):
        if variable.name in inputs:
            owner, param = resolve_target(made, str(variable.params.get("parameter")))
            made.set_param(owner.id, param, inputs[variable.name])
    for left in members_of_studies(made):
        made.remove(left)
    made.name = name
    save_project(made, target)
    _remember(target, ctx.session)
    return {"path": str(target)}


def members_of_studies(project: Project) -> list[str]:
    """The studies a project holds, by id: a point's project is one case, not the study again."""
    group = project.find("/studies")
    return [] if group is None else [c.id for c in group.children]


# ---------------------------------------------------------------- for update and results


def run_engine(session: Session, study: Node, *, force: bool) -> Any:  # Any: RunEngine
    """The engine for one `study.update`, refused while the case cannot be solved at all."""
    from stokes.api.design_outputs import measures
    from stokes.api.design_runs import RunEngine
    from stokes.explore.study_table import table_dir

    if session.project_path is None:
        raise ValidationError(
            "save the project first: the points are meshed and solved beside it",
            code="study.unsaved",
        )
    found = session.execute("setup.check")["findings"]
    wrong = next((f for f in found if f["severity"] == "error"), None)
    if wrong is not None:
        raise ValidationError(
            f"this case cannot be solved yet: {wrong['message']}", code="study.not_ready"
        )
    folder = table_dir(Path(session.project_path), study.id)
    return RunEngine(session, folder, measures(session), force=force)


def run_details(folder: Path, definition: StudyDefinition, table: StudyTable) -> dict[str, Any]:
    """What `study.results` adds for solved points: ``details`` (cells, iterations, converged,
    seconds, by index) and ``stale``: the finished points whose case has changed since."""
    from stokes.api.design_notes import notes_of
    from stokes.explore.engine_run import base_key, point_key

    notes = notes_of(folder)
    base = base_key(definition.project, definition.variables)
    stale = [
        row.index
        for row in table.rows
        if row.status == "done"
        and (
            row.index not in notes
            or notes[row.index].key != point_key(base, row.inputs, definition.variables)
        )
    ]
    return {
        "details": {
            str(i): {
                "cells": n.cells,
                "iterations": n.iterations,
                "converged": n.converged,
                "seconds": n.seconds,
            }
            for i, n in notes.items()
        },
        "stale": stale,
    }
