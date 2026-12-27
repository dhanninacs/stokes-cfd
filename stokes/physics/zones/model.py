"""The zone node types (ADR-0057): heat sources, porous and rotating zones, heat exchangers.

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
HEAT_EXCHANGER = "heat_exchanger"
ZONE_TYPES: tuple[str, ...] = (HEAT_SOURCE, POROUS_ZONE, ROTATING_ZONE, HEAT_EXCHANGER)

MOTIONS: tuple[str, ...] = ("frozen", "sliding")
"""How a rotating zone turns: its flow alone (a frozen rotor), or its cells as well."""
HEAT_GIVEN: tuple[str, ...] = ("power", "power_density")
"""How a heat source's strength is given: in total, or per volume."""
EXCHANGE_PATHS: tuple[str, ...] = ("crossflow", "counterflow")
"""How a heat exchanger's other side runs to this one."""
EXCHANGE_GIVEN: tuple[str, ...] = ("conductance", "effectiveness")
"""How a heat exchanger's strength is given."""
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
    """The four node types, built on call like the other built-in types."""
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
                "motion",
                "enum",
                label="Motion",
                choices=MOTIONS,
                default=MOTIONS[0],
                doc="frozen: the mesh stands still and the flow is solved in a turning frame, "
                "steady or not. sliding: the zone's mesh turns and slides on the rest, so blades "
                "pass what stands beside them; a transient run of the OpenFOAM 14 incompressible "
                "engine.",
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
        doc="A rotor's surroundings: a multiple reference frame (MRF, frozen rotor), where the "
        "flow in the body is solved in a frame that turns, or a sliding mesh. The walls inside "
        "turn.",
    )
    exchanger = NodeSpec(
        HEAT_EXCHANGER,
        "Heat exchanger",
        params=(
            body("The core the flow passes through: a radiator, a condenser, a heater battery."),
            ParamSpec(
                "given",
                "enum",
                label="Given as",
                choices=EXCHANGE_GIVEN,
                default=EXCHANGE_GIVEN[0],
                doc="conductance: UA, its heat for each kelvin between the two sides; "
                "effectiveness: the share of the greatest possible heat it passes on at a rated "
                "flow, from which UA is worked out (NTU = -ln(1 - e)).",
            ),
            ParamSpec(
                "conductance",
                "quantity",
                label="Conductance UA",
                dimension="thermal_conductance",
                default=0.0,
                validate=_bounded("the conductance"),
                doc="Given as conductance: the whole core's, such as '250 [W/K]'.",
            ),
            ParamSpec(
                "effectiveness",
                "number",
                label="Effectiveness",
                default=0.6,
                validate=_share("the effectiveness"),
                doc="Given as effectiveness: above 0 and below 1, at the rated flow.",
            ),
            ParamSpec(
                "rated_flow",
                "quantity",
                label="Rated flow",
                dimension="mass_flow",
                default=0.0,
                validate=_bounded("the rated flow"),
                doc="This flow's mass flow through the core: when it was rated, for an "
                "effectiveness; in this case, for an other side that changes temperature.",
            ),
            ParamSpec(
                "other_temperature",
                "quantity",
                label="Other side's temperature",
                dimension="temperature",
                default=350.0,
                validate=_finite_positive("the other side's temperature"),
                doc="The coolant's or refrigerant's, where it comes in. Without a flow of its own "
                "it stays at it: right for one that boils or condenses, or whose flow is large.",
            ),
            ParamSpec(
                "other_flow",
                "quantity",
                label="Other side's flow",
                dimension="mass_flow",
                default=0.0,
                validate=_bounded("the other side's flow"),
                doc="The coolant's mass flow, for one that warms up or cools down on its way "
                "through. Needs this flow's rated flow too. 0: one temperature.",
            ),
            ParamSpec(
                "other_specific_heat",
                "quantity",
                label="Other side's specific heat",
                dimension="specific_heat",
                default=4180.0,
                validate=_finite_positive("the other side's specific heat"),
                doc="With a flow of its own: the coolant's; water's when left.",
            ),
            ParamSpec(
                "arrangement",
                "enum",
                label="Arrangement",
                choices=EXCHANGE_PATHS,
                default=EXCHANGE_PATHS[0],
                doc="With a flow of its own: the two sides run across each other, neither mixed, "
                "as in a radiator; or against each other.",
            ),
        ),
        doc="A core that heats or cools the flow by its conductance, wherever the flow in it is "
        "warmer or colder than the other side. For its pressure drop, put a porous zone on the "
        "same body. Needs the energy equation.",
    )
    return (heat, porous, rotating, exchanger)


def _share(what: str) -> Any:  # Any: a ParamSpec validate hook
    def check(_node: object, value: Any) -> Any:  # Any: JSON number
        good = isinstance(value, (int, float)) and not isinstance(value, bool)
        if not good or not 0.0 < value < 1.0:
            raise ValidationError(f"{what} is above 0 and below 1; got {value!r}")
        return value

    return check


def _open_area(_node: object, value: Any) -> Any:  # Any: JSON
    from stokes.physics.zones.resistance import checked_open_area

    return checked_open_area(value)


def register_zone_types(target: NodeTypeRegistry) -> None:
    """Register the zone node types (idempotent, like the other built-in types)."""
    for spec in zone_specs():
        target.register(spec, replace=True)
