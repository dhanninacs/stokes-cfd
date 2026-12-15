"""Which walls are in a rotating zone, and which of them turn with it (ADR-0057).

A wall is in the zone when the cells against it are: each of its display triangles is judged by a
point a little way into the fluid from it. That is what `MRFnoSlip` needs to know, because it gives
the whole patch the zone's speed, and what a user needs to see before running.

* On a zone that is the whole region, every wall is in it.
* A wall wholly in the zone turns, unless the user marked it as standing still (a casing round
  about the axis), or it has a motion of its own (a moving or rotating wall keeps that).
* A wall partly in it is reported as such; the solve refuses it, for a patch turns as one.

numpy inside the functions only, as the rest of `stokes.mesh`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from stokes.physics.zones.placement import WHOLE, Placed

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.session import Session

TURNS = "turns"
STILL = "still"
PARTLY = "partly"
#: A wall with less or more of its area than this in the zone is out of it or in it: the rest is
#: the display mesh's rim triangles.
OUT, IN = 0.02, 0.98
#: How far into the fluid a triangle is judged, in base cells: inside the first cell.
DEPTH = 0.1
#: The most triangles of one wall that are judged, the largest first.
MAX_SAMPLES = 3000
#: The most pieces along a triangle's edge when there are few triangles (`_share`).
MAX_CUTS = 16
UNASSIGNED = "unassigned"


@dataclass(frozen=True)
class ZoneWall:
    """A wall in a rotating zone: its patch, its boundary (None for untagged faces), the share of
    its area in the zone and whether it turns."""

    patch: str
    boundary: str | None
    share: float
    state: str

    def to_json(self) -> dict[str, Any]:  # Any: JSON
        return {
            "patch": self.patch,
            "boundary": self.boundary,
            "share": self.share,
            "state": self.state,
        }


def zone_walls(session: Session, zone: Placed) -> list[ZoneWall]:
    """The walls in a rotating zone, in boundary order, untagged faces last. Empty while a body's
    display mesh is not loaded."""
    import numpy as np

    from stokes.geometry.store import GeometryStore
    from stokes.mesh.inner_zones import inside_exact
    from stokes.mesh.snapshot import _arrays

    if zone.part is None:
        return []
    project = session.require_project()
    store = GeometryStore.of(session)
    stationary = set(zone.node.params.get("stationary") or ())
    whole = zone.placement == WHOLE
    body = None if whole else store.mesh(str(zone.part.id))
    if not whole and body is None:
        return []
    surface = None
    if body is not None:
        positions, indices, _ids = _arrays(body)
        surface = np.asarray(positions, dtype="float64")[np.asarray(indices).reshape(-1, 3)]
    depth = DEPTH * _base_size(project)
    out: list[ZoneWall] = []
    for patch, boundary, corners in _walls(session, project, zone):
        share = 1.0
        if surface is not None:
            share = _share(corners, surface, depth, inside_exact)
        if share < OUT:
            continue
        own = boundary is not None and str(boundary.params.get("shear")) in ("moving", "rotating")
        still = own or (boundary.id if boundary is not None else UNASSIGNED) in stationary
        state = STILL if still else TURNS if share > IN else PARTLY
        out.append(ZoneWall(patch, boundary.id if boundary is not None else None, share, state))
    return out


def _share(corners: Any, surface: Any, depth: float, inside: Any) -> float:  # Any: numpy arrays
    """The share of the triangles' area whose fluid side is inside ``surface``.

    **Few triangles are cut into equal pieces first**: a box's side is two of them, whose centres
    say nothing about how much of the side a zone covers.
    """
    import numpy as np

    cuts = min(MAX_CUTS, int((MAX_SAMPLES / max(1, len(corners))) ** 0.5))
    if cuts > 1:
        corners = _cut(corners, cuts)

    normal = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    area = np.linalg.norm(normal, axis=1)
    keep = np.argsort(-area, kind="stable")[:MAX_SAMPLES]
    keep = keep[area[keep] > 0.0]
    if keep.size == 0:
        return 0.0
    unit = normal[keep] / area[keep][:, None]
    # The fluid body's surface faces out of the fluid, so into the fluid is against the normal.
    probe = corners[keep].mean(axis=1) - depth * unit
    return float(area[keep][inside(probe, surface)].sum() / area[keep].sum())


def _cut(corners: Any, cuts: int) -> Any:  # Any: numpy arrays
    """Each triangle as ``cuts`` squared equal ones, wound as it was."""
    import numpy as np

    a = corners[:, 0]
    u, v = (corners[:, 1] - a) / cuts, (corners[:, 2] - a) / cuts
    pieces = []
    for i in range(cuts):
        for j in range(cuts - i):
            at = a + i * u + j * v
            pieces.append(np.stack([at, at + u, at + v], axis=1))
            if i + j < cuts - 1:
                pieces.append(np.stack([at + u, at + u + v, at + v], axis=1))
    return np.concatenate(pieces)


def _walls(session: Session, project: Any, zone: Placed) -> list[tuple[str, Any, Any]]:
    """``(patch, boundary node or None, corners)`` of every wall of the zone's fluid."""
    import numpy as np

    from stokes.api.commands.setup_plan import boundary_nodes, ref_node, stored_members
    from stokes.geometry.store import GeometryStore
    from stokes.mesh.snapshot import _arrays

    store = GeometryStore.of(session)
    whole = zone.placement == WHOLE
    parts = [str(zone.part.id)] if whole else _bodies(project, zone.region)
    meshes: dict[str, tuple[Any, Any]] = {}
    for part in parts:
        mesh = store.mesh(part)
        if mesh is None:
            continue
        positions, indices, ids = _arrays(mesh)
        triangles = np.asarray(positions, dtype="float64")[np.asarray(indices).reshape(-1, 3)]
        meshes[part] = (triangles, np.asarray(ids).reshape(-1))
    free = {part: np.ones(len(ids), dtype=bool) for part, (_t, ids) in meshes.items()}
    out: list[tuple[str, Any, Any]] = []
    for boundary in boundary_nodes(project, zone.region):
        tag = ref_node(project, boundary, "tag", "tag") if boundary.type == "boundary" else None
        if tag is None:
            continue
        chunks = []
        for member in stored_members(tag):
            held = meshes.get(member.part)
            if held is None:
                continue
            triangles, ids = held
            rows = np.ones(len(ids), dtype=bool)
            if member.faces is not None:
                rows = np.zeros(len(ids), dtype=bool)
                for first, last in member.faces:
                    rows |= (ids >= first) & (ids <= last)
            free[member.part] &= ~rows
            chunks.append(triangles[rows])
        if chunks and str(boundary.params.get("kind")) == "wall":
            out.append((str(boundary.name), boundary, np.concatenate(chunks)))
    rest = [meshes[part][0][rows] for part, rows in free.items() if rows.any()]
    if rest:
        out.append((UNASSIGNED, None, np.concatenate(rest)))
    return out


def _bodies(project: Any, region: Any) -> list[str]:  # Any: Project, Node
    from stokes.api.commands.setup_plan import bodies_of, ref_node

    return bodies_of(ref_node(project, region, "tag", "tag"))


def _base_size(project: Any) -> float:  # Any: Project
    from stokes.mesh.model import SETTINGS_PATH

    settings = project.find(SETTINGS_PATH)
    value = settings.params.get("base_size") if settings is not None else None
    found = float(getattr(value, "value", value) or 0.0)
    return found if found > 0.0 else 0.005
