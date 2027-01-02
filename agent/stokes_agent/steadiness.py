"""Whether a steady flow holds when it is pushed (ADR-0023 addendum 2027-01-02, second part).

A steady solver can stop on a flow that solves the equations and is not stable: an evenly split jet
in a widening duct, which goes over to one wall at the least push. Its residuals meet their target
and its numbers stand still. So a finished run's fields are pushed out of balance
(:func:`push`), solved again, and compared with what they were (:func:`change`).

**The push is a shear**: every cell's own velocity, more on one side of the flow and less on the
other, across both directions the flow does not go in. Measured on a widening duct of 61,472 cells,
a tenth of the speed sends the flow to its real state; random numbers of the same size are damped
within a few iterations and do not. Five times as much moves the answer of a stable flow too.

Headless; numpy, imported where used. Reads a finished job's folder and writes this job's.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .foamascii import FoamReadError, read_field, read_mesh
from .start_fields import _internal, _read

#: How much faster the flow is at one edge and slower at the other, of each cell's own speed.
AMOUNT = 0.1
#: What :func:`change` writes, for the desktop to read.
CHANGE_FILE = "fieldChange.json"


def cell_middles(mesh: Any) -> Any:  # Any: a PolyMesh, a numpy array
    """The mean of the middles of each cell's faces: near enough to its centre to say which side
    of the flow it is on, and quick on a large mesh."""
    import numpy as np

    sizes = np.fromiter((len(face) for face in mesh.faces), dtype=np.int64, count=len(mesh.faces))
    corners = np.fromiter(
        (point for face in mesh.faces for point in face), dtype=np.int64, count=int(sizes.sum())
    )
    starts = np.concatenate(([0], np.cumsum(sizes)[:-1]))
    middles = np.add.reduceat(mesh.points[corners], starts, axis=0) / sizes[:, None]
    inner = len(mesh.neighbour)
    cells = np.concatenate((mesh.owner, mesh.neighbour))
    values = np.concatenate((middles, middles[:inner]))
    count = np.bincount(cells, minlength=mesh.cells)
    return np.stack(
        [np.bincount(cells, values[:, axis], mesh.cells) / count for axis in range(3)], axis=1
    )


def sheared(velocity: Any, middles: Any) -> Any:  # Any: numpy arrays
    """``velocity`` with the push in it."""
    import numpy as np

    extent = np.ptp(middles, axis=0)
    along = int(np.argmax(np.abs(velocity.mean(axis=0))))
    factor = np.ones(len(velocity))
    for axis in range(3):
        if axis != along and extent[axis] > 0.0:
            centre = 0.5 * (middles[:, axis].min() + middles[:, axis].max())
            factor += AMOUNT * 2.0 * (middles[:, axis] - centre) / extent[axis]
    return velocity * factor[:, None]


def push(case: Path) -> str:
    """Put the push into ``case``'s `0/U`, which holds a finished run's velocity."""
    import numpy as np

    mesh = read_mesh(case)
    velocity = np.asarray(read_field(case, "0", "U", mesh).internal, dtype=np.float64)
    if velocity.shape != (mesh.cells, 3) or not velocity.any():
        raise FoamReadError("that run's velocity is the same everywhere, so nothing flows to push")
    rows = "\n".join(
        f"({u:.9g} {v:.9g} {w:.9g})" for u, v, w in sheared(velocity, cell_middles(mesh))
    )
    path = case / "0" / "U"
    text = _read(path)
    start, end, _old = _internal(text, "U")
    value = f"nonuniform List<vector>\n{mesh.cells}\n(\n{rows}\n)\n"
    path.write_text(text[:start] + value + text[end:], encoding="utf-8", newline="\n")
    return f"the flow pushed out of balance: {AMOUNT:.0%} of the speed across it"


def change(case: Path, time: str, source: Path, source_time: str) -> dict[str, float]:
    """How far ``case``'s last velocity is from the one it was pushed away from, and put in
    :data:`CHANGE_FILE`: of the whole field (the root of the summed squares) and of the worst cell,
    both as parts of that run's own."""
    import numpy as np

    mesh = read_mesh(case)
    after = np.asarray(read_field(case, time, "U", mesh).internal, dtype=np.float64)
    before = np.asarray(read_field(source, source_time, "U", mesh).internal, dtype=np.float64)
    if before.shape != after.shape:
        raise FoamReadError("the two runs have different meshes")
    size = float(np.linalg.norm(before))
    fastest = float(np.linalg.norm(before, axis=1).max())
    if not size > 0.0 or not np.isfinite(after).all():
        raise FoamReadError("one of the two runs has no velocity to compare")
    found = {
        "whole": float(np.linalg.norm(after - before)) / size,
        "worst": float(np.linalg.norm(after - before, axis=1).max()) / fastest,
    }
    (case / CHANGE_FILE).write_text(json.dumps(found), encoding="utf-8")
    return found
