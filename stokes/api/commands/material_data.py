"""material.compare_fits and material.fit_data: a property from a person's own measurements
(ADR-0066).

Points arrive as two lists in the units they were measured in: temperatures and values, or shear
rates and viscosities. A flow curve may be given as shear stresses, and a data sheet's kinematic
viscosity in cSt; both are turned into the dynamic viscosity the methods take. The numerics are
:mod:`stokes.physics.materials.fit_data`; the points stay with the property (``meta["data"]``), so
the plot shows them and the property can be fitted again.

Import rule: as ``material``; the fit is imported inside the handlers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.api.commands.material import MATERIAL, _material, _service, _si, _summary
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError, UnknownNode, ValidationError
from stokes.physics.materials.model import KIND_PROPERTIES, PROPERTY_DIMENSIONS
from stokes.units import DIMENSIONS, quantity

if TYPE_CHECKING:
    from stokes.model import Node, Project
    from stokes.physics.materials.evaluate import Definition, State
    from stokes.physics.materials.fit_data import Comparison, Points

Json = dict[str, Any]  # Any: JSON
CURVE_POINTS = 61
POOR = 0.05
"""An error on unseen points worth a warning: measured data scatter by a few per cent."""
X_UNITS = {"temperature": "K", "strain_rate": "1/s"}
X_DIMENSIONS = {"temperature": "temperature", "strain_rate": "frequency"}
POINTS = (
    ParamDef(
        "property",
        "string",
        description="density, viscosity, specific_heat or thermal_conductivity.",
    ),
    ParamDef(
        "x",
        "array",
        description="Where each value was measured: temperatures, or shear "
        "rates with sweep strain_rate. Any order; repeats are allowed.",
    ),
    ParamDef("values", "array", description="The measured values, one for each x."),
    ParamDef(
        "units",
        "object",
        required=False,
        description='The units of the two lists when not SI, e.g. {"x": "degC", "values": '
        '"mPa*s"}. A viscosity may also be kinematic ("cSt"; the material\'s density is used), '
        'and a flow curve\'s values shear stresses ("Pa").',
    ),
    ParamDef(
        "sweep",
        "string",
        required=False,
        default="temperature",
        description="What x is: temperature, or strain_rate for a viscosity's flow curve.",
    ),
    ParamDef(
        "tolerance",
        "number",
        required=False,
        default=0.02,
        description="The error, relative, a simple form may have on points left out of its fit "
        "before a longer one is preferred.",
    ),
    ParamDef(
        "max_degree", "integer", required=False, default=4, description="Highest degree, 1 to 7."
    ),
)


def _in_si(values: Any, unit: Any, dimension: str, what: str) -> list[float]:  # Any: raw JSON
    from stokes.units import to_si

    if not isinstance(values, list) or not all(
        isinstance(v, int | float) and not isinstance(v, bool) for v in values
    ):
        raise ValidationError(f"{what} must be a list of numbers", details={"parameter": what})
    if unit is None:
        return [float(v) for v in values]
    if not isinstance(unit, str):
        raise ValidationError(f"the unit of {what} must be text", details={"parameter": "units"})
    dim = DIMENSIONS[dimension]
    return [to_si(quantity(float(v), unit), dim) for v in values]


def _fits(unit: str, dimension: str) -> bool:
    from stokes.units import to_si

    try:
        to_si(quantity(1.0, unit), DIMENSIONS[dimension])
    except StokesError:
        return False
    return True


def _measured(
    prop: str,
    raw: Json,
    state: State,
    definitions: dict[str, Definition],
) -> Points:
    """The points in SI, a shear stress or a kinematic viscosity turned into the viscosity."""
    import numpy as np

    from stokes.physics.materials.evaluate import evaluate_all
    from stokes.physics.materials.fit_data import SWEEPS, points

    sweep = raw.get("sweep") or "temperature"
    if sweep not in SWEEPS:
        raise ValidationError(f"sweep must be one of {', '.join(SWEEPS)}; got {sweep!r}")
    units = raw.get("units") or {}
    if not isinstance(units, dict) or set(units) - {"x", "values"}:
        raise ValidationError('units names the unit of "x", of "values", or of both')
    x = _in_si(raw.get("x"), units.get("x"), X_DIMENSIONS[sweep], "x")
    unit, dimension = units.get("values"), PROPERTY_DIMENSIONS[prop]
    given = dimension
    if prop == "viscosity" and isinstance(unit, str) and not _fits(unit, dimension):
        others = ("kinematic_viscosity", *(("pressure",) if sweep == "strain_rate" else ()))
        given = next((d for d in others if _fits(unit, d)), dimension)
    y = _in_si(raw.get("values"), unit, given, "values")
    if given != dimension and len(x) == len(y):
        if given == "pressure":
            checked = points(prop, x, y, state, sweep)
            return points(prop, checked.x, checked.y / checked.x, state, sweep)
        t = np.array(x) if sweep == "temperature" else np.full(len(x), state.T_ref)
        points(prop, x, y, state, sweep)
        density = evaluate_all(definitions, state, ["density"], t, np.full_like(t, state.p_ref))
        y = [float(v) for v in np.array(y) * density["density"]]
    return points(prop, x, y, state, sweep)


def _curve(found: Comparison, params: Json, method: str) -> tuple[list[float], list[float]]:
    """A fitted form between the first and the last point, to draw it by."""
    import numpy as np

    from stokes.physics.materials.fit_data import evaluated

    data = found.points
    low, high = data.x[0], data.x[-1]
    if data.sweep == "strain_rate":
        x = np.clip(np.geomspace(low, high, CURVE_POINTS), low, high)
    else:
        x = np.clip(np.linspace(low, high, CURVE_POINTS), low, high)
    held = {k: v for k, v in params.items() if k not in ("valid_min", "valid_max")}
    y = evaluated(data, method, held, x)
    return [float(v) for v in x], [float(v) for v in y]


def _meta(found: Comparison, source: str) -> Json:
    """What stays with the property: the points as fitted (SI), and where they are from."""
    data = found.points
    return {
        "x": [float(v) for v in data.x],
        "values": [float(v) for v in data.y],
        "sweep": data.sweep,
        "source": source,
    }


def _label(prop: str, material_kind: str, method: str) -> str:
    from stokes.physics.materials import catalogue

    spec = catalogue.method(prop, method)
    catalogue.check_choice(spec, material_kind)
    return spec.label


def _reply(prop: str, found: Comparison) -> Json:
    kind = found.points.state.kind
    chosen = found.chosen
    said = {**chosen.summary(), "label": _label(prop, kind, chosen.method)}
    advice = None
    error = chosen.rms_rel_err if chosen.cross_rel_err is None else chosen.cross_rel_err
    if error > max(found.tolerance, POOR):
        advice = (
            f"the best form is off by {error:.1%} on points left out of its fit: check "
            "the points for a mistake, or take the table"
        )
    return {
        "property": prop,
        "sweep": found.points.sweep,
        "points": int(found.points.x.size),
        "chosen": said,
        "within_tolerance": found.within_tolerance,
        "advice": advice,
    }


def _compared(
    prop: str,
    raw: Json,
    state: State,
    definitions: dict[str, Definition],
) -> Comparison:
    from stokes.physics.materials.fit import FITTED_PROPERTIES
    from stokes.physics.materials.fit_data import DEFAULT_TOLERANCE, compare

    if prop not in FITTED_PROPERTIES:
        raise ValidationError(
            f"points are fitted for {', '.join(FITTED_PROPERTIES)}; {prop} is one number",
            details={"property": prop},
        )
    method, tolerance, degree = raw.get("method"), raw.get("tolerance"), raw.get("max_degree")
    return compare(
        _measured(prop, raw, state, definitions),
        method=str(method) if method else None,
        degree=raw.get("degree"),
        tolerance=DEFAULT_TOLERANCE if tolerance is None else float(tolerance),
        max_degree=4 if degree is None else int(degree),
    )


def _of(project: Project, node: Node, prop: str, raw: Json) -> Comparison:
    from stokes.physics.materials.evaluate import definitions_of, state_of

    kind = str(node.params.get("kind"))
    if prop not in KIND_PROPERTIES.get(kind, ()):
        raise ValidationError(
            f"a {kind} material has no {prop!r} property; it has "
            f"{', '.join(KIND_PROPERTIES.get(kind, ()))}",
            details={"property": prop},
        )
    return _compared(prop, raw, state_of(node), definitions_of(node))


@command("material.compare_fits", params=(MATERIAL, *POINTS), mutates=False)
def material_compare_fits(
    ctx: CommandContext,
    material: str,
    property: str,  # noqa: A002 - the contract's parameter name
    x: list[Any],  # Any: numbers, checked by _in_si
    values: list[Any],  # Any: numbers, checked by _in_si
    units: dict[str, Any] | None = None,  # Any: JSON, checked by _measured
    sweep: str = "temperature",
    tolerance: float = 0.02,
    max_degree: int = 4,
) -> dict[str, Any]:  # Any: JSON
    """Fit measured points to every form the property can take and say how well each does, without
    changing the material. Errors are relative: ``rms_rel_err`` and ``max_rel_err`` on the points,
    ``cross_rel_err`` on points left out of the fit, which is the one to compare forms by."""
    project = ctx.session.require_project()
    node = _material(project, material)
    raw = {
        "x": x,
        "values": values,
        "units": units,
        "sweep": sweep,
        "tolerance": tolerance,
        "max_degree": max_degree,
    }
    found = _of(project, node, property, raw)
    kind = found.points.state.kind
    fits = []
    for fit in found.fits:
        across, along = _curve(found, fit.params, fit.method)
        fits.append(
            {
                **fit.summary(),
                "label": _label(property, kind, fit.method),
                "chosen": fit is found.chosen,
                "curve": {"x": across, "values": along},
            }
        )
    return {
        **_reply(property, found),
        "data": _meta(found, ""),
        "x_unit": X_UNITS[found.points.sweep],
        "unit": DIMENSIONS[PROPERTY_DIMENSIONS[property]].si_unit,
        "fits": fits,
        "refused": [
            {**r.summary(), "label": _label(property, kind, r.method)} for r in found.refused
        ],
    }


@command(
    "material.fit_data",
    params=(
        MATERIAL,
        *POINTS,
        ParamDef(
            "method",
            "string",
            required=False,
            description="The form to use; default the simplest one that predicts the points left "
            "out of its fit. material.compare_fits lists them.",
        ),
        ParamDef(
            "degree",
            "integer",
            required=False,
            description="Exactly this degree, with method polynomial or log_polynomial.",
        ),
        ParamDef(
            "source",
            "string",
            required=False,
            default="",
            description="Where the points are from: a data sheet, a report, a measurement.",
        ),
    ),
)
def material_fit_data(
    ctx: CommandContext,
    material: str,
    property: str,  # noqa: A002 - the contract's parameter name
    x: list[Any],  # Any: numbers, checked by _in_si
    values: list[Any],  # Any: numbers, checked by _in_si
    units: dict[str, Any] | None = None,  # Any: JSON, checked by _measured
    sweep: str = "temperature",
    tolerance: float = 0.02,
    max_degree: int = 4,
    method: str | None = None,
    degree: int | None = None,
    source: str = "",
) -> dict[str, Any]:  # Any: JSON
    """Fit measured points and give the property the result, as one undo step. The measured range
    becomes the range the fit is trusted in, and the points stay with the property."""
    from stokes.physics.materials.authoring import SetMeta, set_method_command
    from stokes.physics.materials.service import statuses

    project = ctx.session.require_project()
    service = _service(ctx)
    node = _material(project, material)
    raw = {
        "x": x,
        "values": values,
        "units": units,
        "sweep": sweep,
        "tolerance": tolerance,
        "max_degree": max_degree,
        "method": method,
        "degree": degree,
    }
    found = _of(project, node, property, raw)
    prop = node.child(property)
    if prop is None:
        raise UnknownNode(f"{node.path} has no {property} property")
    fit = found.chosen
    # A range left from the method before must not outlive it.
    params = {"valid_min": 0.0, "valid_max": 0.0, **fit.params}
    provenance = any(key in prop.meta for key in ("library", "fit", "signature"))
    detach = provenance and not prop.meta.get("detached")
    cmd = set_method_command(node, prop, fit.method, params, detach=detach)
    cmd.commands.append(SetMeta(prop.id, "data", _meta(found, source[:500])))
    before = statuses(node)
    with service.quiet():
        ctx.session.undo.push(cmd, project)
        for key in ("method", *params):
            ctx.session.emit("node.changed", node_id=prop.id, path=prop.path, param=key)
    service.resync(node, before)
    return {**_summary(project, prop), "fit": _reply(property, found)}


def entries(
    project: Project,
    kind: str,
    base: dict[str, Json],
    given: dict[str, Any],  # Any: raw JSON, checked here
    state: Json,
) -> tuple[dict[str, Json], dict[str, Json]]:
    """The property entries of a new material with ``given`` in place of the template's, and the
    meta of those fitted to points. Each given property is a quantity (a constant), ``{"method",
    "params", "valid_min", "valid_max"}``, or ``{"x", "values", "units", ...}`` to fit."""
    from stokes.physics.materials import catalogue
    from stokes.physics.materials.evaluate import State, definition_from_entry, molar_mass_of

    unknown = sorted(set(given) - set(KIND_PROPERTIES[kind]))
    if unknown:
        raise ValidationError(
            f"a {kind} has no {', '.join(unknown)}; it has {', '.join(KIND_PROPERTIES[kind])}",
            details={"properties": unknown},
        )
    found = dict(base)
    metas: dict[str, Json] = {}
    for prop, raw in given.items():
        if isinstance(raw, dict) and "values" in raw:
            continue
        if not isinstance(raw, dict):
            _si(project, raw, PROPERTY_DIMENSIONS[prop], prop)
            found[prop] = {"method": "constant", "value": raw}
            continue
        extra = sorted(set(raw) - {"method", "params", "valid_min", "valid_max"})
        params = raw.get("params") or {}
        if extra or not isinstance(raw.get("method"), str) or not isinstance(params, dict):
            raise ValidationError(
                f"{prop} is a quantity, a method with its params, or measured x and values",
                details={"property": prop, "unknown": extra},
            )
        spec = catalogue.method(prop, raw["method"])
        catalogue.check_choice(spec, kind)
        unused = sorted(set(params) - set(spec.param_names))
        if unused:
            raise ValidationError(
                f"{prop} method {spec.id} does not use {', '.join(unused)}; it uses "
                f"{', '.join(spec.param_names) or 'no parameters'}",
                details={"unused": unused, "method": spec.id},
            )
        limits = {k: raw[k] for k in ("valid_min", "valid_max") if raw.get(k) is not None}
        found[prop] = {"method": spec.id, **params, **limits}
    # Points last: a kinematic viscosity needs the density given beside it.
    waiting = [p for p in KIND_PROPERTIES[kind] if isinstance(given.get(p), dict)]
    for prop in (p for p in waiting if "values" in given[p]):
        definitions = {
            name: definition_from_entry(name, _numbers(project, name, entry))
            for name, entry in found.items()
        }
        whole = State(kind=kind, molar_mass=molar_mass_of(definitions), **state)
        fitted = _compared(prop, given[prop], whole, definitions)
        found[prop] = fitted.chosen.entry()
        metas[prop] = {"data": _meta(fitted, str(given[prop].get("source") or "")[:500])}
    return found, metas


def _numbers(project: Project, prop: str, entry: Json) -> Json:
    """An entry with its quantity texts and expressions as SI numbers, to evaluate it before the
    material exists."""
    from stokes.model.schema import registry

    spec = registry.get("property")
    held: Json = {}
    for name, value in entry.items():
        if name != "method" and isinstance(value, str):
            dimension = spec.param(name).dimension
            fixed = PROPERTY_DIMENSIONS[prop] if dimension not in DIMENSIONS else dimension
            held[name] = _si(project, value, str(fixed), name)
        else:
            held[name] = value
    return held
