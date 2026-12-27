"""The Parameters window's commands (ADR-0065): which parameters there are, what follows each, any
field of the case made one, and one taken out without leaving broken expressions.

A named parameter was always usable in any quantity's expression; nothing said where it was used,
and making one out of a field that had a number took three steps in the right order. These are the
same steps as one, undone as one.

``parameter.table``     every named parameter with its value, its expression and what follows it
``parameter.promote``   a field of the case becomes a parameter, and follows it
``parameter.rename``    a new name, in the expressions that use it too
``parameter.remove``    a parameter goes; what followed it keeps its value

Import rule: the model and units; nothing heavier.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError, ValidationError
from stokes.model import (
    AddNode,
    Command,
    Composite,
    QuantityValue,
    RemoveNode,
    RenameNode,
    SetParam,
)
from stokes.model.project import PARAMETERS_PATH
from stokes.units import format_quantity

if TYPE_CHECKING:
    from collections.abc import Iterator

    from stokes.model import Node, Project

SHAPE = "/geometry/operations/"
MESH = "/mesh/"


@command("parameter.table", params=(), mutates=False)
def parameter_table(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """Every named parameter: ``{parameters: [{name, id, path, description, dimension, unit, value,
    display, expression, status, error, used_by: [{node, path, name, parameter, label}],
    changes}]}``. ``display`` is in the project's units, ``used_by`` the quantities whose own
    expression names it, and ``changes`` what a new value makes again through all that follows it:
    shape, mesh or nothing (null)."""
    project = ctx.session.require_project()
    uses: dict[str, list[dict[str, str]]] = {}
    for node, field, quantity in _quantities(project):
        for target in _names(project, node, quantity):
            uses.setdefault(target, []).append(_use(project, node, field))
    group = project.find(PARAMETERS_PATH)
    rows = []
    for node in group.children if group is not None else ():
        value = node.params.get("value")
        if node.type != "parameter" or not isinstance(value, QuantityValue):
            continue
        dim = project.param_dimension(node, project.spec_of(node).param("value"))
        unit = dim.unit_for(modelling_units(project, dim.name))
        rows.append(
            {
                "name": node.name,
                "id": node.id,
                "path": node.path,
                "description": str(node.params.get("description") or ""),
                "dimension": dim.name,
                "unit": unit,
                "value": value.value,
                "display": format_quantity(project.value_of(node.id, "value"), unit or None),
                "expression": value.expr,
                "status": node.status,
                "error": node.meta.get("error"),
                "used_by": uses.get(node.id, []),
                "changes": _changes(project, node),
            }
        )
    return {"parameters": rows}


@command(
    "parameter.promote",
    params=(
        ParamDef(
            "parameter",
            "string",
            description="The field, as study.inputs names it: <node path or id>.<parameter> "
            "('/geometry/operations/disc.radius', '/regions/fluid/boundaries/inlet.velocity').",
        ),
        ParamDef(
            "name",
            "string",
            required=False,
            description="The new parameter's name; default from the node's and the field's.",
        ),
        ParamDef("description", "string", required=False, default=""),
        ParamDef("node_id", "string", required=False, description="Reuse an id (journals)."),
    ),
)
def parameter_promote(
    ctx: CommandContext,
    parameter: str,
    name: str | None = None,
    description: str = "",
    node_id: str | None = None,
) -> dict[str, Any]:  # Any: JSON
    """Make a field of the case a named parameter: the parameter takes the field's value (or its
    expression) and the field follows the parameter. One undo step."""
    project = ctx.session.require_project()
    node, field = _field(project, parameter)
    value = node.params[field]
    if value.expr and _names(project, node, value):
        others = [project.get(i).name for i in _names(project, node, value)]
        if value.expr.strip() in others:
            raise ValidationError(
                f"{node.name}'s {field} already follows the parameter {value.expr.strip()}",
                details={"parameter": parameter},
            )
    dim = project.param_dimension(node, project.spec_of(node).param(field.partition(".")[0]))
    wanted = name or _free(project, _suggest(node, field))
    text = value.expr or _as_number(value)
    add = AddNode(
        PARAMETERS_PATH,
        "parameter",
        wanted,
        {"dimension": dim.name, "value": text, "description": description},
        node_id=node_id,
    )
    step = Composite(
        label=f"make {wanted} a parameter", commands=[add, SetParam(node.id, field, wanted)]
    )
    ctx.session.undo.push(step, project)
    ctx.record(name=wanted, node_id=add.node_id)
    ctx.session.emit("node.added", node_id=add.node_id, path=f"{PARAMETERS_PATH}/{wanted}")
    ctx.session.emit("node.changed", node_id=node.id, path=node.path, param=field)
    return {"name": wanted, "id": add.node_id, "node": node.path, "field": field}


@command(
    "parameter.rename",
    params=(
        ParamDef("name", "string", description="The named parameter."),
        ParamDef("new_name", "string", description="What to call it."),
    ),
)
def parameter_rename(ctx: CommandContext, name: str, new_name: str) -> dict[str, Any]:  # Any: JSON
    """Rename a named parameter and write the new name in every expression that uses it (node.rename
    leaves those pointing at nothing). One undo step."""
    project = ctx.session.require_project()
    target = _parameter(project, name)
    word = re.compile(rf"(?<![\w.]){re.escape(name)}(?![\w.])")
    # Each one that uses it holds its number while the name changes: done or undone, no expression
    # is ever written while the name in it does not exist.
    held: list[Command] = []
    written: list[Command] = []
    changed: list[tuple[Node, str]] = []
    for node, field, value in _quantities(project):
        if value.expr and target.id in _names(project, node, value):
            held.append(SetParam(node.id, field, _as_number(value)))
            written.append(SetParam(node.id, field, word.sub(new_name, value.expr)))
            changed.append((node, field))
    commands = [*held, RenameNode(target.id, new_name), *written]
    step = Composite(label=f"rename parameter {name} to {new_name}", commands=commands)
    ctx.session.undo.push(step, project)
    ctx.session.emit("node.changed", node_id=target.id, path=target.path)
    for node, field in changed:
        ctx.session.emit("node.changed", node_id=node.id, path=node.path, param=field)
    return {"name": new_name, "id": target.id, "rewritten": len(changed)}


@command(
    "parameter.remove",
    params=(ParamDef("name", "string", description="The named parameter."),),
)
def parameter_remove(ctx: CommandContext, name: str) -> dict[str, Any]:  # Any: JSON
    """Remove a named parameter. Whatever used it keeps the value it has now (its expression becomes
    that number), so nothing in the case changes. One undo step."""
    project = ctx.session.require_project()
    target = _parameter(project, name)
    kept: list[tuple[Node, str]] = []
    commands: list[Command] = []
    for node, field, value in _quantities(project):
        if target.id in _names(project, node, value):
            commands.append(SetParam(node.id, field, _as_number(value)))
            kept.append((node, field))
    commands.append(RemoveNode(target.id))
    ctx.session.undo.push(Composite(label=f"remove parameter {name}", commands=commands), project)
    for node, field in kept:
        ctx.session.emit("node.changed", node_id=node.id, path=node.path, param=field)
    ctx.session.emit("node.removed", node_id=target.id, path=f"{PARAMETERS_PATH}/{name}")
    return {"removed": name, "kept_values": [f"{n.path}.{f}" for n, f in kept]}


# ------------------------------------------------------------------ helpers
def modelling_units(project: Project, dimension: str) -> str:
    """The unit system a dimension of the model is shown in: millimetres and degrees, as in the
    sketcher and on every feature's page, in a project that shows SI. 0.05 m is no way to read a
    flange, and a bare number must mean the same in this window as beside the feature."""
    if project.display_units == "si" and dimension in ("length", "angle"):
        return "mm"
    return project.display_units


def _parameter(project: Project, name: str) -> Node:
    found = project.find(f"{PARAMETERS_PATH}/{name}")
    if found is None or found.type != "parameter":
        raise ValidationError(f"there is no parameter {name!r}", details={"name": name})
    return found


def _as_number(value: QuantityValue) -> str | float:
    """A quantity as text with no expression in it."""
    return f"{value.value!r} [{value.unit}]" if value.unit else value.value


def _quantities(project: Project) -> Iterator[tuple[Node, str, QuantityValue]]:
    for node in project.nodes():
        for name, value in node.params.items():
            if isinstance(value, QuantityValue):
                yield node, name, value


def _names(project: Project, node: Node, value: QuantityValue) -> list[str]:
    """The ids of the named parameters an expression refers to."""
    from stokes.units.expressions import references

    if not value.expr:
        return []
    found = []
    for ref in references(value.expr):
        try:
            target, _ = project.resolve_param(ref)
        except StokesError:
            continue  # a broken expression: the node's own status says so
        if target.type == "parameter" and target.id != node.id and target.id not in found:
            found.append(target.id)
    return found


def _use(project: Project, node: Node, name: str) -> dict[str, str]:
    spec = project.spec_of(node).param(name.partition(".")[0])
    words = " ".join(filter(None, (str(spec.label or spec.name), name.partition(".")[2])))
    is_parameter = node.type == "parameter"
    return {
        "node": node.id,
        "path": node.path,
        "name": name,
        "parameter": node.name if is_parameter else f"{node.path}.{name}",
        "label": node.name if is_parameter else f"{node.name}: {words}",
    }


def _changes(project: Project, node: Node) -> str | None:
    """What has to be made again when the parameter changes: the shape, the mesh, or neither."""
    reached = [project.find(node_id) for node_id, _ in project.dependents(node.id, "value")]
    paths = [n.path for n in reached if n is not None]
    if any(p.startswith(SHAPE) for p in paths):
        return "shape"
    return "mesh" if any(p.startswith(MESH) for p in paths) else None


def _field(project: Project, reference: str) -> tuple[Node, str]:
    """The node and quantity ``<path or id>.<parameter>`` names."""
    owner, _, field = reference.rpartition(".")
    node = project.find(owner) if owner else None
    if node is None and "." in owner:  # a component: <path>.<vector>.<axis>
        owner, _, vector = owner.rpartition(".")
        node, field = project.find(owner), f"{vector}.{field}"
    if node is None or not isinstance(node.params.get(field), QuantityValue):
        raise ValidationError(
            f"{reference!r} is not a quantity of this case; study.inputs lists them as they are "
            "named here",
            details={"parameter": reference},
        )
    if node.type == "parameter":
        raise ValidationError(f"{node.name} is a parameter already")
    return node, field


def _suggest(node: Node, field: str) -> str:
    text = re.sub(r"\W+", "_", f"{node.name}_{field}").strip("_")
    return text if text[:1].isalpha() else f"p_{text}"


def _free(project: Project, wanted: str) -> str:
    name, number = wanted, 1
    while project.find(f"{PARAMETERS_PATH}/{name}") is not None:
        number += 1
        name = f"{wanted}_{number}"
    return name
