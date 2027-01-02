"""Values a solved case holds for patches that have no faces, cleared before the case is read.

A sliding mesh has coupling patches (`nonConformalError_on_...`) that the mesh on disk has without
a face, since the solver makes their faces anew at every step. It still writes the last step's
values of some of them. `vtkOpenFOAMReader` compares the two counts, and drops the **whole field**
at the points when they differ ("mesh = 0, field = 2904 in U"): a cut, a streamline or an
iso-surface of a turning rotor then had no velocity at all (measured, VTK 9.6.2).

The list is overwritten in place by one uniform zero and blanks, so the file keeps its size and its
times and no other byte moves. The values belong to nothing: the solver works them out again when
it starts from the file.
"""

from __future__ import annotations

import mmap
import os
import re
from pathlib import Path

from stokes.log import fields as fields_of
from stokes.log import get_logger

_log = get_logger(__name__)

_FACELESS = re.compile(
    r"(\w+)\s*\{[^{}]*?\btype\s+nonConformal\w+\s*;[^{}]*?\bnFaces\s+0\s*;[^{}]*\}"
)
_ZERO = {"scalar": b"0", "vector": b"(0 0 0)", "symmTensor": b"(0 0 0 0 0 0)"}
_ZERO["tensor"] = b"(0 0 0 0 0 0 0 0 0)"
#: How much of a file is read for its class.
_HEAD = 2048
#: The files already seen to, by path and time of writing: a case is opened for every cut.
_SEEN: set[tuple[str, int]] = set()


def faceless_patches(case: Path) -> list[str]:
    """The coupling patches of the mesh on disk that have no face."""
    try:
        text = (case / "constant" / "polyMesh" / "boundary").read_text("utf-8", errors="replace")
    except OSError:
        return []
    return _FACELESS.findall(text) if "nonConformal" in text else []


def clear_faceless(case: Path) -> int:
    """Clear the lists of values of patches without faces in every time of ``case``; how many."""
    names = faceless_patches(case)
    if not names:
        return 0
    which = "|".join(re.escape(name) for name in names)
    held = re.compile(
        rb"(?<=\s)(?:"
        + which.encode()
        + rb")\s*\{[^{}]*?\bvalue\s+(nonuniform\s+List<(\w+)>\s*\d+\s*\([^;{}]*\))\s*;"
    )
    cleared = 0
    for folder in case.iterdir():
        if not _is_time(folder):
            continue
        for file in folder.iterdir():
            if file.is_symlink() or not file.is_file():
                continue
            try:
                cleared += _clear(file, held)
            except OSError as why:  # a file the solver still holds: it is seen to at the next read
                _log.warning("a result's leftover patch values stay", extra=fields_of(why=str(why)))
    return cleared


def _is_time(folder: Path) -> bool:
    try:
        return float(folder.name) >= 0.0 and folder.is_dir() and not folder.is_symlink()
    except ValueError:
        return False


def _clear(file: Path, held: re.Pattern[bytes]) -> int:
    stat = file.stat()
    key = (str(file), stat.st_mtime_ns)
    if key in _SEEN or stat.st_size == 0:
        return 0
    with file.open("rb") as stream:
        if re.search(rb"\bclass\s+vol\w+Field\s*;", stream.read(_HEAD)) is None:
            _SEEN.add(key)
            return 0
    cleared = 0
    with file.open("r+b") as held_open, mmap.mmap(held_open.fileno(), 0) as text:
        start = text.rfind(b"boundaryField")
        if start < 0:
            return 0  # still being written
        for found in held.finditer(text[start:]):
            zero = _ZERO.get(found[2].decode())
            if zero is None:
                continue
            first, last = (start + at for at in found.span(1))
            text[first:last] = (b"uniform " + zero).ljust(last - first)
            cleared += 1
        text.flush()
    os.utime(file, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    _SEEN.add(key)
    return cleared
