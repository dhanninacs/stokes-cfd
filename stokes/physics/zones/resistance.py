"""A porous zone's coefficients from data: a pressure-drop curve, or a perforated plate's open area.

**The law** (OpenFOAM 14's `DarcyForchheimer`, its header): `dp/L = mu D U + rho F U^2 / 2`, with U
the superficial velocity (as if the body were empty), D in 1/m2 and F in 1/m.

**The fit.** With the thickness, density and viscosity known, the law is linear in D and F, so a
curve is fitted by least squares on the relative error of each point (each row divided by its
pressure drop: a filter's curve spans decades, and an absolute fit would see only its last point).
Neither coefficient may be negative (OpenFOAM reads a negative one as a multiplier): when the free
fit gives one, that one is zero and the other is fitted alone, which is the constrained optimum for
two unknowns.

**The plate.** Idelchik, *Handbook of Hydraulic Resistance*, 3rd ed., diagram 8-1: a thin
(thickness under 0.015 hole diameters) sharp-edged perforated plate or grid across a duct has
`K = (0.707 sqrt(1 - f) + 1 - f)^2 / f^2` on the velocity before it, f the open share of its area,
for a hole Reynolds number above about 1e5. Spread over a body of thickness t it is `F = K / t`
and no viscous part. A hole in a thick plate, a rounded one or a slow flow has another K: give a
curve then.

Both are to be checked by a person before a result rests on them. Standard library only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from stokes.errors import ValidationError

#: The plate correlation's range of open area: below it the choked jets are outside the diagram.
OPEN_AREA = (0.02, 1.0)
_MAX_POINTS = 200


@dataclass(frozen=True)
class Fit:
    """D (1/m2) and F (1/m), and how well they follow the curve."""

    darcy: float
    forchheimer: float
    #: ``(velocity, given pressure drop, fitted pressure drop)`` in SI, by velocity.
    points: tuple[tuple[float, float, float], ...] = ()
    #: The largest relative error of a point, and the root mean square of all.
    max_error: float = 0.0
    rms_error: float = 0.0

    def to_json(self) -> dict[str, Any]:  # Any: JSON
        return {
            "darcy": self.darcy,
            "forchheimer": self.forchheimer,
            "points": [list(p) for p in self.points],
            "max_error": self.max_error,
            "rms_error": self.rms_error,
        }


def pressure_drop(
    velocity: float,
    darcy: float,
    forchheimer: float,
    thickness: float,
    density: float,
    viscosity: float,
) -> float:
    """The law itself, Pa."""
    return thickness * (viscosity * darcy + 0.5 * density * forchheimer * velocity) * velocity


def checked_curve(value: Any) -> tuple[tuple[float, float], ...]:  # Any: JSON
    """The curve's points by velocity, or a refusal: at least two different velocities, all above
    zero, each with a pressure drop above zero."""
    if not isinstance(value, (list, tuple)) or len(value) > _MAX_POINTS:
        raise ValidationError(
            f"the curve is a list of at most {_MAX_POINTS} points, each [velocity, pressure drop]",
            details={"parameter": "curve"},
        )
    points: list[tuple[float, float]] = []
    for item in value:
        pair = list(item) if isinstance(item, (list, tuple)) else []
        if len(pair) != 2 or not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0
            for v in pair
        ):
            raise ValidationError(
                f"each point of the curve is [velocity, pressure drop], both above zero; "
                f"got {item!r}",
                details={"parameter": "curve"},
            )
        points.append((float(pair[0]), float(pair[1])))
    points.sort()
    if len({v for v, _dp in points}) < 2:
        raise ValidationError(
            "the curve needs at least two different velocities",
            details={"parameter": "curve"},
        )
    return tuple(points)


def fit_curve(curve: Any, thickness: float, density: float, viscosity: float) -> Fit:  # Any: JSON
    """D and F of a measured curve (the module docstring has the method)."""
    points = checked_curve(curve)
    if not all(math.isfinite(v) and v > 0 for v in (thickness, density, viscosity)):
        raise ValidationError(
            "a curve is fitted with a thickness, a density and a viscosity above zero",
            details={"thickness": thickness, "density": density, "viscosity": viscosity},
        )
    # Rows a D + b F = 1, each divided by its own pressure drop.
    rows = [
        (thickness * viscosity * v / dp, 0.5 * thickness * density * v * v / dp) for v, dp in points
    ]
    # Scaled columns: D is of order 1e8 and F of order 1e2.
    sa = math.sqrt(sum(a * a for a, _ in rows))
    sb = math.sqrt(sum(b * b for _, b in rows))
    aa = bb = 1.0
    ab = sum(a * b for a, b in rows) / (sa * sb)
    ra, rb = sum(a for a, _ in rows) / sa, sum(b for _, b in rows) / sb
    det = aa * bb - ab * ab
    d, f = (ra * bb - rb * ab) / det, (rb * aa - ra * ab) / det
    if d < 0:
        d, f = 0.0, rb
    elif f < 0:
        d, f = ra, 0.0
    darcy, forchheimer = d / sa, f / sb
    fitted = tuple(
        (v, dp, pressure_drop(v, darcy, forchheimer, thickness, density, viscosity))
        for v, dp in points
    )
    errors = [abs(got - dp) / dp for _v, dp, got in fitted]
    rms = math.sqrt(sum(e * e for e in errors) / len(errors))
    return Fit(darcy, forchheimer, fitted, max(errors), rms)


def checked_open_area(value: Any) -> float:  # Any: JSON
    low, high = OPEN_AREA
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValidationError(
            f"the open area is a share from {low:g} to {high:g}; got {value!r}",
            details={"parameter": "open_area"},
        )
    return float(value)


def plate_loss(open_area: float) -> float:
    """K of a thin sharp-edged perforated plate on the velocity before it (Idelchik 8-1)."""
    f = checked_open_area(open_area)
    return float(((math.sqrt(0.5 * (1.0 - f)) + 1.0 - f) / f) ** 2)


def plate(open_area: float, thickness: float) -> Fit:
    """The plate's loss spread over a body ``thickness`` thick."""
    if not math.isfinite(thickness) or thickness <= 0:
        raise ValidationError("the body that stands for a plate needs a thickness above zero")
    return Fit(0.0, plate_loss(open_area) / thickness)
