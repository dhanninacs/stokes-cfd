"""`results.reference_*`: measured data drawn over a computed plot, and how far apart they are.

A table arrives as text (pasted, or from an agent) or as a file's bytes in base64; the command reads
two of its columns, converts them to SI and stores the numbers as a `reference_data` node, so the
project carries them and no path to the file is kept. `results.reference_preview` reads a table
without storing it, for choosing the columns. `results.reference_compare` gives the largest and the
RMS difference from a curve the caller was answered by another command (`run.probe`,
`results.wall_profile`, `run.monitor`): one comparison for every plot.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError
from stokes.model import AddNode, Command, Composite, RemoveNode
from stokes.model.reference_data import AXES, PLOTS

if TYPE_CHECKING:
    from stokes.model.nodes import Node

TEXT = ParamDef(
    "text",
    "string",
    required=False,
    description="The table as text: two or more columns separated by tab, semicolon, comma or "
    "spaces, with an optional heading line. Give this or `data`.",
)
DATA = ParamDef(
    "data",
    "string",
    required=False,
    description="A CSV file's bytes in base64 (at most 512 KB, UTF-8 or UTF-16 with its mark).",
)
REFERENCE = ParamDef("reference", "string", description="A set of measured data: its id or name.")
PLOT_HELP = (
    "The plot: line (distance along a line), wall (distance from a wall), wall_plus (y+ and u+), "
    "xy (a coordinate or radius) or history (time, or the iteration)."
)


def _nodes(ctx: CommandContext) -> list[Node]:
    from stokes.model.reference_data import REFERENCE_TYPE, REFERENCES_PATH

    group = ctx.session.require_project().find(REFERENCES_PATH)
    return [] if group is None else [n for n in group.children if n.type == REFERENCE_TYPE]


def _find(ctx: CommandContext, reference: str) -> Node:
    nodes = _nodes(ctx)
    found = next((n for n in nodes if n.id == reference), None) or next(
        (n for n in nodes if n.params.get("name") == reference), None
    )
    if found is None:
        raise ValidationError(
            f"there is no measured data {reference!r}", code="results.reference_unknown"
        )
    return found


def _check_axis(plot: str, axis: str) -> None:
    if (axis not in AXES) or (axis == "") == (plot == "xy"):
        raise ValidationError(
            f"an xy plot needs its axis, one of {', '.join(AXES[1:])}; no other plot has one",
            code="results.reference_plot",
        )


def _check_plot(plot: str) -> None:
    if plot not in PLOTS:
        raise ValidationError(
            f"there is no plot {plot!r}; it is one of {', '.join(PLOTS)}",
            code="results.reference_plot",
        )


def _check_x(plot: str, x_units: str, y_units: str) -> None:
    """Refuse an x column that cannot lie on the plot's axis, naming both."""
    from stokes.post.reference import ReferenceInvalid, same_dimension

    wanted = {"line": ("m",), "wall": ("m",), "xy": ("m",), "wall_plus": ("",)}.get(plot, ("s", ""))
    if not any(same_dimension(x_units, unit) for unit in wanted):
        what = "a time or a number of iterations" if plot == "history" else "a length"
        what = "y+, with no unit" if plot == "wall_plus" else what
        raise ReferenceInvalid(
            f"the x column of a {plot} plot is {what}, not {x_units or 'a plain number'}",
            code="results.reference_units",
        )
    if plot == "wall_plus" and not same_dimension(y_units, ""):
        raise ReferenceInvalid("u+ has no unit", code="results.reference_units")


def describe(node: Node) -> dict[str, Any]:  # Any: JSON
    """A set as the API reports it: its labels, the units it came in, and its points in SI."""
    params = node.params
    points = params.get("points") or {}
    keys = ("name", "plot", "axis", "field", "x_label", "y_label", "x_units", "y_units", "source")
    return {
        "id": node.id,
        **{key: str(params.get(key) or "") for key in keys},
        "x": list(points.get("x") or []),
        "y": list(points.get("y") or []),
    }


@command("results.reference_preview", params=(TEXT, DATA), mutates=False)
def reference_preview(
    ctx: CommandContext, text: str | None = None, data: str | None = None
) -> dict[str, Any]:  # Any: JSON
    """Read a table without storing it, to choose its columns.

    Answers `{columns: [{name, units}], rows, first}`: the headings with the unit each states in
    brackets, how many rows there are and the first few as text. Codes: `results.reference_invalid`,
    `results.reference_encoding`.
    """
    from stokes.post.reference import PREVIEW_ROWS, decode, read_table

    table = read_table(decode(text, data))
    return {
        "columns": [{"name": h, "units": u} for h, u in zip(table.heads, table.units, strict=True)],
        "rows": len(table.rows),
        "first": [[cell[:40] for cell in row] for row in table.rows[:PREVIEW_ROWS]],
    }


@command(
    "results.reference_add",
    params=(
        ParamDef("name", "string", description="What the legend calls the points."),
        ParamDef("plot", "string", description=PLOT_HELP),
        ParamDef(
            "field",
            "string",
            description="The field (U_mag, p) or, for a history, the report the points measure. "
            "For wall_plus: u_plus.",
        ),
        ParamDef(
            "axis",
            "string",
            required=False,
            default="",
            description="For an xy plot, what x is: x, y, z, radius or direction.",
        ),
        TEXT,
        DATA,
        ParamDef(
            "x_column",
            "any",
            required=False,
            default=1,
            description="The x column: its heading, or its number from 1.",
        ),
        ParamDef(
            "y_column",
            "any",
            required=False,
            default=2,
            description="The y column: its heading, or its number from 1.",
        ),
        ParamDef(
            "x_units",
            "string",
            required=False,
            description="The x column's unit, e.g. mm; default: what its heading says.",
        ),
        ParamDef(
            "y_units",
            "string",
            required=False,
            description="The y column's unit, e.g. m/s; default: what its heading says.",
        ),
        ParamDef(
            "source", "string", required=False, description="The file's name (a path is cut to it)."
        ),
        ParamDef("node_id", "string", required=False, description="Reuse an id (journals)."),
    ),
)
def reference_add(
    ctx: CommandContext,
    name: str,
    plot: str,
    field: str,
    axis: str = "",
    text: str | None = None,
    data: str | None = None,
    x_column: str | int = 1,
    y_column: str | int = 2,
    x_units: str | None = None,
    y_units: str | None = None,
    source: str | None = None,
    node_id: str | None = None,
) -> dict[str, Any]:  # Any: JSON
    """Keep measured data with the project and draw it on a plot, as one undo step.

    Answers the set as `results.reference_list` gives it. A unit is needed for each column, from
    the heading or the parameters; a column without a unit must be given `""`. Codes:
    `results.reference_invalid` (the row is named), `results.reference_encoding`,
    `results.reference_units`, `results.reference_plot`, `results.reference_name` (also a name
    that is taken).
    """
    from stokes.model.ids import is_id, new_id, stable_id
    from stokes.model.reference_data import (
        MAX_POINTS,
        REFERENCE_TYPE,
        REFERENCES_GROUP,
        REFERENCES_PATH,
        clean_name,
    )
    from stokes.post.reference import column_index, column_values, decode, read_table, to_si

    project = ctx.session.require_project()
    _check_plot(plot)
    _check_axis(plot, axis)
    label = clean_name(name)
    if any(n.params.get("name") == label for n in _nodes(ctx)):
        raise ValidationError(
            f"there is measured data called {label!r} already; remove it or use another name",
            code="results.reference_name",
        )
    if node_id is not None and (not is_id(node_id) or project.find(node_id) is not None):
        raise ValidationError(f"{node_id!r} is not a free node id", code="validation")
    table = read_table(decode(text, data))
    at_x, at_y = column_index(table, x_column), column_index(table, y_column)
    if at_x == at_y:
        raise ValidationError("x and y are the same column", code="results.reference_invalid")
    units = []
    for given, at in ((x_units, at_x), (y_units, at_y)):
        unit = given if given is not None else table.units[at]
        if unit == "" and given is None:
            raise ValidationError(
                f"say what unit {table.heads[at]} is in (empty for a plain number)",
                code="results.reference_units",
                details={"column": table.heads[at]},
            )
        units.append(unit.strip())
    _check_x(plot, *units)
    pairs = sorted(
        zip(
            to_si(column_values(table, at_x, MAX_POINTS), units[0]),
            to_si(column_values(table, at_y, MAX_POINTS), units[1]),
            strict=True,
        )
    )
    chosen = node_id or new_id()
    steps: list[Command] = []
    if project.find(REFERENCES_PATH) is None:
        group = stable_id("g", REFERENCES_PATH)
        steps.append(AddNode("/", "group", REFERENCES_GROUP, node_id=group))
    values = {
        "name": label,
        "plot": plot,
        "axis": axis,
        "field": field.strip(),
        "x_label": table.heads[at_x],
        "y_label": table.heads[at_y],
        "x_units": units[0],
        "y_units": units[1],
        # **The name only**: a path says where a file was on one computer and whose it was.
        "source": (source or "").replace("\\", "/").rsplit("/", 1)[-1][:120],
        "points": {"x": [p[0] for p in pairs], "y": [p[1] for p in pairs]},
    }
    steps.append(
        AddNode(REFERENCES_PATH, REFERENCE_TYPE, f"d_{chosen[2:]}", values, node_id=chosen)
    )
    ctx.session.undo.push(Composite(label=f"Add measured data {label}", commands=steps), project)
    ctx.record(node_id=chosen, source=values["source"])
    if len(steps) > 1:
        ctx.session.emit(
            "node.added", node_id=stable_id("g", REFERENCES_PATH), path=REFERENCES_PATH
        )
    node = project.get(chosen)
    ctx.session.emit("node.added", node_id=chosen, path=node.path)
    return describe(node)


@command(
    "results.reference_list",
    params=(
        ParamDef("plot", "string", required=False, description="Only this plot's."),
        ParamDef("field", "string", required=False, description="Only this field's."),
        ParamDef("axis", "string", required=False, description="Only this axis's (an xy plot)."),
        ParamDef(
            "units",
            "string",
            required=False,
            description="The plot's y units: a set that measures something else has fits: false.",
        ),
    ),
    mutates=False,
)
def reference_list(
    ctx: CommandContext,
    plot: str | None = None,
    field: str | None = None,
    axis: str | None = None,
    units: str | None = None,
) -> dict[str, Any]:  # Any: JSON
    """The measured data kept with the project.

    Answers `{references: [{id, name, plot, axis, field, x_label, y_label, x_units, y_units,
    source, x, y, fits}]}` with x and y in SI; `x_units` and `y_units` are the units the columns
    were given in.
    """
    from stokes.post.reference import same_dimension

    if plot is not None:
        _check_plot(plot)
    found = [
        describe(n)
        for n in _nodes(ctx)
        if (plot is None or n.params.get("plot") == plot)
        and (field is None or n.params.get("field") == field)
        and (axis is None or n.params.get("axis") == axis)
    ]
    for entry in found:
        entry["fits"] = units is None or same_dimension(entry["y_units"], units)
    return {"references": found}


@command("results.reference_remove", params=(REFERENCE,))
def reference_remove(ctx: CommandContext, reference: str) -> dict[str, Any]:  # Any: JSON
    """Remove a set of measured data, as one undo step. Code: `results.reference_unknown`."""
    project = ctx.session.require_project()
    target = _find(ctx, reference)
    name = str(target.params.get("name") or "")
    cmd = RemoveNode(target.id)
    result = ctx.session.undo.push(cmd, project)
    ctx.session.emit("node.removed", node_id=cmd.node_id, path=result["path"], parent=cmd.parent_id)
    return {"id": target.id, "name": name}


@command(
    "results.reference_compare",
    params=(
        REFERENCE,
        ParamDef("x", "array", description="The computed curve's x in SI, increasing."),
        ParamDef("y", "array", description="Its values in SI, one for each x."),
        ParamDef(
            "units",
            "string",
            required=False,
            default="",
            description="The values' units, e.g. m/s.",
        ),
    ),
    mutates=False,
)
def reference_compare(
    ctx: CommandContext, reference: str, x: list[Any], y: list[Any], units: str = ""
) -> dict[str, Any]:  # Any: JSON
    """The difference of a computed curve from measured data: computed minus measured at each
    measured position, the curve taken as straight between its samples.

    Answers `{id, name, units, points, outside, max, max_at, rms, mean, scale, max_relative,
    rms_relative}`; `outside` counts the measured points past the curve's ends, which are left out,
    and the relative values divide by the largest measured magnitude. Codes:
    `results.reference_units` (the two measure different things), `results.reference_curve` (the
    curve has a gap, or more than one value at an x).
    """
    from stokes.post.reference import ReferenceInvalid, curve, difference, same_dimension

    entry = describe(_find(ctx, reference))
    if not same_dimension(entry["y_units"], units):
        raise ReferenceInvalid(
            f"{entry['name']} is in {entry['y_units'] or 'plain numbers'} and the plot in "
            f"{units or 'plain numbers'}: they are not the same quantity",
            code="results.reference_units",
        )
    xs, ys = curve(x, y)
    return {
        "id": entry["id"],
        "name": entry["name"],
        "units": units,
        **difference(entry["x"], entry["y"], xs, ys),
    }
