"""Read from a cfMesh log whether the layers' smoothing was kept (ADR-0070).

cfMesh evens out the layers and then looks at the whole mesh: if it got worse than allowed, every
point goes back, and only the log says so. The mesh service passes that on.

Same rule as every parser here: a parser may not fail a job, so a line it cannot read is skipped.
"""

from __future__ import annotations

from typing import Any

_KEPT = "Boundary layer optimisation accepted"
_UNDONE = "Boundary layer optimisation rejected"


class CfMeshParser:
    """The `LogParser` for cfMesh's volume meshers."""

    def __init__(self, **_: Any) -> None:
        self._smoothing = ""

    def feed(self, lines: list[str]) -> list[tuple[str, dict[str, Any]]]:
        """Keep the last word on the smoothing. Returns no events, by design."""
        for line in lines:
            if line.startswith(_KEPT):
                self._smoothing = "kept"
            elif line.startswith(_UNDONE):
                self._smoothing = "undone"
        return []

    def report(self) -> dict[str, Any]:
        """``smoothing``: "kept", "undone", or "" when the log says nothing of it."""
        return {"smoothing": self._smoothing}
