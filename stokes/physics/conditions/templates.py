"""The tags the geometry operations give, and the condition each becomes (ADR-0022 decision
10.1; ADR-0021 decisions 6.1 and 6.2).

An enclosure names the faces of the flow volume it made: ``inlet`` and ``outlet`` where the flow
enters and leaves, ``symmetry`` on a symmetry plane, ``ground`` on the floor when one was asked
for, ``far_field`` on the rest of the enclosure's own faces and ``walls`` on the faces the bodies
it cut contributed. A fluid extraction names its openings ``caps``. One table per template maps
such a name to the condition kind it becomes and the values that kind takes, so ``setup.defaults``
(``stokes/api/commands/setup.py``) reads both flows from one place instead of hard-coding them, and
``docs/engineering/setup-schema.md`` is the contract clients read.

Two rules the tables state and the command keeps: a tag qualifies by its name, exactly, and only
when it holds faces of the part the command was given; ``walls`` is last because ``setup.defaults``
extends it with every face of that part which no tag holds (``far_field`` is a wall that slips, so
an external flow keeps its far field instead of growing a no-slip boundary).

Import rule: the standard library only at module level, as the rest of ``stokes.physics.conditions``
requires (``stokes.api`` may load this package with its command modules and nothing here may pull
in numpy, OCP or a provider). The tables are literals.

**Whole set-ups** (ADR-0022 addendum) are the second half: :data:`SETUPS` describes a case by its
models, its boundaries by where they are, its mesh size and its monitors. ``template.preview``
(``stokes/api/setup_templates.py``) turns one into a plan for the body at hand, the person reads
and edits the plan, and ``template.apply`` makes it one undo step. A table names what a value is
and never makes one up: where the case needs a number only the user knows (a speed, a wall
temperature, a heat), the value is :data:`ASK` and the plan cannot be applied until it is given.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

Template = dict[str, tuple[str, dict[str, str]]]
"""One template: a tag name to the condition kind it becomes and the values that kind takes."""

EXTERNAL: Template = {
    "inlet": ("velocity_inlet", {}),
    "outlet": ("pressure_outlet", {}),
    "symmetry": ("symmetry", {}),
    "far_field": ("wall", {"shear": "slip"}),
    "ground": ("wall", {}),
    "walls": ("wall", {}),
}
"""The external flow (after an enclosure, ADR-0021 6.2): the far field slips, everything else is
a no-slip wall."""

INTERNAL: Template = {
    "inlet": ("velocity_inlet", {}),
    "outlet": ("pressure_outlet", {}),
    "walls": ("wall", {}),
}
"""The internal flow (after a fluid extraction, ADR-0021 6.1): the openings the user names are
the inlet and the outlet, and every other face is a no-slip wall (the extraction's ``caps``
included, which ``setup.defaults`` counts in a warning)."""

TEMPLATES: dict[str, Template] = {"external": EXTERNAL, "internal": INTERNAL}
"""The two templates by the name the ``template`` parameter of ``setup.defaults`` takes."""


# ---------------------------------------------------------------- whole set-ups

ASK = None
"""A value only the user knows: shown empty, and required before the template is applied."""


@dataclass(frozen=True)
class Setting:
    """One solver setting a template makes, with the reason the person reads."""

    name: str
    value: Any  # Any: JSON, as `solve.configure` takes it
    why: str


@dataclass(frozen=True)
class Place:
    """One boundary: what it is called and becomes, and the rule that finds its faces
    (``stokes.geometry.placement.find``). ``values`` are the kind's own; ``ASK`` is asked for."""

    name: str
    kind: str
    rule: str
    values: tuple[tuple[str, Any], ...] = ()  # Any: JSON
    body: str = "fluid"


@dataclass(frozen=True)
class Follow:
    """One monitor: ``on`` names a place, a volume monitor has none."""

    name: str
    kind: str
    operation: str
    field: str
    on: str = ""
    why: str = ""


@dataclass(frozen=True)
class Setup:
    """A whole case by description."""

    id: str
    label: str
    summary: str
    settings: tuple[Setting, ...]
    places: tuple[Place, ...]
    monitors: tuple[Follow, ...]
    fluid: str
    """The material the fluid gets when it has none: ``gas`` (air) or ``liquid`` (water)."""
    across: str = "inlet"
    """What the cells are counted across: a place's name, or ``body``."""
    cells: int = 10
    solid: bool = False
    """Whether it needs a second, solid body."""


_STEADY_AIR = (
    Setting("engine", "of14.fluid", "solves the temperature with the flow"),
    Setting("energy", True, "the temperature drives or follows the flow"),
    Setting("density_model", "Boussinesq", "small density changes with temperature lift the air"),
    Setting("gravity", [0.0, 0.0, -9.81], "down is -z; change it if your model stands otherwise"),
)
_SETTLED = Setting("residual_target", 1e-5, "the temperature settles long after the flow")
_LAMINAR = "slow or small flows; choose a turbulence model above a Reynolds number of about 2300"

PIPE = Setup(
    "pipe",
    "Pipe or manifold flow",
    "One fluid in at one end and out at the others, without heat.",
    (
        Setting("engine", "of14.incompressibleFluid", "a liquid, or a gas well below Mach 0.3"),
        Setting("energy", False, "no temperature"),
        Setting("turbulence", "laminar", _LAMINAR),
    ),
    (
        Place("inlet", "velocity_inlet", "inlet", (("velocity", ASK),)),
        Place("outlet", "pressure_outlet", "outlets", (("pressure", 0.0),)),
    ),
    (
        Follow("inlet_pressure", "surface", "area_average", "p", "inlet", "the pressure drop"),
        Follow("outlet_flow", "surface", "flow_rate", "p", "outlet", "what leaves"),
    ),
    "liquid",
)

COOLING = Setup(
    "cooling",
    "Conjugate cooling",
    "A solid that takes heat and a coolant that carries it away.",
    (
        Setting("engine", "of14.fluid", "solves the heat in the solid and the coolant together"),
        Setting("energy", True, "the temperature is the answer"),
        Setting("density_model", "constant", "the coolant's density hardly changes"),
        _SETTLED,
        Setting("turbulence", "laminar", _LAMINAR),
    ),
    (
        Place("coolant_in", "velocity_inlet", "inlet", (("velocity", ASK), ("temperature", ASK))),
        Place("coolant_out", "pressure_outlet", "outlets", (("pressure", 0.0),)),
        Place(
            "heated_face",
            "wall",
            "base",
            (("thermal", "heat_flux"), ("heat_flux", ASK)),
            body="solid",
        ),
    ),
    (
        Follow("coolant_out_T", "surface", "mass_average", "T", "coolant_out", "the coolant's"),
        Follow("inlet_pressure", "surface", "area_average", "p", "coolant_in", "pressure drop"),
        Follow("hottest_wall", "surface", "max", "T", "heated_face", "the hottest spot"),
    ),
    "liquid",
    across="coolant_in",
    solid=True,
)

ROOM = Setup(
    "room",
    "Room ventilation",
    "Air supplied and extracted through openings, lifted by its own warmth.",
    (
        *_STEADY_AIR,
        Setting("turbulence", "kOmegaSST", "the air in a room is turbulent"),
        _SETTLED,
    ),
    (
        Place("supply", "velocity_inlet", "supply", (("velocity", ASK), ("temperature", ASK))),
        Place("return_air", "pressure_outlet", "return", (("pressure", 0.0),)),
    ),
    (
        Follow("room_T", "volume", "average", "T", why="the mean air temperature"),
        Follow("return_T", "surface", "mass_average", "T", "return_air", "the extracted air's"),
        Follow("fastest_air", "volume", "max", "U_mag", why="draughts"),
    ),
    "gas",
    across="body",
    cells=20,
)

NATURAL = Setup(
    "natural_convection",
    "Natural convection",
    "A closed space whose fluid moves because one side is warmer than the other.",
    (
        *_STEADY_AIR,
        Setting("turbulence", "laminar", "holds up to a Rayleigh number of about 1e8"),
        _SETTLED,
    ),
    (
        Place("hot_wall", "wall", "side", (("thermal", "temperature"), ("temperature", ASK))),
        Place("cold_wall", "wall", "far_side", (("thermal", "temperature"), ("temperature", ASK))),
    ),
    (
        Follow("mean_T", "volume", "average", "T", why="settles when the flow does"),
        Follow("fastest", "volume", "max", "U_mag", why="the strength of the circulation"),
    ),
    "gas",
    across="body",
    cells=30,
)

SETUPS: tuple[Setup, ...] = (PIPE, COOLING, ROOM, NATURAL)
"""The set-ups offered, in order. Faces no place names are no-slip adiabatic walls, as the
compiler makes them."""
