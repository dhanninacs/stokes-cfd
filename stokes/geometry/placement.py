"""Which faces of a body are probably its openings and walls, from where they are (ADR-0022
addendum: set-up templates).

A set-up template asks for "the inlet" or "the hot wall"; this answers with faces and with the
reason in words, so the person sees why and changes it. It reads one part's triangles and nothing
else. Every rule is a plain statement about position:

* an **end** of a body is a flat face at its extreme along the way it faces;
* the **openings** of a pipe are its flat ends when the rest is curved, else the two ends of its
  longest direction;
* the **openings in the walls** of a room are flat faces that share a plane with a larger one;
* a **side** is a flat end that faces across gravity, and the **base** the one that faces down.

A rule that finds nothing says so and the template leaves the choice to the person.

Headless: numpy inside functions only.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from stokes.geometry.mesh import PartMesh

Vector = tuple[float, float, float]
FLAT = 0.9995
"""|sum of the area vectors| / area of a face that is flat."""
NEAR = 0.01
"""How far from the extreme still counts as at it, as a share of the body's largest extent."""
OPENING_SHARE = 0.5
"""A face no larger than this share of the largest in its plane is an opening in it."""


@dataclass(frozen=True)
class Face:
    """One face of a body: metres, square metres, and whether it is flat."""

    id: int
    centroid: Vector
    normal: Vector
    area: float
    width: float
    """The smaller of its two extents: what has to hold enough cells."""
    flat: bool
    end: str
    """``x_min`` ... ``z_max`` when it is at that end of the body, ``other`` for an end that is not
    along an axis, "" otherwise."""


@dataclass(frozen=True)
class Body:
    faces: tuple[Face, ...]
    size: Vector

    @property
    def box(self) -> bool:
        """Whether it is a plain box, which a block mesher fills exactly."""
        ends = {f.end for f in self.faces if f.end not in ("", "other")}
        return len(self.faces) == 6 and len(ends) == 6

    @property
    def curved(self) -> bool:
        return any(not f.flat for f in self.faces)


@dataclass(frozen=True)
class Found:
    """The faces a rule chose and why; no faces when it found none, and what to do."""

    faces: tuple[Face, ...]
    why: str


def read_body(mesh: PartMesh) -> Body:
    """The faces of a part, from its display triangles."""
    import numpy as np

    points, triangles, ids = [], [], []
    start = 0
    for solid in mesh.solids:
        p = np.asarray(solid.positions, dtype=np.float64).reshape(-1, 3)
        points.append(p)
        triangles.append(np.asarray(solid.indices, dtype=np.int64).reshape(-1, 3) + start)
        ids.append(np.asarray(solid.face_ids).reshape(-1))
        start += len(p)
    if not points:
        return Body((), (0.0, 0.0, 0.0))
    p, t, face_of = np.concatenate(points), np.concatenate(triangles), np.concatenate(ids)
    low, high = p.min(axis=0), p.max(axis=0)
    extent = float((high - low).max()) or 1.0
    a, b, c = p[t[:, 0]], p[t[:, 1]], p[t[:, 2]]
    vectors = 0.5 * np.cross(b - a, c - a)
    areas = np.linalg.norm(vectors, axis=1)
    middles = (a + b + c) / 3.0
    found = []
    for face in np.unique(face_of):
        chosen = face_of == face
        area = float(areas[chosen].sum())
        if area <= 0.0:
            continue
        total = vectors[chosen].sum(axis=0)
        length = float(np.linalg.norm(total))
        normal = total / length if length > 0 else total
        centroid = (middles[chosen] * areas[chosen, None]).sum(axis=0) / area
        corners = p[np.unique(t[chosen])]
        flat = length / area >= FLAT
        end = ""
        if flat and float((p @ normal).max()) - float(normal @ centroid) <= NEAR * extent:
            axis = int(np.argmax(np.abs(normal)))
            side = "max" if normal[axis] > 0 else "min"
            end = f"{'xyz'[axis]}_{side}" if abs(normal[axis]) > 0.999 else "other"
        found.append(
            Face(
                int(face),
                (float(centroid[0]), float(centroid[1]), float(centroid[2])),
                (float(normal[0]), float(normal[1]), float(normal[2])),
                area,
                _width(corners, normal),
                flat,
                end,
            )
        )
    size = high - low
    return Body(tuple(found), (float(size[0]), float(size[1]), float(size[2])))


def _width(corners: Any, normal: Any) -> float:  # Any: float arrays
    """The smallest extent of a face in its own plane, looked for every five degrees."""
    import numpy as np

    n = np.asarray(normal, dtype=np.float64)
    aside = np.eye(3)[int(np.argmin(np.abs(n)))]
    u = np.cross(n, aside)
    u /= np.linalg.norm(u) or 1.0
    v = np.cross(n, u)
    angles = np.radians(np.arange(0.0, 180.0, 5.0))
    ways = np.outer(np.cos(angles), u) + np.outer(np.sin(angles), v)
    return float(np.ptp(np.asarray(corners) @ ways.T, axis=0).min())


# ------------------------------------------------------------------------------------ in words

_END_WORDS = {"min": "low", "max": "high"}


def describe(face: Face) -> str:
    """Where a face is: "the low-x end, 25 mm²"."""
    if face.end in ("", "other"):
        where = "a flat end" if face.end else "a face"
    else:
        axis, side = face.end.split("_")
        where = f"the {_END_WORDS[side]}-{axis} end"
    return f"{where}, {_area_words(face.area)}"


def _area_words(area: float) -> str:
    return f"{area:.3g} m²" if area >= 0.01 else f"{area * 1e6:.3g} mm²"


# ------------------------------------------------------------------------------------ the rules


def openings(body: Body) -> tuple[list[Face], str]:
    """A pipe's or a manifold's open ends, the likely inlet first, and why these."""
    walled = in_walls(body)
    if walled:
        found, why = walled, "flat faces set in a larger wall"
    else:
        ends = [f for f in body.faces if f.end]
        if body.curved and len(ends) >= 2:
            found, why = ends, "the flat ends of the body"
        else:
            axis = max(range(3), key=lambda i: body.size[i])
            names = {f"{'xyz'[axis]}_min", f"{'xyz'[axis]}_max"}
            found = [f for f in ends if f.end in names]
            why = f"the two ends of its longest direction ({'xyz'[axis]})"
    largest = max((f.area for f in found), default=0.0)
    # Alike ends: the low one first. A manifold's inlet is usually its largest opening.
    found.sort(key=lambda f: (f.area < 0.99 * largest, not f.end.endswith("_min"), f.id))
    return found, why


def in_walls(body: Body) -> list[Face]:
    """The flat faces that share a plane with a larger one: grilles, vents, ports."""
    reach = NEAR * max(body.size) if body.faces else 0.0
    out = []
    for face in body.faces:
        if not face.end:
            continue
        same = [g for g in body.faces if g is not face and _coplanar(face, g, reach)]
        if any(face.area <= OPENING_SHARE * g.area for g in same):
            out.append(face)
    return out


def _coplanar(a: Face, b: Face, reach: float) -> bool:
    return (
        b.flat
        and _dot(a.normal, b.normal) > FLAT
        and abs(_dot(a.normal, a.centroid) - _dot(a.normal, b.centroid)) <= reach
    )


def _dot(a: Vector, b: Vector) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def find(rule: str, body: Body, up: Vector) -> Found:  # noqa: PLR0911 - an answer per rule
    """The faces of one rule of a template's table (``SETUPS``), and why."""
    if rule in ("inlet", "outlets"):
        found, why = openings(body)
        if len(found) < 2:
            return Found((), "no two open ends were found: pick the faces")
        chosen = found[:1] if rule == "inlet" else found[1:]
        return Found(tuple(chosen), _said(chosen, why))
    if rule in ("supply", "return"):
        vents = sorted(in_walls(body), key=lambda f: -_dot(f.centroid, up))
        if len(vents) < 2:
            return Found((), "no openings are drawn in the walls: pick the faces")
        chosen = vents[:1] if rule == "supply" else vents[1:]
        level = "the highest opening" if rule == "supply" else "the openings below it"
        return Found(tuple(chosen), _said(chosen, f"{level} in the walls"))
    if rule in ("side", "far_side"):
        sides = [f for f in body.faces if f.end and abs(_dot(f.normal, up)) < 0.05]
        pair = _facing(sides)
        if pair is None:
            return Found((), "no two flat sides face each other: pick the faces")
        chosen = [pair[0] if rule == "side" else pair[1]]
        return Found(tuple(chosen), _said(chosen, "one of the two largest facing sides"))
    if rule == "base":
        down = [f for f in body.faces if f.end and _dot(f.normal, up) < -FLAT]
        if not down:
            return Found((), "it has no flat underside: pick the faces")
        base = [max(down, key=lambda f: f.area)]
        return Found(tuple(base), _said(base, "its flat underside"))
    raise ValueError(f"unknown placement rule {rule!r}")


def _facing(sides: Sequence[Face]) -> tuple[Face, Face] | None:
    """The largest pair of sides that face opposite ways; the low end first."""
    pairs = [
        (a, b)
        for i, a in enumerate(sides)
        for b in sides[i + 1 :]
        if _dot(a.normal, b.normal) < -FLAT
    ]
    if not pairs:
        return None
    a, b = max(pairs, key=lambda p: p[0].area + p[1].area)
    return (a, b) if a.end.endswith("_min") or not b.end.endswith("_min") else (b, a)


def _said(faces: Sequence[Face], why: str) -> str:
    named = "; ".join(describe(f) for f in faces[:3])
    more = f" and {len(faces) - 3} more" if len(faces) > 3 else ""
    return f"{named}{more} ({why})"
