"""A mesh's quality in three words (good, acceptable, poor), and what to do about a poor one.

checkMesh answers pass or fail. A person deciding whether to run wants to know how far from trouble
the mesh is, so each worst value is graded against two bars: the upper one is where the answer is in
doubt (the project's own limits for non-orthogonality and skewness, checkMesh's own 1000 for the
aspect ratio), the lower one where nothing needs a thought.

**The lower bars are practice, not a theorem**: non-orthogonality under 60 degrees, skewness under 2
and an aspect ratio under 100. They are to be checked by a person before anyone quotes them. The
average is reported and not graded: no limit for it is stated by the mesher or the project.

Import rules: standard library only. Headless.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

GOOD, ACCEPTABLE, POOR, UNKNOWN = "good", "acceptable", "poor", "unknown"

#: checkMesh flags a cell above this aspect ratio itself; the project has no setting for it.
ASPECT_LIMIT = 1000.0


@dataclass(frozen=True)
class _Metric:
    key: str
    label: str
    value: str
    average: str
    unit: str
    good: float
    limit: float
    limit_param: str
    #: What to do, in a few words for a panel, and the sentence for its tooltip.
    fix: str
    advice: str


_METRICS: tuple[_Metric, ...] = (
    _Metric(
        "non_ortho",
        "Non-orthogonality",
        "max_non_ortho",
        "avg_non_ortho",
        "deg",
        60.0,
        70.0,
        "max_non_ortho",
        "use smaller cells",
        "Use smaller cells where the shape turns sharply, or another mesher. The solver can "
        "still run: it limits its correction on such a mesh, at some cost in accuracy.",
    ),
    _Metric(
        "skewness",
        "Skewness",
        "max_skewness",
        "",
        "",
        2.0,
        4.0,
        "max_skewness",
        "smaller cells at sharp edges",
        "Use smaller cells at sharp edges and narrow gaps, or fewer boundary layers there.",
    ),
    _Metric(
        "aspect_ratio",
        "Aspect ratio",
        "max_aspect_ratio",
        "",
        "",
        100.0,
        ASPECT_LIMIT,
        "",
        "thicken the wall layers",
        "Make the wall layers thicker, or the cells beside them smaller, so no cell is this flat.",
    ),
)


def _number(value: Any) -> float | None:  # Any: JSON
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


def grade_of(value: float | None, good: float, limit: float) -> str:
    """`good` up to ``good``, `acceptable` up to ``limit``, `poor` past it, `unknown` unmeasured."""
    if value is None:
        return UNKNOWN
    if value <= min(good, limit):
        return GOOD
    return ACCEPTABLE if value <= limit else POOR


def grades(quality: dict[str, Any]) -> dict[str, Any]:  # Any: a result's `quality` JSON
    """`{overall, metrics: [{key, label, value, average, unit, good, limit, grade, fix, advice}]}`.

    ``fix`` (a few words) and ``advice`` are filled for a poor metric only. The overall grade is the
    worst of the metrics; a cell of negative volume makes it poor whatever they say, and an
    unmeasured mesh is `unknown`.
    """
    limits = quality.get("thresholds")
    limits = limits if isinstance(limits, dict) else {}
    rows: list[dict[str, Any]] = []
    for metric in _METRICS:
        value = _number(quality.get(metric.value))
        limit = _number(limits.get(metric.limit_param)) if metric.limit_param else None
        bar = metric.limit if limit is None or limit <= 0 else limit
        word = grade_of(value, metric.good, bar)
        rows.append(
            {
                "key": metric.key,
                "label": metric.label,
                "value": value,
                "average": _number(quality.get(metric.average)) if metric.average else None,
                "unit": metric.unit,
                "good": min(metric.good, bar),
                "limit": bar,
                "grade": word,
                "fix": metric.fix if word == POOR else "",
                "advice": metric.advice if word == POOR else "",
            }
        )
    negative = _number(quality.get("negative_volume_cells")) or 0
    words = [str(row["grade"]) for row in rows]
    overall = next((w for w in (POOR, UNKNOWN, ACCEPTABLE) if w in words), GOOD)
    out: dict[str, Any] = {"overall": POOR if negative > 0 else overall, "metrics": rows}
    if negative > 0:
        out["negative_volume_cells"] = int(negative)
        out["fix"] = "mesh again with smaller cells"
        out["advice"] = (
            "Some cells have a negative volume, which no solver can use: mesh again with smaller "
            "cells, fewer wall layers, or another mesher."
        )
    return out
