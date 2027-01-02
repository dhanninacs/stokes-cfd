"""The two fluids of a free-surface run, from the model (ADR-0059).

`with_two_fluids` completes the snapshot the one-region builder made from the region's own material:
both fluids ordered by density, the surface tension, gravity, what is filled at the start, and for
each patch the fluid that comes in there or the angle the surface makes with it. Every refusal is a
`SolveInvalid` that names what to set, so `solve.check` reports it before a run.

`fill_of` is also what the viewport's preview draws (`fluids.status`), so the picture before
the run is the shape the solver is given.

Import rule: headless; the geometry loads only when a body is filled.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from stokes.compile.errors import CompileUnsupported
from stokes.compile.two_phase import (
    ENGINE,
    ENGINES,
    HEAVY,
    LIGHT,
    Fill,
    PhaseFluid,
    TwoPhaseCase,
)
from stokes.run.errors import SolveInvalid
from stokes.run.thermal import gravity_of

if TYPE_CHECKING:
    from stokes.api.session import Session
    from stokes.compile.snapshot import PatchCondition, SolveSnapshot
    from stokes.model.nodes import Node

#: The parameter each kind's phase share is read from: what flows in, or back in at an outlet.
SHARE_PARAM: dict[str, str] = {
    "velocity_inlet": "phase_fraction",
    "mass_flow_inlet": "phase_fraction",
    "pressure_inlet": "phase_fraction",
    "pressure_outlet": "backflow_phase_fraction",
}
_WALLS = ("wall", "slip_wall", "unassigned")


def refuse(message: str, code: str = "solve.two_fluids", **details: Any) -> SolveInvalid:
    return SolveInvalid(message, code=code, details=details)


def number(value: Any, default: float = 0.0) -> float:  # Any: a QuantityValue or a number
    found = getattr(value, "value", value)
    return default if found is None else float(found)


def refuse_regions(settings: Node, mesh_status: dict[str, Any]) -> None:
    """A free surface is solved in one region; said here by name, before the multi-region builder
    asks for an energy equation this engine does not have."""
    if settings.params.get("engine") in ENGINES and len(mesh_status.get("regions") or ()) > 1:
        raise CompileUnsupported(
            "a free surface between two fluids is solved in one region, and this mesh has several: "
            "leave the other bodies out of the simulation and mesh again",
            details={"code": "compile.unsupported", "engine": ENGINE},
        )


def with_two_fluids(
    session: Session, settings: Node, snap: SolveSnapshot, mesh_status: dict[str, Any]
) -> SolveSnapshot:
    """``snap`` with its two fluids; unchanged for every other engine."""
    if snap.engine not in ENGINES:
        return snap
    from stokes.run.snapshot import _boundary_for, _domain_part, _material_of

    project = session.require_project()
    if str(settings.params.get("initial_fields") or "automatic") == "inlets":
        raise refuse(
            "a free surface starts at rest or from given values, not from the inlets' mean "
            "velocity, which would move both fluids at once: change Starting fields",
            setting="initial_fields",
        )
    region = _material_of(project, str(mesh_status.get("part") or "") or _domain_part(project))
    heavy, light = fluids_of(session, region)
    gravity = gravity_of(settings.params.get("gravity"))
    case = TwoPhaseCase(
        heavy=heavy,
        light=light,
        sigma=number(region.params.get("surface_tension")),
        gravity=gravity,
        fill=fill_of(session, region),
        max_interface_courant=number(settings.params.get("max_surface_courant"), 0.5),
    )
    case = replace(case, max_delta_t=_step_limit(project, snap, case, mesh_status))
    angle = number(region.params.get("contact_angle"), math.pi / 2)
    return replace(
        snap,
        rho=heavy.rho,
        nu=heavy.mu / heavy.rho,
        # `p` is a gauge pressure in Pa, so nothing is taken off it (`ENERGY_FIELDS`, not hashed).
        p_ref=0.0,
        patches=tuple(
            _with_phase(condition, _boundary_for(project, mesh_status, condition.name), angle)
            for condition in snap.patches
        ),
        two_phase=case,
    )


def _with_phase(condition: PatchCondition, node: Any, angle: float) -> PatchCondition:
    """A patch with the fluid that comes in there, or the angle the surface makes with it."""
    params = {} if node is None else node.params
    name = SHARE_PARAM.get(condition.kind)
    if name is not None:
        share = number(params.get(name), 1.0 if name == "phase_fraction" else 0.0)
        # A pressure inlet starts still: the share of its loss-free speed a single-fluid run starts
        # from was made with one density.
        still = condition.kind == "pressure_inlet"
        return replace(
            condition, phase_fraction=share, velocity=None if still else condition.velocity
        )
    if condition.kind in _WALLS:
        # Zero, the parameter's default, is "the region's" (`stokes.geometry.two_fluids`).
        return replace(condition, contact_angle=number(params.get("contact_angle")) or angle)
    return condition


# ---------------------------------------------------------------------- the fluids


def fluids_of(session: Session, region: Any) -> tuple[PhaseFluid, PhaseFluid]:
    """The region's two fluids at their reference temperatures, the heavier first."""
    if region is None:
        raise refuse(
            "the fluid region has no material; give it one before solving", "solve.no_material"
        )
    second = session.require_project().find(str(region.params.get("second_material") or ""))
    if second is None:
        raise refuse(
            f"{region.name} has one fluid; a free surface needs a second one: choose it beside "
            "the first",
            "solve.no_second_fluid",
            region=str(region.id),
        )
    first = session.require_project().find(str(region.params.get("material") or ""))
    found = sorted(
        (_fluid(session, material) for material in (first, second)), key=lambda f: -f.rho
    )
    if found[0].rho == found[1].rho:
        raise refuse(
            f"{found[0].label} and {found[1].label} have the same density, so neither is the "
            "heavier one: choose two different fluids",
            region=str(region.id),
        )
    return found[0], found[1]


def _fluid(session: Session, material: Any) -> PhaseFluid:
    from stokes.run.snapshot import _reference_temperature, _scalar
    from stokes.run.viscosity import viscosity_law

    if str(material.params.get("kind") or "fluid") != "fluid":
        raise refuse(
            f"{material.name} is a solid; a free surface is between two fluids",
            "materials.kind_mismatch",
        )
    reply = session.execute(
        "material.evaluate",
        material=str(material.id),
        properties=["density", "viscosity"],
        T=[_reference_temperature(session, str(material.id))],
    )
    rho, mu = _scalar(reply, "density"), _scalar(reply, "viscosity")
    if not rho or not mu:
        raise refuse(
            f"{material.name} has no density and viscosity at its reference temperature",
            "solve.no_viscosity",
            material=str(material.id),
        )
    if viscosity_law(material, rho) is not None:
        raise refuse(
            f"the viscosity of {material.name} follows the strain rate, and a free-surface run "
            "keeps each fluid's constant: choose a constant viscosity",
            "solve.non_newtonian",
            material=str(material.id),
        )
    return PhaseFluid(str(material.name), rho, mu)


# ---------------------------------------------------------------------- the fill


@dataclass(frozen=True)
class _Shape:
    """A region's fill read as a mesh refinement, so both take one shape vocabulary."""

    name: str
    id: str
    params: dict[str, Any]


def fill_of(session: Session, region: Any, *, surface: bool = True) -> Fill:
    """What one fluid fills at the start; ``surface`` off leaves a body's triangles out."""
    from stokes.mesh.errors import MeshInvalid
    from stokes.mesh.refinements import shape_of

    params = region.params
    shape = str(params.get("fill") or "level")
    inside = LIGHT if params.get("fill_with") == "lighter" else HEAVY
    if shape == "none":
        return Fill("none", inside=inside)
    if shape == "level":
        return Fill("level", level=number(params.get("fill_level")), inside=inside)
    if shape == "body":
        return _body_fill(session, region, inside, surface)
    stored = {
        name.removeprefix("fill_"): value
        for name, value in params.items()
        if name.startswith("fill_")
    }
    try:
        found = shape_of(_Shape("the fill", str(region.id), {**stored, "shape": shape}))
    except MeshInvalid as exc:
        raise refuse(
            f"the {shape} that is filled at the start needs its sizes above zero",
            "solve.fill_invalid",
            region=str(region.id),
            why=str(exc),
        ) from exc
    renamed = {"min": "low", "max": "high"}
    return Fill(**{renamed.get(name, name): value for name, value in found.items()}, inside=inside)


def _body_fill(session: Session, region: Any, inside: str, surface: bool) -> Fill:
    from stokes.geometry.export import Solid, ascii_stl_text, corners_of
    from stokes.geometry.store import GeometryStore

    part = session.require_project().find(str(region.params.get("fill_body") or ""))
    if part is None:
        raise refuse(
            "choose the body that is filled at the start, or fill to a level",
            "solve.fill_invalid",
            region=str(region.id),
        )
    if not surface:
        return Fill("body", inside=inside)
    mesh = GeometryStore.of(session).mesh(str(part.id))
    if mesh is None:
        raise refuse(
            f"{part.name} has no surface to fill: rebuild it first",
            "solve.fill_invalid",
            region=str(region.id),
            part=str(part.id),
        )
    corners = corners_of(mesh, None)
    text = ascii_stl_text(Solid(name="fill", corners=corners, faces=len(corners)))
    return Fill("body", surface=text, inside=inside)


# ---------------------------------------------------------------------- the time step


def capillary_step(density_sum: float, sigma: float, cell: float) -> float:
    """The longest stable step, s, of a surface tension taken explicitly: sqrt((rho1 + rho2) dx3 /
    (4 pi sigma)), the time the shortest wave a mesh holds takes to cross a cell.

    From Brackbill, Kothe and Zemach, J. Comput. Phys. 100 (1992) 335-354, eq. 61. To be checked by
    a person against the paper. The Courant number does not see it: a still drop has no speed, so an
    adaptive step would grow without end."""
    if sigma <= 0 or cell <= 0 or density_sum <= 0:
        return 0.0
    return math.sqrt(density_sum * cell**3 / (4.0 * math.pi * sigma))


def _step_limit(
    project: Any, snap: SolveSnapshot, case: TwoPhaseCase, mesh_status: dict[str, Any]
) -> float:
    """`capillary_step` on the mesh's smallest cell, for a run whose step adapts. The cell is the
    cube root of the smallest volume, or the base size where that is smaller (a 2D mesh's cells are
    as thick as the body)."""
    from stokes.mesh.model import SETTINGS_PATH

    if not snap.max_courant:
        return 0.0
    quality = mesh_status.get("quality")
    volume = number(quality.get("min_volume") if isinstance(quality, dict) else None)
    settings = project.find(SETTINGS_PATH)
    base = number(settings.params.get("base_size") if settings is not None else None)
    cells = [size for size in (max(volume, 0.0) ** (1 / 3), base) if size > 0]
    if not cells:
        return 0.0
    step = capillary_step(case.heavy.rho + case.light.rho, case.sigma, min(cells))
    return float(f"{step:.4g}")
