"""The zone node types (ADR-0057): `heat_source`, `porous_zone` and `rotating_zone`.

They live at `/regions/<region>/zones/<name>`, in a group the first `zone.create` of a region makes
in its own undo step. Each names one body (``body``, a part). Where that body is decides what the
zone covers (`stokes.physics.zones.placement`): a body the region holds is a whole mesh region, and
a body no region holds is a volume inside the region's flow.

Registration: `stokes.model.schema.register_builtin_types` calls `register_zone_types`. Import rule:
the standard library at module level.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from stokes.errors import ValidationError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.model.schema import NodeSpec, NodeTypeRegistry, ParamSpec

ZONES_GROUP = "zones"
"""The group inside a region that holds its zones."""
HEAT_SOURCE = "heat_source"
POROUS_ZONE = "porous_zone"
ROTATING_ZONE = "rotating_zone"
ZONE_TYPES: tuple[str, ...] = (HEAT_SOURCE, POROUS_ZONE, ROTATING_ZONE)

HEAT_GIVEN: tuple[str, ...] = ("power", "power_density")
"""How a heat source's strength is given: in total, or per volume."""
RESISTANCE_GIVEN: tuple[str, ...] = ("coefficients", "curve", "perforated_plate")
"""How a porous zone's resistance is given."""

MAX_CURVE_POINTS = 200
MAX_STATIONARY = 200


def _finite_positive(what: str) -> Any:  # Any: a ParamSpec validate hook
    return _bounded(what, positive=True)


def _bounded(what: str, *, positive: bool = False) -> Any:  # Any: a ParamSpec validate hook
    def check(_node: object, value: Any) -> Any:  # Any: stored JSON or QuantityValue
        number = getattr(value, "value", value)
        good = not isinstance(number, bool) and isinstance(number, (int, float))
        if not good or not math.isfinite(number) or number < 0 or (positive and number == 0):
            raise ValidationError(
                f"{what} must be {'greater than zero' if positive else 'zero or more'}; "
                f"got {number!r}"
            )
        return value

    return check


def _curve(_node: object, value: Any) -> Any:  # Any: JSON
    """A pressure-drop curve: ``[[velocity, pressure drop], ...]`` in m/s and Pa."""
    from stokes.physics.zones.resistance import checked_curve

    return [list(point) for point in checked_curve(value)] if value else []


def _stationary(_node: object, value: Any) -> Any:  # Any: JSON
    if (
        not isinstance(value, list)
        or len(value) > MAX_STATIONARY
        or not all(isinstance(v, str) and 0 < len(v) <= 128 for v in value)
    ):
        raise ValidationError("the stationary walls are a list of boundary ids")
    return list(dict.fromkeys(value))


def _direction(what: str) -> Any:  # Any: a ParamSpec validate hook
    def check(_node: object, value: Any) -> Any:  # Any: JSON
        good = isinstance(value, (list, tuple)) and len(value) == 3
        if not good or not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            for v in value
        ):
            raise ValidationError(f"{what} is three finite numbers; got {value!r}")
        if math.hypot(*value) < 1e-12:
            raise ValidationError(f"{what} cannot be zero-length")
        return value

    return check


def zone_specs() -> tuple[NodeSpec, ...]:
    """The three node types, built on call like the other built-in types."""
    from stokes.model.schema import NodeSpec, ParamSpec

    def body(doc: str) -> ParamSpec:
        return ParamSpec("body", "ref", label="Body", ref_type="part", required=True, doc=doc)

    heat = NodeSpec(
        HEAT_SOURCE,
        "Heat source",
        params=(
            body("The body that gives off the heat: a chip, a heater, a battery, or the fluid."),
            ParamSpec(
                "given",
                "enum",
                label="Given as",
                choices=HEAT_GIVEN,
                default=HEAT_GIVEN[0],
                doc="power: the whole body's heat, spread evenly over its volume; power_density: "
                "the heat per volume.",
            ),
            ParamSpec(
                "power",
                "quantity",
                label="Power",
                dimension="power",
                default=0.0,
                doc="Given as power: the heat of the whole body; negative takes heat away.",
            ),
            ParamSpec(
                "power_density",
                "quantity",
                label="Power density",
                dimension="power_density",
                default=0.0,
                doc="Given as power_density: the heat per volume of the body.",
            ),
        ),
        doc="Heat made evenly through one body, solid or fluid. Needs the energy equation.",
    )
    coefficients = tuple(
        ParamSpec(
            f"{law}_{axis}",
            "quantity",
            label=f"{label} {axis}",
            dimension=dimension,
            default=0.0,
            validate=_bounded(f"the {label} coefficient"),
            doc=f"Given as coefficients: {symbol} along {along}.",
        )
        for law, label, dimension, symbol in (
            ("darcy", "Darcy", "inverse_area", "D in dp/L = mu D U + rho F U^2 / 2, the viscous"),
            ("forchheimer", "Forchheimer", "inverse_length", "F in the same law, the inertial"),
        )
        for axis, along in (
            (1, "direction_1"),
            (2, "direction_2"),
            (3, "the direction normal to both"),
        )
    )
    porous = NodeSpec(
        POROUS_ZONE,
        "Porous zone",
        params=(
            body("The body the flow passes through with a resistance: a filter, a core, a bed."),
            ParamSpec(
                "given",
                "enum",
                label="Given as",
                choices=RESISTANCE_GIVEN,
                default=RESISTANCE_GIVEN[0],
                doc="coefficients: D and F along each direction; curve: a measured pressure drop "
                "over velocity, fitted to D and F; perforated_plate: from the open area of a "
                "thin sharp-edged plate (Idelchik). The last two act along direction_1.",
            ),
            ParamSpec(
                "direction_1",
                "array",
                label="Direction 1",
                dimension="dimensionless",
                default=(1.0, 0.0, 0.0),
                validate=_direction("direction 1"),
                doc="The first direction of the resistance, usually the flow's.",
            ),
            ParamSpec(
                "direction_2",
                "array",
                label="Direction 2",
                dimension="dimensionless",
                default=(0.0, 1.0, 0.0),
                validate=_direction("direction 2"),
                doc="The second direction; the part of it along direction 1 is left out.",
            ),
            *coefficients,
            ParamSpec(
                "curve",
                "json",
                label="Pressure-drop curve",
                default=[],
                validate=_curve,
                doc="Given as curve: points of velocity (m/s, before the body, not in its pores) "
                "and pressure drop (Pa), as [[0.5, 12], [1, 40]].",
            ),
            ParamSpec(
                "thickness",
                "quantity",
                label="Thickness",
                dimension="length",
                default=0.01,
                validate=_finite_positive("the thickness"),
                doc="Given as curve: the thickness the curve was measured over; given as "
                "perforated_plate: the thickness of the body that stands for the plate.",
            ),
            ParamSpec(
                "curve_density",
                "quantity",
                label="Curve density",
                dimension="density",
                default=0.0,
                validate=_bounded("the curve's density"),
                doc="Given as curve: the density of the fluid it was measured with; 0 takes the "
                "region's.",
            ),
            ParamSpec(
                "curve_viscosity",
                "quantity",
                label="Curve viscosity",
                dimension="dynamic_viscosity",
                default=0.0,
                validate=_bounded("the curve's viscosity"),
                doc="Given as curve: the viscosity of the fluid it was measured with; 0 takes "
                "the region's.",
            ),
            ParamSpec(
                "open_area",
                "number",
                label="Open area",
                default=0.4,
                validate=_open_area,
                doc="Given as perforated_plate: the holes' share of the plate's area, 0.02 to 1.",
            ),
            ParamSpec(
                "cross_factor",
                "number",
                label="Cross factor",
                default=1.0,
                validate=_bounded("the cross factor"),
                doc="Given as curve or perforated_plate: the resistance across direction 1 over "
                "the one along it; 1 is the same each way, 1000 lets no flow turn aside.",
            ),
        ),
        doc="A resistance to flow in one body: dp/L = mu D U + rho F U^2 / 2 (Darcy-Forchheimer), "
        "U the velocity as if the body were empty.",
    )
    rotating = NodeSpec(
        ROTATING_ZONE,
        "Rotating zone",
        params=(
            body("The round body that encloses the rotor: the flow in it is solved turning."),
            ParamSpec(
                "origin",
                "vector",
                label="Origin",
                dimension="length",
                default=(0.0, 0.0, 0.0),
                doc="A point on the axis: three lengths.",
            ),
            ParamSpec(
                "axis",
                "array",
                label="Axis",
                dimension="dimensionless",
                default=(0.0, 0.0, 1.0),
                validate=_direction("the axis"),
                doc="The axis' direction; the zone turns right-handed about it.",
            ),
            ParamSpec(
                "speed",
                "quantity",
                label="Speed",
                dimension="angular_velocity",
                default=0.0,
                doc="Its speed, '1500 [rpm]' or '157 [rad/s]'; negative turns the other way.",
            ),
            ParamSpec(
                "stationary",
                "json",
                label="Walls that stand still",
                default=[],
                validate=_stationary,
                doc="The boundary ids of walls in the zone that do not turn with it, such as a "
                "round casing. Every other no-slip wall in the zone turns.",
            ),
        ),
        doc="A multiple reference frame (MRF, frozen rotor): the flow in the body is solved in a "
        "frame that turns, with the walls inside turning too. The mesh does not move.",
    )
    return (heat, porous, rotating)


def _open_area(_node: object, value: Any) -> Any:  # Any: JSON
    from stokes.physics.zones.resistance import checked_open_area

    return checked_open_area(value)


def register_zone_types(target: NodeTypeRegistry) -> None:
    """Register the zone node types (idempotent, like the other built-in types)."""
    for spec in zone_specs():
        target.register(spec, replace=True)
