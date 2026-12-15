"""How fast a running solve goes and how long it has left, from the blocks it has reported.

The rate is iterations (or time steps) per second of the solver's own `ExecutionTime` over the last
blocks, so a slow start does not weigh on it. What is left is one of three things:

* `limit`: a steady run's iterations to its limit. Always known, and the longest it can take.
* `time`: a transient run's physical time to its end time.
* `residual`: a steady run's iterations until every residual is under the target, from a straight
  line through `log10(residual)` against the iteration. **Said only when it means something**:
  enough blocks, every residual still above the target falling along its line (R2 of 0.8), and no
  further ahead than ten times the stretch the line was fitted to. It is an estimate and is named
  as one; a run that stalls falls back to `limit`.

Import rules: standard library only. Headless.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

#: The blocks the rate is measured over, and the fewest that give one.
RATE_WINDOW = 50
RATE_FEWEST = 5
#: The least time the window must span, seconds: ExecutionTime is written to 0.01 s or so.
RATE_SPAN = 0.5
#: The blocks a residual's line is fitted to, and the fewest.
FIT_WINDOW = 100
FIT_FEWEST = 30
FIT_QUALITY = 0.8
REACH = 10.0


def pace(
    blocks: Sequence[dict[str, Any]],
    *,
    limit: int = 0,
    target: float = 0.0,
    end_time: float = 0.0,
    transient: bool = False,
) -> dict[str, Any] | None:
    """`{rate, remaining, basis, iterations_left}`, or None before there is a rate.

    ``rate`` is iterations per second and ``remaining`` seconds; ``basis`` says what it counts to
    and is null, with ``remaining``, when nothing says where the run ends.
    """
    recent = blocks[-RATE_WINDOW:]
    clocks = [(_number(b.get("execution_s")), _number(b.get("iteration")), b) for b in recent]
    timed = [(c, i, b) for c, i, b in clocks if c is not None and i is not None]
    if len(timed) < RATE_FEWEST:
        return None
    (first_clock, first_it, first), (last_clock, last_it, last) = timed[0], timed[-1]
    spent = last_clock - first_clock
    if spent < RATE_SPAN or last_it <= first_it:
        return None
    rate = (last_it - first_it) / spent
    out: dict[str, Any] = {
        "rate": rate,
        "remaining": None,
        "basis": None,
        "iterations_left": None,
    }
    if transient:
        start, now = _number(first.get("time")), _number(last.get("time"))
        if end_time > 0 and start is not None and now is not None and now > start:
            speed = (now - start) / spent
            out["remaining"] = max(0.0, end_time - now) / speed
            out["basis"] = "time"
        return out
    left = max(0.0, limit - last_it) if limit > 0 else None
    sooner = to_target(blocks, target)
    if sooner is not None and (left is None or sooner < left):
        out.update(iterations_left=round(sooner), remaining=sooner / rate, basis="residual")
    elif left is not None:
        out.update(iterations_left=round(left), remaining=left / rate, basis="limit")
    return out


def to_target(blocks: Sequence[dict[str, Any]], target: float) -> float | None:
    """The iterations until every residual is under ``target``, or None when no line says so."""
    window = blocks[-FIT_WINDOW:]
    if not target > 0 or len(window) < FIT_FEWEST:
        return None
    names = {str(n) for n in window[-1].get("residuals") or {}}
    most = 0.0
    for name in names:
        points = [
            (it, math.log10(v))
            for b in window
            if (it := _number(b.get("iteration"))) is not None
            and (v := _number((b.get("residuals") or {}).get(name))) is not None
            and v > 0
        ]
        if not points or points[-1][1] <= math.log10(target):
            continue  # already under the target
        if len(points) < FIT_FEWEST:
            return None
        slope, value, quality = _line(points)
        if slope >= 0 or quality < FIT_QUALITY:
            return None
        most = max(most, (math.log10(target) - value) / slope)
    reach = REACH * len(window)
    return most if 0 < most <= reach else None


def _line(points: Sequence[tuple[float, float]]) -> tuple[float, float, float]:
    """`(slope, the line's value at the last point, R2)` by least squares."""
    n = len(points)
    mx = sum(x for x, _ in points) / n
    my = sum(y for _, y in points) / n
    sxx = sum((x - mx) ** 2 for x, _ in points)
    syy = sum((y - my) ** 2 for _, y in points)
    sxy = sum((x - mx) * (y - my) for x, y in points)
    if sxx == 0 or syy == 0:
        return 0.0, points[-1][1], 0.0
    slope = sxy / sxx
    return slope, my + slope * (points[-1][0] - mx), sxy * sxy / (sxx * syy)


def _number(value: Any) -> float | None:  # Any: JSON
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)
