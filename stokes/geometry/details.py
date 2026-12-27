"""The small details of a body: what they are, how large and where (ADR-0073).

**Why.** A hole of 1 mm or a strip of 0.05 mm sets the size of the cells round it, and a mesh of a
CAD model as it was drawn can cost ten times what the flow needs. Every preparation tool works the
same way: find the details of one kind up to a size, look at them, leave out the ones that matter,
take the rest away. This is the finding: a pure function of what is known of each face and edge, so
that the API, the app and the operation that removes them (`operations/clean_up.py`) see the same.

==============  =================================================  ==========================
kind            what it is                                         its size
==============  =================================================  ==========================
holes           a round hole with its floor, cone and steps        the largest diameter
pockets         a recess in a flat face, an engraving              across its opening
bosses          a stud, a rib, raised lettering on a flat face     across its foot
fillets         a round between two faces, inside or outside       the radius
chamfers        a flat strip that cuts an edge off                 the width
short_edges     an edge                                            the length
narrow_faces    a strip or sliver                                  the width
small_faces     a face small in every direction                    across
spikes          a corner of a face                                 degrees between its edges
knife_edges     an edge of the body                                degrees of solid there
cracks          an inner edge                                      degrees of space there
voids           a closed hollow inside                             across
small_bodies    a solid by itself                                  across
==============  =================================================  ==========================

The first five can be taken away one by one, `voids` and `small_bodies` too; `short_edges`,
`narrow_faces` and `small_faces` are merged into what is round them. The three sharp ones are only
told: where a layer of cells ends, and nothing but another shape cures them.

Lengths in metres, angles in degrees. Import rule: standard library only.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

Vec = tuple[float, float, float]

FEATURES: tuple[str, ...] = ("holes", "pockets", "bosses", "fillets", "chamfers")
"""Kinds that are a group of faces, taken away by growing the faces round them."""
MERGED: tuple[str, ...] = ("short_edges", "narrow_faces", "small_faces")
"""Kinds merged into their neighbours."""
WHOLE: tuple[str, ...] = ("voids", "small_bodies")
SHARP: tuple[str, ...] = ("spikes", "knife_edges", "cracks")
"""Kinds measured in degrees, which no clean-up takes away."""
KINDS: tuple[str, ...] = (*FEATURES, *MERGED, *WHOLE, *SHARP)

SIZE_IS: dict[str, str] = {
    "holes": "the largest diameter",
    "pockets": "across its opening",
    "bosses": "across its foot",
    "fillets": "the radius",
    "chamfers": "the width",
    "short_edges": "the length",
    "narrow_faces": "the width",
    "small_faces": "across",
    "voids": "across",
    "small_bodies": "across",
    "spikes": "degrees between two edges of a face",
    "knife_edges": "degrees of solid between two faces",
    "cracks": "degrees of space between two faces",
}

SMOOTH = 3.0
"""Degrees: faces that turn by less at an edge go over into each other."""
FULL_TURN = 0.99 * 2.0 * math.pi
MOST_FACES = 200
"""A feature of more faces than this is a part of the body, not a detail of it."""
SHARP_BELOW = 20.0
"""Degrees: corners and edges sharper than this are listed."""


@dataclass(frozen=True)
class Face:
    """What is asked of a face, in metres."""

    id: int
    surface: str
    """plane, cylinder, cone, sphere, torus or other."""
    centre: Vec
    area: float
    perimeter: float
    low: Vec
    high: Vec
    normal: Vec | None = None
    """The outward unit normal of a flat face; of a round one, the way from its axis to its
    middle."""
    radius: float | None = None
    axis: Vec | None = None
    sweep: float = 0.0
    """Radians a round face goes round its axis."""
    hollow: bool = False
    """The solid is outside of a round face, as it is round a hole."""
    rims: tuple[tuple[int, ...], ...] = ()
    """The edges of each inner loop."""
    corners: tuple[tuple[float, Vec], ...] = ()
    """The sharp corners: degrees between two of its edges, and where."""
    body: int = 0

    @property
    def across(self) -> float:
        return math.dist(self.low, self.high)

    @property
    def width(self) -> float:
        """The shorter side of the rectangle with this area and perimeter."""
        half = 0.5 * self.perimeter
        return 0.5 * (half - math.sqrt(max(half * half - 4.0 * self.area, 0.0)))


@dataclass(frozen=True)
class Edge:
    id: int
    length: float
    centre: Vec
    faces: tuple[int, ...]
    angle: float | None = None
    """Degrees of solid between its two faces: 90 at a box's edge, 180 where they are one smooth
    face, 270 at an inner corner."""

    @property
    def smooth(self) -> bool:
        return self.angle is not None and abs(self.angle - 180.0) < SMOOTH


@dataclass(frozen=True)
class Detail:
    kind: str
    size: float
    at: Vec
    faces: tuple[int, ...] = ()
    edges: tuple[int, ...] = ()
    note: str = ""

    def to_json(self) -> dict[str, Any]:  # Any: JSON
        at = [round(x, 9) for x in self.at]
        out: dict[str, Any] = {"kind": self.kind, "size": round(self.size, 9), "at": at}
        out |= {"faces": list(self.faces), "edges": list(self.edges)}
        return out | ({"note": self.note} if self.note else {})


@dataclass
class Body:
    """Faces and edges of one shape, with who is beside whom."""

    faces: Sequence[Face]
    edges: Sequence[Edge]
    voids: Sequence[tuple[float, Vec, tuple[int, ...]]] = ()
    """Each closed hollow: its size across, its middle and its faces."""
    solids: Sequence[tuple[float, Vec, tuple[int, ...]]] = ()
    beside: dict[int, set[int]] = field(init=False)
    """Each face's neighbours."""
    joints: dict[int, list[Edge]] = field(init=False)
    """Each face's edges."""

    def __post_init__(self) -> None:
        self.beside, self.joints = defaultdict(set), defaultdict(list)
        for edge in self.edges:
            for one in edge.faces:
                self.joints[one].append(edge)
                self.beside[one] |= set(edge.faces) - {one}


def find(body: Body, sharp: float = SHARP_BELOW) -> list[Detail]:
    """Every detail of every kind, the smallest of a kind first.

    A face is part of one feature only: a hole's floor is no pocket, and a round between a stud and
    its foot goes with the stud.
    """
    faces = {face.id: face for face in body.faces}
    holes = _holes(body, faces)
    taken = {f for d in holes for f in d.faces}
    raised = [d for d in _on_flat_faces(body, faces) if not taken & set(d.faces)]
    taken |= {f for d in raised for f in d.faces}
    rounds = _fillets(body, faces, taken)
    taken |= {f for d in rounds for f in d.faces}
    found = [*holes, *raised, *rounds, *_chamfers(body, faces, taken), *_small(body, sharp)]
    found += [Detail("voids", size, at, own) for size, at, own in body.voids]
    if len(body.solids) > 1:
        largest = max(size for size, _at, _own in body.solids)
        found += [Detail("small_bodies", s, at, own) for s, at, own in body.solids if s < largest]
    order = {kind: i for i, kind in enumerate(KINDS)}
    return sorted(found, key=lambda d: (order[d.kind], d.size, d.at))


# ---------------------------------------------------------------- holes
def _holes(body: Body, faces: dict[int, Face]) -> list[Detail]:
    """Round holes: hollow cylinders and cones that go all the way round one axis, side by side,
    with every face that has only them beside it (a floor, a step, a drill's cone)."""
    groups: dict[tuple[Any, ...], list[Face]] = defaultdict(list)
    for face in body.faces:
        if face.hollow and face.surface in ("cylinder", "cone") and face.axis and face.sweep:
            groups[_line(face)].append(face)
    out = []
    for group in groups.values():
        walls = {f.id for f in group}
        # The step of a counterbore has nothing beside it but walls of the hole, and joins them
        for whole in _connected(_closed_over(walls, body), body):
            # Half a bore and its other half make one; a rounded inner corner never closes. Pieces
            # of different radius are other steps of the hole, so each radius is asked by itself.
            turns: dict[tuple[str, float], float] = defaultdict(float)
            for i in whole & walls:
                turns[(faces[i].surface, round(faces[i].radius or 0.0, 9))] += faces[i].sweep
            ends = _ends(whole, body)
            if max(turns.values(), default=0.0) < FULL_TURN or not ends:  # a hollow opens nowhere
                continue
            radius = max(_reach(faces[i]) for i in whole & walls)
            note = "blind" if ends < 2 else "through"
            out.append(Detail("holes", 2.0 * radius, _middle(whole, faces), _ids(whole), (), note))
    return out


def _line(face: Face) -> tuple[Any, ...]:
    """What two faces on one axis have in common: its direction either way, and where it passes."""
    axis = face.axis or (0.0, 0.0, 1.0)
    if (axis[0], axis[1], axis[2]) < (0.0, 0.0, 0.0):
        axis = (-axis[0], -axis[1], -axis[2])
    along = sum(a * c for a, c in zip(axis, _on_axis(face), strict=True))
    foot = [c - along * a for a, c in zip(axis, _on_axis(face), strict=True)]
    return (*(round(a, 4) + 0.0 for a in axis), *(round(x, 6) + 0.0 for x in foot))


def _on_axis(face: Face) -> Vec:
    """A point of a round face's axis: the middle of its box, which half a bore has beside it."""
    if face.sweep >= FULL_TURN or face.radius is None or face.axis is None:
        return face.centre if face.sweep >= FULL_TURN else _box_middle(face)
    # The centre of area of a part of a cylinder is off the axis by r sin(s/2) / (s/2)
    half = 0.5 * face.sweep
    off = face.radius * math.sin(half) / half
    away = face.normal or (0.0, 0.0, 0.0)
    return (
        face.centre[0] - off * away[0],
        face.centre[1] - off * away[1],
        face.centre[2] - off * away[2],
    )


def _box_middle(face: Face) -> Vec:
    low, high = face.low, face.high
    return (0.5 * (low[0] + high[0]), 0.5 * (low[1] + high[1]), 0.5 * (low[2] + high[2]))


def _reach(face: Face) -> float:
    """The largest radius of a round face. A cone's is half its box across the axis."""
    if face.surface == "cylinder" and face.radius:
        return face.radius
    axis = face.axis or (0.0, 0.0, 1.0)
    spans = [h - low for low, h in zip(face.low, face.high, strict=True)]
    across = [s for a, s in zip(axis, spans, strict=True) if abs(a) < 0.9]
    return 0.5 * max(across or spans)


def _connected(ids: set[int], body: Body) -> list[set[int]]:
    left, out = set(ids), []
    while left:
        todo, one = [left.pop()], set()
        while todo:
            face = todo.pop()
            one.add(face)
            near = body.beside[face] & left
            left -= near
            todo += near
        out.append(one)
    return out


def _closed_over(ids: set[int], body: Body) -> set[int]:
    """These faces and every one beside them that has no neighbour but them."""
    grown = True
    while grown:
        grown = False
        for near in set().union(*(body.beside[i] for i in ids)) - ids:
            if body.beside[near] <= ids:
                ids = ids | {near}
                grown = True
    return ids


def _ends(ids: set[int], body: Body) -> int:
    """How many of the body's other faces a group opens into."""
    return len(set().union(*(body.beside[i] for i in ids)) - ids)


# ---------------------------------------------------------------- on flat faces
def _on_flat_faces(body: Body, faces: dict[int, Face]) -> list[Detail]:
    """Studs and pockets: what an inner loop of a flat face leads to, and nothing else does."""
    out: list[Detail] = []
    seen: set[int] = set()
    for base in body.faces:
        if base.normal is None or base.surface != "plane":
            continue
        for rim in base.rims:
            inside = {f for e in body.joints[base.id] if e.id in rim for f in e.faces} - {base.id}
            group = _behind(inside, base.id, body)
            if not group or group & seen:
                continue
            seen |= group
            middle = _middle(group, faces)
            height = sum(
                n * (m - c) for n, m, c in zip(base.normal, middle, base.centre, strict=True)
            )
            size = _across([e for e in body.joints[base.id] if e.id in rim])
            kind = "bosses" if height > 0.0 else "pockets"
            out.append(Detail(kind, size, middle, _ids(group)))
    return out


def _behind(start: set[int], base: int, body: Body) -> set[int]:
    """The faces reached from ``start`` without crossing ``base``, or none when that is a large part
    of the body or leads round to ``base`` by another way (its outer edge)."""
    if not start:
        return set()
    group, todo = set(start), list(start)
    while todo:
        for near in body.beside[todo.pop()] - group - {base}:
            group.add(near)
            todo.append(near)
            if len(group) > MOST_FACES:
                return set()
    return group if 2 * len(group) < len(body.faces) else set()


def _across(edges: list[Edge]) -> float:
    """The width of a loop: a round one's diameter."""
    if not edges:
        return 0.0
    length = sum(e.length for e in edges)
    far = max((math.dist(a.centre, b.centre) for a in edges for b in edges), default=0.0)
    return max(far, length / math.pi if len(edges) < 3 else 0.0)


# ---------------------------------------------------------------- rounds and chamfers
def _fillets(body: Body, faces: dict[int, Face], taken: set[int]) -> list[Detail]:
    """Round faces that go over smoothly into two others, and the balls where three of them meet."""
    found: set[int] = set()
    for face in body.faces:
        if face.id in taken or face.radius is None or face.sweep >= 0.999 * math.pi:
            continue
        long = [e for e in body.joints[face.id] if e.smooth]
        if face.surface in ("cylinder", "torus") and len(long) >= 2:
            # Smooth at its ends only is a bend of a pipe, not a round
            if sum(e.length for e in long) >= 0.5 * face.perimeter:
                found.add(face.id)
        elif face.surface == "sphere" and len(long) >= 3:
            found.add(face.id)
    out = []
    for group in _connected(found, body):
        by_radius: dict[float, set[int]] = defaultdict(set)
        for i in group:
            by_radius[round(faces[i].radius or 0.0, 7)].add(i)
        for radius, own in by_radius.items():
            note = "inside" if any(faces[i].hollow for i in own) else "outside"
            out.append(Detail("fillets", radius, _middle(own, faces), _ids(own), (), note))
    return out


def _chamfers(body: Body, faces: dict[int, Face], taken: set[int]) -> list[Detail]:
    """Flat strips and narrow cones that cut an edge off: long beside their width, with a slant to
    the face on either long side."""
    out = []
    for face in body.faces:
        if face.id in taken or face.surface not in ("plane", "cone") or face.hollow:
            continue
        width = face.width
        sides = sorted(
            (e for e in body.joints[face.id] if e.angle is not None), key=lambda e: -e.length
        )
        if len(sides) < 2 or sides[1].length < 3.0 * width:
            continue
        slants = [abs(180.0 - (e.angle or 0.0)) for e in sides[:2]]
        convex = [(e.angle or 0.0) < 180.0 for e in sides[:2]]
        others = {f for e in sides[:2] for f in e.faces} - {face.id}
        big = len(others) == 2 and all(faces[i].area > 2.0 * face.area for i in others)
        if big and convex[0] == convex[1] and all(15.0 <= s <= 75.0 for s in slants):
            out.append(Detail("chamfers", width, face.centre, (face.id,)))
    return out


# ---------------------------------------------------------------- small and sharp
def _small(body: Body, sharp: float) -> Iterable[Detail]:
    for edge in body.edges:
        if edge.length > 0.0:
            yield Detail("short_edges", edge.length, edge.centre, edge.faces, (edge.id,))
        if edge.angle is not None and edge.angle < sharp:
            yield Detail("knife_edges", edge.angle, edge.centre, edge.faces, (edge.id,))
        if edge.angle is not None and 360.0 - edge.angle < sharp:
            yield Detail("cracks", 360.0 - edge.angle, edge.centre, edge.faces, (edge.id,))
    for face in body.faces:
        yield Detail("small_faces", face.across, face.centre, (face.id,))
        if face.width < 0.1 * face.across:
            yield Detail("narrow_faces", face.width, face.centre, (face.id,))
        for angle, at in face.corners:
            if angle < sharp:
                yield Detail("spikes", angle, at, (face.id,))


def _middle(ids: Iterable[int], faces: dict[int, Face]) -> Vec:
    own = [faces[i] for i in ids]
    low = [min(f.low[k] for f in own) for k in range(3)]
    high = [max(f.high[k] for f in own) for k in range(3)]
    return (0.5 * (low[0] + high[0]), 0.5 * (low[1] + high[1]), 0.5 * (low[2] + high[2]))


def _ids(ids: Iterable[int]) -> tuple[int, ...]:
    return tuple(sorted(ids))


# ---------------------------------------------------------------- choosing
def chosen(
    details: Iterable[Detail], limits: dict[str, float], keep: Iterable[int] = ()
) -> list[Detail]:
    """The details of each kind in ``limits`` up to its size, without those that hold a face to be
    kept."""
    held = set(keep)
    return [
        d
        for d in details
        if d.size <= limits.get(d.kind, -1.0) * (1.0 + 1e-6) and not held & set(d.faces)
    ]
