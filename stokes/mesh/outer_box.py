"""Whether a volume's outside is a box square to the axes that nothing touches: a tunnel, a room, an
open sea round a body. The mesher that fills from a surface mesh can then put cubes right up to it
(ADR-0072 addendum), and needs no surface mesh there.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: Of the box's diagonal: how far a corner may be off a side.
FLAT = 1e-6
#: Of a side's area: how much may be missing. Less than any footprint worth meshing.
WHOLE = 1e-4


def sides_of_box(corners: Mapping[str, Any]) -> tuple[str, ...]:  # Any: (n, 3, 3) arrays
    """The boundaries that make the whole box round everything, or () when they do not.

    ``corners`` has each boundary's triangles. A boundary may hold several sides, but a side is of
    one boundary, and a boundary with a face anywhere else is no side: the mesher could not tell its
    cubes' faces apart.
    """
    import numpy as np

    held = {name: np.asarray(c, dtype=np.float64).reshape(-1, 3, 3) for name, c in corners.items()}
    held = {name: c for name, c in held.items() if len(c)}
    if len(held) < 2:  # a box alone has nothing in it, and a part of one boundary is no box
        return ()
    low = np.min([c.min(axis=(0, 1)) for c in held.values()], axis=0)
    high = np.max([c.max(axis=(0, 1)) for c in held.values()], axis=0)
    near = FLAT * float(np.linalg.norm(high - low))
    covered = np.zeros(6)
    owner = [""] * 6
    names = []
    for name, c in held.items():
        on = np.stack(
            [
                np.all(np.abs(c[:, :, a] - at[a]) <= near, axis=1)
                for a in range(3)
                for at in (low, high)
            ]
        )
        if not on.any():
            continue  # what lies in the box
        if not on.any(axis=0).all():
            return ()
        area = 0.5 * np.linalg.norm(np.cross(c[:, 1] - c[:, 0], c[:, 2] - c[:, 0]), axis=1)
        for side in np.flatnonzero(on.any(axis=1)):
            if owner[side]:
                return ()
            owner[side] = name
            covered[side] = float(area[on[side]].sum())
        names.append(name)
    size = high - low
    whole = [size[(s // 2 + 1) % 3] * size[(s // 2 + 2) % 3] for s in range(6)]
    if any(abs(c - w) > WHOLE * w for c, w in zip(covered, whole, strict=True)):
        return ()
    return tuple(names) if len(names) < len(held) else ()
