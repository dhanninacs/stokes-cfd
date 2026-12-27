"""Which of several meshes comes closest to what was asked for (`mesh.try`).

Pure: quality records and goals in, an order and its reasons out.
"""

from __future__ import annotations

import math
from typing import Any

from stokes.mesh.errors import MeshInvalid

#: Goal -> the figure it is held against, how it is called, and whether it is a ceiling.
GOALS: dict[str, tuple[str, str, bool]] = {
    "max_cells": ("cells", "cells", True),
    "min_cells": ("cells", "cells", False),
    "max_non_ortho": ("max_non_ortho", "worst non-orthogonality", True),
    "avg_non_ortho": ("avg_non_ortho", "average non-orthogonality", True),
    "max_skewness": ("max_skewness", "worst skewness", True),
    "max_aspect_ratio": ("max_aspect_ratio", "largest aspect ratio", True),
}

#: What a figure is weighed against when two meshes meet the same goals: a good mesh has 1 of each.
_USUAL = {"max_non_ortho": 65.0, "avg_non_ortho": 15.0, "max_skewness": 3.0}


def checked_goals(goals: Any) -> dict[str, float]:  # Any: what the caller sent
    if goals is None:
        return {}
    if not isinstance(goals, dict):
        raise MeshInvalid("goals is an object, for example {max_cells: 500000, max_skewness: 3}")
    unknown = sorted(set(goals) - set(GOALS))
    if unknown:
        raise MeshInvalid(
            f"there is no goal {', '.join(map(str, unknown))}; there are {', '.join(GOALS)}",
            details={"code": "mesh.invalid", "parameter": "goals"},
        )
    out = {}
    for name, value in goals.items():
        good = isinstance(value, int | float) and not isinstance(value, bool)
        if not good or not math.isfinite(value) or value <= 0:
            raise MeshInvalid(
                f"the goal {name} is a number above zero; got {value!r}",
                details={"code": "mesh.invalid", "parameter": "goals"},
            )
        out[str(name)] = float(value)
    return out


def missed(quality: dict[str, Any], goals: dict[str, float]) -> list[str]:  # Any: JSON
    """The goals this mesh misses, each in words with both numbers."""
    out = []
    for name, goal in goals.items():
        key, words, ceiling = GOALS[name]
        value = _figure(quality, key)
        if value is None:
            out.append(f"{words} not measured")
        elif (value > goal) if ceiling else (value < goal):
            side = "over" if ceiling else "under"
            out.append(f"{words} {_text(value)}, {side} {_text(goal)}")
    return out


def strain(quality: dict[str, Any]) -> float:  # Any: JSON
    """How far a mesh is towards being poor: 1 for a usual one, less is better."""
    found = [(_figure(quality, key), usual) for key, usual in _USUAL.items()]
    shares = [value / usual for value, usual in found if value is not None]
    return sum(shares) / len(shares) if shares else math.inf


def ranked(rows: list[dict[str, Any]], goals: dict[str, float]) -> list[dict[str, Any]]:
    """The rows with `missed`, `strain` and `rank`, the best first: a sound mesh before one that
    fails its check, then the fewest goals missed, then the better cells, then the fewer."""
    judged = []
    for row in rows:
        quality = dict(row.get("quality") or {})
        done = row.get("state") == "done"
        lost = missed(quality, goals) if done else []
        # What mesh.quality would have changed counts as well, such as a passage that was lost
        found = (row.get("next") or []) if done else []
        lost += [str(step["problem"]) for step in found if "problem" in step]
        judged.append(
            {**row, "missed": lost, "strain": round(strain(quality), 3) if done else None}
        )

    def order(row: dict[str, Any]) -> tuple[Any, ...]:
        if row.get("state") != "done":
            return (2, 0, 0.0, 0)
        ok = 0 if row.get("mesh_ok") else 1
        # A hundredth either way is no difference: then the smaller mesh is the better one
        return (ok, len(row["missed"]), round(float(row["strain"]), 2), int(row.get("cells") or 0))

    judged.sort(key=order)
    for number, row in enumerate(judged, start=1):
        row["rank"] = number if row.get("state") == "done" else None
    return judged


def verdict(rows: list[dict[str, Any]], goals: dict[str, float]) -> str:
    """One sentence on the first of the ranked rows."""
    done = [row for row in rows if row.get("rank")]
    if not done:
        return "None of them could be meshed."
    best = done[0]
    if not best.get("mesh_ok"):
        return f"None passes its check; {best['name']} comes closest."
    cells = f"{int(best.get('cells') or 0):,} cells"
    if best["missed"]:
        return f"None meets every goal; {best['name']} comes closest ({cells}): " + "; ".join(
            best["missed"]
        )
    if goals:
        return f"{best['name']} meets every goal with {cells}."
    return f"{best['name']} has the best cells of those that pass, {cells}."


def _figure(quality: dict[str, Any], key: str) -> float | None:
    value = quality.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


def _text(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:.3g}"
