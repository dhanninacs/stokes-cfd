"""How long the steps of a job may take on a large mesh.

A step's limit ends a program that hangs. The drivers and writers give the ones that suit a mesh of
up to five million cells, the settings' usual cap. On more cells every program takes longer in
proportion, and a mesh of 50 million would be killed while it is written or checked, so the limits
grow with the cells above that. **A solve has no such measure**: how long it takes is a matter of
its iterations, and a long one that goes well is not a hung one. It gets the agent's own maximum
and is stopped by hand; two hours, as it was, failed any larger case (2026-12-26).

Headless; pure functions over the steps.
"""

from __future__ import annotations

from typing import Any

#: Cells up to which the steps' own limits are enough.
USUAL_CELLS = 5_000_000
#: The most the agent accepts for one step, a day (`stokes_agent.jobs`).
LONGEST_S = 86_400
SOLVE = "solve"


def for_cells(steps: list[dict[str, Any]], cells: int) -> list[dict[str, Any]]:
    """The steps with the time a mesh of so many cells needs. A list that needs no change comes
    back equal, so a small case is what it always was."""
    share = max(1.0, cells / USUAL_CELLS)

    def limit(step: dict[str, Any]) -> int:
        own = int(step.get("timeout_s", LONGEST_S))
        return LONGEST_S if step.get("name") == SOLVE else min(LONGEST_S, round(own * share))

    return [{**step, "timeout_s": limit(step)} for step in steps]
