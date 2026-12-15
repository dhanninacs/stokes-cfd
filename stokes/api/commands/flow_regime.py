"""solve.flow_regime: the Reynolds number at each inlet and what it says about the flow model.

**It suggests and never changes anything**: the reply names the model the numbers point to
(``suggested_model``) and a client's button sends ``solve.configure`` itself. The speed is the
inlet's own (a flow over the area of its faces), the length the hydraulic diameter of those faces
(``stokes.geometry.perimeter``), the fluid the region's material as a run takes it: at its
reference temperature, but an ideal gas's density at the inlet's temperature and the operating
pressure. What cannot be known before a run (the speed of a pressure inlet, the temperature of a
wall with a heat flux) is left out with the reason.

Read-only, not journaled. Formulas and thresholds: ``stokes.physics.flow_numbers``. Import rule: the
geometry store and numpy inside the functions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext, command
from stokes.errors import StokesError
from stokes.physics import flow_numbers as fn

if TYPE_CHECKING:
    from stokes.api.session import Session
    from stokes.model import Node, Project

#: The kinds whose speed is known before a run.
_INLETS = ("velocity_inlet", "mass_flow_inlet", "volume_flow_inlet")
#: Density methods of a gas, for the Mach number.
_GASES = ("ideal_gas", "incompressible_ideal_gas", "peng_robinson")
_Y_PLUS = (1.0, 30.0)


def _number(value: Any) -> float:  # Any: a QuantityValue, a number or nothing
    return float(getattr(value, "value", value) or 0.0)


@dataclass(frozen=True)
class _Fluid:
    """A region's fluid as a run takes it, SI."""

    density: float
    viscosity: float
    specific_heat: float
    conductivity: float
    molar_mass: float
    t_ref: float
    gas: bool
    method: str
    parameters: dict[str, float]
    material: Any  # Any: the material Node

    @property
    def follows_strain_rate(self) -> bool:
        from stokes.physics.materials.catalogue import method

        return self.method != "" and method("viscosity", self.method).independent == "strain_rate"

    def viscosity_at(self, rate: float) -> float:
        """The viscosity at a strain rate; the one value of a fluid that has one."""
        import numpy as np

        from stokes.physics.materials.evaluate import definitions_of, evaluate_one, state_of

        held = definitions_of(self.material)["viscosity"]
        state = state_of(self.material)
        one = np.ones(1)
        found = evaluate_one(
            held, state, one * state.T_ref, one * state.p_ref, strain_rate=one * rate
        )
        return float(found[0])


def _fluid(material: Node) -> _Fluid:
    import numpy as np

    from stokes.physics.materials.evaluate import definitions_of, evaluate_all, state_of

    state, definitions = state_of(material), definitions_of(material)
    at, p = np.array([state.T_ref]), np.array([state.p_ref])

    def value(kind: str) -> float:
        try:
            found = float(np.ravel(evaluate_all(definitions, state, [kind], at, p)[kind])[0])
        except StokesError:
            return 0.0
        return found if math.isfinite(found) and found > 0.0 else 0.0

    held = definitions.get("viscosity")
    density = definitions.get("density")
    return _Fluid(
        density=value("density"),
        viscosity=value("viscosity"),
        specific_heat=value("specific_heat"),
        conductivity=value("thermal_conductivity"),
        molar_mass=state.molar_mass,
        t_ref=state.T_ref,
        gas=density is not None and density.method in _GASES,
        method=held.method if held is not None else "",
        parameters=dict(held.values) if held is not None else {},
        material=material,
    )


class _Openings:
    """The areas and wetted perimeters of a project's boundaries, from the display meshes."""

    def __init__(self, ctx: CommandContext, boundaries: list[Node]) -> None:
        from stokes.api.commands.selection import _Geometry
        from stokes.mesh.two_d import from_settings

        self.geo = _Geometry(ctx)
        self.project: Project = self.geo.project
        settings = self.project.find("/mesh/settings")
        own = {k: getattr(v, "value", v) for k, v in settings.params.items()} if settings else {}
        self.two_d = from_settings(own)
        #: part id -> the faces that are not walls
        self.dry: dict[str, set[int]] = {}
        for node in boundaries:
            kind = str(node.params.get("kind") or "")
            if kind == "wall" and str(node.params.get("shear") or "no_slip") != "slip":
                continue
            for part, faces in self.faces(node).items():
                self.dry.setdefault(part, set()).update(faces)

    def faces(self, boundary: Node) -> dict[str, list[int]]:
        from stokes.api.commands.setup_plan import stored_members
        from stokes.geometry.selection import ids_of

        tag = self.project.find(str(boundary.params.get("tag") or ""))
        if tag is None:
            return {}
        return {
            m.part: [int(i) for i in ids_of(m.faces, self.geo.count(m.part))]
            for m in stored_members(tag)
            if self.geo.node(m.part) is not None and self.geo.count(m.part) is not None
        }

    def measure(self, boundary: Node) -> tuple[float, float]:
        """``(area, wetted perimeter)`` of a boundary's faces, over the parts it holds."""
        from stokes.geometry.perimeter import faces_across, opening

        area = wetted = 0.0
        for part, faces in self.faces(boundary).items():
            mesh = self.geo.mesh(part)
            if mesh is None:
                continue
            dry = set(self.dry.get(part, ()))
            if self.two_d is not None:
                dry.update(faces_across(mesh, self.two_d.normal))
            found = opening(mesh, faces, dry - set(faces))
            area, wetted = area + found[0], wetted + found[1]
        return area, wetted


def _speed(boundary: Node, area: float, density: float) -> float:
    """The inlet's mean speed, m/s; 0 when it is not set."""
    params = boundary.params
    kind = str(params.get("kind"))
    if kind == "velocity_inlet":
        if str(params.get("direction") or "normal") == "components":
            return math.hypot(*(_number(params.get(f"velocity_{a}")) for a in "xyz"))
        return abs(_number(params.get("velocity")))
    flow = _number(params.get("volume_flow" if kind == "volume_flow_inlet" else "mass_flow"))
    through = area if kind == "volume_flow_inlet" else area * density
    return abs(flow) / through if through > 0.0 else 0.0


def _difference(boundaries: list[Node]) -> float | None:
    """The spread of the temperatures the set-up fixes, K; None with fewer than two of them."""
    held = []
    for node in boundaries:
        kind = str(node.params.get("kind") or "")
        fixed = kind.endswith("_inlet") or (
            kind == "wall" and node.params.get("thermal") == "temperature"
        )
        value = _number(node.params.get("temperature"))
        if fixed and value > 0.0:
            held.append(value)
    return max(held) - min(held) if len(held) > 1 else None


def _buoyancy(
    session: Session, settings: Any, fluid: _Fluid, part: str, boundaries: list[Node]
) -> dict[str, Any] | None:  # Any: JSON; the settings Node
    """What Grashof needs, or None with buoyancy off: ``{g, beta, difference, reason}``."""
    from stokes.run.snapshot import _thermal_expansion, density_law
    from stokes.run.thermal import gravity_of

    params = settings.params if settings is not None else {}
    gravity = math.hypot(*gravity_of(params.get("gravity")))
    if not params.get("energy") or gravity == 0.0 or density_law(params) == "constant":
        return None
    found: dict[str, Any] = {"g": gravity, "beta": None, "difference": None, "reason": ""}
    try:
        found["beta"] = _thermal_expansion(
            session, session.require_project(), part, {"T_ref": fluid.t_ref}
        )
    except StokesError as exc:
        found["reason"] = str(exc)
        return found
    found["difference"] = _difference(boundaries)
    if not found["difference"]:
        found["reason"] = (
            "the temperature difference is not known before a run: fewer than two different "
            "temperatures are set on inlets and walls"
        )
    return found


def _numbers(
    fluid: _Fluid, speed: float, diameter: float, t_inlet: float, density: float
) -> dict[str, Any]:  # Any: JSON
    """Re, Pr and Ma of one inlet."""
    note, mu = "", fluid.viscosity
    if fluid.method == "shear_power_law":
        n, k = fluid.parameters["exponent"], fluid.parameters["consistency"]
        value = fn.power_law_reynolds(density, speed, diameter, k, n)
        mu = density * speed * diameter / value
        note = "generalised Reynolds number of Metzner and Reed"
    else:
        if fluid.follows_strain_rate:
            mu = fluid.viscosity_at(8.0 * speed / diameter)
            note = "with the viscosity at the wall shear rate 8 U / D"
        value = fn.reynolds(density, speed, diameter, mu)
    thermal = fluid.specific_heat > 0.0 and fluid.conductivity > 0.0
    return {
        "viscosity": mu,
        "reynolds": value,
        "regime": fn.regime(value),
        "note": note,
        "prandtl": fn.prandtl(mu, fluid.specific_heat, fluid.conductivity) if thermal else None,
        "mach": fn.mach(speed, t_inlet, fluid.specific_heat, fluid.molar_mass)
        if fluid.gas and fluid.molar_mass > 0.0 and thermal
        else None,
    }


def _first_layer(
    session: Session, region: Node, speed: float, diameter: float
) -> list[dict[str, Any]]:  # Any: JSON
    """`mesh.layer_height` at y+ 1 and 30 for this inlet: the Mesh page's own estimate."""
    heights = []
    for y_plus in _Y_PLUS:
        found = session.execute(
            "mesh.layer_height", y_plus=y_plus, velocity=speed, length=diameter, region=region.id
        )
        heights.append({"y_plus": y_plus, "first_height": found["first_height"]})
    return heights


def _advice(worst: dict[str, Any] | None, model: str) -> dict[str, Any]:  # Any: JSON
    """The suggestion in words, and the model to offer when the chosen one does not fit."""
    if worst is None:
        return {"suggestion": "", "suggested_model": None, "agrees": None}
    regime, laminar_now = worst["regime"], model == "laminar"
    value = float(worst["reynolds"])
    where = f"Re {f'{value:,.0f}' if value >= 100 else f'{value:.3g}'} at {worst['name']}"
    if worst["strain_rate_law"] and regime != fn.LAMINAR:
        text = (
            f"{where} is {regime}, but a viscosity that follows the strain rate is solved as "
            "laminar only; expect a turbulent flow to lose more pressure than the run says"
        )
        return {"suggestion": text, "suggested_model": None, "agrees": False}
    if regime == fn.LAMINAR:
        text = f"{where}, below {fn.LAMINAR_BELOW:.0f}: the flow should be laminar"
        return {
            "suggestion": text,
            "suggested_model": None if laminar_now else "laminar",
            "agrees": laminar_now,
        }
    if regime == fn.TRANSITIONAL:
        text = (
            f"{where}, between {fn.LAMINAR_BELOW:.0f} and {fn.TURBULENT_ABOVE:.0f}: it can be "
            "either. k-omega SST is the safer choice for the pressure drop"
        )
    else:
        text = f"{where}, above {fn.TURBULENT_ABOVE:.0f}: the flow should be turbulent"
    return {
        "suggestion": text,
        "suggested_model": "kOmegaSST" if laminar_now else None,
        "agrees": not laminar_now,
    }


_UNITS = {
    "speed": "velocity",
    "hydraulic_diameter": "length",
    "wetted_perimeter": "length",
    "area": "area",
    "viscosity": "dynamic_viscosity",
    "density": "density",
    "first_height": "length",
}


def _displays(project: Project, values: dict[str, Any]) -> dict[str, str]:  # Any: JSON
    """The quantities of a row in the project's units, as text."""
    from stokes.units import DIMENSIONS, format_quantity, quantity

    shown = {}
    for key, name in _UNITS.items():
        value = values.get(key)
        if isinstance(value, int | float):
            dim = DIMENSIONS[name]
            unit = dim.unit_for(project.display_units)
            shown[key] = format_quantity(quantity(value, dim.si_unit), unit, precision=3)
    return shown


@dataclass(frozen=True)
class _Case:
    """What every inlet's row reads: the solver settings, the openings and the fluid regions."""

    session: Session
    project: Project
    settings: Any  # Any: the settings Node, or None
    openings: _Openings
    fluids: list[Node]

    @property
    def params(self) -> dict[str, Any]:  # Any: node params
        return dict(self.settings.params) if self.settings is not None else {}

    def inlet_state(self, node: Node, fluid: _Fluid) -> tuple[float, float]:
        """``(temperature, density)`` at an inlet: the material's at T_ref, but an ideal gas's at
        the inlet's temperature and the operating pressure, as the perfect-gas run has it."""
        from stokes.run.snapshot import density_law

        params = self.params
        held = _number(node.params.get("temperature")) if params.get("energy") else 0.0
        kelvin = held if held > 0.0 else fluid.t_ref
        if density_law(params) != "ideal_gas":
            return kelvin, fluid.density
        molar = _number(params.get("molar_mass")) or 0.02897
        pressure = _number(params.get("operating_pressure")) or 101325.0
        return kelvin, pressure * molar / (fn.GAS_CONSTANT * kelvin)


def _length(openings: _Openings, area: float, wetted: float) -> tuple[float | None, str]:
    """The hydraulic diameter, or None and why there is none."""
    if area <= 0.0:
        return None, "its faces have no mesh yet"
    if openings.two_d is not None and openings.two_d.axisymmetric:
        return None, "a hydraulic diameter is not worked out for an axisymmetric slice"
    diameter = fn.hydraulic_diameter(area, wetted)
    if diameter is None:
        return None, "no wall touches it, as in an outer flow: use the body's own length"
    return diameter, ""


def _add_buoyancy(case: _Case, row: dict[str, Any], region: Node, fluid: _Fluid) -> None:
    """Grashof and Richardson on a row that has its Reynolds number, with buoyancy on."""
    from stokes.api.commands.setup_plan import bodies_of, boundary_nodes

    bodies = bodies_of(case.project.find(str(region.params.get("tag") or "")))
    held = _buoyancy(
        case.session,
        case.settings,
        fluid,
        bodies[0] if bodies else "",
        boundary_nodes(case.project, region),
    )
    if held is None:
        return
    row["buoyancy"] = held
    if held["difference"] and held["beta"]:
        row["grashof"] = fn.grashof(
            held["g"],
            held["beta"],
            held["difference"],
            row["hydraulic_diameter"],
            row["viscosity"] / row["density"],
        )
        row["richardson"] = row["grashof"] / row["reynolds"] ** 2
        row["convection"] = fn.convection(row["richardson"])


def _inlet(case: _Case, node: Node) -> dict[str, Any]:  # Any: JSON
    """One inlet's row: its numbers, or in ``reason`` what stands in the way of them."""
    from stokes.api.commands.setup_plan import region_of

    kind = str(node.params.get("kind") or "")
    row: dict[str, Any] = {"boundary": node.id, "name": node.name, "kind": kind, "reason": ""}
    own = region_of(node)
    region = own if own is not None and own.type == "region" else next(iter(case.fluids), None)
    material = case.project.find(str(region.params.get("material") or "")) if region else None
    if region is None or material is None:
        return {**row, "reason": "its region has no material yet"}
    fluid = _fluid(material)
    area, wetted = case.openings.measure(node)
    kelvin, density = case.inlet_state(node, fluid)
    row.update(
        region=region.id,
        material=material.id,
        strain_rate_law=fluid.follows_strain_rate,
        area=area,
        wetted_perimeter=wetted,
        density=density,
    )
    if density <= 0.0 or fluid.viscosity <= 0.0:
        return {**row, "reason": "its material has no density or viscosity"}
    diameter, why = _length(case.openings, area, wetted)
    if diameter is not None:
        row["hydraulic_diameter"] = diameter
    if kind not in _INLETS:
        return {**row, "reason": "its speed comes out of the run"}
    speed = _speed(node, area, density)
    if speed <= 0.0:
        return {**row, "reason": why or "its speed is not set"}
    row["speed"] = speed
    if diameter is None:
        return {**row, "reason": why}
    row.update(_numbers(fluid, speed, diameter, kelvin, density))
    _add_buoyancy(case, row, region, fluid)
    if row["regime"] != fn.LAMINAR and not fluid.follows_strain_rate:
        row["first_layer"] = _first_layer(case.session, region, speed, diameter)
        for entry in row["first_layer"]:
            entry["display"] = _displays(case.project, entry)["first_height"]
    return row


@command("solve.flow_regime", params=(), mutates=False)
def solve_flow_regime(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """The Reynolds number, hydraulic diameter, Prandtl and (for a gas) Mach number at every inlet,
    Grashof and Richardson with buoyancy on, and in words whether the chosen flow model fits.
    Suggests only: nothing changes."""
    from stokes.api.commands.setup_plan import boundary_nodes, region_nodes
    from stokes.engines.model import SETTINGS_PATH

    project = ctx.session.require_project()
    boundaries = [b for b in boundary_nodes(project) if b.type == "boundary"]
    case = _Case(
        ctx.session,
        project,
        project.find(SETTINGS_PATH),
        _Openings(ctx, boundaries),
        [r for r in region_nodes(project) if r.params.get("kind") == "fluid"],
    )
    rows = [
        _inlet(case, b) for b in boundaries if str(b.params.get("kind") or "").endswith("_inlet")
    ]
    for row in rows:
        row["displays"] = _displays(project, row)
    solved = [row for row in rows if "reynolds" in row]
    worst = max(solved, key=lambda row: float(row["reynolds"])) if solved else None
    model = str(case.params.get("turbulence") or "laminar")
    return {
        "inlets": rows,
        "model": model,
        "regime": worst["regime"] if worst else None,
        **_advice(worst, model),
        "thresholds": {
            "laminar_below": fn.LAMINAR_BELOW,
            "turbulent_above": fn.TURBULENT_ABOVE,
            "source": fn.SOURCE,
        },
        "compressible": any((row.get("mach") or 0.0) > fn.COMPRESSIBLE_ABOVE for row in rows),
    }
