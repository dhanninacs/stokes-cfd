"""The parameters two fluids with a free surface add to a region and to a boundary (ADR-0059).

A fluid region holds its material as before and, for a free surface, a **second** one; which of the
two is the heavier is read from their densities, never asked. What the region starts with is a
shape in the vocabulary of a mesh refinement (`stokes.mesh.refinements.shape_of`): a box, a sphere
or a cylinder given by its centre and sizes, or everything below a level, or a body of the model.

Every parameter is ignored by every engine but `of14.incompressibleVoF`. Registered with the region
and boundary types by `stokes.geometry.model`. Import rule: the standard library and
`stokes.errors` at module level.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from stokes.errors import ValidationError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.model.schema import ParamSpec

#: What is filled at the start (`stokes.compile.two_phase.FILL_SHAPES`); the first is the default.
FILLS: tuple[str, ...] = ("level", "box", "sphere", "cylinder", "body", "none")
#: The fluid inside it.
FILL_FLUIDS: tuple[str, ...] = ("heavier", "lighter")
#: N/m: water against air at 25 degC, 71.97 mN/m (IAPWS R1-76(2014), surface tension of ordinary
#: water substance), rounded.
WATER_AIR_TENSION = 0.072
#: The region parameters, in the order a form shows them.
REGION_PARAMS: tuple[str, ...] = (
    "second_material",
    "surface_tension",
    "contact_angle",
    "fill",
    "fill_with",
    "fill_level",
    "fill_centre",
    "fill_size",
    "fill_radius",
    "fill_axis",
    "fill_length",
    "fill_body",
)


def _number(value: Any) -> float:  # Any: a QuantityValue or a number
    return float(getattr(value, "value", value))


def _share(node: Any, value: Any) -> Any:  # Any: Node and JSON
    if not 0.0 <= _number(value) <= 1.0:
        raise ValidationError(
            f"the share of the heavier fluid at {node.path} is between 0 (none of it) and 1 (only "
            f"it); got {_number(value):g}"
        )
    return value


def _angle(node: Any, value: Any) -> Any:  # Any: Node and a QuantityValue
    if value is not None and not 0.0 <= _number(value) <= math.pi + 1e-12:
        raise ValidationError(f"the contact angle of {node.path} is between 0 and 180 degrees")
    return value


def _tension(node: Any, value: Any) -> Any:  # Any: Node and a QuantityValue
    if not 0.0 <= _number(value) < math.inf:
        raise ValidationError(f"the surface tension of {node.path} is zero or more")
    return value


def region_params() -> tuple[ParamSpec, ...]:
    """The second fluid, the surface between the two, and where it starts."""
    from stokes.model.schema import ParamSpec

    return (
        ParamSpec(
            "second_material",
            "ref",
            label="Second fluid",
            ref_type="material",
            doc="Two fluids with a free surface: the other fluid in this region. The one with the "
            "larger density is the heavier; null is a single fluid.",
        ),
        ParamSpec(
            "surface_tension",
            "quantity",
            label="Surface tension",
            dimension="surface_tension",
            default=WATER_AIR_TENSION,
            validate=_tension,
            doc="Two fluids: the tension of the surface between them; 0.072 N/m is water against "
            "air at 25 degC. Zero leaves it out.",
        ),
        ParamSpec(
            "contact_angle",
            "quantity",
            label="Contact angle",
            dimension="angle",
            default=math.pi / 2,
            validate=_angle,
            doc="Two fluids: the angle the surface makes with the walls, measured through the "
            "heavier fluid: below 90 degrees it wets them. A wall may have its own.",
        ),
        ParamSpec(
            "fill",
            "enum",
            label="Filled at the start",
            choices=FILLS,
            default=FILLS[0],
            doc="Two fluids: what one of them fills at time zero: level, everything below a "
            "height; box, sphere or cylinder, that shape; body, a body of the model; none, "
            "nothing but that fluid. The other fluid fills the rest.",
        ),
        ParamSpec(
            "fill_with",
            "enum",
            label="Filled with",
            choices=FILL_FLUIDS,
            default=FILL_FLUIDS[0],
            doc="The fluid inside it: the heavier (a tank, a drop) or the lighter (a bubble).",
        ),
        ParamSpec(
            "fill_level",
            "quantity",
            label="Level",
            dimension="length",
            default=0.0,
            doc="fill level: the height of the surface along the direction against gravity, from "
            "the origin; with gravity down y, its y coordinate.",
        ),
        ParamSpec(
            "fill_centre",
            "vector",
            label="Centre",
            dimension="length",
            doc="fill box, sphere or cylinder: the centre of the shape.",
        ),
        ParamSpec(
            "fill_size",
            "vector",
            label="Size",
            dimension="length",
            doc="fill box: its edge lengths along x, y and z.",
        ),
        ParamSpec(
            "fill_radius",
            "quantity",
            label="Radius",
            dimension="length",
            default=0.0,
            doc="fill sphere or cylinder: the radius.",
        ),
        ParamSpec(
            "fill_axis",
            "enum",
            label="Axis",
            choices=("x", "y", "z"),
            default="z",
            doc="fill cylinder: the axis it is along.",
        ),
        ParamSpec(
            "fill_length",
            "quantity",
            label="Length",
            dimension="length",
            default=0.0,
            doc="fill cylinder: the length along its axis.",
        ),
        ParamSpec(
            "fill_body",
            "ref",
            label="Filled body",
            ref_type="part",
            doc="fill body: the closed body whose inside is filled. Leave it out of the "
            "simulation: it only says where the fluid starts.",
        ),
    )


def opening_params() -> tuple[ParamSpec, ...]:
    """Which fluid comes in at an opening."""
    from stokes.model.schema import ParamSpec

    return (
        ParamSpec(
            "phase_fraction",
            "number",
            label="Share of the heavier fluid",
            default=1.0,
            validate=_share,
            doc="Inlets, with two fluids: the heavier fluid's share of the volume that flows in: "
            "1 is only it (water), 0 only the lighter one (air).",
        ),
        ParamSpec(
            "backflow_phase_fraction",
            "number",
            label="Backflow share of the heavier fluid",
            default=0.0,
            validate=_share,
            doc="Pressure outlet, with two fluids: the heavier fluid's share of what flows back "
            "in: 0 for an opening to the air.",
        ),
    )


def wall_params() -> tuple[ParamSpec, ...]:
    """How the surface meets a wall."""
    from stokes.model.schema import ParamSpec

    return (
        ParamSpec(
            "contact_angle",
            # Zero is "the region's", as a zero `mesh_size` is the mesh's: a wall the fluid wets
            # completely is asked for with a small angle.
            "quantity",
            label="Contact angle",
            dimension="angle",
            default=0.0,
            validate=_angle,
            doc="Wall, with two fluids: the angle the surface makes with this wall, measured "
            "through the heavier fluid; zero takes the region's (for a wall it wets completely "
            "give a small one, such as 1 deg).",
        ),
    )
