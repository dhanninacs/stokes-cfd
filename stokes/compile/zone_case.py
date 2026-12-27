"""One body zone as the case writers take it (ADR-0057): plain SI numbers and a cell zone name."""

from __future__ import annotations

from dataclasses import dataclass

#: The cell zone of a zone that covers its whole mesh region: OpenFOAM 14's own word for it.
ALL = "all"

Vector = tuple[float, float, float]


@dataclass(frozen=True)
class ZoneCase:
    """A heat source, a porous resistance or a rotating frame over one cell zone.

    Only the fields of its ``kind`` are set; the others are None, so the run basis of one kind does
    not move when another gains a field.
    """

    name: str
    #: `heat_source`, `porous_zone`, `rotating_zone` or `heat_exchanger`.
    kind: str
    #: The mesh's cell zone, or `ALL` for the whole region.
    cell_zone: str = ALL
    #: W over the whole body, or W/m3; one of the two.
    power: float | None = None
    power_density: float | None = None
    #: D (1/m2) and F (1/m) along `axis_1`, `axis_2` and the direction normal to both.
    darcy: Vector | None = None
    forchheimer: Vector | None = None
    axis_1: Vector | None = None
    axis_2: Vector | None = None
    #: A point of the axis (m), its direction, and the speed about it (rad/s, right-handed).
    origin: Vector | None = None
    axis: Vector | None = None
    speed: float | None = None
    #: True when the zone's mesh turns with it (`sliding`), None for a frozen rotor: out of the
    #: basis then, so a run made before the choice keeps its own.
    sliding: bool | None = None
    #: A heat exchanger: UA over its volume (W/(m3 K)) and the other side's temperature (K). None,
    #: and out of the basis, for every other kind.
    conductance: float | None = None
    other_temperature: float | None = None
