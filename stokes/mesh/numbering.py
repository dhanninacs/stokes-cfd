"""Numbers the cells of a finished mesh so that neighbours lie close together in memory.

A mesher numbers cells in the order it makes them. cfMesh's hex-dominant type puts its layers after
everything else, so a cell and its neighbour can be a whole mesh apart, and each sweep of the solver
waits for memory. Measured on a ball in a box, 70 thousand to 1.1 million cells: after
`renumberMesh` an iteration takes 14 to 21 % less time on one core and up to 6 % less on four, for
0.4 to 4 s once. **Only that type gains.** snappyHexMesh, the filled types and their tetrahedra
changed by no more than the measurement's own noise, or got slower, and are left as they are.

Headless: the standard library and the core.
"""

from __future__ import annotations

from typing import Any

from stokes.mesh.controls import CHECK_STEP
from stokes.mesh.edits import split_factor

NUMBER_STEP = "numberCells"
#: The mesher whose meshes were measured to gain.
GAINS = "cfmesh"


def with_numbering(
    steps: list[dict[str, Any]], snap: Any, has_it: bool
) -> list[dict[str, Any]]:  # Any: MeshSnapshot
    """The steps with the cells numbered anew before the mesh is checked, where that pays.

    Not for what was not measured: bodies meshed apart, with shared faces or placed in the mesh, a
    mesh whose cells were converted, and one split into eight times its cells, which is written
    piece by piece so that it need not fit in memory. A preview is left as the mesher made it.
    """
    controls = dict(getattr(snap, "controls", None) or {})
    plain = not (getattr(snap, "apart", ()) or getattr(snap, "shared_faces", False))
    changed = {"stop_after", "cell_finish", "periodic"} & controls.keys()
    if not has_it or str(snap.mesher) != GAINS or not plain or changed:
        return steps
    edits = controls.get("edits", [])
    if split_factor(edits) > 1 or any(edit["kind"] == "place" for edit in edits):
        return steps
    checks = ("checkMesh", CHECK_STEP)
    at = next((i for i, step in enumerate(steps) if step["name"] in checks), len(steps))
    step = {"name": NUMBER_STEP, "argv": ["renumberMesh", "-noFields"], "timeout_s": 3600}
    return [*steps[:at], step, *steps[at:]]
