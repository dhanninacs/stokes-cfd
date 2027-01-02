"""An Ansys Fluent mesh file (``.msh``) read into arrays, and those arrays as an OpenFOAM mesh.

Written from the format's published description (ANSYS Fluent User's Guide, "Case and Data File
Formats"); no other program's code is here. ASCII and binary files are read, in 3D, with cells of
any shape. The HDF5 form (``.msh.h5``), 2D meshes and meshes with hanging nodes are refused by
name.

The input is untrusted: every size a section claims is checked against what follows it, and every
index against the mesh, before it is used. Whole blocks are read at once; no list of numbers passes
through Python one by one.

Headless; numpy only.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.errors import StokesError

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

    F64 = npt.NDArray[np.float64]
    I64 = npt.NDArray[np.int64]

#: The largest file read. The arrays of a mesh are about as large as its file.
MAX_BYTES = 4 * 1024**3
#: The face type of a zone inside the mesh.
INTERIOR = 2
#: How many entries are written by one formatting call.
_FORMS = 20_000
_HANGING = (58, 59, 61)
_TYPE_NAMES = {
    2: "interior",
    3: "wall",
    4: "pressure-inlet",
    5: "pressure-outlet",
    7: "symmetry",
    8: "shadow",
    9: "pressure-far-field",
    10: "velocity-inlet",
    12: "periodic",
    20: "mass-flow-inlet",
    24: "interface",
    36: "outflow",
    37: "axis",
}
#: Zones that keep two cells of one flow apart.
_SOLID_FACES = ("wall", "shadow")
_SECTION = re.compile(rb"\s*\(\s*(\d+)")
_HEAD = re.compile(rb"\s*\(([^()]*)\)\s*")
_ZONE = re.compile(rb'\s*\(\s*(\d+)\s+([\w-]+)\s+"?([^\s()"]+)"?[^()]*\)')


class VolumeFileError(StokesError):
    """The file holds no volume mesh Stokes can read."""

    code = "mesh.volume_file"


class FluentFileError(VolumeFileError):
    """The file is not a Fluent mesh Stokes can read."""

    code = "mesh.fluent_file"


@dataclass(frozen=True)
class Zone:
    """One named set of the file's faces or cells."""

    id: int
    name: str
    type: str
    """As the file's zone list has it: ``wall``, ``velocity-inlet``, ``fluid``, ``solid``."""
    members: I64
    """Zero-based faces, or cells."""


@dataclass
class FluentMesh:
    """A mesh as the file has it: zero-based, the owner on the side a face's normal leaves."""

    points: F64
    nodes: I64
    """Every face's points, one face after another."""
    offsets: I64
    """Where each face starts in ``nodes``; one more than there are faces."""
    owner: I64
    neighbour: I64
    """-1 on the outside."""
    cells: int
    faces: list[Zone] = field(default_factory=list)
    domains: list[Zone] = field(default_factory=list)


@dataclass(frozen=True)
class _Nodes:
    first: int
    last: int
    points: F64


@dataclass(frozen=True)
class _Faces:
    zone: int
    first: int
    last: int
    type: int
    nodes: I64
    counts: I64
    sides: I64
    """(n, 2): c0 and c1, one-based, 0 for none."""


def read(path: Path) -> FluentMesh:
    """The mesh of ``path``, or `FluentFileError` saying what is wrong with it."""
    data = _bytes(path)
    nodes: list[_Nodes] = []
    faces: list[_Faces] = []
    cells: list[tuple[int, int, int, int]] = []
    names: dict[int, tuple[str, str]] = {}
    for number, start, end in _sections(data):
        kind = number % 1000
        if number == 2:
            if data[start:end].split()[:1] != [b"3"]:
                raise FluentFileError("the mesh is two-dimensional; Stokes reads 3D meshes")
        elif kind in _HANGING:
            raise FluentFileError("the mesh has hanging nodes; save it as a conformal mesh")
        elif kind in (10, 12, 13):
            block = _block(data, number, start, end)
            if kind == 10:
                nodes.extend(_block_nodes(data, number, *block))
            elif kind == 13:
                faces.extend(_block_faces(data, number, *block))
            elif block[0][0]:
                zone, first, last, active = (*block[0], 0, 0, 0, 0)[:4]
                cells.append((zone, first, last, active))
        elif number in (39, 45) and (found := _ZONE.match(data, start, end)):
            names[int(found[1])] = (found[2].decode(), found[3].decode("ascii", "replace"))
    return _assemble(nodes, faces, cells, names)


def _bytes(path: Path) -> bytes:
    if path.name.lower().endswith((".h5", ".hdf5", ".gz")):
        raise FluentFileError(
            "this is a compressed Fluent file; in Fluent, write the mesh as a legacy .msh file"
        )
    if path.stat().st_size > MAX_BYTES:
        raise FluentFileError(f"the file is larger than {MAX_BYTES // 1024**3} GiB")
    return path.read_bytes()


def _sections(data: bytes) -> Iterator[tuple[int, int, int]]:
    """Each top-level section: its number, and where what follows the number starts and ends."""
    at, seen = 0, False
    while (match := _SECTION.match(data, at)) is not None:
        number, start = int(match[1]), match.end()
        if number >= 2000:
            tail = b"End of Binary Section"
            close = data.find(tail, start)
            # A binary body can hold any bytes, the closing words of another number included
            while close >= 0 and not re.match(
                rb"\s*%d\s*\)" % number, data[close + 21 : close + 40]
            ):
                close = data.find(tail, close + 1)
            if close < 0:
                raise FluentFileError(f"the binary section {number} has no end")
            end = close
            at = data.index(b")", close) + 1
        else:
            end = _closing(data, start)
            at = end + 1
        seen = True
        yield number, start, end
    if not seen or data[at:].strip():
        raise FluentFileError(f"not a Fluent mesh file: nothing readable at byte {at}")


def _closing(data: bytes, start: int) -> int:
    """Where the bracket that opened before ``start`` closes; text in quotes does not count."""
    depth, at = 1, start
    token = re.compile(rb'[()"]')
    while (match := token.search(data, at)) is not None:
        at = match.end()
        if match[0] == b'"':
            at = data.find(b'"', at) + 1
            if not at:
                break
        elif match[0] == b"(":
            depth += 1
        else:
            depth -= 1
            if not depth:
                return match.start()
    raise FluentFileError("a section of the file is not closed")


def _block(data: bytes, number: int, start: int, end: int) -> tuple[list[int], int, int]:
    """A section's head in numbers, and where its body starts and ends (equal without one)."""
    head = _HEAD.match(data, start, end)
    if head is None:
        raise FluentFileError(f"section {number} has no heading")
    try:
        values = [int(word, 16) for word in head[1].split()]
    except ValueError as exc:
        raise FluentFileError(f"section {number} has a heading that is not numbers") from exc
    opened = data.find(b"(", head.end(1) + 1, min(end, head.end() + 8))
    if opened < 0:
        return values, end, end
    return values, opened + 1, data.rindex(b")", opened, end)


def _count(first: int, last: int, room: int) -> int:
    if first < 1 or last < first or last - first >= room:
        raise FluentFileError("a section claims more than the file holds")
    return last - first + 1


def _block_nodes(data: bytes, number: int, head: list[int], start: int, end: int) -> list[_Nodes]:
    """The points of one section 10; none for the section that only declares them."""
    import numpy as np

    if len(head) < 3 or head[0] == 0 or start == end:
        return []
    if len(head) > 4 and head[4] != 3:
        raise FluentFileError("the mesh is two-dimensional; Stokes reads 3D meshes")
    count = _count(head[1], head[2], end - start)
    if number >= 2000:
        kind = np.dtype("<f8" if number >= 3000 else "<f4")
        if end - start < 3 * count * kind.itemsize:
            raise FluentFileError("a section claims more points than the file holds")
        values = np.frombuffer(data, dtype=kind, count=3 * count, offset=start)
    else:
        values = np.array(data[start:end].split(), dtype=np.float64)
        if values.size != 3 * count:
            raise FluentFileError("a section's points are not the number it claims")
    points = values.astype(np.float64).reshape(-1, 3)
    if not np.isfinite(points).all():
        raise FluentFileError("the mesh has a point that is not a number")
    return [_Nodes(head[1] - 1, head[2], points)]


def _block_faces(data: bytes, number: int, head: list[int], start: int, end: int) -> list[_Faces]:
    import numpy as np

    if len(head) < 4 or head[0] == 0 or start == end:
        return []
    zone, first, last, kind = head[:4]
    shape = head[4] if len(head) > 4 else 0
    if kind == 31:
        raise FluentFileError("the mesh has hanging nodes; save it as a conformal mesh")
    count = _count(first, last, end - start)
    if number >= 2000:
        size = (end - start) // 4
        values = np.frombuffer(data, dtype="<i4", count=size, offset=start).astype(np.int64)
    else:
        try:
            values = np.array([int(word, 16) for word in data[start:end].split()], dtype=np.int64)
        except (ValueError, OverflowError) as exc:
            raise FluentFileError("a face is not written in numbers") from exc
    if shape in (0, 5):
        at = _starts(values, count)
        counts = values[at]
        keep = np.ones(int(at[-1] + counts[-1] + 3), dtype=bool)
        keep[at] = False
        rows = values[: keep.size][keep]
    elif shape in (3, 4):
        if values.size < count * (shape + 2):
            raise FluentFileError("a section claims more faces than the file holds")
        counts = np.full(count, shape, dtype=np.int64)
        rows = values[: count * (shape + 2)]
    else:
        raise FluentFileError("the mesh is two-dimensional; Stokes reads 3D meshes")
    ends = np.cumsum(counts + 2)
    cell = np.zeros(rows.size, dtype=bool)
    cell[ends - 1] = cell[ends - 2] = True
    return [_Faces(zone, first, last, kind, rows[~cell], counts, rows[cell].reshape(-1, 2))]


def _starts(values: I64, count: int) -> I64:
    """Where each face of a mixed section starts: every one says how many points it has."""
    import numpy as np

    at, starts, numbers, size = 0, [], values.tolist(), values.size
    for _ in range(count):
        if at >= size or not 3 <= numbers[at] <= 1000:
            raise FluentFileError("a face has fewer than three points, or the file ends early")
        starts.append(at)
        at += numbers[at] + 3
    if at > size:
        raise FluentFileError("a section claims more faces than the file holds")
    return np.array(starts, dtype=np.int64)


def _assemble(
    nodes: list[_Nodes],
    faces: list[_Faces],
    cells: list[tuple[int, int, int, int]],
    names: dict[int, tuple[str, str]],
) -> FluentMesh:
    import numpy as np

    if not nodes or not faces:
        raise FluentFileError("the file has no volume mesh in it")
    nodes.sort(key=lambda block: block.first)
    faces.sort(key=lambda block: block.first)
    at = 0
    for points in nodes:
        if points.first != at:
            raise FluentFileError("the points are not numbered one after another")
        at = points.last
    at = 0
    for block in faces:
        if block.first - 1 != at:
            raise FluentFileError("the faces are not numbered one after another")
        at = block.last
    every = np.concatenate([block.points for block in nodes])
    held = np.concatenate([block.nodes for block in faces]) - 1
    offsets = np.concatenate([[0], np.cumsum(np.concatenate([b.counts for b in faces]))])
    sides = np.concatenate([block.sides for block in faces]) - 1
    total = int(sides.max()) + 1
    if held.min() < 0 or held.max() >= len(every) or sides.min() < -1 or total < 1:
        raise FluentFileError("a face names a point or a cell that is not in the mesh")
    if (sides.max(axis=1) < 0).any():
        raise FluentFileError("a face belongs to no cell; this looks like a surface mesh")
    if np.unique(sides[sides >= 0]).size != total:
        raise FluentFileError("a cell of the mesh has no faces")
    held, sides = _outwards(held, offsets, sides)
    mesh = FluentMesh(every, held, offsets, sides[:, 0], sides[:, 1], total)
    for block in faces:
        kind, name = names.get(block.zone, ("", ""))
        kind = kind or _TYPE_NAMES.get(block.type, "wall")
        members = np.arange(block.first - 1, block.last)
        mesh.faces.append(Zone(block.zone, name or f"{kind}_{block.zone}", kind, members))
    for zone, first, last, active in cells:
        if not active or last < first:
            continue
        if first < 1 or last > total:
            raise FluentFileError("a cell zone names cells that are not in the mesh")
        kind, name = names.get(zone, ("fluid", ""))
        mesh.domains.append(Zone(zone, name or f"{kind}_{zone}", kind, np.arange(first - 1, last)))
    return mesh


def _outwards(nodes: I64, offsets: I64, sides: I64) -> tuple[I64, I64]:
    """Faces turned so the normal leaves the owner, which is the lower-numbered cell.

    The file's thumb points to c0 (measured on other programs' files), so as it stands a face's
    normal leaves c1. A face is turned round by keeping its first point and reversing the rest.
    """
    import numpy as np

    first, second = sides[:, 0], sides[:, 1]
    turn = (second < 0) | ((first >= 0) & (first < second))
    counts = np.diff(offsets)
    rank = np.arange(nodes.size) - np.repeat(offsets[:-1], counts)
    size = np.repeat(counts, counts)
    back = np.where(rank == 0, 0, size - rank)
    source = np.repeat(offsets[:-1], counts) + np.where(np.repeat(turn, counts), back, rank)
    owner = np.where(turn, first, second)
    other = np.where(turn, second, first)
    return nodes[source], np.stack([owner, other], axis=1)


# ------------------------------------------------------------------------------------- bodies


@dataclass(frozen=True)
class BodyFace:
    """One zone's faces on one body: what the part has as a face."""

    name: str
    type: str
    other: int
    """The body on the far side, or -1 on the outside of the mesh."""
    faces: I64


@dataclass(frozen=True)
class Body:
    """One domain of the mesh, with the faces round it."""

    name: str
    kind: str
    """``fluid`` or ``solid``."""
    cells: I64
    faces: list[BodyFace]

    def facts(self) -> dict[str, Any]:  # Any: JSON
        """What a part keeps of it, so that a set-up can be made without the file."""
        return {
            "name": self.name,
            "kind": self.kind,
            "cells": int(self.cells.size),
            "faces": [{"name": f.name, "type": f.type, "other": f.other} for f in self.faces],
        }


@dataclass(frozen=True)
class Bodies:
    """The mesh made ready for OpenFOAM, and its bodies in the file's order."""

    mesh: FluentMesh
    bodies: list[Body]
    notes: tuple[str, ...]


def bodies(mesh: FluentMesh) -> Bodies:
    """The mesh's domains as bodies.

    A wall Fluent keeps as two zones on the same points (a wall and its shadow) is one wall inside
    the mesh again; a wall inside one flow becomes two faces, one for each side; and fluid domains
    with nothing between them are one body, since they are one flow.
    """
    import numpy as np

    of, domains = _domains(mesh)
    mesh = _split_plates(_join_shadows(mesh, of), of)
    of, domains, notes = _one_flow(mesh, of, domains)
    zone = np.full(mesh.owner.size, -1, dtype=np.int64)
    for index, held in enumerate(mesh.faces):
        zone[held.members] = index
    mine = of[mesh.owner]
    theirs = np.where(mesh.neighbour >= 0, of[mesh.neighbour], -1)
    out: list[Body] = []
    for index, (name, kind) in enumerate(domains):
        faces: list[BodyFace] = []
        here = np.flatnonzero((mine != theirs) & ((mine == index) | (theirs == index)))
        far = np.where(mine[here] == index, theirs[here], mine[here])
        keys = np.stack([zone[here], far], axis=1)
        for number, other in np.unique(keys, axis=0).tolist():
            held = mesh.faces[number]
            rows = here[(keys[:, 0] == number) & (keys[:, 1] == other)]
            faces.append(BodyFace(held.name, held.type, other, rows))
        out.append(Body(name, kind, np.flatnonzero(of == index), faces))
    return Bodies(mesh, out, notes)


def surface(ready: Bodies, body: Body) -> tuple[F64, I64, I64]:
    """The body's skin: points, triangles turned outwards, and the body face of each triangle."""
    import numpy as np

    mesh = ready.mesh
    rows = np.concatenate([f.faces for f in body.faces])
    ids = np.repeat(np.arange(len(body.faces)), [f.faces.size for f in body.faces])
    inside = np.zeros(mesh.cells, dtype=bool)
    inside[body.cells] = True
    counts = np.diff(mesh.offsets)[rows]
    fans = counts - 2
    within = np.arange(fans.sum()) - np.repeat(np.cumsum(fans) - fans, fans)
    start = np.repeat(mesh.offsets[:-1][rows], fans)
    first, second, third = (mesh.nodes[start + k] for k in (0, within + 1, within + 2))
    back = np.repeat(~inside[mesh.owner[rows]], fans)
    corners = np.stack([first, np.where(back, third, second), np.where(back, second, third)], 1)
    used, compact = np.unique(corners, return_inverse=True)
    return mesh.points[used], compact.reshape(-1, 3), np.repeat(ids, fans)


def _domains(mesh: FluentMesh) -> tuple[I64, list[tuple[str, str]]]:
    """The domain of every cell, and each domain's name and kind."""
    import numpy as np

    of = np.full(mesh.cells, -1, dtype=np.int64)
    named = []
    for index, zone in enumerate(mesh.domains):
        of[zone.members] = index
        named.append((zone.name, "solid" if zone.type == "solid" else "fluid"))
    if (of < 0).any():
        of[of < 0] = len(named)
        named.append(("fluid", "fluid"))
    return of, named


def _join_shadows(mesh: FluentMesh, of: I64) -> FluentMesh:
    """Outside faces of two domains on the same points become one face between them."""
    import numpy as np

    outer = np.flatnonzero(mesh.neighbour < 0)
    counts = np.diff(mesh.offsets)
    first, second = [], []
    for size in np.unique(counts[outer]).tolist():
        rows = outer[counts[outer] == size]
        corners = np.sort(mesh.nodes[mesh.offsets[rows][:, None] + np.arange(size)], axis=1)
        order = np.lexsort(corners.T[::-1])
        same = (corners[order][1:] == corners[order][:-1]).all(axis=1)
        first.append(rows[order[:-1][same]])
        second.append(rows[order[1:][same]])
    one, two = np.concatenate(first), np.concatenate(second)
    apart = of[mesh.owner[one]] != of[mesh.owner[two]]
    one, two = one[apart], two[apart]
    if not one.size:
        return mesh
    keep, drop = np.minimum(one, two), np.maximum(one, two)
    a, b = mesh.owner[keep], mesh.owner[drop]
    owner, neighbour = mesh.owner.copy(), mesh.neighbour.copy()
    owner[keep], neighbour[keep] = np.minimum(a, b), np.maximum(a, b)
    turn = np.zeros(owner.size, dtype=bool)
    turn[keep] = a > b
    held = np.ones(owner.size, dtype=bool)
    held[drop] = False
    return _taken(mesh, np.flatnonzero(held), turn, owner, neighbour)


def _split_plates(mesh: FluentMesh, of: I64) -> FluentMesh:
    """A wall between two cells of one domain becomes an outside face of each."""
    import numpy as np

    solid = np.zeros(mesh.owner.size, dtype=bool)
    for zone in mesh.faces:
        if zone.type in _SOLID_FACES:
            solid[zone.members] = True
    inner = mesh.neighbour >= 0
    plate = np.flatnonzero(solid & inner & (of[mesh.owner] == of[mesh.neighbour]))
    if not plate.size:
        return mesh
    rows = np.concatenate([np.arange(mesh.owner.size), plate])
    owner = np.concatenate([mesh.owner, mesh.neighbour[plate]])
    neighbour = mesh.neighbour.copy()
    neighbour[plate] = -1
    neighbour = np.concatenate([neighbour, np.full(plate.size, -1)])
    turn = np.zeros(rows.size, dtype=bool)
    turn[mesh.owner.size :] = True
    grown = _taken(mesh, rows, turn, owner, neighbour, whole=True)
    where = np.full(mesh.owner.size, -1, dtype=np.int64)
    where[plate] = np.arange(mesh.owner.size, rows.size)
    grown.faces = [
        replace(z, members=np.concatenate([z.members, where[z.members][where[z.members] >= 0]]))
        for z in mesh.faces
    ]
    return grown


def _taken(
    mesh: FluentMesh,
    rows: I64,
    turn: npt.NDArray[np.bool_],
    owner: I64,
    neighbour: I64,
    *,
    whole: bool = False,
) -> FluentMesh:
    """The mesh with only the faces ``rows``, some turned round. ``turn``, ``owner`` and
    ``neighbour`` are by old face, or with ``whole`` by new one."""
    import numpy as np

    if not whole:
        turn, owner, neighbour = turn[rows], owner[rows], neighbour[rows]
    counts = np.diff(mesh.offsets)[rows]
    offsets = np.concatenate([[0], np.cumsum(counts)])
    rank = np.arange(offsets[-1]) - np.repeat(offsets[:-1], counts)
    back = np.where(rank == 0, 0, np.repeat(counts, counts) - rank)
    source = np.repeat(mesh.offsets[:-1][rows], counts)
    source = source + np.where(np.repeat(turn, counts), back, rank)
    where = np.full(mesh.owner.size, -1, dtype=np.int64)
    where[rows[: mesh.owner.size]] = np.arange(min(rows.size, mesh.owner.size))
    zones = []
    for zone in mesh.faces:
        members = where[zone.members]
        zones.append(replace(zone, members=members[members >= 0]))
    return FluentMesh(
        mesh.points, mesh.nodes[source], offsets, owner, neighbour, mesh.cells, zones, mesh.domains
    )


def _one_flow(
    mesh: FluentMesh, of: I64, domains: list[tuple[str, str]]
) -> tuple[I64, list[tuple[str, str]], tuple[str, ...]]:
    """Fluid domains that open into each other become one, under the first one's name."""
    import numpy as np

    solid = np.zeros(mesh.owner.size, dtype=bool)
    for zone in mesh.faces:
        if zone.type in _SOLID_FACES:
            solid[zone.members] = True
    open_ = np.flatnonzero((mesh.neighbour >= 0) & ~solid)
    pairs = np.unique(np.stack([of[mesh.owner[open_]], of[mesh.neighbour[open_]]], 1), axis=0)
    into = list(range(len(domains)))

    def top(index: int) -> int:
        while into[index] != index:
            index = into[index]
        return index

    for a, b in pairs.tolist():
        if domains[a][1] == domains[b][1] == "fluid" and top(a) != top(b):
            low, high = sorted((top(a), top(b)))
            into[high] = low
    kept = [i for i in range(len(domains)) if top(i) == i]
    if len(kept) == len(domains):
        return of, domains, ()
    joined = [domains[i][0] for i in range(len(domains)) if top(i) != i]
    number = np.array([kept.index(top(i)) for i in range(len(domains))])
    note = f"{', '.join(joined)}: part of the flow it opens into, and not a body of its own"
    return number[of], [domains[i] for i in kept], (note,)


# ---------------------------------------------------------------------------------- OpenFOAM


@dataclass(frozen=True)
class Patch:
    """One patch of the mesh as OpenFOAM is to have it."""

    name: str
    type: str
    faces: I64


def foam_files(
    mesh: FluentMesh,
    patches: list[Patch],
    scale: float = 1.0,
    zones: list[tuple[str, I64]] | None = None,
) -> dict[str, str]:
    """``constant/polyMesh`` as text (what the rest of Stokes reads), by path within the case.

    Every outside face must be in exactly one patch. Inner faces are ordered as OpenFOAM wants
    them (by owner, then by neighbour). ``zones`` names sets of cells.
    """
    import numpy as np

    inner = np.flatnonzero(mesh.neighbour >= 0)
    inner = inner[np.lexsort((mesh.neighbour[inner], mesh.owner[inner]))]
    outer = np.concatenate([p.faces for p in patches]) if patches else inner[:0]
    if not np.array_equal(np.sort(outer), np.flatnonzero(mesh.neighbour < 0)):
        raise FluentFileError("every outside face must be in exactly one boundary")
    order = np.concatenate([inner, outer])
    counts = np.diff(mesh.offsets)[order]
    starts = np.concatenate([[0], np.cumsum(counts)])
    within = np.arange(starts[-1]) - np.repeat(starts[:-1], counts)
    nodes = mesh.nodes[np.repeat(mesh.offsets[:-1][order], counts) + within]

    entries, at = [], inner.size
    for patch in patches:
        entries.append(
            f"    {patch.name}\n    {{\n        type {patch.type};\n"
            f"        nFaces {patch.faces.size};\n        startFace {at};\n    }}\n"
        )
        at += patch.faces.size
    folder = "constant/polyMesh"
    corners = (mesh.points * scale).ravel()
    corner = "(%.12g %.12g %.12g)\n"
    files = {
        "points": _text("vectorField", "points", [corner] * len(mesh.points), corners),
        "faces": _text("faceList", "faces", _face_forms(counts), nodes),
        "owner": _text("labelList", "owner", ["%d\n"] * order.size, mesh.owner[order]),
        "neighbour": _text("labelList", "neighbour", ["%d\n"] * inner.size, mesh.neighbour[inner]),
        "boundary": _head("polyBoundaryMesh", "boundary")
        + f"{len(patches)}\n(\n{''.join(entries)})\n",
    }
    if zones:
        body = "".join(
            f"{name}\n{{\n    type cellZone;\n    cellLabels List<label> "
            f"{cells.size}\n(\n" + _filled(["%d\n"] * cells.size, cells) + ");\n}\n"
            for name, cells in zones
        )
        files["cellZones"] = _head("cellZoneList", "cellZones") + f"{len(zones)}\n(\n{body})\n"
    return {f"{folder}/{name}": text for name, text in files.items()}


def _head(kind: str, name: str) -> str:
    return (
        f"FoamFile\n{{\n    version 2.0;\n    format ascii;\n    class {kind};\n"
        f'    location "constant/polyMesh";\n    object {name};\n}}\n\n'
    )


def _face_forms(counts: I64) -> list[str]:
    """The text of each face with places for its points: ``4(%d %d %d %d)``."""
    forms = {n: f"{n}({' '.join(['%d'] * n)})\n" for n in set(counts.tolist())}
    return [forms[n] for n in counts.tolist()]


def _filled(forms: list[str], values: I64 | F64) -> str:
    """The forms with the numbers put in, a block at a time (one call of ``%`` for thousands)."""
    out, at, numbers = [], 0, values.tolist()
    for begin in range(0, len(forms), _FORMS):
        form = "".join(forms[begin : begin + _FORMS])
        size = form.count("%")
        out.append(form % tuple(numbers[at : at + size]))
        at += size
    return "".join(out)


def _text(kind: str, name: str, forms: list[str], values: I64 | F64) -> str:
    return f"{_head(kind, name)}{len(forms)}\n(\n{_filled(forms, values)})\n"
