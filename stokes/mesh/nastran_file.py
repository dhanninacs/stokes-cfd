"""A Nastran bulk data file (``.nas``, ``.bdf``) with a volume mesh in it.

From the published description of the bulk data entries (the Nastran Quick Reference Guide:
``GRID``, ``CTETRA``, ``CPYRAM``, ``CPENTA``, ``CHEXA``, the shells, ``PSOLID``). Small fields,
large fields and comma-separated lines are read, with their continuations.

Solid elements are the cells, a body for each property. Shell elements lying on them are the
boundaries, one for each property too. The format gives a property no name; the programs that write
it put one in a comment, and those of ANSA, HyperMesh, Femap and Patran are understood. A body is a
solid when the file has fluid elements (``PFLUID`` or ``MAT10``) and its own are not.

Second-order elements are read by their corners. Points in a coordinate system of their own and
``INCLUDE`` are refused by name: the one would put the mesh elsewhere, the other opens a file the
person did not choose.

Headless; numpy only.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from stokes.mesh.element_mesh import FaceSet, Volume, assemble
from stokes.mesh.fluent_file import MAX_BYTES, FluentMesh, VolumeFileError

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

    F64 = npt.NDArray[np.float64]
    I64 = npt.NDArray[np.int64]
    Text = npt.NDArray[np.bytes_]

#: Solid element -> its corners. The points after those are in the middle of its edges.
CELLS = {b"CTETRA": 4, b"CPYRAM": 5, b"CPYRA": 5, b"CPENTA": 6, b"CHEXA": 8}
#: Shell element -> its corners.
SHELLS = {
    b"CTRIA3": 3,
    b"CTRIAR": 3,
    b"CTRIA6": 3,
    b"CQUAD4": 4,
    b"CQUADR": 4,
    b"CQUAD8": 4,
    b"CQUAD": 4,
}
_KEPT = {b"GRID", b"GRDSET", b"PSOLID", b"MAT10", *CELLS, *SHELLS}
#: The longest line that is one: a comment of more is not, and a binary file has no lines at all.
_LINE = 4096
#: How most lines of a large file begin. They need no closer look.
_PLAIN = {
    (name + mark).ljust(8): (name, width)
    for name in (b"GRID", *CELLS, *SHELLS)
    for mark, width in ((b"", 8), (b"*", 16))
}
#: Nastran lets the E of an exponent be left out: ``1.5-3`` is 0.0015.
_EXPONENT = re.compile(rb"(?<=[0-9.])([+-])(?=[0-9])")
_ANSA = re.compile(rb"\$ANSA_NAME_COMMENT;(\d+);([A-Z0-9]+);([^;]*);", re.IGNORECASE)
_HYPERMESH = re.compile(rb'\$HMNAME\s+(?:COMPS?|PROP)\s+(\d+)\s*"([^"]*)"', re.IGNORECASE)
_FEMAP = re.compile(rb"\$.*\bFemap\b.*\bProperty\s+(\d+)\s*:\s*(.*\S)", re.IGNORECASE)
_PATRAN = re.compile(
    rb"\$\s*Elements and Element Properties for region\s*:\s*(.*\S)", re.IGNORECASE
)


class NastranFileError(VolumeFileError):
    """The file is not a Nastran mesh Stokes can read."""

    code = "mesh.nastran_file"


@dataclass
class _Deck:
    """The entries kept, each as one row of fields of one width, by name and width."""

    rows: dict[tuple[bytes, int], list[bytes]] = field(default_factory=dict)
    names: dict[int, str] = field(default_factory=dict)


def read(path: Path) -> tuple[FluentMesh, tuple[str, ...]]:
    """The mesh of ``path`` and what to tell the person, or `NastranFileError`."""
    import numpy as np

    if path.stat().st_size > MAX_BYTES:
        raise NastranFileError(f"the file is larger than {MAX_BYTES // 1024**3} GiB")
    with path.open("rb") as handle:
        deck = _deck(iter(lambda: handle.readline(_LINE), b""))
    numbers, points = _points(deck)
    cells, second = _elements(deck, CELLS, numbers)
    shells, _ = _elements(deck, SHELLS, numbers)
    if not cells:
        raise NastranFileError(
            "the file has no solid elements (CTETRA, CPYRAM, CPENTA, CHEXA); this is a surface "
            "mesh, which Stokes reads as STL"
        )
    bodies = np.unique(np.concatenate([held for _, held in cells]))
    volumes = _volumes(deck, bodies.tolist())
    blocks = [(corners, np.searchsorted(bodies, held)) for corners, held in cells]
    sets = []
    for number in sorted({n for _, held in shells for n in np.unique(held).tolist()}):
        rows = [corners[held == number] for corners, held in shells]
        padded = [np.pad(r, ((0, 0), (0, 4 - r.shape[1])), constant_values=-1) for r in rows]
        name = deck.names.get(number, f"boundary_{number}")
        sets.append(FaceSet(name, np.concatenate(padded)))
    mesh, lost = assemble(points, blocks, volumes, sets)
    notes = []
    if lost:
        notes.append(f"{lost} shell elements lie on no solid element and were left out")
    if second:
        notes.append("second-order elements were read by their corners")
    return mesh, tuple(notes)


# --------------------------------------------------------------------------------------- the text


def _deck(lines: Iterable[bytes]) -> _Deck:
    deck = _Deck()
    held: list[bytes] = []
    key: tuple[bytes, int] | None = None
    region = ""

    def close() -> None:
        nonlocal held, key
        if key is not None:
            deck.rows.setdefault(key, []).append(b"".join(held))
        held, key = [], None

    for raw in lines:
        if len(raw) >= _LINE or b"\0" in raw:
            raise NastranFileError("this is not a Nastran bulk data file: it has no lines of text")
        plain = _PLAIN.get(raw[:8])
        if plain is not None and not (b"," in raw or b"$" in raw or b"\t" in raw):
            close()
            key, held = plain, [raw[8:72].rstrip().ljust(64)]
            continue
        if raw[:1] == b"$":
            region = _comment(deck, raw) or region
            continue
        line = raw.split(b"$", 1)[0].rstrip()
        if not line:
            continue
        name, width, fields = _fields(line)
        goes_on = not name or name[:1] in (b"+", b"*")
        if not width and (name in _KEPT or (goes_on and key is not None)):
            raise NastranFileError("a field of the file is longer than 16 characters")
        if goes_on:
            if key is not None:
                if key[1] != width:  # a small first line may go on in large fields, or in commas
                    held = [_widened(b"".join(held), key[1], 16)]
                    fields = _widened(fields, width, 16)
                    key = (key[0], 16)
                held.append(fields)
            continue
        close()
        if name == b"BEGIN" or line.upper().split()[:2] == [b"BEGIN", b"BULK"]:
            deck.rows.clear()  # what came before was the case, not the mesh
        elif name == b"ENDDATA":
            break
        elif name == b"INCLUDE" or line[:7].upper() == b"INCLUDE":
            raise NastranFileError("the file includes another one; save the mesh as a single file")
        elif name in _KEPT:
            key, held = (name, width), [fields]
        if region and name in (b"PSOLID", b"PSHELL", b"PCOMP"):
            _name(deck, fields[:width], region)
            region = ""
    close()
    return deck


def _fields(line: bytes) -> tuple[bytes, int, bytes]:
    """A line's entry name, the width of its fields, and the fields, all of that width. The width
    is 0 when one is too long, as in a title before the mesh."""
    if b"," in line:
        words = [word.strip() for word in line.split(b",")]
        name, large = words[0].upper(), words[0].endswith(b"*") or words[0][:1] == b"*"
        most = 4 if large else 8
        if any(len(word) > 16 for word in words[1 : most + 1]):
            return name, 0, b""
        body = b"".join(word.ljust(16) for word in words[1 : most + 1])
        return name.rstrip(b"*") or name, 16, body.ljust(16 * most)
    if b"\t" in line:
        line = line.expandtabs(8)
    name = line[:8].strip().upper()
    if name[:1] == b"*" or name[-1:] == b"*":
        return name.rstrip(b"*") or name, 16, line[8:72].ljust(64)
    return name, 8, line[8:72].ljust(64)


def _widened(row: bytes, width: int, to: int) -> bytes:
    return b"".join(row[at : at + width].ljust(to) for at in range(0, len(row), width))


def _comment(deck: _Deck, line: bytes) -> str:
    """Keep the name a comment gives a property; the Patran kind names the next one and is
    returned."""
    if (found := _ANSA.match(line)) is not None:
        if found[2].upper() in (b"PSHELL", b"PSOLID", b"PCOMP"):
            _name(deck, found[1], _text(found[3]))
    elif (found := _HYPERMESH.match(line) or _FEMAP.match(line)) is not None:
        _name(deck, found[1], _text(found[2]))
    elif (found := _PATRAN.match(line)) is not None:
        return _text(found[1])
    return ""


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", "replace").strip()


def _name(deck: _Deck, number: bytes, name: str) -> None:
    digits = number.strip()
    if name and digits.isdigit() and len(digits) <= 16:
        deck.names[int(digits)] = name


# ------------------------------------------------------------------------------------ the numbers


def _columns(rows: list[bytes], width: int, count: int) -> Text:
    """The first ``count`` fields of each row, blank ones as empty text."""
    import numpy as np

    size = width * count
    joined = b"".join(row[:size].ljust(size) for row in rows)
    fields = np.frombuffer(joined, dtype=f"S{width}").reshape(len(rows), count)
    return np.char.strip(fields)


def _whole(fields: Text, what: str) -> I64:
    """Fields as whole numbers; an empty one is 0."""
    import numpy as np

    try:
        return np.where(fields == b"", b"0", fields).astype(np.int64)
    except (ValueError, OverflowError) as exc:
        raise NastranFileError(f"{what} is not a whole number") from exc


def _real(fields: Text) -> F64:
    import numpy as np

    text = b" ".join(np.where(fields == b"", b"0", fields).ravel().tolist())
    text = _EXPONENT.sub(rb"e\1", text.upper().replace(b"D", b"E"))
    try:
        values = np.array(text.split(), dtype=np.float64)
    except ValueError as exc:
        raise NastranFileError("a point of the mesh is not written in numbers") from exc
    if values.size != fields.size or not np.isfinite(values).all():
        raise NastranFileError("a point of the mesh is not written in numbers")
    return values.reshape(fields.shape)


def _points(deck: _Deck) -> tuple[I64, F64]:
    """The points' numbers in order, and the points."""
    import numpy as np

    for width in (8, 16):
        for row in deck.rows.get((b"GRDSET", width), []):
            if row[width : 2 * width].strip() not in (b"", b"0"):
                raise NastranFileError(_LOCAL)
    numbers, points = [], []
    for width in (8, 16):
        rows = deck.rows.get((b"GRID", width))
        if rows:
            fields = _columns(rows, width, 5)
            numbers.append(_whole(fields[:, 0], "a point's number"))
            if _whole(fields[:, 1], "a point's coordinate system").any():
                raise NastranFileError(_LOCAL)
            points.append(_real(fields[:, 2:5]))
    if not numbers:
        raise NastranFileError("the file has no points (GRID) in it")
    every = np.concatenate(numbers)
    order = np.argsort(every, kind="stable")
    every = every[order]
    if every[0] < 1 or (every[1:] == every[:-1]).any():
        raise NastranFileError("two points of the file have the same number, or one has none")
    return every, np.concatenate(points)[order]


_LOCAL = (
    "the points are in a coordinate system of their own; export the mesh in the basic (global) one"
)


def _elements(
    deck: _Deck, shapes: dict[bytes, int], numbers: I64
) -> tuple[list[tuple[I64, I64]], bool]:
    """The elements of these kinds as places in the list of points, with each one's property, and
    whether any had points besides its corners."""
    import numpy as np

    out, second = [], False
    for (name, width), rows in deck.rows.items():
        corners = shapes.get(name)
        if corners is None:
            continue
        fields = _whole(_columns(rows, width, 2 + corners), "an element's point")
        wanted = fields[:, 2:]
        at = np.searchsorted(numbers, wanted)
        if (numbers[np.minimum(at, numbers.size - 1)] != wanted).any():
            raise NastranFileError("an element names a point that is not in the file")
        # An empty property is the element's own number
        out.append((at, np.where(fields[:, 1] == 0, fields[:, 0], fields[:, 1])))
        beyond = width * (2 + corners)
        # A shell's angle and offset follow its corners, so only the solids are looked at
        second = second or (name in CELLS and any(row[beyond:].strip() for row in rows))
    return out, second


def _volumes(deck: _Deck, bodies: list[int]) -> list[Volume]:
    fluid_materials = {
        int(row[:width])
        for width in (8, 16)
        for row in deck.rows.get((b"MAT10", width), [])
        if row[:width].strip().isdigit()
    }
    fluid = set()
    for width in (8, 16):
        for row in deck.rows.get((b"PSOLID", width), []):
            words = [row[at : at + width].strip() for at in range(0, 7 * width, width)]
            material = int(words[1]) if words[1].isdigit() else 0
            if words[0].isdigit() and (words[6] == b"PFLUID" or material in fluid_materials):
                fluid.add(int(words[0]))
    fluid &= set(bodies)
    return [
        Volume(
            deck.names.get(number, f"body_{number}"),
            "solid" if fluid and number not in fluid else "fluid",
        )
        for number in bodies
    ]
