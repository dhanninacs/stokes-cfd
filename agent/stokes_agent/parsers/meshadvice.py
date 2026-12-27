"""What `stokesmesh advise --json` says of a finished mesh: one JSON object over several lines.

The problems with their places, and the layers each wall really has. Only the figures named here are
passed on; anything malformed is left out, and a parser never fails a job.
"""

from __future__ import annotations

import json
import math
from typing import Any

#: No more text than this is kept: a row is a few hundred bytes and there are at most a few hundred.
LONGEST = 1_000_000
MAX_PROBLEMS = 20
MAX_WALLS = 1024


class _Printed:
    """Keeps the object a program printed, over as many lines as it took."""

    def __init__(self, **_params: Any) -> None:
        self._lines: list[str] = []
        self._size = 0

    def feed(self, lines: list[str]) -> list[tuple[str, dict[str, Any]]]:
        """Keep the object's lines. Returns no events: they are read at the end."""
        for line in lines:
            if not self._lines and not line.startswith("{"):
                continue
            if self._size + len(line) > LONGEST:
                break
            self._lines.append(line)
            self._size += len(line)
        return []

    def said(self) -> dict[str, Any]:
        try:
            said, _end = json.JSONDecoder().raw_decode("\n".join(self._lines))
        except (ValueError, RecursionError):
            return {}
        return said if isinstance(said, dict) else {}


class MeshAdviceParser(_Printed):
    """What is wrong with the mesh and where, and the layers of each wall."""

    def report(self) -> dict[str, Any]:
        said = self.said()
        if not said:
            return {}
        problems = [_problem(row) for row in _rows(said, "problems")[:MAX_PROBLEMS]]
        walls = [_wall(row) for row in _rows(said, "walls")[:MAX_WALLS]]
        return {
            "problems": [row for row in problems if row is not None],
            "walls": [row for row in walls if row is not None],
        }


class LeakParser(_Printed):
    """What `stokesmesh surface-leak` says: whether a way leads out, how wide, and where."""

    def report(self) -> dict[str, Any]:
        said = self.said()
        if not isinstance(said.get("open"), bool):
            return {}
        width, at = _number(said.get("width")), _place(said.get("narrowest"))
        if width is None or at is None:
            return {"open": said["open"]}
        return {"open": said["open"], "width": width, "at": at}


def _rows(said: dict[str, Any], name: str) -> list[dict[str, Any]]:
    found = said.get(name)
    return [row for row in found if isinstance(row, dict)] if isinstance(found, list) else []


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


def _place(value: Any) -> list[float] | None:
    if not isinstance(value, list) or len(value) != 3:
        return None
    numbers = [_number(x) for x in value]
    return [x for x in numbers if x is not None] if None not in numbers else None


def _problem(row: dict[str, Any]) -> dict[str, Any] | None:
    count, worst, limit = (_number(row.get(name)) for name in ("count", "worst", "limit"))
    at, what = _place(row.get("at")), row.get("what")
    if count is None or worst is None or limit is None or at is None or not isinstance(what, str):
        return None
    return {
        "what": what[:200],
        "fails_check": row.get("fails_check") is True,
        "count": int(count),
        "worst": worst,
        "limit": limit,
        "at": at,
        "near": str(row.get("near") or "")[:200],
    }


def _wall(row: dict[str, Any]) -> dict[str, Any] | None:
    figures = {
        name: _number(row.get(name))
        for name in ("faces", "covered", "layers", "fewest", "most", "first", "total")
    }
    name = row.get("wall")
    if not isinstance(name, str) or None in figures.values():
        return None
    return {"wall": name[:200], **figures, "bare_at": _place(row.get("bare_at"))}
