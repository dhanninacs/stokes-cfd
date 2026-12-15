"""The `monitor` node type: a number of interest followed while a run solves (ADR-0023 addendum
2026-12-15).

A monitor is a field at a point, a surface's average, minimum, maximum, integral or flow rate, the
difference between two surfaces' averages (a pressure drop), a volume's average, minimum or maximum,
or the force or moment on walls. It may carry a criterion: the run may end once the value has moved
by less than ``tolerance`` of itself over ``window`` iterations.

Monitors live at `/monitors/<name>` in a group the first `monitor.create` makes in its own undo
step, as `/views` is made. A monitor's name is the node's name, an identifier: it becomes the name
of the function object that measures it and of its folder on the host.

Boundaries are held by node id, so renaming a boundary keeps the monitor; `monitor.*`
(`stokes.api.commands.monitors`) checks them and `stokes.run.monitor_specs` finds their patches.

Registration: `stokes.model.schema.register_builtin_types` calls `register_monitor_types`. Import
rule: the standard library at module level.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from stokes.errors import ValidationError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.model.nodes import Node
    from stokes.model.schema import NodeSpec, NodeTypeRegistry

MONITOR_TYPE = "monitor"
MONITORS_GROUP = "monitors"
MONITORS_PATH = f"/{MONITORS_GROUP}"

KINDS: tuple[str, ...] = ("point", "surface", "volume", "force")
#: One list for the two kinds that have operations; `monitor.*` says which apply to which.
OPERATIONS: tuple[str, ...] = (
    "area_average",
    "mass_average",
    "min",
    "max",
    "integral",
    "flow_rate",
    "difference",
    "average",
)
QUANTITIES: tuple[str, ...] = ("force", "moment", "force_coefficient", "moment_coefficient")
PARTS: tuple[str, ...] = ("total", "pressure", "viscous")
#: The longest name: it is a folder under a job's deep path, and Windows stops at 260 characters.
MAX_NAME = 40
MAX_BOUNDARIES = 200
MAX_WINDOW = 100_000


def _ids(node: Node, value: Any) -> Any:  # Any: JSON
    """A list of boundary ids, at most `MAX_BOUNDARIES`."""
    if (
        not isinstance(value, list)
        or len(value) > MAX_BOUNDARIES
        or not all(isinstance(v, str) and v for v in value)
    ):
        raise ValidationError(f"the boundaries of {node.path} must be a list of boundary ids")
    return value


def _tolerance(node: Node, value: Any) -> Any:  # Any: JSON
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 < value < 1:
        raise ValidationError(
            f"the tolerance of {node.path} is a fraction between 0 and 1, such as 1e-3; "
            f"got {value!r}",
            code="monitor.invalid",
        )
    return value


def _window(node: Node, value: Any) -> Any:  # Any: JSON
    if isinstance(value, bool) or not isinstance(value, int) or not 2 <= value <= MAX_WINDOW:
        raise ValidationError(
            f"the window of {node.path} is a whole number of iterations, 2 or more; got {value!r}",
            code="monitor.invalid",
        )
    return value


def unit_vector(values: Any) -> tuple[float, float, float] | None:  # Any: three numbers
    """A direction scaled to length 1, or None for a zero or a non-finite one."""
    x, y, z = (float(v) for v in values)
    length = math.sqrt(x * x + y * y + z * z)
    if not math.isfinite(length) or length <= 0:
        return None
    return (x / length, y / length, z / length)


def monitor_specs() -> tuple[NodeSpec, ...]:
    """The `monitor` type, built on call like the other optional types."""
    from stokes.model.schema import NodeSpec, ParamSpec

    return (
        NodeSpec(
            MONITOR_TYPE,
            "Monitor",
            params=(
                ParamSpec("kind", "enum", label="Kind", default="surface", choices=KINDS),
                ParamSpec(
                    "field",
                    "string",
                    label="Field",
                    default="p",
                    pattern=r"[A-Za-z][A-Za-z0-9_]{0,39}",
                    doc="p, U_mag, U_x, U_y, U_z, T with energy, the turbulence model's fields, or "
                    "a species. A flow rate and a force take none.",
                ),
                ParamSpec(
                    "operation",
                    "enum",
                    label="Operation",
                    default="area_average",
                    choices=OPERATIONS,
                    doc="Over a surface: area_average, mass_average, min, max, integral, "
                    "flow_rate, or difference (the average on the boundaries minus the average on "
                    "the second set). Over a volume: average, min or max.",
                ),
                ParamSpec(
                    "boundaries",
                    "json",
                    label="Boundaries",
                    default=[],
                    max_bytes=8192,
                    validate=_ids,
                    doc="The boundaries a surface or force monitor measures, by id.",
                ),
                ParamSpec(
                    "against",
                    "json",
                    label="Minus",
                    default=[],
                    max_bytes=8192,
                    validate=_ids,
                    doc="The second set of a difference, by id.",
                ),
                ParamSpec(
                    "region",
                    "ref",
                    label="Region",
                    ref_type="region",
                    doc="The region a volume monitor covers; empty for the only fluid.",
                ),
                ParamSpec("position", "vector", label="Position", dimension="length"),
                ParamSpec(
                    "quantity",
                    "enum",
                    label="Quantity",
                    default="force",
                    choices=QUANTITIES,
                    doc="A force monitor's value: the force along the direction (N), the moment "
                    "about it through the centre (N m), or either as a coefficient.",
                ),
                ParamSpec("part", "enum", label="Part", default="total", choices=PARTS),
                ParamSpec(
                    "direction",
                    "vector",
                    label="Direction",
                    dimension="dimensionless",
                    default=(1.0, 0.0, 0.0),
                ),
                ParamSpec("centre", "vector", label="Moment centre", dimension="length"),
                ParamSpec(
                    "reference_velocity",
                    "quantity",
                    label="Reference velocity",
                    dimension="velocity",
                    default=0.0,
                ),
                ParamSpec(
                    "reference_area",
                    "quantity",
                    label="Reference area",
                    dimension="area",
                    default=0.0,
                ),
                ParamSpec(
                    "reference_length",
                    "quantity",
                    label="Reference length",
                    dimension="length",
                    default=0.0,
                ),
                ParamSpec(
                    "reference_density",
                    "quantity",
                    label="Reference density",
                    dimension="density",
                    default=0.0,
                    doc="Zero takes the fluid's own density.",
                ),
                ParamSpec(
                    "stop",
                    "bool",
                    label="Stop when steady",
                    default=False,
                    doc="Let a steady run end once the value has settled.",
                ),
                ParamSpec(
                    "tolerance",
                    "number",
                    label="Tolerance",
                    default=1e-3,
                    validate=_tolerance,
                    doc="Settled means the value moved by less than this fraction of itself.",
                ),
                ParamSpec(
                    "window",
                    "int",
                    label="Over iterations",
                    default=50,
                    validate=_window,
                    doc="The iterations the tolerance is held over, and that the average covers.",
                ),
            ),
            doc="A number followed while a run solves: a field at a point, over a surface or a "
            "volume, or the force on walls. It lives at /monitors/<name>.",
        ),
    )


def register_monitor_types(target: NodeTypeRegistry) -> None:
    """Register the monitor node type (idempotent, like the other built-in types)."""
    for spec in monitor_specs():
        target.register(spec, replace=True)
