"""Bounded nonlinear least squares in relative residuals, for fitting a law to measured points.

It lives here because this package is the only one that imports scipy (ADR-0016); the material fits
(`stokes.physics.materials.fit_data`) are its caller. A law's values may span decades, as a flow
curve's do, and a relative residual weighs them alike.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

import numpy as np
import numpy.typing as npt

Array = npt.NDArray[np.float64]
MAX_STEPS = 40
"""Largest number of steps from one start; a law that suits the points needs a few dozen."""


def relative_least_squares(
    model: Callable[[Array, Array], Array],
    starts: Sequence[Sequence[float]],
    x: Array,
    y: Array,
    low: Sequence[float],
    high: Sequence[float],
) -> Array | None:
    """The parameters of ``model(x, parameters)`` with the least sum of squared relative residuals
    inside the bounds, from the best of ``starts``; None when no start led anywhere."""
    from scipy.optimize import least_squares

    best: Array | None = None
    cost = math.inf
    bottom, top = np.asarray(low, dtype=np.float64), np.asarray(high, dtype=np.float64)

    def residual(p: Array) -> Array:
        with np.errstate(all="ignore"):
            found: Array = np.nan_to_num(model(x, p) / y - 1.0, nan=1e6, posinf=1e6, neginf=-1e6)
        return found

    for start in starts:
        inside = np.clip(np.asarray(start, dtype=np.float64), bottom, top)
        try:
            found = least_squares(
                residual,
                inside,
                bounds=(bottom, top),
                x_scale="jac",
                ftol=1e-7,
                xtol=1e-7,
                max_nfev=MAX_STEPS,
            )
        except (ValueError, np.linalg.LinAlgError):
            continue
        if np.all(np.isfinite(found.x)) and float(found.cost) < cost:
            best, cost = np.asarray(found.x, dtype=np.float64), float(found.cost)
    return best
