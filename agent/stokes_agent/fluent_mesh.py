"""A finished OpenFOAM mesh as an Ansys Fluent mesh file (``.msh``), written by Stokes itself.

Written from the format's published description (ANSYS Fluent User's Guide, "Case and Data File
Formats": sections 10 nodes, 12 cells, 13 faces, 18 periodic pairs, 45 zones). No other program is
needed on the host, and no code of one is here.

**Domains.** Every region of a multi-region mesh, and every body set apart inside a flow, is a cell
zone under its own name: OpenFOAM's `cellZones` gives the names, `constant/cellToRegion` the rest.
Where two domains share faces (shared topology) the faces are one zone, `<a>-to-<b>`: a wall when
either side is solid, for which Fluent makes the shadow itself, and `interior` between two fluids.

**Which way a face turns.** The guide's text says the right hand's thumb points to c1. In 3D the
programs that exchange meshes with Fluent do the opposite (measured 2026-12-26: OpenFOAM's
`foamMeshToFluent` on 1,640 faces, and VTK's reader), so the nodes here run so that it points to c0.

The input is untrusted: sizes and indices are checked before use. Reading and writing work on whole
arrays; no list of numbers passes through Python one by one.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

from stokes.errors import StokesError

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

    F64 = npt.NDArray[np.float64]
    I64 = npt.NDArray[np.int64]
    U8 = npt.NDArray[np.uint8]

#: Zone type -> the number a face section carries.
FACE_TYPES: dict[str, int] = {
    "interior": 2,
    "wall": 3,
    "pressure-inlet": 4,
    "pressure-outlet": 5,
    "symmetry": 7,
    "shadow": 8,
    "velocity-inlet": 10,
    "periodic": 12,
    "mass-flow-inlet": 20,
    "interface": 24,
    "outflow": 36,
}
#: What a patch becomes when the client names no type for it, by its type in the mesh.
_BY_PATCH = {
    "wall": "wall",
    "mappedWall": "wall",
    "symmetry": "symmetry",
    "symmetryPlane": "symmetry",
    "empty": "symmetry",
    "wedge": "symmetry",
}
MAX_FILE_BYTES = 16 << 30
#: Items formatted at a time; between two blocks a cancel is heard.
BLOCK = 1_000_000

Stop = Callable[[], bool]


class FluentMeshError(StokesError):
    """The mesh cannot be written as a Fluent mesh."""

    code = "agent.mesh_format"


@dataclass(frozen=True)
class FoamPatch:
    name: str
    type: str
    start: int
    size: int
    partner: str = ""


@dataclass
class FoamMesh:
    points: F64
    nodes: I64
    """Every face's points one after the other."""
    offsets: I64
    """Where each face begins in `nodes`; one more entry than faces."""
    owner: I64
    neighbour: I64
    patches: list[FoamPatch]
    zones: dict[str, I64] = field(default_factory=dict)
    region: I64 | None = None
    cells: int = 0


# ------------------------------------------------------------------------------------- reading


def _body(path: Path) -> bytes:
    """The file after its header, comments removed."""
    if not path.is_file() or path.is_symlink():
        raise FluentMeshError(f"the mesh has no {path.name}")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise FluentMeshError(f"{path.name} is over {MAX_FILE_BYTES >> 30} GiB")
    raw = path.read_bytes()
    head = re.search(rb"FoamFile\s*\{([^{}]*)\}", raw[:65536])
    if head and re.search(rb"\bformat\s+binary\s*;", head.group(1)):
        raise FluentMeshError(f"{path.name} is binary; this export reads meshes written as text")
    start = head.end() if head else 0
    # Comments stand before the list and after it, never inside
    lead = re.sub(rb"/\*.*?\*/|//[^\n]*", b" ", raw[start : start + 65536], flags=re.DOTALL)
    return lead + raw[start + 65536 : raw.rfind(b")") + 1] if len(raw) > start + 65536 else lead


_FLAT = bytes.maketrans(b"(){}\r\n\t", b"       ")
_NUMERIC = b"0123456789+-.eE(){} \r\n\t"


def _numbers(text: bytes, kind: type) -> npt.NDArray[np.generic]:
    import numpy as np

    if text.translate(None, _NUMERIC):
        raise FluentMeshError("the mesh holds something that is not a number")
    flat = text.translate(_FLAT)
    # Counted first: without a count numpy makes its array longer a few thousand numbers at a time,
    # and copies it each time (four minutes for two million cells, against five seconds)
    raw = np.frombuffer(flat, dtype=np.uint8) != 32
    count = int(np.count_nonzero(raw[1:] & ~raw[:-1])) + int(raw[:1].sum())
    try:
        return np.fromstring(flat.decode("ascii"), dtype=kind, sep=" ", count=count)
    except ValueError as exc:
        raise FluentMeshError("the mesh holds something that is not a number") from exc


def _labels(path: Path) -> I64:
    import numpy as np

    held = _numbers(_body(path), np.int64).astype(np.int64)
    if not held.size or held[0] != held.size - 1:
        raise FluentMeshError(f"{path.name} does not hold as many entries as it says")
    return held[1:]


def _points(path: Path) -> F64:
    import numpy as np

    held = _numbers(_body(path), np.float64).astype(np.float64)
    if not held.size or held.size != 3 * int(held[0]) + 1 or not np.isfinite(held).all():
        raise FluentMeshError(f"{path.name} does not hold as many points as it says")
    return held[1:].reshape(-1, 3)


def _faces(path: Path) -> tuple[I64, I64]:
    """All faces' points in one array, and where each face begins."""
    import numpy as np

    text = _body(path)
    held = _numbers(text, np.int64).astype(np.int64)
    # A face is written `4(0 1 2 3)`: the number before each bracket is how many follow. The first
    # bracket opens the whole list
    raw = np.frombuffer(text, dtype=np.uint8)
    digit = (raw >= 48) & (raw <= 57)
    begins = digit.copy()
    begins[1:] &= ~digit[:-1]
    seen = np.cumsum(begins)
    counts_at = seen[raw == 40][1:] - 1
    del seen, begins, digit
    if not held.size or counts_at.size != held[0]:
        raise FluentMeshError(f"{path.name} does not hold as many faces as it says")
    counts = held[counts_at]
    offsets = np.concatenate([[0], np.cumsum(counts)])
    if counts.size and (counts.min() < 3 or int(offsets[-1]) + counts.size + 1 != held.size):
        raise FluentMeshError(f"{path.name} holds a face that is not one")
    keep = np.ones(held.size, dtype=bool)
    keep[0] = False
    keep[counts_at] = False
    return held[keep], offsets.astype(np.int64)


def _patches(path: Path) -> list[FoamPatch]:
    text = _body(path).decode("utf-8", errors="replace")
    out = []
    for name, body in re.findall(r"([^\s(){};]+)\s*\{([^{}]*)\}", text):
        held = dict(re.findall(r"\b(type|nFaces|startFace|neighbourPatch)\s+([^\s;]+)\s*;", body))
        try:
            first, size = int(held["startFace"]), int(held["nFaces"])
            out.append(FoamPatch(name, held["type"], first, size, held.get("neighbourPatch", "")))
        except (KeyError, ValueError) as exc:
            raise FluentMeshError(f"the patch {name[:60]} is not whole") from exc
    return out


def _zones(path: Path, cells: int) -> dict[str, I64]:
    """The named cell sets, in the file's order."""
    import numpy as np

    if not path.is_file():
        return {}
    text = _body(path)
    out: dict[str, I64] = {}
    entry = rb"([^\s(){};]+)\s*\{[^{}]*?\b(?:cellLabels|indices)\s+(?:List<label>\s*)?\d*\s*"
    for found in re.finditer(entry + rb"\(([^()]*)\)", text):
        held = _numbers(found.group(2), np.int64).astype(np.int64)
        if held.size and (held.min() < 0 or held.max() >= cells):
            raise FluentMeshError("a cell zone names a cell that is not in the mesh")
        if held.size:
            out[found.group(1).decode("utf-8", errors="replace")] = held
    return out


def read(case: Path) -> FoamMesh:
    """The whole mesh of a case with its named cell sets."""
    import numpy as np

    folder = case / "constant" / "polyMesh"
    points, (nodes, offsets) = _points(folder / "points"), _faces(folder / "faces")
    owner, neighbour = _labels(folder / "owner"), _labels(folder / "neighbour")
    faces = offsets.size - 1
    # The cfMesh programs write an entry for every face, -1 for those on the outside
    outside = np.flatnonzero(neighbour < 0)
    if outside.size and neighbour.size == faces and (neighbour[outside[0] :] == -1).all():
        neighbour = neighbour[: outside[0]]
    patches = _patches(folder / "boundary")
    ends = neighbour.size
    for patch in patches:
        if patch.start != ends or patch.size < 0:
            raise FluentMeshError(f"the patch {patch.name} does not follow the one before it")
        ends += patch.size
    if owner.size != faces or ends != faces or not faces:
        raise FluentMeshError("the mesh's faces, owners and patches do not belong together")
    cells = int(max(owner.max(), neighbour.max() if neighbour.size else -1)) + 1
    if min(nodes.min(), owner.min()) < 0 or nodes.max() >= len(points):
        raise FluentMeshError("a face names a point or a cell that is not in the mesh")
    if neighbour.size and neighbour.min() < 0:
        raise FluentMeshError("a face names a cell that is not in the mesh")
    mesh = FoamMesh(points, nodes, offsets, owner, neighbour, patches, cells=cells)
    mesh.zones = _zones(folder / "cellZones", cells)
    ranks = case / "constant" / "cellToRegion"
    if ranks.is_file():
        region = _labels(ranks)
        if region.size == cells and region.min() >= 0:
            mesh.region = region
    return mesh


# -------------------------------------------------------------------------------------- zones


def zone_names(case: Path) -> set[str]:
    """The names of a case's cell zones that hold any cell."""
    return set(_zones(case / "constant" / "polyMesh" / "cellZones", 2**62))


def zone_name(name: str, taken: set[str]) -> str:
    """A name Fluent takes: small letters, digits and a few marks, a letter first, each once."""
    word = re.sub(r"[^a-z0-9_.+\-]+", "-", name.strip().lower()).strip("-.+") or "zone"
    if not re.match(r"[a-z_]", word):
        word = f"z-{word}"
    word = word[:60]
    base, number = word, 2
    while word in taken:
        word, number = f"{base}-{number}", number + 1
    taken.add(word)
    return word


def _domains(mesh: FoamMesh, rest: str) -> tuple[list[str], I64]:
    """The cell domains' names, and which one every cell is in. Small sets lie inside large ones
    (a porous block in its flow), so the smaller one has the cell; ``rest`` has those in none."""
    import numpy as np

    of = np.full(mesh.cells, -1, dtype=np.int64)
    names = sorted(mesh.zones, key=lambda n: -mesh.zones[n].size)
    if mesh.region is not None and not names:
        # OpenFOAM named the regions only by their folders; their numbers are all that is left
        names = [f"region{k}" for k in range(int(mesh.region.max()) + 1)]
        of = mesh.region.copy()
    else:
        for index, name in enumerate(names):
            of[mesh.zones[name]] = index
    if (of < 0).any():
        of[of < 0] = len(names)
        names.append(rest)
    used = np.unique(of)
    order = np.full(len(names), -1, dtype=np.int64)
    order[used] = np.arange(used.size)
    return [names[int(i)] for i in used], order[of]


@dataclass(frozen=True)
class FaceZone:
    name: str
    type: str
    faces: I64


def _partner_zone(name: str, domains: list[str]) -> bool:
    """Whether a boundary patch is one side of a wall between two domains (faces do not match)."""
    return any(name == f"{a}_to_{b}" for a in domains for b in domains if a != b)


def _same_place(mesh: FoamMesh, patch: FoamPatch) -> bool:
    """Whether a cyclic patch lies on its partner: a fan or a porous sheet, for instance."""
    other = next((p for p in mesh.patches if p.name == patch.partner), None)
    if other is None or other.size != patch.size:
        return False

    def first(p: FoamPatch) -> F64:
        nodes = mesh.nodes[mesh.offsets[p.start] : mesh.offsets[p.start + 1]]
        middle: F64 = mesh.points[nodes].mean(axis=0)
        return middle

    size = float((mesh.points.max(axis=0) - mesh.points.min(axis=0)).max())
    return bool(abs(first(patch) - first(other)).max() < 1e-6 * size)


def _face_zones(
    mesh: FoamMesh, of: I64, domains: list[str], solids: set[str], types: Mapping[str, str]
) -> list[FaceZone]:
    import numpy as np

    out: list[FaceZone] = []
    n = mesh.neighbour.size
    a, b = of[mesh.owner[:n]], of[mesh.neighbour]
    pair = np.minimum(a, b) * len(domains) + np.maximum(a, b)
    for key in np.unique(pair):
        i, j = divmod(int(key), len(domains))
        faces = np.flatnonzero(pair == key)
        if i == j:
            out.append(FaceZone(f"interior-{domains[i]}", "interior", faces))
        else:
            wall = domains[i] in solids or domains[j] in solids
            kind = "wall" if wall else "interior"
            out.append(FaceZone(f"{domains[i]}-to-{domains[j]}", kind, faces))
    names = {p.name for p in mesh.patches}
    shadows: set[str] = set()
    for patch in mesh.patches:
        if not patch.size:
            continue
        kind = types.get(patch.name) or _BY_PATCH.get(patch.type, "wall")
        if _partner_zone(patch.name, domains):
            kind = "interface"
        elif patch.type == "cyclic" and _same_place(mesh, patch):
            kind = "interface"  # the two sides of a sheet inside the flow, not a repeating pair
        elif patch.type == "cyclic" and patch.partner in names:
            kind = "shadow" if patch.name in shadows else "periodic"
            shadows.add(patch.partner)
        if kind not in FACE_TYPES:
            raise FluentMeshError(f"{kind} is not a Fluent zone type")
        out.append(FaceZone(patch.name, kind, np.arange(patch.start, patch.start + patch.size)))
    return out


def cell_shapes(mesh: FoamMesh) -> I64:
    """Fluent's cell type for every cell. The number of faces of each kind settles it: only a
    hexahedron has six four-sided faces, only a wedge two triangles and three of them, and so on."""
    import numpy as np

    counts = np.diff(mesh.offsets)
    n = mesh.neighbour.size
    cell = np.concatenate([mesh.owner, mesh.neighbour])
    sides = np.concatenate([counts, counts[:n]])
    three, four, more = (
        np.bincount(cell[pick], minlength=mesh.cells)
        for pick in (sides == 3, sides == 4, sides > 4)
    )
    out = np.full(mesh.cells, 7, dtype=np.int64)
    out[(three == 4) & (four == 0) & (more == 0)] = 2
    out[(three == 0) & (four == 6) & (more == 0)] = 4
    out[(three == 4) & (four == 1) & (more == 0)] = 5
    out[(three == 2) & (four == 3) & (more == 0)] = 6
    return out


# ------------------------------------------------------------------------------------- writing


def _hex(values: I64, ends: npt.NDArray[np.bool_]) -> bytes:
    """Numbers in hexadecimal, a new line after those that end one. All have the same width, which
    lets whole arrays be written at once."""
    import numpy as np

    width = max(1, (int(values.max()).bit_length() + 3) // 4) if values.size else 1
    out: U8 = np.empty((values.size, width + 1), dtype=np.uint8)
    digits = np.frombuffer(b"0123456789abcdef", dtype=np.uint8)
    for k in range(width):
        out[:, k] = digits[(values >> (4 * (width - 1 - k))) & 15]
    out[:, width] = np.where(ends, 10, 32)
    return out.tobytes()


def _face_lines(mesh: FoamMesh, faces: I64, number: I64, counted: bool) -> bytes:
    """`[count] points c0 c1` for each face."""
    import numpy as np

    counts = mesh.offsets[faces + 1] - mesh.offsets[faces]
    lead = 1 if counted else 0
    length = counts + lead + 2
    ends_at = np.cumsum(length)
    starts = ends_at - length
    total = int(ends_at[-1])
    row = np.repeat(np.arange(faces.size), length)
    place = np.arange(total) - starts[row] - lead
    out = np.empty(total, dtype=np.int64)
    nodes = (place >= 0) & (place < counts[row])
    # OpenFOAM's faces turn towards the neighbour, these towards the owner (c0): the points run back
    back = mesh.offsets[faces][row] + counts[row] - 1 - place
    out[nodes] = mesh.nodes[back[nodes]] + 1
    if counted:
        out[starts] = counts
    out[ends_at - 2] = number[mesh.owner[faces]] + 1
    inside = faces < mesh.neighbour.size
    other = np.zeros(faces.size, dtype=np.int64)
    other[inside] = number[mesh.neighbour[faces[inside]]] + 1
    out[ends_at - 1] = other
    ends = np.zeros(total, dtype=bool)
    ends[ends_at - 1] = True
    return _hex(out, ends)


@dataclass(frozen=True)
class Written:
    """What went into the file, for the client to say."""

    domains: dict[str, str]
    """Domain -> its cell zone's name."""
    zones: dict[str, str]
    """Face zone name -> its type."""


def write(
    mesh: FoamMesh,
    target: Path,
    *,
    types: Mapping[str, str],
    solids: set[str],
    rest: str = "fluid",
    stop: Stop = lambda: False,
) -> Written:
    """Write ``target``. ``types`` gives patches their Fluent types, ``solids`` the solid domains,
    ``rest`` the name of the cells no named set holds."""
    import numpy as np

    domains, of = _domains(mesh, rest)
    # Each zone's cells follow one another
    order = np.argsort(of, kind="stable")
    number = np.empty(mesh.cells, dtype=np.int64)
    number[order] = np.arange(mesh.cells)
    shapes = cell_shapes(mesh)[order]
    zones = _face_zones(mesh, of, domains, solids, types)
    faces = mesh.offsets.size - 1
    taken: set[str] = set()
    cell_names = [zone_name(name, taken) for name in domains]
    face_names = [zone_name(zone.name, taken) for zone in zones]
    first_face = 2 + len(domains)

    with target.open("xb") as out:
        for block in _head(mesh, faces):
            out.write(block)
        _write_points(out, mesh.points, stop)
        begin = 1
        for index in range(len(domains)):
            held = shapes[begin - 1 : begin - 1 + int((of == index).sum())]
            last = begin + held.size - 1
            only = int(held[0]) if (held == held[0]).all() else 0
            out.write(b"(12 (%x %x %x 1 %x)" % (index + 2, begin, last, only))
            if only:
                out.write(b")\n")
            else:
                out.write(b"(\n" + _hex(held, np.arange(1, held.size + 1) % 40 == 0) + b"\n))\n")
            begin = last + 1
        begin = 1
        counts = np.diff(mesh.offsets)
        where: dict[str, tuple[int, int]] = {}
        for index, zone in enumerate(zones):
            sides = counts[zone.faces]
            low, high = int(sides.min()), int(sides.max())
            shape = low if low == high and low in (3, 4) else 5 if high > 4 else 0
            last = begin + zone.faces.size - 1
            head = (first_face + index, begin, last, FACE_TYPES[zone.type], shape)
            out.write(b"(13 (%x %x %x %x %x)(\n" % head)
            for at in range(0, zone.faces.size, BLOCK):
                _go_on(stop)
                out.write(_face_lines(mesh, zone.faces[at : at + BLOCK], number, shape in (0, 5)))
            out.write(b"))\n")
            where[zone.name] = (first_face + index, begin)
            begin = last + 1
        for patch in mesh.patches:
            if patch.type == "cyclic" and patch.name in where and patch.partner in where:
                (one, a), (two, b) = where[patch.name], where[patch.partner]
                if one < two:
                    pairs = np.stack([np.arange(patch.size) + a, np.arange(patch.size) + b], axis=1)
                    out.write(b"(18 (1 %x %x %x)(\n" % (patch.size, one, two))
                    out.write(_hex(pairs.ravel(), np.arange(2 * patch.size) % 2 == 1) + b"))\n")
        for index, name in enumerate(cell_names):
            kind = "solid" if domains[index] in solids else "fluid"
            out.write(f"(45 ({index + 2} {kind} {name})())\n".encode("ascii"))
        for index, (zone, name) in enumerate(zip(zones, face_names, strict=True)):
            out.write(f"(45 ({first_face + index} {zone.type} {name})())\n".encode("ascii"))
    return Written(
        dict(zip(domains, cell_names, strict=True)),
        {name: zone.type for name, zone in zip(face_names, zones, strict=True)},
    )


def _go_on(stop: Stop) -> None:
    from stokes_agent.export import ExportCancelled

    if stop():
        raise ExportCancelled("the export was cancelled")


def _head(mesh: FoamMesh, faces: int) -> Iterator[bytes]:
    yield b'(0 "Written by Stokes; lengths in metres")\n(2 3)\n'
    yield b"(10 (0 1 %x 1 3))\n" % len(mesh.points)
    yield b"(12 (0 1 %x 0))\n" % mesh.cells
    yield b"(13 (0 1 %x 0))\n" % faces


def _write_points(out: BinaryIO, points: F64, stop: Stop) -> None:
    out.write(b"(10 (1 1 %x 1 3)(\n" % len(points))
    for at in range(0, len(points), BLOCK // 4):
        _go_on(stop)
        part = points[at : at + BLOCK // 4]
        out.write((("%.15e %.15e %.15e\n" * len(part)) % tuple(part.ravel().tolist())).encode())
    out.write(b"))\n")
