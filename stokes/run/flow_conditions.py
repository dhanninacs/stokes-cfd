"""The flow conditions of ADR-0022's 2026-12-15 addendum, as the solve snapshot reads them.

Walls that move or turn, rough walls, developed and swirling inlets, pressure inlets, outlets that
take a given flow, and the fields the solve starts from. `stokes.run.snapshot` calls these for each
patch; this module holds what they need beyond one boundary: the region's inflow (a fraction of it,
the mean inlet velocity) and the speed an inlet without a given velocity has for its turbulence.

## The formulas, each to be checked by a person

- a mass-flow inlet's mean speed, `m / (rho A)` (continuity);
- a pressure inlet's loss-free speed, `sqrt(2 (P0 - p) / rho)`, the Bernoulli equation between still
  fluid at the total pressure `P0` and the region's mean outlet pressure `p`. It is an upper bound,
  used only to size the inflow turbulence (an estimate within its factor of two or so anyway);
- the mean inlet velocity, the inlets' mean velocities weighted by their volume flow.

Headless; no tree is changed.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from stokes.compile.of14.start_up import natural_convection
from stokes.compile.snapshot import InitialFields, PatchCondition, SolveSnapshot
from stokes.run.errors import SolveInvalid

#: The share of a pressure inlet's loss-free speed its iterations start from. **A pressure inlet
#: must not start from rest** (measured on FoamWin 14, 2026-12-15, a 20-cell duct at 60 Pa): with no
#: flow at the opening the first momentum equation has almost no diagonal, the first correction
#: threw the speed from 0 to 3500 m/s, `p0 - U^2 / 2` followed it, and the run ended in NaN or
#: reversed. Started at half the loss-free speed it converged to the right one, with and without
#: friction.
START_SHARE = 0.5

#: The walls roughness and motion mean something on.
_MOVING = ("moving", "rotating")

Vector = tuple[float, float, float]


def number(value: Any) -> float:  # Any: a stored parameter value
    """A parameter's value as a float, unwrapping a `QuantityValue`."""
    return float(getattr(value, "value", value) or 0.0)


def vector(value: Any) -> Vector:  # Any: a stored array
    """A stored three-number array as floats; a missing one is zero."""
    items = [number(item) for item in (value or (0.0, 0.0, 0.0))]
    if len(items) != 3:
        raise SolveInvalid(
            f"a direction or a point needs three numbers, not {len(items)}",
            code="solve.invalid",
            details={"values": items},
        )
    return (items[0], items[1], items[2])


@dataclass(frozen=True)
class FlowContext:
    """What the region's other settings decide about its boundaries."""

    #: kg/m³, the material's at its reference temperature.
    rho: float
    #: A turbulence model other than laminar.
    turbulence: bool = False
    #: Energy on, with the density following the ideal-gas law: an inlet's density is then
    #: `rho T_ref / T`, at the operating pressure.
    ideal_gas: bool = False
    reference_temperature: float = 300.0

    def inlet_density(self, params: Any) -> float:  # Any: node params
        temperature = number(params.get("temperature"))
        if self.ideal_gas and temperature > 0.0:
            return self.rho * self.reference_temperature / temperature
        return self.rho


def wall_values(params: Any, patch: str, *, turbulence: bool) -> dict[str, Any]:  # Any: node params
    """A wall's motion and roughness. `values` stay out when they are not asked for, so a plain
    wall's snapshot, and its basis, are what they always were."""
    shear = str(params.get("shear") or "no_slip")
    out: dict[str, Any] = {}
    if shear == "slip":
        return out
    if shear == "moving":
        velocity = (
            number(params.get("velocity_x")),
            number(params.get("velocity_y")),
            number(params.get("velocity_z")),
        )
        if math.hypot(*velocity) == 0.0:
            raise SolveInvalid(
                f"the moving wall {patch!r} has no velocity: give it one, or make it no-slip",
                code="solve.invalid",
                details={"patch": patch, "shear": shear},
            )
        out["wall_velocity"] = velocity
    elif shear == "rotating":
        speed = number(params.get("rotation_speed"))
        axis = vector(params.get("rotation_axis"))
        if speed == 0.0 or math.hypot(*axis) == 0.0:
            raise SolveInvalid(
                f"the rotating wall {patch!r} needs a speed and an axis direction",
                code="solve.invalid",
                details={"patch": patch, "speed": speed, "axis": list(axis)},
            )
        out["rotation_speed"] = speed
        out["rotation_axis"] = axis
        out["rotation_origin"] = vector(params.get("rotation_origin"))
    height = number(params.get("roughness_height"))
    # A laminar flow does not feel sand-grain roughness: the parameter is then not in use, as the
    # inlets' turbulence parameters are not.
    if turbulence and height > 0.0:
        out["roughness_height"] = height
        out["roughness_constant"] = number(params.get("roughness_constant")) or 0.5
    return out


def inlet_shape(params: Any, kind: str, *, turbulence: bool) -> dict[str, Any]:  # Any: params
    """An inlet's developed profile and swirl, for the kinds that take them."""
    out: dict[str, Any] = {}
    normal = kind != "velocity_inlet" or str(params.get("direction") or "normal") == "normal"
    if normal and str(params.get("inlet_profile") or "uniform") == "developed":
        out["inlet_profile"] = "turbulent" if turbulence else "laminar"
    swirl = number(params.get("swirl_speed")) if kind != "velocity_inlet" else 0.0
    if swirl != 0.0:
        out["swirl"] = swirl
    return out


def condition_values(
    params: Any,
    kind: str,
    patch: str,
    *,
    turbulence: bool,  # Any: node params
) -> dict[str, Any]:
    """The addendum's values of one boundary, for the snapshot's patch; empty for a kind that has
    none of them."""
    if kind == "wall":
        return wall_values(params, patch, turbulence=turbulence)
    if kind in ("velocity_inlet", "mass_flow_inlet", "volume_flow_inlet"):
        return inlet_shape(params, kind, turbulence=turbulence)
    return {}


# ---------------------------------------------------------------- the region's inflow


@dataclass(frozen=True)
class Inflow:
    """One inlet's flow: its mean velocity vector, m³/s and kg/s."""

    patch: str
    velocity: Vector
    volume: float
    mass: float


def inflow_of(condition: PatchCondition, inward: Vector, area: float, rho: float) -> Inflow | None:
    """An inlet's flow from its snapshot values, or None for a kind that brings in no known flow.

    ``inward`` is the unit normal into the region and ``area`` the faces' (both `tag.anchor`'s).
    A velocity inlet that faces several ways brings in its speed times the whole area.
    """
    if area <= 0.0:
        return None
    if condition.kind == "mass_flow_inlet" and condition.mass_flow is not None:
        speed = condition.mass_flow / (rho * area)
        velocity = (inward[0] * speed, inward[1] * speed, inward[2] * speed)
        return Inflow(condition.name, velocity, speed * area, condition.mass_flow)
    if condition.kind != "velocity_inlet" or condition.velocity is None:
        return None
    if condition.volume_flow is not None:
        volume = condition.volume_flow
    elif condition.normal_speed is not None:
        volume = condition.normal_speed * area
    else:
        volume = sum(v * n for v, n in zip(condition.velocity, inward, strict=True)) * area
    if volume <= 0.0:
        return None
    return Inflow(condition.name, condition.velocity, volume, rho * volume)


def mean_outlet_pressure(patches: Sequence[PatchCondition]) -> float:
    """The mean gauge pressure of the pressure outlets, 0 without one."""
    held = [p.pressure for p in patches if p.kind == "pressure_outlet" and p.pressure is not None]
    return sum(held) / len(held) if held else 0.0


def outlet_shares(
    fractions: dict[str, float], patches: Sequence[PatchCondition], inflows: Sequence[Inflow]
) -> dict[str, float]:
    """kg/s for each outlet given as a fraction of the region's inflow.

    Refused by name: a region whose inflow is not known beforehand (a pressure inlet), an inflow
    that varies in time, and fractions that leave nothing for the pressure outlet.
    """
    if not fractions:
        return {}
    names = ", ".join(sorted(fractions))
    unknown = [p.name for p in patches if p.kind == "pressure_inlet"]
    varying = [
        p.name
        for p in patches
        if p.velocity_profile or p.mass_flow_profile or p.volume_flow_profile
    ]
    if unknown or varying or not inflows:
        why = (
            f"the inflow through {', '.join(unknown)} is a result"
            if unknown
            else f"the inflow through {', '.join(varying)} varies in time"
            if varying
            else "the region has no inlet with a given flow"
        )
        raise SolveInvalid(
            f"{names} takes a fraction of the inflow, but {why}; give it a mass flow instead",
            code="solve.outlet_fraction",
            details={"outlets": sorted(fractions)},
        )
    if sum(fractions.values()) >= 1.0:
        raise SolveInvalid(
            f"the fractions of {names} add up to {sum(fractions.values()):g}; they must leave a "
            "share for the pressure outlet (below 1)",
            code="solve.outlet_fraction",
            details={"fractions": fractions},
        )
    total = sum(inflow.mass for inflow in inflows)
    return {name: fraction * total for name, fraction in fractions.items()}


def reference_speed(
    condition: PatchCondition, inflow: Inflow | None, area: float, rho: float, outlet: float
) -> float | None:
    """The speed an inlet's turbulence is made from, for a kind whose velocity is not given."""
    if condition.kind == "mass_flow_inlet":
        return inflow.volume / area if inflow is not None and area > 0.0 else None
    if condition.kind == "pressure_inlet" and condition.total_pressure is not None:
        head = condition.total_pressure - outlet
        return math.sqrt(2.0 * head / rho) if head > 0.0 and rho > 0.0 else None
    return None


# ---------------------------------------------------------------- what the solve starts from


def initial_fields(
    params: Any,  # Any: the settings node's params
    patches: Sequence[PatchCondition],
    inflows: Sequence[Inflow],
    *,
    energy: bool,
    species: bool,
    region_temperature: float | None,
) -> InitialFields | None:
    """The starting fields, or None for a start at rest at the writer's own temperature (the
    snapshot every run had before the setting existed)."""
    choice = str(params.get("initial_fields") or "automatic")
    velocity: Vector = (0.0, 0.0, 0.0)
    pressure = 0.0
    temperature: float | None = None
    if choice == "inlets":
        total = sum(inflow.volume for inflow in inflows)
        if total > 0.0:
            velocity = (
                sum(i.velocity[0] * i.volume for i in inflows) / total,
                sum(i.velocity[1] * i.volume for i in inflows) / total,
                sum(i.velocity[2] * i.volume for i in inflows) / total,
            )
        pressure = mean_outlet_pressure(patches)
        temperature = _inlet_temperature(patches, inflows)
    elif choice == "values":
        velocity = (
            number(params.get("start_velocity_x")),
            number(params.get("start_velocity_y")),
            number(params.get("start_velocity_z")),
        )
        pressure = number(params.get("start_pressure"))
        temperature = number(params.get("initial_temperature")) or None
    if species:
        temperature = None  # the species engine's own initial_temperature, always (ADR-0052)
    if region_temperature is not None and region_temperature > 0.0:
        temperature = region_temperature
    found = InitialFields(
        velocity=velocity,
        pressure=pressure,
        temperature=temperature if energy else None,
        potential=choice == "potential",
    )
    return None if found == InitialFields() else found


def with_automatic_start(snap: SolveSnapshot, params: Any) -> SolveSnapshot:  # Any: node params
    """``snap`` with the start `automatic` picks for it (ADR-0022 addendum 2027-01-01).

    Each rule is a measurement: potential flow settled a ball's drag to 1 % in 94 iterations
    against 220 from rest, and never blew up as the inlets' mean velocity did in a duct with a
    corner. Steady natural convection from rest went to `nan` from Ra 1e5 up. A run in time starts
    at rest, because its start is part of the question asked. Anything not measured does too.
    """
    # `coarse` starts as `automatic` does when its coarse run fails (`stokes.api.coarse_start`).
    if str(params.get("initial_fields") or "automatic") not in ("automatic", "coarse"):
        return snap
    if snap.transient or snap.regions or snap.zones or snap.species or snap.two_phase:
        return snap
    start = snap.initial or InitialFields()
    if snap.engine == "of14.incompressibleFluid" and _flows_through(snap.patches):
        return replace(snap, initial=replace(start, potential=True))
    if snap.engine == "of14.fluid" and natural_convection(snap):
        return replace(snap, initial=replace(start, start_up=True))
    return snap


def _flows_through(patches: Sequence[PatchCondition]) -> bool:
    """A given flow in and a pressure outlet. Not a pressure inlet: potential flow takes the same
    potential at every pressure opening, which is no flow between them."""
    kinds = {p.kind for p in patches}
    return (
        bool(kinds & {"velocity_inlet", "mass_flow_inlet"})
        and "pressure_outlet" in kinds
        and "pressure_inlet" not in kinds
    )


def _inlet_temperature(
    patches: Sequence[PatchCondition], inflows: Sequence[Inflow]
) -> float | None:
    """The inlets' mean temperature weighted by their mass flow (equal weights when no inlet's
    flow is given), or None without one."""
    mass = {inflow.patch: inflow.mass for inflow in inflows}
    held = [
        (p.temperature, mass.get(p.name, 0.0 if mass else 1.0))
        for p in patches
        if p.kind in ("velocity_inlet", "mass_flow_inlet", "pressure_inlet")
        and p.temperature is not None
        and p.temperature > 0.0
    ]
    weight = sum(w for _t, w in held)
    return sum(t * w for t, w in held) / weight if weight > 0.0 else None


def walls_drive(patches: Sequence[PatchCondition]) -> bool:
    """Whether a moving or rotating wall drives the flow: no inlet is then needed."""
    return any(p.wall_velocity is not None or p.rotation_speed is not None for p in patches)


def wall_moves(params: Any) -> bool:  # Any: node params
    """Whether a boundary is a wall that moves or turns."""
    return params.get("kind") == "wall" and str(params.get("shear") or "") in _MOVING
