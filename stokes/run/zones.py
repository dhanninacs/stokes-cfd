"""The body zones of a solve snapshot (ADR-0057): the tree's zone nodes over the mesh's cell zones.

`attach` runs once, on the finished snapshot of one region or several. A zone on a body a region
holds covers that whole mesh region; one on a body laid inside a region's flow covers the cell zone
the mesher made for it, which the mesh result recorded (`meta.inner_zones`). A mesh without it was
made before the zone (or by a mesher that makes none) and is refused: the case would run without the
zone and say nothing.

A porous zone given by a curve or a plate gets its coefficients here, from the region's material at
its reference temperature (`resistance_of`), so a change of fluid is a change of the fit.

A rotating zone's walls are found from the geometry (`stokes.mesh.zone_walls`): every no-slip wall
whose cells are in the zone turns with it, but the ones the user marked as standing still.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from stokes.compile.snapshot import PatchCondition, SolveSnapshot
from stokes.compile.zone_case import ALL, Vector, ZoneCase
from stokes.physics.zones.model import HEAT_SOURCE, POROUS_ZONE
from stokes.physics.zones.placement import WHOLE, Placed, placed_zones
from stokes.run.errors import SolveInvalid

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.session import Session
    from stokes.model.nodes import Node
    from stokes.physics.zones.resistance import Fit

_UNASSIGNED = "unassigned"


def number(node: Node, name: str) -> float:
    """A zone's numeric parameter in SI."""
    value = node.params.get(name)
    return float(getattr(value, "value", value) or 0.0)


def vector(node: Node, name: str) -> Vector:
    values = [float(v) for v in node.params.get(name) or (0.0, 0.0, 0.0)]
    return (values[0], values[1], values[2])


def resistance_of(node: Node, density: float, viscosity: float) -> Fit | None:
    """The fit of a porous zone given by a curve or a plate; None for one given its coefficients."""
    from stokes.physics.zones.resistance import fit_curve, plate

    given = str(node.params.get("given"))
    if given == "curve":
        return fit_curve(
            node.params.get("curve") or [],
            number(node, "thickness"),
            number(node, "curve_density") or density,
            number(node, "curve_viscosity") or viscosity,
        )
    if given == "perforated_plate":
        return plate(float(node.params.get("open_area") or 0.0), number(node, "thickness"))
    return None


def case_of(node: Node, cell_zone: str, density: float, viscosity: float) -> ZoneCase:
    """A zone node as the writers take it."""
    name, kind = str(node.name), str(node.type)
    if kind == HEAT_SOURCE:
        given = str(node.params.get("given"))
        strength = number(node, given)
        return ZoneCase(
            name,
            kind,
            cell_zone,
            power=strength if given == "power" else None,
            power_density=strength if given == "power_density" else None,
        )
    if kind == POROUS_ZONE:
        fit = resistance_of(node, density, viscosity)
        if fit is None:
            darcy = tuple(number(node, f"darcy_{i}") for i in (1, 2, 3))
            forchheimer = tuple(number(node, f"forchheimer_{i}") for i in (1, 2, 3))
        else:
            across = float(node.params.get("cross_factor") or 0.0)
            darcy = (fit.darcy, across * fit.darcy, across * fit.darcy)
            forchheimer = (fit.forchheimer, across * fit.forchheimer, across * fit.forchheimer)
        return ZoneCase(
            name,
            kind,
            cell_zone,
            darcy=(darcy[0], darcy[1], darcy[2]),
            forchheimer=(forchheimer[0], forchheimer[1], forchheimer[2]),
            axis_1=vector(node, "direction_1"),
            axis_2=vector(node, "direction_2"),
        )
    return ZoneCase(
        name,
        kind,
        cell_zone,
        origin=(number(node, "origin.x"), number(node, "origin.y"), number(node, "origin.z")),
        axis=vector(node, "axis"),
        speed=number(node, "speed"),
    )


def attach(session: Session, snap: SolveSnapshot, mesh_status: dict[str, Any]) -> SolveSnapshot:
    """``snap`` with the project's zones on its regions; the same record when there are none."""
    project = session.require_project()
    placed = placed_zones(project)
    if not placed:
        return snap
    made = {
        str(row.get("part")): row
        for row in mesh_status.get("inner_zones") or []
        if isinstance(row, dict)
    }
    meshed = {
        str(r.get("part")): str(r.get("name"))
        for r in mesh_status.get("regions") or []
        if isinstance(r, dict)
    }
    by_region: dict[str, list[tuple[Placed, str]]] = {}
    for zone in placed:
        if zone.part is None:
            raise _refused(zone, "names a body that is gone: choose its body again")
        if zone.part.params.get("simulate", True) is False:
            raise _refused(zone, "is on a body left out of the simulation: use the body again")
        key = str(zone.part.id)
        if zone.placement == WHOLE:
            if snap.regions and key not in meshed:
                raise _refused(zone, "is on a body the mesh does not hold: generate it again")
            by_region.setdefault(meshed.get(key, ""), []).append((zone, ALL))
            continue
        row = made.get(key)
        if row is None:
            raise SolveInvalid(
                f"the mesh has no cells set apart for {zone.part.name!r}, the body of the zone "
                f"{zone.node.name!r}: generate the mesh again with snappyHexMesh",
                code="solve.zone_not_meshed",
                details={"zone": str(zone.node.id), "part": key},
            )
        by_region.setdefault(str(row.get("region") or ""), []).append((zone, str(row["name"])))
    _refuse_other_streams(project, snap, mesh_status, by_region)
    if not snap.regions:
        return _fluid(session, snap, by_region.get("", []))
    regions = []
    for region in snap.regions:
        zones = by_region.get(region.name, [])
        if region.fluid is not None:
            regions.append(replace(region, fluid=_fluid(session, region.fluid, zones)))
        else:
            solids = tuple(case_of(z.node, name, region.rho, 0.0) for z, name in zones)
            regions.append(replace(region, zones=solids))
    return replace(snap, regions=tuple(regions))


def _refuse_other_streams(
    project: Any,  # Any: Project
    snap: SolveSnapshot,
    mesh_status: dict[str, Any],
    by_region: dict[str, list[tuple[Placed, str]]],
) -> None:
    """One mesh region, and a zone on a body that is not it: a mesher that meshes the domain part
    alone left that body out, so its zone would silently be the whole flow's."""
    if snap.regions:
        return
    from stokes.run.snapshot import _domain_part

    domain = str(mesh_status.get("part") or mesh_status.get("domain_part") or "")
    domain = domain or _domain_part(project)
    for zone, cell_zone in by_region.get("", []):
        if cell_zone == ALL and str(zone.part.id) != domain:
            raise _refused(
                zone,
                "is on a body this mesh left out: mesh every region with snappyHexMesh, or put "
                "the zone on the meshed body",
            )


def _refused(zone: Placed, why: str) -> SolveInvalid:
    return SolveInvalid(
        f"the zone {zone.node.name!r} {why}",
        code="solve.zone_invalid",
        details={"zone": str(zone.node.id)},
    )


def _fluid(session: Session, snap: SolveSnapshot, zones: list[tuple[Placed, str]]) -> SolveSnapshot:
    """One fluid's snapshot with its zones, and its walls that turn with one."""
    if not zones:
        return snap
    viscosity = snap.mu if snap.mu > 0 else snap.nu * snap.rho
    cases = tuple(case_of(z.node, name, snap.rho, viscosity) for z, name in zones)
    turning: dict[str, str] = {}
    for (zone, _name), case in zip(zones, cases, strict=True):
        if case.speed is None:
            continue
        for patch in _turning_walls(session, zone, snap.patches):
            if patch in turning:
                raise _refused(zone, f"and {turning[patch]!r} both turn the wall {patch!r}")
            turning[patch] = case.name
    patches = tuple(
        replace(p, mrf_zone=turning[p.name]) if p.name in turning else p for p in snap.patches
    )
    return replace(snap, zones=cases, patches=patches)


def _turning_walls(
    session: Session, zone: Placed, patches: tuple[PatchCondition, ...]
) -> list[str]:
    """The patches of ``patches`` that turn with a rotating zone, by `zone_walls`' verdict."""
    from stokes.mesh.zone_walls import PARTLY, TURNS, zone_walls

    verdicts = {wall.patch: wall for wall in zone_walls(session, zone)}
    out: list[str] = []
    for patch in patches:
        wall = verdicts.get(patch.name)
        if wall is None or patch.kind not in ("wall", "slip_wall", _UNASSIGNED):
            continue
        if wall.state == PARTLY:
            raise _refused(
                zone,
                f"holds {wall.share:.0%} of the wall {patch.name!r}, and a wall turns as one: "
                "give the part that turns its own boundary, or mark the wall as standing still",
            )
        if wall.state != TURNS:
            continue
        if patch.kind == "slip_wall":
            raise _refused(
                zone,
                f"would turn the frictionless wall {patch.name!r}: make it no-slip, or mark it as "
                "standing still",
            )
        out.append(patch.name)
    return out


def prune(body: dict[str, Any]) -> None:  # Any: asdict JSON
    """Leave the zones out of the run basis where there are none, so an older run keeps its own."""
    regions = body.get("regions") or ()
    for held in (body, *regions, *(r.get("fluid") for r in regions)):
        if isinstance(held, dict) and not held.get("zones"):
            held.pop("zones", None)
