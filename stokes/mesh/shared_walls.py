"""Which faces of the simulated bodies are shared with another body: the fluid-solid walls.

A conjugate case couples such a wall by itself (ADR-0042: the mesher makes it an interface, the
solver keeps temperature and heat flux continuous across it), so nobody sets a condition on it. The
boundary lists said "unassigned, wall by default" all the same, and a user took the set-up for
incomplete. This answers it per CAD face with the mesher's own classifier
(`stokes.mesh.conjugate.classify`), so the list and the mesh agree on what is coupled.

Import rule: numpy inside the functions only, as the rest of `stokes.mesh`.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.session import Session

#: More triangles than this over all bodies and the question is not asked: it is answered on the
#: session's thread between two edits, and the list falls back to what it said before.
MAX_TRIANGLES = 200_000
#: A CAD face is shared when at least this share of its area faces another body; a face that only
#: partly touches one still has an outer part that needs a condition, so it stays in the list.
SHARED_AREA = 0.98

_lock = threading.Lock()
_cache: OrderedDict[tuple[Any, ...], dict[str, dict[int, str]]] = OrderedDict()
_CACHED = 8


def shared_faces(session: Session) -> dict[str, dict[int, str]]:
    """Per part id, its faces another simulated body shares and that body's name; empty for a
    project that is not conjugate, whose meshes are not loaded, or that is too large to ask."""
    from stokes.geometry.store import GeometryStore
    from stokes.mesh.conjugate import is_multi_region, region_bodies
    from stokes.mesh.from_file import shared_in_file
    from stokes.mesh.model import SETTINGS_PATH
    from stokes.mesh.snapshot import _arrays
    from stokes.model import registry

    project = session.require_project()
    if not is_multi_region(project):
        return {}
    import numpy as np

    store = GeometryStore.of(session)
    parts = [held[0] for _node, _kind, held, _name in region_bodies(project)]
    if (known := shared_in_file(parts)) is not None:
        return known  # the mesh's own file says it, whatever the size of the cells
    settings = project.find(SETTINGS_PATH)
    stored = settings.params.get("base_size") if settings is not None else None
    if stored is None:
        stored = registry.get("mesh_settings").param("base_size").default
    base_size = float(getattr(stored, "value", stored))
    bodies: list[tuple[Any, Any]] = []
    faces: list[Any] = []
    for part in parts:
        mesh = store.mesh(str(part.id))
        if mesh is None:
            return {}
        positions, indices, ids = _arrays(mesh)
        bodies.append((np.asarray(positions, dtype="float64"), np.asarray(indices).reshape(-1, 3)))
        faces.append(np.asarray(ids).reshape(-1))
    if base_size <= 0.0 or sum(len(t) for _p, t in bodies) > MAX_TRIANGLES:
        return {}
    key = (base_size, *((str(p.id), str(p.name), store.basis(p)) for p in parts))
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    found = _by_face(bodies, faces, parts, base_size)
    with _lock:
        _cache[key] = found
        while len(_cache) > _CACHED:
            _cache.popitem(last=False)
    return found


def _by_face(
    bodies: list[tuple[Any, Any]], faces: list[Any], parts: list[Any], base_size: float
) -> dict[str, dict[int, str]]:
    """The classifier's triangles gathered per CAD face, by area."""
    import numpy as np

    from stokes.mesh.conjugate import classify, columns_of

    rows = [np.arange(len(triangles)) for _positions, triangles in bodies]
    result = classify(bodies, rows, base_size, columns_of(bodies, base_size))
    out: dict[str, dict[int, str]] = {}
    for index, (positions, triangles) in enumerate(bodies):
        _shared, neighbour = result[index]
        corners = positions[triangles]
        area = np.linalg.norm(
            np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1
        )
        ids = faces[index]
        if len(ids) != len(triangles):  # a mesh with no face ids (an STL): no faces to name
            continue
        total = np.bincount(ids, weights=area)
        for other in range(len(bodies)):
            on = np.bincount(ids, weights=area * (neighbour == other), minlength=len(total))
            for face in np.flatnonzero((total > 0) & (on >= SHARED_AREA * total)):
                out.setdefault(str(parts[index].id), {})[int(face)] = str(parts[other].name)
    return out
