"""Coarse faces cut where another body's wall begins, before the bodies are classified (ADR-0057).

`stokes.mesh.conjugate.classify` judges a triangle by its centre, which is right while a triangle is
about a cell, as the implicit modeller's are. A flat face of a CAD body is two triangles however
large, so a 10 mm chip in the middle of a 40 mm channel's top was under neither centre: the two
bodies "shared no wall" and the case was refused. A chip a little longer took the whole top for the
wall and left a hole in the skin beside it.

Each face with a triangle longer than `COARSE` base cells is cut along the other bodies' triangles
that lie on it (`stokes.mesh.on_surface`), into the part on them and the part off them. A face no
other body lies partly on keeps its triangles, so a finely tessellated model is read exactly as
before.

numpy inside the functions only, as the rest of `stokes.mesh`.
"""

from __future__ import annotations

from typing import Any

#: A face is cut only when a triangle of it has an edge this many base cells long.
COARSE = 2.0
#: A face this share on or off the other bodies is wholly so: the rest is float noise at an edge.
WHOLE = 1e-6


def cut_along_walls(
    meshes: list[tuple[Any, Any]], face_ids: list[Any], gap: float, base_size: float
) -> tuple[list[tuple[Any, Any]], list[Any]]:  # Any: numpy arrays
    """The bodies' ``(positions, triangles)`` and face ids with their coarse shared faces cut."""
    import numpy as np

    corners = [np.asarray(p, dtype="float64")[np.asarray(t)] for p, t in meshes]
    out_meshes, out_ids = list(meshes), list(face_ids)
    for index, own in enumerate(corners):
        ids = np.asarray(face_ids[index])
        edges = np.linalg.norm(own - np.roll(own, 1, axis=1), axis=2).max(axis=1)
        coarse = np.unique(ids[edges > COARSE * base_size])
        if coarse.size == 0 or len(corners) < 2:
            continue
        others = np.concatenate([c for k, c in enumerate(corners) if k != index])
        pieces, names, kept = [], [], np.ones(len(own), dtype=bool)
        for face in coarse.tolist():
            rows = ids == face
            parts = _parts(own[rows], others, gap)
            if parts is None:
                continue
            kept &= ~rows
            pieces.append(parts)
            names.append(np.full(len(parts), face, dtype=ids.dtype))
        if not pieces:
            continue
        whole = np.concatenate([own[kept], *pieces])
        out_meshes[index] = (whole.reshape(-1, 3), np.arange(3 * len(whole)).reshape(-1, 3))
        out_ids[index] = np.concatenate([ids[kept], *names])
    return out_meshes, out_ids


def _parts(face: Any, others: Any, gap: float) -> Any:  # Any: numpy arrays
    """One face's triangles cut into the part off ``others`` and the part on them, or None when it
    is wholly one of the two."""
    import numpy as np

    from stokes.mesh.on_surface import off_surface

    low, high = face.reshape(-1, 3).min(axis=0) - gap, face.reshape(-1, 3).max(axis=0) + gap
    near = others[((others.max(axis=1) >= low) & (others.min(axis=1) <= high)).all(axis=1)]
    if len(near) == 0:
        return None
    off = off_surface(face, near, gap)
    share = _area(off) / max(_area(face), 1e-300)
    if not WHOLE < share < 1.0 - WHOLE:
        return None
    return np.concatenate([off, off_surface(face, off, gap)])


def _area(corners: Any) -> float:  # Any: numpy array
    import numpy as np

    if len(corners) == 0:
        return 0.0
    cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    return float(0.5 * np.linalg.norm(cross, axis=1).sum())
