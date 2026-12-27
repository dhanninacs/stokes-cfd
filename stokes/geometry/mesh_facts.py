"""What a face rule asks of a body, read from its display mesh (:mod:`stokes.geometry.pick_rules`).

The worker reads the exact surface (:mod:`stokes.geometry.operations.pick_facts`); the server has
the mesh, which is enough to name a boundary: where a face is, which way it looks, how large it is,
and whether it is flat, a cylinder, a cone or a ball. The corners of the triangles lie on the exact
surface, so a radius fitted to them is the exact one. A torus is ``other`` here. Import rule: numpy
inside the functions.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.geometry.pick_rules import FaceFacts, Vec

if TYPE_CHECKING:
    from stokes.geometry.mesh import PartMesh

FLAT = 1.0 - 1e-6
"""A face whose triangles' areas add up to this share of their sum as vectors is flat."""
FITS = 1e-3
"""How far the corners may be off a round surface, as a share of its radius."""


def mesh_facts(mesh: PartMesh) -> list[FaceFacts]:
    """Every face of the mesh, in id order, in metres."""
    import numpy as np

    out: list[FaceFacts] = []
    for solid in mesh.solids:
        p = np.asarray(solid.positions, dtype=np.float64).reshape(-1, 3)
        triangles = np.asarray(solid.indices).reshape(-1, 3)
        ids = np.asarray(solid.face_ids).reshape(-1)
        for face in np.unique(ids):
            a, b, c = (p[triangles[ids == face][:, k]] for k in range(3))
            turned = np.cross(b - a, c - a) / 2
            areas = np.linalg.norm(turned, axis=1)
            area = float(areas.sum())
            if area <= 0.0:
                continue
            total = turned.sum(axis=0)
            size = float(np.linalg.norm(total))
            flat = size >= FLAT * area
            corners = np.concatenate([a, b, c])
            centre = ((a + b + c) / 3 * areas[:, None]).sum(axis=0) / area
            some = areas > 1e-9 * area
            shape, radius = ("plane", None) if flat else _round(corners, turned[some], areas[some])
            out.append(
                FaceFacts(
                    int(face),
                    shape,
                    _vec(centre),
                    _vec(total / size) if flat else None,
                    area,
                    radius,
                    _vec(corners.min(axis=0)),
                    _vec(corners.max(axis=0)),
                )
            )
    return sorted(out, key=lambda f: f.id)


def _round(points: Any, turned: Any, areas: Any) -> tuple[str, float | None]:  # Any: arrays
    """What a curved face is, and the radius of a cylinder or a ball. The normals of a cylinder and
    a cone lie on a circle about its axis; that of a cylinder is a great one."""
    import numpy as np

    normals = turned / areas[:, None]
    weights = areas / areas.sum()
    mean = (normals * weights[:, None]).sum(axis=0)
    spread = ((normals - mean) * weights[:, None]).T @ (normals - mean)
    size, ways = np.linalg.eigh(spread)
    if size[1] > 1e-9 and size[0] <= 1e-4 * size[2]:
        axis = ways[:, 0]
        if abs(mean @ axis) > 1e-2:
            return "cone", None
        radius, off = _fitted(points @ ways[:, 1:])
        if off <= FITS * radius:
            return "cylinder", radius
    radius, off = _fitted(points)
    return ("sphere", radius) if off <= FITS * radius else ("other", None)


def _fitted(seen: Any) -> tuple[float, float]:  # Any: arrays (N, 2 or 3)
    """The circle or ball through some points by least squares: its radius, and how far off the
    worst one is."""
    import numpy as np

    middle = seen.mean(axis=0)
    p = seen - middle
    scale = float(np.abs(p).max()) or 1.0
    p = p / scale
    system = np.column_stack([2.0 * p, np.ones(len(p))])
    found, *_rest = np.linalg.lstsq(system, (p * p).sum(axis=1), rcond=None)
    centre = found[:-1]
    radius = float(np.sqrt(max(found[-1] + centre @ centre, 0.0)))
    off = float(np.abs(np.linalg.norm(p - centre, axis=1) - radius).max())
    return radius * scale, off * scale


def _vec(v: object) -> Vec:
    x, y, z = (float(k) for k in v)  # type: ignore[attr-defined]  # an array of three
    return x, y, z
