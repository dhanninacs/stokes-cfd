"""What `stokesmesh surface-check` says of a surface mesh: one JSON object on a line (ADR-0072)."""

from __future__ import annotations

import json
import math
from typing import Any

#: The figures passed on, all of them numbers; anything else in the line is left out.
FIGURES: tuple[str, ...] = (
    "triangles",
    "open_edges",
    "crossings",
    "folds",
    "smallest_angle",
    "under_ten_degrees",
    "shortest_edge",
    "longest_edge",
)
#: No line of it is longer: twenty places at most, and a dozen numbers.
LONGEST_LINE = 20_000


class SurfaceCheckParser:
    """Keeps the figures of the last object the program printed."""

    def __init__(self, **_params: Any) -> None:
        self._found: dict[str, float] = {}

    def feed(self, lines: list[str]) -> list[tuple[str, dict[str, Any]]]:
        """Keep the figures. Returns no events: they are read at the end."""
        for line in lines:
            if not line.startswith("{") or len(line) > LONGEST_LINE:
                continue
            try:
                said = json.loads(line)
            except ValueError:
                continue
            if isinstance(said, dict):
                self._read(said)
        return []

    def _read(self, said: dict[str, Any]) -> None:
        self._found = {
            name: float(said[name])
            for name in FIGURES
            if isinstance(said.get(name), int | float)
            and not isinstance(said[name], bool)
            and math.isfinite(said[name])
        }

    def report(self) -> dict[str, Any]:
        return dict(self._found)
