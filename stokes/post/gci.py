"""The Grid Convergence Index: how far a result on the finest of three meshes may be from the answer
no mesh would change.

Pure arithmetic over three cell counts and three values of one output. The procedure is the one the
ASME Journal of Fluids Engineering asks authors to follow - I. B. Celik, U. Ghia, P. J. Roache,
C. J. Freitas, H. Coleman, P. E. Raad, "Procedure for Estimation and Reporting of Uncertainty Due to
Discretization in CFD Applications", J. Fluids Eng. 130 (2008) 078001 - built on P. J. Roache,
"Perspective: A Method for Uniform Reporting of Grid Refinement Studies", J. Fluids Eng. 116 (1994)
405-413. With mesh 1 the finest and 3 the coarsest:

    h_i    = (V / N_i) ** (1/D)           the representative cell size; V cancels in the ratios
    r21    = h2 / h1,  r32 = h3 / h2
    e21    = f2 - f1,  e32 = f3 - f2
    p      : e32 / e21 = r21**p (r32**p - 1) / (r21**p - 1)     (their eq. 3, solved for p)
    f_ext  = (r21**p f1 - f2) / (r21**p - 1)                    (Richardson extrapolation)
    GCI21  = 1.25 |(f1 - f2) / f1| / (r21**p - 1)

1.25 is Roache's factor of safety for a study of three or more meshes. An observed p above 2, the
order of the schemes the engines use, is reported as it is, but 2 takes its place in the last two
lines: three meshes that are not quite in the asymptotic range can show any order at all, and a high
one makes the error vanish on paper (measured through the app: a snapped mesh pair of nearly equal
size gave p = 20 and an "error" of 0.002 % on a pressure drop that had just moved 4 %).
The ratio is written out
here rather than as their fixed-point form: its right-hand side rises with p from ln r32 / ln r21
at p = 0 (shown in `_order`), so one bisection finds the only root and a ratio at or below that
value has none, which is what "diverging" means for unequal ratios.

**No number where the theory gives none.** The index assumes the output approaches its limit from
one side, each step smaller than the last. When the steps alternate in sign (oscillatory) or grow
(divergent), `verdict` says which and `gci` is None.

The formulas are to be checked by a person before a design rests on them.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

from stokes.errors import ValidationError

SAFETY = 1.25
"""Roache's factor of safety with three or more meshes."""
MIN_RATIO = 1.3
"""The refinement ratio Celik et al. ask for; below it the estimate is dominated by noise."""
MAX_ORDER = 20.0
"""Where the search for the order stops: far past any scheme's, so a change that has died out."""
TRUSTED_ORDERS = (0.5, 3.5)
"""Outside this range the observed order is not a second-order solver's, and the result says so."""
FORMAL_ORDER = 2.0
"""The highest order the extrapolation and the index may use."""
ROUND_OFF = 1e-9
"""A change below this share of the value is no change: the numbers agree to the digits kept."""

CONVERGING = "converging"
UNCHANGED = "unchanged"
OSCILLATORY = "oscillatory"
DIVERGENT = "divergent"
TOO_SIMILAR = "too_similar"


@dataclass(frozen=True)
class Gci:
    """One output's grid convergence, fine mesh first. Fractions, not percent."""

    verdict: str
    ratio_fine: float
    ratio_coarse: float
    #: |f2 - f1| / |f1|; None when the fine value is zero.
    change: float | None
    order: float | None = None
    extrapolated: float | None = None
    #: The index on the fine mesh: the estimated numerical uncertainty as a fraction of f1.
    gci: float | None = None
    #: Why there is no index, or what to be careful about; empty when there is nothing to say.
    reason: str = ""

    def to_json(self) -> dict[str, Any]:  # Any: JSON
        return asdict(self)


def _order(step_ratio: float, r21: float, r32: float) -> float | None:
    """The p with ``step_ratio == r21**p (r32**p - 1) / (r21**p - 1)``, or None when p <= 0.

    The right side g is increasing: d(ln g)/dp = ln r32 / (1 - r32**-p) - ln r21 / (r21**p - 1),
    whose first term is at least 1/p and whose second is at most 1/p. Capped at `MAX_ORDER`.
    """
    a, b = math.log(r21), math.log(r32)
    if step_ratio <= b / a * (1.0 + 1e-12):
        return None

    def g(p: float) -> float:
        return math.exp(p * a) * math.expm1(p * b) / math.expm1(p * a)

    low, high = 0.0, MAX_ORDER
    if g(high) <= step_ratio:
        return MAX_ORDER
    for _ in range(200):
        middle = 0.5 * (low + high)
        if middle in (low, high):
            break
        low, high = (middle, high) if g(middle) < step_ratio else (low, middle)
    return 0.5 * (low + high)


def convergence(cells: Sequence[float], values: Sequence[float], dimensions: int = 3) -> Gci:
    """The grid convergence of one output from three meshes, in any order of cell count.

    ``dimensions`` is 2 for a mesh refined in its plane only (one cell thick), else 3.
    """
    if len(cells) != 3 or len(values) != 3:
        raise ValidationError("a grid convergence index needs three meshes and three values")
    if dimensions not in (2, 3):
        raise ValidationError("dimensions is 2 or 3")
    if not all(math.isfinite(v) for v in values) or not all(
        math.isfinite(n) and n > 0 for n in cells
    ):
        raise ValidationError("the cell counts and values must be finite, and the counts positive")
    (n1, f1), (n2, f2), (n3, f3) = sorted(
        zip(map(float, cells), map(float, values), strict=True), reverse=True
    )
    r21 = (n1 / n2) ** (1.0 / dimensions)
    r32 = (n2 / n3) ** (1.0 / dimensions)
    e21, e32 = f2 - f1, f3 - f2
    change = abs(e21 / f1) if f1 != 0.0 else None
    if min(r21, r32) < 1.05:
        return Gci(
            TOO_SIMILAR,
            r21,
            r32,
            change,
            reason="two of the meshes have almost the same number of cells, so they cannot show "
            "how the result changes with cell size; use a larger ratio",
        )
    scale = max(abs(f1), abs(f2), abs(f3))
    small = ROUND_OFF * scale
    if abs(e21) <= small and abs(e32) <= small:
        return Gci(UNCHANGED, r21, r32, change, extrapolated=f1, gci=0.0)
    if abs(e21) > small and abs(e32) > small and (e21 > 0.0) != (e32 > 0.0):
        return Gci(
            OSCILLATORY,
            r21,
            r32,
            change,
            reason="the value goes up on one refinement and down on the other, so no error "
            "can be estimated from these three meshes; refine further and repeat",
        )
    order = MAX_ORDER if abs(e21) <= small else _order(e32 / e21, r21, r32)
    if order is None:
        return Gci(
            DIVERGENT,
            r21,
            r32,
            change,
            reason="the change from medium to fine is not smaller than from coarse to medium, so "
            "the result is not settling yet; start from a smaller cell size",
        )
    grown = math.expm1(min(order, FORMAL_ORDER) * math.log(r21))
    cautions = []
    word = " of at least" if order >= MAX_ORDER else ""
    if not TRUSTED_ORDERS[0] <= order <= TRUSTED_ORDERS[1]:
        cautions.append(
            f"the observed order{word} {order:.2g} is far from the second order the solver aims "
            "for, so the meshes are not yet fine enough for more than a rough estimate"
        )
    if min(r21, r32) < MIN_RATIO:
        cautions.append(
            f"the cell sizes differ by less than {MIN_RATIO:g} times, less than the method asks for"
        )
    return Gci(
        CONVERGING,
        r21,
        r32,
        change,
        order=order,
        extrapolated=f1 - e21 / grown,
        gci=SAFETY * change / grown if change is not None else None,
        reason="; ".join(cautions),
    )
