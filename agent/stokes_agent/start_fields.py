"""A case's starting fields taken from a finished run of this agent (ADR-0022 addendum 2026-12-15).

`run.start`'s ``start_from`` continues on a **changed** set-up: another inlet value, turbulence
model or scheme, or another mesh. A resume (`JobStore._copy_latest_time`) cannot: it starts from the
old time folder, whose files carry the old boundary conditions. So the new case keeps its own `0/`
files and only their `internalField` is replaced, field by field, by what the finished run last
wrote:

- **on the same mesh** (``same``): the source's cell values are written into the new case's files;
  the two meshes' `owner` files are compared byte for byte first, because the values are by cell
  number;
- **on another mesh** (``map``): the source mesh and its cell values are staged under
  :data:`SOURCE`, as plain fields with no condition of their own, and OpenFOAM's own `mapFieldsPar`
  (the job's next step) interpolates them onto the new `0/` files.

A field the source did not solve, or solved in other units (the incompressible `p` is `p/rho`),
keeps the value the new case starts it with. The values are checked to be numbers and nothing else
before they are written: the source is a solver's output, and a diverged one holds `nan`.

Headless; the standard library only. Reads another job's folder and writes this job's.
"""

from __future__ import annotations

import filecmp
import os
import re
import shutil
from pathlib import Path

from .foamascii import MAX_BYTES, FoamReadError

#: The folder of this job that holds the source case `mapFieldsPar` reads.
SOURCE = "startFrom"
MODES = ("same", "map")

_FIELD_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.()-]{0,63}$")
_CLASS_RE = re.compile(r"\bclass\s+(vol(?:Scalar|Vector|SymmTensor|Tensor)Field)\s*;")
_DIMENSIONS_RE = re.compile(r"\bdimensions\s+\[([^\]]*)\]\s*;")
_INTERNAL_RE = re.compile(r"\binternalField\s+")
_LIST_RE = re.compile(r"nonuniform\s+List<(?:scalar|vector|symmTensor|tensor)>\s*\d+\s*")
_PATCH_RE = re.compile(r"([A-Za-z_][\w.:-]*)\s*\{[^{}]*?\btype\s+(\w+)\s*;")
#: What a list of numbers is written with, removed to see that nothing else is there.
_NUMERIC = str.maketrans("", "", "0123456789eE+-.() \t\r\n")
#: The mesh patch types whose fields must name the same type.
_CONSTRAINTS = ("empty", "wedge", "symmetry", "symmetryPlane", "cyclic", "processor")
_MESH_FILES = ("points", "faces", "owner", "neighbour", "boundary")


def _read(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise FoamReadError(f"{path.name} is not a file of the case")
    if path.stat().st_size > MAX_BYTES:
        raise FoamReadError(f"{path.name} is larger than {MAX_BYTES >> 20} MiB")
    text = path.read_text(encoding="utf-8", errors="replace")
    if re.search(r"\bformat\s+binary\s*;", text[:4096]):
        raise FoamReadError(f"{path.name} is binary; the fields must be written as text")
    return text


def _dimensions(text: str) -> tuple[float, ...] | None:
    """The seven exponents, or None when the file names them another way."""
    found = _DIMENSIONS_RE.search(text[:8192])
    if found is None:
        return None
    if not found.group(1).strip():
        return (0.0,) * 7  # `[]`: how version 14 writes a pure number, such as a volume fraction
    try:
        values = [float(item) for item in found.group(1).split()]
    except ValueError:
        return None
    return (*values, *([0.0] * (7 - len(values)))) if 5 <= len(values) <= 7 else None


def _internal(text: str, name: str) -> tuple[int, int, str]:
    """Where the `internalField`'s value starts and ends (its `;`), and the value."""
    found = _INTERNAL_RE.search(text)
    if found is None:
        raise FoamReadError(f"{name} has no internalField")
    end = text.find(";", found.end())
    if end < 0:
        raise FoamReadError(f"{name}: the internalField has no end")
    return found.end(), end, text[found.end() : end].strip()


def _checked(value: str, name: str) -> str:
    """A source field's value, refused unless it is numbers and their brackets."""
    head = _LIST_RE.match(value)
    if head is None and not value.startswith("uniform"):
        raise FoamReadError(f"{name}: the internalField is neither uniform nor a list")
    numbers = value[head.end() :] if head is not None else value[len("uniform") :]
    if numbers.translate(_NUMERIC):
        raise FoamReadError(
            f"{name} of that run holds values that are not numbers; it diverged, so nothing can "
            "start from it"
        )
    return value


def _matching(case: Path, source_time: Path) -> tuple[list[tuple[Path, Path]], list[str]]:
    """The new case's `0/` fields that the source wrote in the same units, as pairs of files, and
    why each other one is left alone."""
    pairs: list[tuple[Path, Path]] = []
    left: list[str] = []
    start = case / "0"
    for root, folders, names in os.walk(start, followlinks=False):
        folders.sort()
        for name in sorted(names):
            mine = Path(root) / name
            rel = mine.relative_to(start)
            theirs = source_time / rel
            if not _FIELD_RE.match(name) or mine.is_symlink():
                continue
            if not theirs.is_file() or theirs.is_symlink():
                left.append(f"{rel.as_posix()} (not in that run)")
                continue
            if _dimensions(_head(mine)) != _dimensions(_head(theirs)):
                left.append(f"{rel.as_posix()} (other units)")
                continue
            pairs.append((mine, theirs))
    return pairs, left


def _head(path: Path) -> str:
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        return handle.read(8192)


def _same_mesh(case: Path, source: Path) -> bool:
    """Whether the two cases number the cells of every mesh alike (`owner`, byte for byte)."""
    regions = [p.name for p in (case / "0").iterdir() if p.is_dir() and not p.is_symlink()]
    for folder in [f"constant/{name}/polyMesh" for name in regions] or ["constant/polyMesh"]:
        mine, theirs = case / folder / "owner", source / folder / "owner"
        if not mine.is_file() or not theirs.is_file():
            return False
        if not filecmp.cmp(mine, theirs, shallow=False):
            return False
    return True


def take_fields(case: Path, source: Path, time: str, mode: str) -> str:
    """Give ``case``'s `0/` fields the last values of ``source`` (``same``), or stage them for
    `mapFieldsPar` (``map``). Returns the step's log; :class:`FoamReadError` says why not."""
    if mode not in MODES:
        raise FoamReadError(f"start fields: unknown mode {mode!r}")
    pairs, left = _matching(case, source / time)
    if not pairs:
        raise FoamReadError("that run wrote no field this case starts from")
    if mode == "same":
        if not _same_mesh(case, source):
            raise FoamReadError("that run was solved on another mesh than this case's")
        for mine, theirs in pairs:
            value = _checked(_internal(_read(theirs), theirs.name)[2], theirs.name)
            text = _read(mine)
            start, end, _old = _internal(text, mine.name)
            mine.write_text(text[:start] + value + text[end:], encoding="utf-8", newline="\n")
    else:
        _stage(case, source, time, pairs)
    names = " ".join(mine.relative_to(case / "0").as_posix() for mine, _ in pairs)
    lines = [f"starting fields from time {time} of {source.name}: {names}"]
    if left:
        lines.append("left as the case starts them: " + ", ".join(left))
    return "\n".join(lines)


def _stage(case: Path, source: Path, time: str, pairs: list[tuple[Path, Path]]) -> None:
    """The source case `mapFieldsPar` reads: its mesh, its cell values and nothing that names a
    condition, so no library of the source's conditions is needed."""
    target = case / SOURCE
    if any((case / "0").glob("*/")):
        raise FoamReadError("a case of several regions starts from a run on the same mesh only")
    if target.exists():
        raise FoamReadError(f"the case already has a {SOURCE} folder")
    mesh = source / "constant" / "polyMesh"
    (target / "constant" / "polyMesh").mkdir(parents=True)
    for name in _MESH_FILES:
        if (mesh / name).is_symlink() or not (mesh / name).is_file():
            raise FoamReadError(f"that run's mesh has no {name}")
        shutil.copy2(mesh / name, target / "constant" / "polyMesh" / name)
    (target / "system").mkdir()
    for name in ("controlDict", "fvSchemes", "fvSolution"):
        shutil.copy2(case / "system" / name, target / "system" / name)
    patches = _PATCH_RE.findall(_read(mesh / "boundary"))
    (target / time).mkdir()
    for _mine, theirs in pairs:
        text = _read(theirs)
        cls = _CLASS_RE.search(text[:8192])
        dims = _DIMENSIONS_RE.search(text[:8192])
        if cls is None or dims is None:
            continue
        value = _checked(_internal(text, theirs.name)[2], theirs.name)
        boundary = "".join(
            f"    {patch}\n    {{\n        type            "
            f"{kind if kind in _CONSTRAINTS else 'zeroGradient'};\n    }}\n"
            for patch, kind in patches
            if patch != "FoamFile"
        )
        (target / time / theirs.name).write_text(
            "FoamFile\n{\n    format          ascii;\n"
            f"    class           {cls.group(1)};\n    object          {theirs.name};\n}}\n\n"
            f"dimensions      [{dims.group(1)}];\n\ninternalField   {value};\n\n"
            f"boundaryField\n{{\n{boundary}}}\n",
            encoding="utf-8",
            newline="\n",
        )
