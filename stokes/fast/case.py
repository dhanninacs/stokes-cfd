"""``FastCase``: everything the Fast solver needs, as plain data (ADR-0047).

Built from a session by ``stokes.api.fast_inputs``; read by ``stokes.fast.runner``. Two cases with
the same ``geometry_key`` have the same field, box and ports, so an edit that changes only a value
(a speed, a pressure, the viscosity) keeps the lattice and the flow as they are.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from stokes.fast.ports import INLET, OUTLET, Port

if TYPE_CHECKING:
    from stokes.fast.reacting import Flamelet
    from stokes.fast.sdf import SdfSpec


@dataclass(frozen=True)
class Zone:
    """One body of the case: a fluid with its own flow, or a solid that only conducts heat
    (ADR-0047 addendum 2). Two fluid zones never mix; every zone exchanges heat with its
    neighbours."""

    name: str
    kind: str
    """``fluid`` or ``solid``."""
    field_text: str
    """The body's field in Fidget's text format: negative inside, in mm, world frame."""
    nu: float = 0.0
    """Kinematic viscosity, m2/s (a fluid's)."""
    rho: float = 1000.0
    """Density, kg/m3."""
    cp: float = 0.0
    """Specific heat, J/kg/K; 0 when the temperature is not solved."""
    kappa: float = 0.0
    """Thermal conductivity, W/m/K."""
    wall: str = "adiabatic"
    """What the zone's outside faces do unless a thermal wall holds them: ``adiabatic``,
    ``temperature`` or ``heat_flux``."""
    wall_value: float = 0.0
    """The outside faces' temperature (K) or heat flux into the body (W/m2)."""
    start: float | None = None
    """The temperature the zone starts at, K; None for the case's reference."""
    sdf: SdfSpec | None = field(default=None, compare=False)
    """An imported body's sampled field (``stokes.fast.sdf``): ``field_text`` is then its ``sdf``
    line, and the samples go at the end of the masks' buffer, in zone order."""


@dataclass(frozen=True)
class FastCase:
    field_text: str
    """The fluid's field in Fidget's text format: negative in the fluid, in mm, world frame."""
    low: tuple[float, float, float]
    """The fluid's bounding box, m."""
    high: tuple[float, float, float]
    ports: tuple[Port, ...]
    nu: float
    """Kinematic viscosity, m2/s."""
    smallest: float = 0.0
    """The fluid body's smallest dimension (m), for the thin-feature warning; 0 when unknown."""
    label: str = ""
    """What the fluid is, for messages: the part's path."""
    zones: tuple[Zone, ...] = ()
    """Every body of the case, fluids first; empty for one fluid, which is then
    ``field_text`` and ``nu``."""
    thermal: bool = False
    """True when the temperature is solved."""
    solve_model: str = ""
    """The turbulence model the solve is set to (``/solver/settings``), as the model tree names it;
    "" when the project has no solver settings. The preview follows it with ``turbulence: auto``
    (``stokes.fast.following``)."""
    solve_family: str = ""
    """That model's family: ``laminar``, ``RAS`` or ``LES``."""
    flat: int = -1
    """The axis across the plane of a 2D case (ADR-0031 ``planar``): the lattice has one cell
    there and wraps onto itself, so the flow is exactly 2D. -1 in 3D."""
    depth: float = 0.0
    """A 2D case's thickness across its plane, m (the fluid box's extent along ``flat``); a flow
    in m3/s is through that depth, as ADR-0031 decision 7 has it for OpenFOAM. 0 in 3D."""
    reacting: Flamelet | None = field(default=None, compare=False)
    """The reacting preview's table (``stokes.fast.reacting``): the temperature's step then
    carries the mixture fraction, and the flow takes the flame's expansion. None otherwise."""
    time_means: tuple[str, ...] = ()
    """The boundaries whose values vary in time (ADR-0022 addendum 2026-11-24): the preview is
    steady and holds each at its time-mean, which the panel says."""

    @property
    def all_zones(self) -> tuple[Zone, ...]:
        """The zones, with the one fluid of a case that names none."""
        return self.zones or (Zone("fluid", "fluid", self.field_text, self.nu),)

    def fastest_in(self, zone: int) -> float:
        """The fastest inlet of one zone, m/s; 0 with none."""
        speeds = [sum(c * c for c in p.velocity) ** 0.5 for p in self.inlets if p.zone == zone]
        return max(speeds, default=0.0)

    @property
    def sampled(self) -> tuple[SdfSpec, ...]:
        """The imported bodies' sampled fields, in zone order."""
        return tuple(z.sdf for z in self.all_zones if z.sdf is not None)

    @property
    def inlets(self) -> tuple[Port, ...]:
        return tuple(p for p in self.ports if p.kind == INLET)

    @property
    def outlets(self) -> tuple[Port, ...]:
        return tuple(p for p in self.ports if p.kind == OUTLET)

    @property
    def fastest(self) -> float:
        """The fastest inlet's speed, m/s; 0 with no inlet."""
        speeds = [sum(c * c for c in p.velocity) ** 0.5 for p in self.inlets]
        return max(speeds, default=0.0)

    @property
    def geometry_key(self) -> str:
        """What the lattice's classification depends on: the field, the box and the port shapes."""
        digest = hashlib.sha256(self.field_text.encode("utf-8"))
        for zone in self.zones:
            digest.update(repr((zone.name, zone.kind)).encode())
            digest.update(zone.field_text.encode("utf-8"))
        digest.update(repr(self.thermal).encode())
        if self.reacting is not None:
            digest.update(self.reacting.digest.encode())
        digest.update(repr(self.flat).encode())
        digest.update(repr((self.low, self.high)).encode("utf-8"))
        for p in self.ports:
            digest.update(
                repr(
                    (p.name, p.kind, p.zone, p.origin, p.normal, p.u_min, p.v_min, p.pixel)
                ).encode()
            )
            digest.update(p.mask.tobytes())
        return digest.hexdigest()[:16]
