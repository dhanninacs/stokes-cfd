"""The `reference_data` node type: measured (or published) points drawn over a computed plot.

A set is two columns of numbers with their units, the plot it belongs to and the field it measures.
It is **model state**, saved with the project, so a plot or a report shows the same comparison when
the project is reopened on another computer. The numbers themselves are stored, in SI; of the
file they came from only its name is kept, never its path.

Sets live at `/reference_data/<id-name>` in a group the first `results.reference_add` makes in its
own undo step, as `/field_functions` is made.

Registration: `stokes.model.schema.register_builtin_types` calls `register_reference_types`.
Import rule: the standard library at module level.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from stokes.errors import ValidationError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.model.nodes import Node
    from stokes.model.schema import NodeSpec, NodeTypeRegistry

REFERENCE_TYPE = "reference_data"
REFERENCES_GROUP = "reference_data"
REFERENCES_PATH = f"/{REFERENCES_GROUP}"

#: The plots a set can belong to, and what each has along x.
PLOTS: tuple[str, ...] = ("line", "wall", "wall_plus", "xy", "history")

#: What an `xy` plot has along x; a set keeps the one its points were measured against.
AXES: tuple[str, ...] = ("", "x", "y", "z", "radius", "direction")

#: The most points one set holds: more cannot be told apart on a plot.
MAX_POINTS = 5000
#: What the two columns may weigh when serialised (5000 pairs of 17-digit numbers fit).
MAX_POINTS_BYTES = 320 * 1024
MAX_NAME = 80
TEXT_PATTERN = r"[^\x00-\x1f\x7f]{0,120}"
NAME_PATTERN = r"[^\x00-\x1f\x7f]{1,80}"


def clean_name(name: str) -> str:
    """A set's name as stored: trimmed; refused when empty, too long or with control characters."""
    text = name.strip()
    if not text or len(text) > MAX_NAME or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise ValidationError(
            f"a set of measured data needs a name of 1 to {MAX_NAME} plain characters",
            code="results.reference_name",
        )
    return text


def validate_points(node: Node, value: Any) -> Any:  # Any: JSON
    """`points` when written: `{x: [...], y: [...]}`, equally long, finite, at most MAX_POINTS.

    Checked here too, not only by the command, because a project file is untrusted input.
    """
    where = f"the points of {node.path}"
    if not isinstance(value, dict) or set(value) != {"x", "y"}:
        raise ValidationError(f"{where} must be an object with x and y")
    x, y = value["x"], value["y"]
    if not isinstance(x, list) or not isinstance(y, list) or len(x) != len(y):
        raise ValidationError(f"{where} must be two lists of one length")
    if len(x) > MAX_POINTS:
        raise ValidationError(f"{where} are more than {MAX_POINTS}")
    for number in (*x, *y):
        if isinstance(number, bool) or not isinstance(number, int | float):
            raise ValidationError(f"{where} must be numbers")
        if not math.isfinite(number):
            raise ValidationError(f"{where} must be finite")
    return value


def reference_specs() -> tuple[NodeSpec, ...]:
    """The `reference_data` type, built on call like the other optional types."""
    from stokes.model.schema import NodeSpec, ParamSpec

    def text(name: str, label: str, doc: str) -> ParamSpec:
        return ParamSpec(name, "string", label=label, default="", pattern=TEXT_PATTERN, doc=doc)

    return (
        NodeSpec(
            REFERENCE_TYPE,
            "Measured data",
            params=(
                ParamSpec(
                    "name",
                    "string",
                    label="Name",
                    default="Measured",
                    pattern=NAME_PATTERN,
                    doc="What the points are called in a plot's legend.",
                ),
                ParamSpec(
                    "plot",
                    "enum",
                    label="Plot",
                    default="line",
                    choices=PLOTS,
                    doc="The plot the points are drawn on: a line, a profile from a wall (in "
                    "metres or in wall units), a field against a coordinate, or a history.",
                ),
                ParamSpec(
                    "axis",
                    "enum",
                    label="Against",
                    default="",
                    choices=AXES,
                    doc="For a field against a coordinate: which one the x column is.",
                ),
                text("field", "Field", "The field or report the points measure, e.g. U_mag."),
                text("x_label", "X column", "The name of the x column."),
                text("y_label", "Y column", "The name of the y column."),
                text("x_units", "X units", "The unit the x column was given in."),
                text("y_units", "Y units", "The unit the y column was given in."),
                text("source", "File", "The name of the file the points came from."),
                ParamSpec(
                    "points",
                    "json",
                    label="Points",
                    default={"x": [], "y": []},
                    max_bytes=MAX_POINTS_BYTES,
                    validate=validate_points,
                    hidden=True,
                    doc="The two columns as {x: [...], y: [...]}, converted to SI.",
                ),
            ),
            doc="Measured or published points drawn over a computed plot. It lives at "
            "/reference_data/<id>.",
        ),
    )


def register_reference_types(target: NodeTypeRegistry) -> None:
    """Register the measured-data node type (idempotent)."""
    for spec in reference_specs():
        target.register(spec, replace=True)
