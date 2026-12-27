"""First-layer heights from the wall shear of a finished run (`mesh.fit_layers`). Pure.

`stokes.mesh.yplus` guesses the shear from a flat plate; a run has it. The height that gives a y+
follows from the friction velocity alone:

    u_tau = sqrt(tau_w / rho)
    height = 2 * y+ * nu / u_tau      (y+ is at the first cell's centre, half-way up)

The shear depends little on the first height itself, so one round is usually enough; a wall that was
far off (a wall function at y+ 1000, say) takes a second.

**Which shear of a wall counts.** Resolving the wall (y+ up to `RESOLVED`) needs it nearly
everywhere, so the height is that of the highest shear but for the top twentieth of the area. With
wall functions a y+ that is too low somewhere does less harm than one that is off everywhere, so it
is the mean.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

#: Up to here the first cell is meant to lie in the viscous sublayer.
RESOLVED = 5.0
#: A height is not changed by more than this factor in one round.
MOST = 50.0


@dataclass(frozen=True)
class WallFit:
    """One wall: what it had, and the height that gives the y+ asked for. SI."""

    y_plus_mean: float
    y_plus_high: float
    friction_velocity: float
    first_height: float


def fit(
    y_plus: Any,  # Any: numpy arrays, one value for each triangle
    shear: Any,
    areas: Any,
    *,
    target: float,
    nu: float,
) -> WallFit | None:
    """The first height for one wall; None where nothing flows along it. ``shear`` is over the
    density, m2/s2."""
    import numpy as np

    y_plus, shear, areas = (np.asarray(a, dtype=float).ravel() for a in (y_plus, shear, areas))
    good = np.isfinite(y_plus) & np.isfinite(shear) & (areas > 0.0)
    if not good.any():
        return None
    y_plus, areas = y_plus[good], areas[good]
    friction = np.sqrt(np.abs(shear[good]))
    counted = (
        _quantile(friction, areas, 0.95)
        if target <= RESOLVED
        else float(np.average(friction, weights=areas))
    )
    if counted <= 0.0:
        return None
    mean = float(np.average(y_plus, weights=areas))
    return WallFit(
        y_plus_mean=mean,
        y_plus_high=_quantile(y_plus, areas, 0.95),
        friction_velocity=counted,
        first_height=2.0 * target * nu / counted,
    )


def _quantile(values: Any, weights: Any, share: float) -> float:  # Any: numpy arrays
    """The value that this share of the area is at or below."""
    import numpy as np

    order = np.argsort(values)
    reached = np.cumsum(weights[order])
    index = int(np.searchsorted(reached, share * reached[-1]))
    return float(values[order][min(index, len(order) - 1)])
