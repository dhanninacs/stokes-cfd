"""Where a point is: in the fluid, in a solid, or outside, and the nearest body (monitors).

A probe outside the fluid reads nothing (OpenFOAM writes -1.8e307 and carries on), so a monitor at
such a point is refused when it is made, naming the body it is in or nearest to. The test is ray
parity along the three axes over the bodies' display triangles, majority vote, the test
`stokes.geometry.inside.is_inside` states (vectorised here: one point against a million triangles
is tens of milliseconds). The display mesh is a tessellation, so a point within its chord error of
a curved wall may be judged either way; the solver has the last word (`monitors.NOT_FOUND`).

What is fluid follows the mesh's domain: the fluid bodies themselves (`part`), the space around the
part inside the grown box (`enclosure`), or the box (`box`).

Read-only; numpy and the geometry store load inside the functions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from stokes.api.session import Session

Point = tuple[float, float, float]


@dataclass(frozen=True)
class Body:
    """One body of the simulation: its name, its region's kind and its triangles' corners."""

    name: str
    kind: str
    #: The mesh region's name in a multi-region mesh (`conjugate.region_bodies`), else "".
    region: str
    corners: Any  # Any: a numpy array (T, 3, 3)


@dataclass(frozen=True)
class Place:
    """``fluid`` says whether the point can be measured; ``region`` is its mesh region ("" for a
    one-region mesh); ``why`` says where it is instead, in words."""

    fluid: bool
    region: str = ""
    kind: str = "fluid"
    why: str = ""


def inside(corners: Any, point: Point) -> bool:  # Any: numpy (T, 3, 3)
    """Whether ``point`` is inside the closed surface, by the majority of three ray parities."""
    import numpy as np

    votes = 0
    for axis, (u, v) in enumerate(((1, 2), (0, 2), (0, 1))):
        a, b, c = (corners[:, i, :] - np.asarray(point) for i in range(3))
        d1 = b[:, u] * a[:, v] - a[:, u] * b[:, v]
        d2 = c[:, u] * b[:, v] - b[:, u] * c[:, v]
        d3 = a[:, u] * c[:, v] - c[:, u] * a[:, v]
        area = d1 + d2 + d3
        hit = ~(((d1 < 0) | (d2 < 0) | (d3 < 0)) & ((d1 > 0) | (d2 > 0) | (d3 > 0))) & (area != 0)
        if hit.any():
            height = (
                d2[hit] * a[hit, axis] + d3[hit] * b[hit, axis] + d1[hit] * c[hit, axis]
            ) / area[hit]
            # An edge two triangles share is crossed once: equal heights are one crossing.
            crossings = np.unique(np.round(height[height > 0], 12))
            votes += len(crossings) % 2
    return votes >= 2


def distance(corners: Any, point: Point) -> float:  # Any: numpy (T, 3, 3)
    """About how far the surface is: to the nearest corner, edge middle or centre of a triangle,
    or to the box around it when that is nearer. For a message, not for a decision."""
    import numpy as np

    if len(corners) == 0:
        return math.inf
    at = np.asarray(point)
    near = [corners.reshape(-1, 3), corners.mean(axis=1), (corners + corners[:, (1, 2, 0)]) / 2]
    found = min(float(np.linalg.norm(p.reshape(-1, 3) - at, axis=1).min()) for p in near)
    low, high = corners.min(axis=(0, 1)), corners.max(axis=(0, 1))
    outside = np.maximum(np.maximum(low - at, at - high), 0.0)
    to_box = float(np.linalg.norm(outside))
    return to_box if to_box > 0 and np.count_nonzero(outside) == 1 else found


def bodies(session: Session) -> list[Body]:
    """The simulated bodies with a display mesh, fluids first; the domain part alone when no
    region holds a body."""
    from stokes.geometry.store import GeometryStore
    from stokes.mesh import conjugate
    from stokes.mesh.model import SETTINGS_PATH

    project = session.require_project()
    store = GeometryStore.of(session)
    several = conjugate.is_multi_region(project)
    held = [
        (part, kind, word if several else "")
        for _node, kind, parts, word in conjugate.region_bodies(project)
        for part in parts
    ]
    if not held:
        settings = project.find(SETTINGS_PATH)
        part = project.find(str(settings.params.get("domain_part") or "")) if settings else None
        held = [(part, "fluid", "")] if part is not None and part.type == "part" else []
    out: list[Body] = []
    for part, kind, word in held:
        mesh = store.mesh(str(part.id))
        if mesh is not None:
            out.append(Body(str(part.name), kind, word, _corners(mesh)))
    return out


def _corners(mesh: Any) -> Any:  # Any: PartMesh in, numpy out
    import numpy as np

    pieces = [
        np.asarray(s.positions, dtype="float64").reshape(-1, 3)[
            np.asarray(s.indices, dtype="int64").reshape(-1, 3)
        ]
        for s in mesh.solids
    ]
    return np.concatenate(pieces) if pieces else np.zeros((0, 3, 3))


def _text(value: float) -> str:
    return f"{value * 1000:.3g} mm" if value < 1 else f"{value:.3g} m"


def locate(session: Session, point: Point) -> Place | None:
    """Where ``point`` (metres) is; None when there is no geometry to judge it by."""
    from stokes.mesh.model import SETTINGS_PATH

    project = session.require_project()
    settings = project.find(SETTINGS_PATH)
    domain = str((settings.params.get("domain") if settings is not None else None) or "part")
    if domain == "box":
        return _in_box(_box(settings), point)
    found = bodies(session)
    if not found:
        return None
    holders = [b for b in found if inside(b.corners, point)]
    if domain == "enclosure":
        if holders:
            return Place(False, why=f"it is inside the body {holders[0].name}")
        return _in_box(_box(settings, found), point)
    # A solid inside a fluid's outline (a tube in a shell) wins: the fluid is the space around it.
    solids = [b for b in holders if b.kind == "solid"]
    if holders:
        chosen = (solids or holders)[0]
        return Place(chosen.kind != "solid", chosen.region, chosen.kind, _inside_text(chosen))
    nearest = min(found, key=lambda b: distance(b.corners, point))
    away = _text(distance(nearest.corners, point))
    return Place(False, why=f"it is outside every body; the nearest is {nearest.name}, {away} away")


def _inside_text(body: Body) -> str:
    return f"it is inside the {body.kind} {body.name}"


def _box(settings: Any, around: list[Body] | None = None) -> tuple[float, ...] | None:
    """The meshed box: the settings' own, or the one around the bodies, grown by the margin."""
    from stokes.mesh import snapshot
    from stokes.model import registry

    if settings is None:
        return None
    own = snapshot._params(settings, registry)
    if around:
        low = [min(float(b.corners[..., i].min()) for b in around) for i in range(3)]
        high = [max(float(b.corners[..., i].max()) for b in around) for i in range(3)]
        plain: Any = (*low, *high)  # Any: six floats, as `_box_of` returns them
    else:
        plain = snapshot._box_of(own["box"], "the box")
    return None if plain is None else snapshot._grow(plain, float(own["margin"]))


def _in_box(box: tuple[float, ...] | None, point: Point) -> Place | None:
    if box is None:
        return None
    if all(box[i] < point[i] < box[i + 3] for i in range(3)):
        return Place(True)
    return Place(False, why="it is outside the meshed box")


# ---------------------------------------------------------------- a click in the view


@dataclass(frozen=True)
class Pick:
    """What a click on a body's surface means to a monitor: the boundary the face belongs to
    (a node id, "" for an unnamed face) and the point halfway through the fluid behind it."""

    boundary: str
    inside: Point | None


def pick(session: Session, point: Point) -> Pick:
    """Read a clicked surface point (metres).

    A probe must be in the fluid and a click is on its skin, so the point offered is **halfway
    along the inward normal** to the surface opposite: the axis of a pipe, the middle of a gap. The
    nearest face to the click decides the boundary, through the tag that holds it."""
    import numpy as np

    from stokes.geometry.store import GeometryStore

    project = session.require_project()
    store = GeometryStore.of(session)
    best: tuple[float, Any, int, Any, int] | None = None
    parts = [n for n in project.root.walk() if n.type == "part" and n.params.get("simulate", True)]
    for part in parts:
        mesh = store.mesh(str(part.id))
        if mesh is None:
            continue
        corners = _corners(mesh)
        if len(corners) == 0:
            continue
        away = _to_triangles(corners, np.asarray(point))
        row = int(np.argmin(away))
        if best is None or away[row] < best[0]:
            faces = np.concatenate([np.asarray(s.face_ids) for s in mesh.solids])
            best = (float(away[row]), part, int(faces[row]), corners, row)
    if best is None:
        return Pick("", None)
    _distance, part, face, corners, row = best
    return Pick(_boundary_of(project, str(part.id), face), _behind(corners, row, point))


def _to_triangles(corners: Any, at: Any) -> Any:  # Any: numpy arrays
    """The distance from ``at`` to every triangle (its plane where the foot is inside, else its
    nearest edge)."""
    import numpy as np

    a, b, c = corners[:, 0], corners[:, 1], corners[:, 2]
    normal = np.cross(b - a, c - a)
    length = np.linalg.norm(normal, axis=1)
    unit = normal / np.where(length > 0, length, 1.0)[:, None]
    height = np.einsum("ij,ij->i", at - a, unit)
    foot = at - unit * height[:, None]
    within = np.ones(len(corners), dtype=bool)
    edge = np.full(len(corners), np.inf)
    for p, q in ((a, b), (b, c), (c, a)):
        side = q - p
        within &= np.einsum("ij,ij->i", np.cross(side, foot - p), unit) >= 0
        along = np.einsum("ij,ij->i", at - p, side) / np.maximum((side * side).sum(axis=1), 1e-300)
        near = p + side * np.clip(along, 0.0, 1.0)[:, None]
        edge = np.minimum(edge, np.linalg.norm(at - near, axis=1))
    return np.where(within & (length > 0), np.abs(height), edge)


def _boundary_of(project: Any, part: str, face: int) -> str:
    """The boundary whose tag holds face ``face`` of ``part``, or ""."""
    from stokes.api.commands.setup_plan import stored_members

    for node in project.root.walk():
        if node.type != "boundary":
            continue
        tag = project.find(str(node.params.get("tag") or ""))
        for member in stored_members(tag) if tag is not None else ():
            if str(member.part) == part and (member.whole or face in set(member.ids(face + 1))):
                return str(node.id)
    return ""


def _behind(corners: Any, row: int, point: Point) -> Point | None:
    """Halfway from the clicked point to the next surface inward, or None when nothing is there.
    A body's triangles face outward, so inward is against the normal."""
    import numpy as np

    a, b, c = corners[row]
    normal = np.cross(b - a, c - a)
    length = float(np.linalg.norm(normal))
    if length <= 0:
        return None
    ray = -normal / length
    size = float(np.ptp(corners.reshape(-1, 3), axis=0).max())
    start = np.asarray(point) + ray * 1e-6 * size
    e1, e2 = corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    h = np.cross(ray, e2)
    det = np.einsum("ij,ij->i", e1, h)
    ok = np.abs(det) > 1e-30
    inverse = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    s = start - corners[:, 0]
    u = inverse * np.einsum("ij,ij->i", s, h)
    q = np.cross(s, e1)
    v = inverse * (q @ ray)
    t = inverse * np.einsum("ij,ij->i", e2, q)
    hits = t[ok & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (t > 1e-5 * size)]
    if hits.size == 0:
        return None
    middle = start + ray * float(hits.min()) / 2
    return (float(middle[0]), float(middle[1]), float(middle[2]))
