"""Fits of a person's own measured points to the catalogue's methods (ADR-0066).

:mod:`stokes.physics.materials.fit` follows a library that answers at any temperature, so it judges
a form by its largest deviation on a dense grid. Measured points are few, uneven and scattered, and
a polynomial through all of them is not the better fit. Here every form is fitted by least squares
in relative residuals and judged by **cross-validation**: the points are left out in turn, the form
is fitted to the rest, and the error is the one it makes on the points it did not see.

The form with the fewest free parameters is chosen among those whose cross-validated error is
within the tolerance, or within :data:`NEARLY` of the best when none is. All of them are returned
with their errors, so a person can choose another.

A form needs more points than free parameters, must be finite and positive over the measured range,
and must survive being stored (raw powers of T). Polynomials are solved directly; the other laws by
bounded least squares (`stokes.explore.least_squares`), started from the data.

Import rule: numpy and this package; `stokes.explore.least_squares` (scipy) inside a function only.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from stokes.errors import StokesError, ValidationError
from stokes.physics.materials.evaluate import MAX_TABLE, Definition, State, evaluate_one
from stokes.physics.materials.fit import _conditioned, _polyfit, _raw
from stokes.physics.materials.methods import Array

FOLDS = 10
"""Largest number of groups the points are left out in."""
NEARLY = 1.2
"""A simpler form is taken when its error is within this factor of the best one's."""
DEFAULT_TOLERANCE = 0.02
DENSE = 201
"""Points a fitted curve is checked on between the first and the last measurement."""
SWEEPS: tuple[str, ...] = ("temperature", "strain_rate")

Params = dict[str, Any]  # Any: JSON parameter values (numbers and coefficient lists)
Solver = Callable[["Points", Array, Array], Params | str]


@dataclass(frozen=True)
class Points:
    """Measured values of one property, SI, sorted along ``x`` (temperature or strain rate)."""

    kind: str
    x: Array
    y: Array
    state: State
    sweep: str = "temperature"


@dataclass(frozen=True)
class DataFit:
    """One form fitted to the points, with the errors to judge it by."""

    method: str
    degree: int
    free: int
    params: Params
    max_rel_err: float
    rms_rel_err: float
    cross_rel_err: float | None
    """The error on points left out of the fit; None where there are too few to leave any out."""
    note: str = ""

    def entry(self) -> Params:
        return {"method": self.method, **self.params}

    def summary(self) -> dict[str, Any]:  # Any: JSON
        return {
            "method": self.method,
            "degree": self.degree,
            "free_parameters": self.free,
            "params": self.params,
            "max_rel_err": self.max_rel_err,
            "rms_rel_err": self.rms_rel_err,
            "cross_rel_err": self.cross_rel_err,
            "note": self.note,
        }


@dataclass(frozen=True)
class Refused:
    """A form that could not be used on these points, and why."""

    method: str
    degree: int
    reason: str

    def summary(self) -> dict[str, Any]:  # Any: JSON
        return {"method": self.method, "degree": self.degree, "reason": self.reason}


@dataclass(frozen=True)
class Comparison:
    """Every form tried, simplest first, and the one to use."""

    points: Points
    fits: tuple[DataFit, ...]
    refused: tuple[Refused, ...]
    chosen: DataFit
    tolerance: float

    @property
    def within_tolerance(self) -> bool:
        return _judged(self.chosen) <= self.tolerance


@dataclass(frozen=True)
class _Form:
    method: str
    degree: int
    free: int
    solve: Solver


def _judged(fit: DataFit) -> float:
    """The error a form is ranked by."""
    return fit.rms_rel_err if fit.cross_rel_err is None else fit.cross_rel_err


# ---------------------------------------------------------------- the points


def points(
    kind: str,
    x: Sequence[float] | Array,
    y: Sequence[float] | Array,
    state: State,
    sweep: str = "temperature",
) -> Points:
    """The points checked and sorted, or a refusal that names what is wrong with them."""
    if sweep not in SWEEPS:
        raise ValidationError(f"sweep must be one of {', '.join(SWEEPS)}; got {sweep!r}")
    if sweep == "strain_rate" and kind != "viscosity":
        raise ValidationError("only a viscosity depends on the strain rate")
    across, values = np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
    if across.ndim != 1 or across.shape != values.shape:
        raise ValidationError(
            f"the points need one value for each {sweep.replace('_', ' ')}; got "
            f"{across.size} and {values.size}"
        )
    if not 1 <= across.size <= MAX_TABLE:
        raise ValidationError(f"a fit takes 1 to {MAX_TABLE} points; got {across.size}")
    for what, held in ((sweep.replace("_", " "), across), (kind.replace("_", " "), values)):
        bad = np.flatnonzero(~(np.isfinite(held) & (held > 0.0)))
        if bad.size:
            row = int(bad[0])
            raise ValidationError(
                f"row {row + 1}: the {what} must be a positive number; got {held[row]:g} in SI "
                "(a temperature in degC needs its unit given)",
                details={"row": row, "value": float(held[row])},
            )
    order = np.argsort(across, kind="stable")
    return Points(kind, across[order], values[order], state, sweep)


def _merged(x: Array, y: Array) -> tuple[Array, Array]:
    """Repeat measurements at one abscissa averaged, as a table needs increasing ones."""
    at, where = np.unique(x, return_inverse=True)
    return at, np.bincount(where, weights=y) / np.bincount(where)


# ---------------------------------------------------------------- solving


def _least_squares(
    model: Callable[[Array, Array], Array],
    starts: Sequence[Sequence[float]],
    x: Array,
    y: Array,
    low: Sequence[float],
    high: Sequence[float],
) -> Array | str:
    from stokes.explore.least_squares import relative_least_squares

    found = relative_least_squares(model, starts, x, y, low, high)
    return "the fit did not converge" if found is None else found


def _constant(_: Points, x: Array, y: Array) -> Params | str:
    # The least relative residual, as every other form is fitted.
    return {"value": float(np.sum(1.0 / y) / np.sum(1.0 / y**2))}


def _ideal_gas(data: Points, x: Array, y: Array) -> Params | str:
    return {} if data.state.molar_mass > 0.0 else "the molar mass is unknown"


def _polynomial(degree: int) -> Solver:
    def solve(data: Points, x: Array, y: Array) -> Params | str:
        series = _polyfit(x, y, degree, 1.0 / y)
        if isinstance(series, str):
            return series
        raw = _raw(series, degree)
        return {"coefficients": raw} if _conditioned(series, raw, x) else "ill-conditioned in T"

    return solve


def _log_polynomial(degree: int) -> Solver:
    def solve(data: Points, x: Array, y: Array) -> Params | str:
        series = _polyfit(np.log(x), np.log(y), degree, None)
        if isinstance(series, str):
            return series
        raw = _raw(series, degree)
        return (
            {"coefficients": raw}
            if _conditioned(series, raw, np.log(x))
            else "ill-conditioned in ln T"
        )

    return solve


def _rational(data: Points, x: Array, y: Array) -> Params | str:
    series = _polyfit(x, 1.0 / y, 2, y)
    if isinstance(series, str):
        return series
    raw = _raw(series, 2)
    if not _conditioned(series, raw, x):
        return "ill-conditioned in T"
    return {"coefficients": [*raw, 0.0, 0.0]}


def _power(data: Points, x: Array, y: Array) -> Params | str:
    """value (T / T_ref)^n: a straight line in the logarithms starts it."""
    t0 = data.state.T_ref
    slope, level = np.polyfit(np.log(x / t0), np.log(y), 1)
    found = _least_squares(
        lambda t, p: p[0] * (t / t0) ** p[1],
        [(math.exp(level), slope)],
        x,
        y,
        (0.0, -50.0),
        (np.inf, 50.0),
    )
    if isinstance(found, str):
        return found
    return {"value": float(found[0]), "reference_temperature": t0, "exponent": float(found[1])}


def _sutherland(data: Points, x: Array, y: Array) -> Params | str:
    slope, level = np.polyfit(x, x**1.5 / y, 1)
    if slope <= 0.0:
        return "the points do not rise as a gas's viscosity does"
    found = _least_squares(
        lambda t, p: p[0] * 1e-6 * t**1.5 / (t + p[1]),
        [(1e6 / slope, max(level / slope, 1.0))],
        x,
        y,
        (0.0, 0.0),
        (np.inf, 1e5),
    )
    if isinstance(found, str):
        return found
    return {
        "sutherland_coefficient": float(found[0]) * 1e-6,
        "sutherland_temperature": float(found[1]),
    }


def _vogel(data: Points, x: Array, y: Array) -> Params | str:
    """ln mu = A + B / (T - C): the Andrade method with its two polynomial terms at zero. The
    singular temperature stays below the coldest point."""
    cold, logs = float(x[0]), np.log(y)

    def line(c: float) -> tuple[float, float]:
        slope, level = np.polyfit(1.0 / (x - c), logs, 1)
        return float(level), float(slope)

    starts = [(*line(c), -c) for c in (0.0, 0.4 * cold, 0.7 * cold)]
    found = _least_squares(
        lambda t, p: np.exp(p[0] + p[1] / (t + p[2])),
        starts,
        x,
        y,
        (-200.0, 0.0, -0.98 * cold),
        (200.0, 1e5, 1e3),
    )
    if isinstance(found, str):
        return found
    a, b, c = (float(v) for v in found)
    return {"coefficients": [a, 0.0, 0.0, b, c]}


def _table(data: Points, x: Array, y: Array) -> Params | str:
    at, values = _merged(x, y)
    if at.size < 2:
        return "a table needs two different temperatures"
    return {"table_temperatures": at.tolist(), "table_values": values.tolist()}


# ---------------------------------------------------------------- laws of the strain rate


def _held(law: Callable[[Array], Array], x: Array) -> tuple[float, float]:
    """The law's lowest and highest viscosity on the measured rates. The solver holds them beyond:
    a power law has no limit of its own, and nothing was measured there."""
    ends = law(np.array([x[0], x[-1]]))
    return float(ends.min()), float(ends.max())


def _shear_power(data: Points, x: Array, y: Array) -> Params | str:
    slope, level = np.polyfit(np.log(x), np.log(y), 1)
    found = _least_squares(
        lambda g, p: np.exp(p[0]) * g ** (p[1] - 1.0),
        [(level, slope + 1.0)],
        x,
        y,
        (-100.0, 0.01),
        (100.0, 5.0),
    )
    if isinstance(found, str):
        return found
    k, n = math.exp(float(found[0])), float(found[1])
    low, high = _held(lambda g: k * g ** (n - 1.0), x)
    return {"consistency": k, "exponent": n, "viscosity_min": low, "viscosity_max": high}


def _plateaus(x: Array, y: Array) -> tuple[list[tuple[float, float, float, float]], float]:
    """Starts for a law between two plateaus: (ln at rest, share at high shear, ln time, n)."""
    top = float(y.max())
    middle = math.sqrt(float(x[0]) * float(x[-1]))
    share = min(max(float(y[-1]) / top * 0.5, 1e-6), 0.9)
    times = (1.0 / float(x[0]), 1.0 / middle, 1.0 / float(x[-1]))
    return [(math.log(top), share, math.log(t), 0.5) for t in times], top


def _carreau(data: Points, x: Array, y: Array) -> Params | str:
    """Carreau with the transition exponent 2 (Carreau-Yasuda's fifth parameter is rarely
    determined by a flow curve)."""
    starts, top = _plateaus(x, y)
    found = _least_squares(
        lambda g, p: (
            np.exp(p[0])
            * (p[1] + (1.0 - p[1]) * (1.0 + (np.exp(p[2]) * g) ** 2) ** ((p[3] - 1.0) / 2.0))
        ),
        starts,
        x,
        y,
        (math.log(top) - 2.0, 0.0, -30.0, 0.01),
        (math.log(top) + 12.0, 1.0, 30.0, 1.0),
    )
    if isinstance(found, str):
        return found
    rest = math.exp(float(found[0]))
    return {
        "value": rest,
        "viscosity_infinite": rest * float(found[1]),
        "time_constant": math.exp(float(found[2])),
        "exponent": float(found[3]),
        "transition_exponent": 2.0,
    }


def _cross(data: Points, x: Array, y: Array) -> Params | str:
    starts, top = _plateaus(x, y)
    found = _least_squares(
        lambda g, p: np.exp(p[0]) * (p[1] + (1.0 - p[1]) / (1.0 + (np.exp(p[2]) * g) ** p[3])),
        starts,
        x,
        y,
        (math.log(top) - 2.0, 0.0, -30.0, 0.05),
        (math.log(top) + 12.0, 1.0, 30.0, 3.0),
    )
    if isinstance(found, str):
        return found
    rest = math.exp(float(found[0]))
    return {
        "value": rest,
        "viscosity_infinite": rest * float(found[1]),
        "time_constant": math.exp(float(found[2])),
        "exponent": float(found[3]),
    }


def _herschel_bulkley(data: Points, x: Array, y: Array) -> Params | str:
    stress = y * x
    least = float(stress.min())
    slope, level = np.polyfit(np.log(x), np.log(stress), 1)
    found = _least_squares(
        lambda g, p: (p[0] * least + np.exp(p[1]) * g ** p[2]) / g,
        [(s, level + math.log(1.0 - 0.9 * s), max(slope, 0.2)) for s in (0.0, 0.5, 0.9)],
        x,
        y,
        (0.0, -60.0, 0.05),
        (1.0, 60.0, 3.0),
    )
    if isinstance(found, str):
        return found
    yielding, k, n = float(found[0]) * least, math.exp(float(found[1])), float(found[2])
    _, top = _held(lambda g: (yielding + k * g**n) / g, x)
    return {"value": top, "yield_stress": yielding, "consistency": k, "exponent": n}


def _casson(data: Points, x: Array, y: Array) -> Params | str:
    """sqrt(stress) = sqrt(yield) + sqrt(k g): straight in the square roots."""
    root = math.sqrt(float((x * y).min()))
    slope, level = np.polyfit(np.sqrt(x), np.sqrt(x * y), 1)
    found = _least_squares(
        lambda g, p: (p[0] / np.sqrt(g) + p[1]) ** 2,
        [(max(float(level), 0.0), max(float(slope), 1e-9)), (root / 2.0, float(slope))],
        x,
        y,
        (0.0, 0.0),
        (np.inf, np.inf),
    )
    if isinstance(found, str):
        return found
    a, b = float(found[0]), float(found[1])
    low, high = _held(lambda g: (a / np.sqrt(g) + b) ** 2, x)
    return {
        "consistency": b**2,
        "yield_stress": a**2,
        "viscosity_min": low,
        "viscosity_max": high,
    }


_LIMITLESS: dict[str, float] = {"viscosity_min": 0.0, "viscosity_max": 1e30}
_UNHELD: dict[str, dict[str, float]] = {
    "shear_power_law": _LIMITLESS,
    "casson": _LIMITLESS,
    "herschel_bulkley": {"value": 1e30},
}
"""The limits of each law that is held at its measured ends, moved out of the way."""

# ---------------------------------------------------------------- which forms

_CONSTANT = _Form("constant", 0, 1, _constant)
_RATE_FORMS: tuple[_Form, ...] = (
    _CONSTANT,
    _Form("shear_power_law", 0, 2, _shear_power),
    _Form("casson", 0, 2, _casson),
    _Form("herschel_bulkley", 0, 3, _herschel_bulkley),
    _Form("cross", 0, 4, _cross),
    _Form("carreau", 0, 4, _carreau),
)


def _forms(data: Points, max_degree: int) -> list[_Form]:
    """The laws that describe this property, physical ones before a polynomial of equal size."""
    if data.sweep == "strain_rate":
        return list(_RATE_FORMS)
    solid, kind = data.state.kind == "solid", data.kind
    if solid and kind == "density":
        return [_CONSTANT]  # a solid's cells keep their mass in every engine
    polys = [_Form("polynomial", d, d + 1, _polynomial(d)) for d in range(1, max_degree + 1)]
    logs = [_Form("log_polynomial", d, d + 1, _log_polynomial(d)) for d in range(2, max_degree + 1)]
    special: list[_Form] = []
    if kind == "density":
        special = [
            _Form("ideal_gas", 0, 0, _ideal_gas),
            _Form("rational_polynomial", 2, 3, _rational),
        ]
    elif kind == "viscosity":
        special = [
            _Form("sutherland", 0, 2, _sutherland),
            _Form("power_law", 0, 2, _power),
            _Form("andrade", 0, 3, _vogel),
            *logs,
        ]
    elif kind == "specific_heat":
        special = [_Form("power", 0, 2, _power)]
    elif kind == "thermal_conductivity":
        special = [_Form("exponential", 0, 2, _power), *logs]
    else:
        return [_CONSTANT]
    return sorted([_CONSTANT, *special, *polys], key=lambda f: f.free)


def forms_for(kind: str, material_kind: str, sweep: str) -> tuple[str, ...]:
    """The method ids a fit may be asked for by name."""
    empty = np.empty(0)
    data = Points(kind, empty, empty, State(kind=material_kind), sweep)
    names = list(dict.fromkeys(f.method for f in _forms(data, 2)))
    if sweep == "temperature" and names != ["constant"]:
        names.append("piecewise_linear")
    return tuple(names)


# ---------------------------------------------------------------- judging


def evaluated(data: Points, method: str, params: Mapping[str, Any], x: Array) -> Array:
    """A method on the points' own axis, by the evaluator every other caller uses."""
    values = {k: float(v) for k, v in params.items() if not isinstance(v, list)}
    arrays = {k: tuple(float(c) for c in v) for k, v in params.items() if isinstance(v, list)}
    definition = Definition(data.kind, method, values, arrays)
    pressure = np.full_like(x, data.state.p_ref)
    if data.sweep == "strain_rate":
        at = np.full_like(x, data.state.T_ref)
        return evaluate_one(definition, data.state, at, pressure, strain_rate=x)
    return evaluate_one(definition, data.state, x, pressure)


def deviation(found: Array, measured: Array) -> tuple[float, float]:
    """The largest and the root-mean-square relative deviation."""
    relative = np.abs(found / measured - 1.0)
    return float(relative.max()), float(np.sqrt(np.mean(relative**2)))


def _cross_validated(data: Points, form: _Form) -> float | None:
    """The error on points left out in turn. Interleaved groups, so that the ends are left out
    too: a form that runs wild past its points is found out there."""
    n = data.x.size
    folds = min(n, FOLDS)
    left = np.full(n, np.nan)
    for fold in range(folds):
        out = np.arange(n) % folds == fold
        x, y = data.x[~out], data.y[~out]
        if np.unique(x).size <= form.free - 1 or x.size < max(form.free, 1):
            return None
        try:
            params = form.solve(data, x, y)
            if isinstance(params, str):
                return None
            # A law held at its measured ends must not be judged by where a fold's ends lie.
            params = {**params, **_UNHELD.get(form.method, {})}
            left[out] = evaluated(data, form.method, params, data.x[out]) / data.y[out] - 1.0
        except (StokesError, np.linalg.LinAlgError, ValueError):
            return None
    return float(np.sqrt(np.mean(left**2))) if np.all(np.isfinite(left)) else None


def _tried(data: Points, form: _Form) -> DataFit | Refused:
    distinct = np.unique(data.x).size
    line = form.method == "polynomial" and form.degree == 1 and distinct == 2
    if form.free > 1 and distinct <= form.free and not line:
        return Refused(
            form.method,
            form.degree,
            f"needs {form.free + 1} points at different values; there are {distinct}",
        )
    try:
        params = form.solve(data, data.x, data.y)
        if isinstance(params, str):
            return Refused(form.method, form.degree, params)
        found = evaluated(data, form.method, params, data.x)
        ends = (np.log(data.x[0]), np.log(data.x[-1]))
        between = np.exp(np.linspace(*ends, DENSE)) if distinct > 1 else data.x
        curve = evaluated(data, form.method, params, np.clip(between, data.x[0], data.x[-1]))
    except (StokesError, np.linalg.LinAlgError, ValueError) as exc:
        return Refused(form.method, form.degree, str(exc))
    if not (np.all(np.isfinite(curve)) and np.all(curve > 0.0) and np.all(np.isfinite(found))):
        return Refused(form.method, form.degree, "not positive everywhere between the points")
    worst, rms = deviation(found, data.y)
    return DataFit(form.method, form.degree, form.free, params, worst, rms, None)


def _as_table(data: Points) -> DataFit | Refused:
    """The points themselves. It has no error of its own to judge it by, so it is offered and
    never chosen."""
    params = _table(data, data.x, data.y)
    if isinstance(params, str):
        return Refused("piecewise_linear", 0, params)
    worst, rms = deviation(evaluated(data, "piecewise_linear", params, data.x), data.y)
    size = len(params["table_values"])
    note = "runs through the points, scatter included"
    return DataFit("piecewise_linear", 0, size, params, worst, rms, None, note)


def _ranged(data: Points, fit: DataFit) -> DataFit:
    """The fit with the measured temperatures as the range it is trusted in. The ideal-gas law
    claims none, and a law of the strain rate has no range of temperatures."""
    if data.sweep != "temperature" or fit.method == "ideal_gas" or data.x[0] == data.x[-1]:
        return fit
    span = {"valid_min": float(data.x[0]), "valid_max": float(data.x[-1])}
    return replace(fit, params={**fit.params, **span})


def compare(
    data: Points,
    *,
    method: str | None = None,
    degree: int | None = None,
    tolerance: float = DEFAULT_TOLERANCE,
    max_degree: int = 4,
) -> Comparison:
    """Every form fitted to the points and the one to use: ``method`` (of exactly ``degree``) when
    given, else the simplest one that predicts the points it was not shown."""
    if degree is not None:
        if method not in ("polynomial", "log_polynomial"):
            raise ValidationError("degree goes with method polynomial or log_polynomial")
        max_degree = degree
    if not 0.0 < tolerance < 1.0:
        raise ValidationError(f"tolerance must lie between 0 and 1; got {tolerance!r}")
    if not 1 <= max_degree <= 7:
        raise ValidationError(f"max_degree must be 1 to 7; got {max_degree!r}")
    allowed = forms_for(data.kind, data.state.kind, data.sweep)
    if method is not None and method not in allowed:
        raise ValidationError(
            f"{data.kind} against {data.sweep.replace('_', ' ')} cannot be fitted as {method!r}; "
            f"choose one of {', '.join(allowed)}",
            details={"property": data.kind, "method": method, "allowed": list(allowed)},
        )
    fits: list[DataFit] = []
    refused: list[Refused] = []
    for form in _forms(data, max_degree):
        found = _tried(data, form)
        if isinstance(found, Refused):
            refused.append(found)
        else:
            fits.append(_ranged(data, replace(found, cross_rel_err=_cross_validated(data, form))))
    ranked = list(fits)
    if "piecewise_linear" in allowed:
        table = _as_table(data)
        if isinstance(table, Refused):
            refused.append(table)
        else:
            fits.append(_ranged(data, table))
    asked = [f for f in fits if f.method == method] if method is not None else ranked
    if degree is not None:
        asked = [f for f in asked if f.degree == degree]
    if not asked:
        why = "; ".join(f"{r.method}: {r.reason}" for r in refused if r.method == method)
        raise ValidationError(
            f"{data.kind} cannot be fitted as {method}: {why or 'no form could be fitted'}",
            details={"refused": [r.summary() for r in refused]},
        )
    return Comparison(data, tuple(fits), tuple(refused), _choice(asked, tolerance), tolerance)


def _choice(fits: Sequence[DataFit], tolerance: float) -> DataFit:
    limit = max(tolerance, NEARLY * min(_judged(f) for f in fits))
    good = [f for f in fits if _judged(f) <= limit]
    # A form no point could be left out of is taken only when nothing was cross-validated.
    checked = [f for f in good if f.cross_rel_err is not None] or good
    return min(checked, key=lambda f: (f.free, _judged(f)))
