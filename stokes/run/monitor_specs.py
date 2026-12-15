"""The project's monitors as the writer takes them (ADR-0023 addendum 2026-12-15).

`build` turns the `/monitors` nodes into `stokes.compile.snapshot.MonitorSpec` records against a
solve snapshot: boundaries become the mesh's patches, the field is checked against what the engine
solves, a point is checked against the fluid, and the solver's number gets its scale and unit.

**What the user reads is always in SI units a person expects**, whatever the solver writes:

* an incompressible engine's pressure is kinematic (p/rho, m²/s²): times the density, Pa;
* the energy engines' pressure is absolute: less the operating pressure, so every pressure a
  monitor reads is a gauge one, as the outlet's value is given;
* a flow rate is positive **into** the domain when every boundary measured is an inlet, else out of
  it (the rule `results.streams` states); m³/s from an incompressible engine, kg/s with energy;
* a force is in N: `rhoInf` is the fluid's density for a kinematic pressure. Along the direction
  given, acting **on** the wall;
* the coefficients are `F / (½ rho V² A)` and `M / (½ rho V² A L)`, the definitions OpenFOAM's
  `forceCoeffs` uses (its template `forces/forceCoeffsIncompressible` names the same references).

Checked with typed refusals, so `solve.check` lists them before a run. Import rule: headless; the
geometry loads only when a monitor is a point.
"""

from __future__ import annotations

import contextlib
import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from stokes.compile.monitors import LIQUID_LEVEL
from stokes.compile.snapshot import MonitorSpec, PatchCondition, SolveSnapshot
from stokes.compile.two_phase import ALPHA
from stokes.model.monitors import MONITOR_TYPE, MONITORS_PATH, unit_vector
from stokes.run.errors import SolveInvalid

if TYPE_CHECKING:
    from stokes.api.session import Session
    from stokes.model.nodes import Node
    from stokes.model.project import Project

INLET_KINDS = frozenset({"velocity_inlet", "mass_flow_inlet", "volume_flow_inlet"})
WALL_KINDS = frozenset({"wall", "slip_wall"})
SPEEDS: tuple[str, ...] = ("U_mag", "U_x", "U_y", "U_z")

_UNITS: dict[str, str] = {
    "p": "Pa",
    "T": "K",
    **dict.fromkeys(SPEEDS, "m/s"),
    "k": "m2/s2",
    "epsilon": "m2/s3",
    "omega": "1/s",
    "nut": "m2/s",
}
#: Units times an area that have a name of their own; another becomes `<unit> m2`.
_INTEGRAL_UNITS: dict[str, str] = {"Pa": "N", "m/s": "m3/s", "": "m2"}
_OPERATION_WORDS: dict[str, str] = {
    "area_average": "Average",
    "mass_average": "Flow-weighted",
    "average": "Average",
    "min": "Lowest",
    "max": "Highest",
    "integral": "Integral of",
}
_PART_WORDS = {"total": "", "pressure": "Pressure ", "viscous": "Viscous "}


@dataclass(frozen=True)
class FieldChoice:
    """One field a monitor may follow with the current settings."""

    name: str
    unit: str


def monitor_nodes(project: Project) -> list[Node]:
    """The project's monitors, in tree order."""
    group = project.find(MONITORS_PATH)
    return [] if group is None else [n for n in group.children if n.type == MONITOR_TYPE]


#: What a free-surface run adds (ADR-0059): the heavier fluid's volume fraction, under a name with
#: no dot, and the depth of that fluid at a point.
PHASE_FRACTION = "phase_fraction"
_FREE_SURFACE = (FieldChoice(PHASE_FRACTION, ""), FieldChoice(LIQUID_LEVEL, "m"))


def fields_of(
    energy: bool, turbulence: str, species: tuple[str, ...] = (), *, two_fluids: bool = False
) -> list[FieldChoice]:
    """The fields a solve with these settings has, p and the speed first."""
    from stokes.engines.turbulence import model

    names = ["p", *SPEEDS, *(["T"] if energy else [])]
    # An unknown model is `solve.check`'s finding, not this list's.
    with contextlib.suppress(ValueError):
        names += [f for f in model(turbulence or "laminar").fields if f in _UNITS]
    return [
        *(FieldChoice(n, _UNITS[n]) for n in dict.fromkeys(names)),
        *(FieldChoice(n, "") for n in species if n not in _UNITS),
        *(_FREE_SURFACE if two_fluids else ()),
    ]


def refuse(name: str, why: str, code: str = "monitor.invalid", **details: Any) -> SolveInvalid:
    """A monitor's refusal, naming it."""
    return SolveInvalid(
        f"the monitor {name!r}: {why}", code=code, details={"monitor": name, **details}
    )


def vector(node: Node, name: str) -> tuple[float, float, float]:
    """A vector parameter's components, SI."""
    x, y, z = (float(getattr(node.params.get(f"{name}.{a}"), "value", 0.0)) for a in "xyz")
    return (x, y, z)


def number(node: Node, name: str) -> float:
    """A quantity parameter's value, SI; 0 when unset."""
    return float(getattr(node.params.get(name), "value", 0.0) or 0.0)


def build(
    session: Session, settings: Node, snap: SolveSnapshot, mesh_status: dict[str, Any]
) -> SolveSnapshot:
    """``snap`` with the project's monitors and the settings' stop rule; unchanged without any."""
    project = session.require_project()
    nodes = monitor_nodes(project)
    if not nodes:
        return snap
    context = _Context(session, project, snap, mesh_status)
    return replace(
        snap,
        user_monitors=tuple(context.spec(node) for node in nodes),
        stop_rule=str(settings.params.get("stop_rule") or "any"),
    )


class _Context:
    """The snapshot a set of monitors is read against, and the mesh region of each patch."""

    def __init__(
        self, session: Session, project: Project, snap: SolveSnapshot, mesh_status: dict[str, Any]
    ) -> None:
        self.session, self.project, self.snap = session, project, snap
        self.region_of: dict[str, str] = {}
        if snap.regions:
            regions = [r for r in mesh_status.get("regions") or [] if isinstance(r, dict)]
            # The fluids first: a patch a fluid and a solid both list is the fluid's opening.
            for region in sorted(regions, key=lambda r: r.get("kind") == "solid"):
                for patch in region.get("patches") or ():
                    self.region_of.setdefault(str(patch), str(region.get("name")))

    # ---------------------------------------------------------------- one monitor

    def spec(self, node: Node) -> MonitorSpec:
        kind = str(node.params.get("kind"))
        base = MonitorSpec(
            name=node.name,
            kind=kind,
            tolerance=float(node.params.get("tolerance") or 1e-3) if node.params.get("stop") else 0,
            window=int(node.params.get("window") or 50),
        )
        build_kind = {
            "point": self._point,
            "surface": self._surface,
            "volume": self._volume,
            "force": self._force,
        }[kind]
        return build_kind(node, base)

    def _case(self, region: str) -> SolveSnapshot | None:
        """The fluid case of a mesh region (None for a solid), the snapshot itself for one."""
        if not region:
            return self.snap
        return next((r.fluid for r in self.snap.regions if r.name == region), None)

    def _field(self, node: Node, region: str) -> tuple[str, float, str]:
        """``(field, scale, unit)``, refused when the region's equations do not have the field."""
        name = str(node.params.get("field"))
        case = self._case(region)
        if case is None:
            choices = [FieldChoice("T", "K")]  # a solid conducts and nothing else
        else:
            species = case.species.species if case.species is not None else ()
            choices = fields_of(
                case.energy,
                case.turbulence,
                tuple(species),
                two_fluids=case.two_phase is not None,
            )
        found = next((c for c in choices if c.name == name), None)
        if found is None:
            known = ", ".join(c.name for c in choices[:12])
            raise refuse(
                node.name,
                f"this set-up solves no field {name!r}; it has {known}",
                "monitor.field_unavailable",
                field=name,
            )
        if name == LIQUID_LEVEL and node.params.get("kind") != "point":
            raise refuse(node.name, "the liquid level is read at a point; make it a point monitor")
        scale = case.rho if name == "p" and case is not None and self._kinematic(case) else 1.0
        return ALPHA if name == PHASE_FRACTION else name, scale, found.unit

    def _offset(self, field: str, region: str) -> float:
        """The operating pressure the solver's p includes, Pa; 0 for a kinematic one."""
        case = self._case(region)
        if field != "p" or case is None or self._kinematic(case):
            return 0.0
        return float(case.p_ref)

    def _kinematic(self, case: SolveSnapshot) -> bool:
        """Whether the engine's pressure is p/rho: every one that does not run a `fluid` case. A
        multi-region case is one whichever solver runs it (ADR-0055: the coupled solvers read
        `foamMultiRun`'s files unchanged)."""
        return case.two_phase is None and not (self._mass_flux and case.energy)

    @property
    def _mass_flux(self) -> bool:
        return bool(self.snap.regions) or self.snap.engine in _MASS_FLUX_ENGINES

    def _patches(self, node: Node, param: str) -> tuple[PatchCondition, ...]:
        """The mesh patches of a list of boundaries, refused when one is gone or not meshed."""
        out: list[PatchCondition] = []
        for ref in node.params.get(param) or []:
            boundary = self.project.find(str(ref))
            if boundary is None:
                raise refuse(
                    node.name,
                    "one of its boundaries was deleted; choose its boundaries again",
                    "monitor.boundary_missing",
                )
            region = self.region_of.get(boundary.name, "")
            case = self._case(region) or self.snap
            patch = next((p for p in case.patches if p.name == boundary.name), None)
            if patch is None:
                raise refuse(
                    node.name,
                    f"the mesh has no patch for the boundary {boundary.name!r}; mesh again, or "
                    "choose another",
                    "monitor.boundary_missing",
                    boundary=boundary.name,
                )
            out.append(patch)
        if not out:
            raise refuse(node.name, "it has no boundaries; choose at least one")
        return tuple(out)

    def _one_region(self, node: Node, patches: tuple[PatchCondition, ...]) -> str:
        """The one mesh region the patches are in: a function object reads one region."""
        found = {self.region_of.get(p.name, "") for p in patches}
        if len(found) > 1:
            raise refuse(
                node.name,
                f"its boundaries are in several regions ({', '.join(sorted(found))}); make one "
                "monitor for each",
            )
        return found.pop()

    def _point(self, node: Node, base: MonitorSpec) -> MonitorSpec:
        position = vector(node, "position")
        region = check_point(self.session, node.name, position, bool(self.snap.regions))
        field, scale, unit = self._field(node, region)
        return replace(
            base,
            offset=self._offset(field, region),
            field=field,
            position=position,
            region=region,
            scale=scale,
            unit=unit,
            label=f"{_shown(field)} at a point",
        )

    def _surface(self, node: Node, base: MonitorSpec) -> MonitorSpec:
        operation = str(node.params.get("operation"))
        patches = self._patches(node, "boundaries")
        against = self._patches(node, "against") if operation == "difference" else ()
        region = self._one_region(node, (*patches, *against))
        names = tuple(p.name for p in patches)
        where = _listed(names)
        base = replace(base, operation=operation, patches=names, region=region)
        if operation == "flow_rate":
            inward = all(p.kind in INLET_KINDS for p in patches)
            mass = self._mass_flux and (self._case(region) or self.snap).energy
            return replace(
                base,
                scale=-1.0 if inward else 1.0,
                unit="kg/s" if mass else "m3/s",
                label=f"Flow {'into' if inward else 'out of'} {where}",
            )
        field, scale, unit = self._field(node, region)
        base = replace(base, field=field, scale=scale, unit=unit)
        offset = self._offset(field, region)
        if operation == "difference":
            other = tuple(p.name for p in against)
            word = "Pressure drop" if field == "p" else f"Difference in {field}"
            return replace(base, against=other, label=f"{word}, {where} to {_listed(other)}")
        if operation == "integral":
            if offset and base.tolerance:
                raise refuse(
                    node.name,
                    "this engine integrates the absolute pressure, which the operating pressure "
                    "swamps; let an average or the force on the walls stop the run instead",
                )
            base = replace(base, unit=_INTEGRAL_UNITS.get(unit, f"{unit} m2"))
            offset = 0.0  # the solver's own integral is of the absolute pressure
        base = replace(base, offset=offset)
        return replace(base, label=f"{_OPERATION_WORDS[operation]} {_shown(field)} on {where}")

    def _volume(self, node: Node, base: MonitorSpec) -> MonitorSpec:
        operation, region = str(node.params.get("operation")), ""
        if self.snap.regions:
            region = self._volume_region(node)
        field, scale, unit = self._field(node, region)
        where = region or "the fluid"
        return replace(
            base,
            offset=self._offset(field, region),
            operation=operation,
            region=region,
            field=field,
            scale=scale,
            unit=unit,
            label=f"{_OPERATION_WORDS[operation]} {_shown(field)} in {where}",
        )

    def _volume_region(self, node: Node) -> str:
        from stokes.mesh.conjugate import region_bodies

        wanted = node.params.get("region")
        names = [
            name
            for owner, kind, _parts, name in region_bodies(self.project)
            if (owner.id == wanted if wanted else kind != "solid")
        ]
        if len(names) != 1:
            raise refuse(
                node.name,
                "this case has several regions; choose the one it covers"
                if not wanted
                else f"its region holds {len(names)} bodies; a volume monitor covers one",
                "monitor.region_needed",
            )
        return names[0]

    def _force(self, node: Node, base: MonitorSpec) -> MonitorSpec:
        patches = self._patches(node, "boundaries")
        open_ones = [p.name for p in patches if p.kind not in WALL_KINDS]
        if open_ones:
            raise refuse(node.name, f"{open_ones[0]!r} is not a wall; a force needs walls")
        region = self._one_region(node, patches)
        case = self._case(region) or self.snap
        quantity, part = str(node.params.get("quantity")), str(node.params.get("part"))
        direction = unit_vector(vector(node, "direction"))
        if direction is None:
            raise refuse(node.name, "its direction is zero; give one, such as (1, 0, 0)")
        moment = quantity.startswith("moment")
        scale, unit = 1.0, "N m" if moment else "N"
        if quantity.endswith("_coefficient"):
            scale, unit = 1.0 / reference(node, case.rho, moment), ""
        names = tuple(p.name for p in patches)
        word = ("Moment" if moment else "Force") + (" coefficient" if unit == "" else "")
        word = _PART_WORDS[part] + (word.lower() if part != "total" else word)
        return replace(
            base,
            patches=names,
            region=region,
            quantity="moment" if moment else "force",
            part=part,
            direction=direction,
            centre=vector(node, "centre"),
            density=case.rho if self._kinematic(case) else 0.0,
            scale=scale,
            unit=unit,
            label=f"{word} on {_listed(names)}, {axis_words(direction, moment)}",
        )


#: The engines whose `phi` is a mass flux and whose pressure is in Pa (the `fluid` solver modules).
_MASS_FLUX_ENGINES = frozenset({"of14.fluid", "of14.multicomponentFluid", "of14.multiRegion"})


def reference(node: Node, density: float, moment: bool) -> float:
    """The force (or moment) a coefficient divides by: ½ rho V² A, times L for a moment."""
    speed, area = number(node, "reference_velocity"), number(node, "reference_area")
    length = number(node, "reference_length")
    rho = number(node, "reference_density") or density
    missing = [
        word
        for word, value in (
            ("velocity", speed),
            ("area", area),
            ("length", length if moment else 1.0),
        )
        if not (math.isfinite(value) and value > 0)
    ]
    if missing:
        raise refuse(
            node.name,
            f"a coefficient needs a reference {' and '.join(missing)} above zero",
            "monitor.reference_missing",
            missing=missing,
        )
    return 0.5 * rho * speed * speed * area * (length if moment else 1.0)


def axis_words(direction: tuple[float, float, float], moment: bool) -> str:
    """The direction in words: `along x`, `about -z`, `along (0.6, 0.8, 0)`."""
    preposition = "about" if moment else "along"
    for axis, value in zip("xyz", direction, strict=True):
        if abs(abs(value) - 1.0) < 1e-9:
            return f"{preposition} {'-' if value < 0 else ''}{axis}"
    return f"{preposition} ({', '.join(f'{v:.3g}' for v in direction)})"


def _shown(field: str) -> str:
    """A field in a label; the two fluids' are no names a person knows."""
    return {ALPHA: "share of the heavier fluid", LIQUID_LEVEL: "Liquid level"}.get(field, field)


def _listed(names: tuple[str, ...]) -> str:
    return (
        ", ".join(names) if len(names) <= 3 else f"{', '.join(names[:2])} and {len(names) - 2} more"
    )


def check_point(
    session: Session, name: str, point: tuple[float, float, float], several: bool
) -> str:
    """The mesh region a point is in ("" for a one-region case), or the refusal that says where
    the point is instead. A solid is refused in a one-region case, whose mesh has no cells there."""
    from stokes.mesh.locate import locate

    place = locate(session, point)
    if place is None:
        return ""
    if place.fluid or (several and place.region):
        return place.region if several else ""
    at = ", ".join(f"{v:g}" for v in point)
    raise refuse(
        name, f"the point ({at}) m is not in the fluid: {place.why}", "monitor.point_outside"
    )
