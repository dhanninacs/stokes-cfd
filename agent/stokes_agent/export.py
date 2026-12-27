"""Pack parts of a finished job into one zip the desktop fetches (ADR-0024 addendum 2026-12-15).

The desktop never reads a case folder on a host (ADR-0005), so an export is made here and handed
out through ``artifact.get`` like every other artifact. What can be packed (``CONTENT``):

- ``mesh``: every ``polyMesh`` folder under ``constant`` (a multi-region case has one per region)
  and the ``cellToRegion`` map that goes with them;
- ``case``: ``0``, ``0.orig``, ``constant`` and ``system`` - a case someone can run - and, when
  ``times`` asks for them, the written time folders and ``postProcessing``;
- ``vtk``: the whole mesh with the case's fields as VTK XML files (``.vtu`` for the volume, one
  ``.vtp`` per boundary patch, and ``results.pvd`` that lists them by time), written by VTK itself;
- ``fluent``, ``cgns``, ``su2``, ``fire``: the mesh as other programs read it
  (`stokes_agent.mesh_files`).

**Only those names are walked**, so the agent's own files (logs, artifacts, the job record) and the
``processor*`` folders never leave the host. A symbolic link is never followed or packed. The zip is
written to a temporary name and renamed, and every loop asks ``stop`` so a cancel is honoured within
one block of one file.

VTK is imported inside the one function that needs it, as in `extract`.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import zipfile
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any
from xml.sax.saxutils import quoteattr

from stokes.errors import StokesError
from stokes_agent.extract import (
    MAX_ARTIFACT_BYTES,
    AgentTooLarge,
    _contained,
    _stream_digest,
    all_times,
    case_root,
    open_case,
)
from stokes_agent.jobs import _time_dirs
from stokes_agent.mesh_files import FORMATS, write_formats

CONTENT = ("mesh", "case", "vtk", *FORMATS)
TIMES = ("none", "latest", "all")

#: The id a client gives an export, so it can cancel one whose reply it is still waiting for.
TOKEN_RE = re.compile(r"^[0-9a-f]{12}$")
#: The most an export may read: past it the zip could not stay under the artifact limit anyway.
MAX_SOURCE_BYTES = 32 * 1024 * 1024 * 1024
MAX_FILES = 200_000
#: Space left free on the host's disk after the zip.
FREE_MARGIN_BYTES = 256 * 1024 * 1024
BLOCK = 1024 * 1024
_CASE_FOLDERS = ("0", "0.orig", "constant", "system")
_UNSAFE = re.compile(r"[^A-Za-z0-9_.\-]+")

Progress = Callable[[str, float], None]
Stop = Callable[[], bool]


class ExportCancelled(StokesError):
    """The client cancelled the export; nothing it wrote is left."""

    code = "agent.cancelled"


def artifact_name(token: str) -> str:
    if not isinstance(token, str) or not TOKEN_RE.match(token):
        raise ValueError(f"{token!r} is not an export id")
    return f"export-{token}.zip"


def _walk(folder: Path) -> Iterator[Path]:
    """Every regular file under ``folder``, sorted, links left out."""
    for entry in sorted(folder.iterdir()):
        if entry.is_symlink():
            continue
        if entry.is_dir():
            yield from _walk(entry)
        elif entry.is_file():
            yield entry


def _mesh_files(job_dir: Path) -> Iterator[Path]:
    constant = job_dir / "constant"
    if not constant.is_dir() or constant.is_symlink():
        return
    for path in _walk(constant):
        rel = path.relative_to(constant).parts
        if "polyMesh" in rel[:-1] or rel[-1] == "cellToRegion":
            yield path


def chosen_times(job_dir: Path, times: str) -> list[str]:
    """The written time folders ``times`` asks for, oldest first."""
    if times not in TIMES:
        raise ValueError(f"times must be one of {', '.join(TIMES)}")
    written = _time_dirs(job_dir) if times != "none" else []
    return written[-1:] if times == "latest" else written


def collect(job_dir: Path, include: list[str], times: str) -> list[Path]:
    """The files of the case to pack (VTK files are made later). Refused when none or too big."""
    found: dict[Path, None] = {}
    if "case" in include:
        tops = [*_CASE_FOLDERS, *chosen_times(job_dir, times)]
        if times != "none":
            tops.append("postProcessing")
        for top in tops:
            folder = job_dir / top
            if folder.is_dir() and not folder.is_symlink():
                found.update(dict.fromkeys(_walk(folder)))
    elif "mesh" in include:
        found.update(dict.fromkeys(_mesh_files(job_dir)))
    if ("case" in include or "mesh" in include) and not any(
        "polyMesh" in path.parts for path in found
    ):
        raise ValueError("this job has no mesh (constant/polyMesh) to export")
    if len(found) > MAX_FILES:
        raise AgentTooLarge(f"the export has {len(found)} files; at most {MAX_FILES}")
    return list(found)


def pack(
    job_dir: Path,
    token: str,
    include: list[str],
    times: str,
    progress: Progress,
    stop: Stop,
    fluent: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Write ``artifacts/export-<token>.zip`` and return its name, size, sha256 and contents.

    ``fluent`` is what the client knows of a Fluent mesh's zones; the reply's ``formats`` says what
    was made of it."""
    unknown = [item for item in include if item not in CONTENT]
    if unknown or not include:
        raise ValueError(f"include must name some of {', '.join(CONTENT)}")
    target = _contained(job_dir, artifact_name(token))
    files = collect(job_dir, include, times)
    raw = sum(path.stat().st_size for path in files)
    target.parent.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(target.parent).free
    if raw > MAX_SOURCE_BYTES:
        raise AgentTooLarge(
            f"the export reads {raw / 2**30:.1f} GiB, over the "
            f"{MAX_SOURCE_BYTES / 2**30:.0f} GiB limit; export fewer times",
            details={"bytes": raw},
        )
    if free < min(raw, MAX_ARTIFACT_BYTES) + FREE_MARGIN_BYTES:
        raise AgentTooLarge(
            f"the host has {free / 2**30:.1f} GiB free, too little for this export",
            details={"bytes": raw, "free": free},
        )
    scratch = _contained(job_dir, f"export-{token}.tmp")
    temp = _contained(job_dir, f"export-{token}.part")
    written: list[str] = []
    said: dict[str, Any] = {}
    vtk = "vtk" in include
    formats = [item for item in FORMATS if item in include]
    if formats and not (job_dir / "constant" / "polyMesh").is_dir():
        raise ValueError("this job has no mesh (constant/polyMesh) to export")
    share = 0.5 if vtk and files else 1.0  # of the progress, the case files' part
    try:
        with zipfile.ZipFile(temp, "x", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            done = 0
            for path in files:
                done = _add(
                    archive, path, path.relative_to(job_dir).as_posix(), written, stop, temp, done
                )
                progress("pack", share * done / raw if raw else share)
            if vtk:
                start = share if files else 0.0
                scratch.mkdir()
                for made in write_vtk(
                    job_dir,
                    scratch,
                    times,
                    lambda part: progress("vtk", start + (1.0 - start) * part),
                    stop,
                ):
                    _add(
                        archive,
                        made,
                        "VTK/" + made.relative_to(scratch).as_posix(),
                        written,
                        stop,
                        temp,
                        0,
                    )
                    made.unlink()
            if formats:
                scratch.mkdir(exist_ok=True)
                for made in write_formats(job_dir, scratch, formats, stop, fluent, said):
                    progress("formats", 0.9)
                    _add(archive, made, made.name, written, stop, temp, 0)
                    made.unlink()
        if stop():
            raise ExportCancelled("the export was cancelled")
        temp.replace(target)
    finally:
        with contextlib.suppress(OSError):
            temp.unlink()
        shutil.rmtree(scratch, ignore_errors=True)
    with target.open("rb") as handle:
        digest = _stream_digest(handle)
    size = target.stat().st_size
    _index(job_dir, target.name, {"size": size, "sha256": digest})
    return {
        "artifact": target.name,
        "size": size,
        "sha256": digest,
        "files": len(written),
        "bytes": raw,
        "times": chosen_times(job_dir, times),
        "formats": said,
    }


def _add(
    archive: zipfile.ZipFile,
    path: Path,
    name: str,
    written: list[str],
    stop: Stop,
    temp: Path,
    done: int,
) -> int:
    """Copy one file into the zip in blocks; the bytes read so far come back."""
    info = zipfile.ZipInfo.from_file(path, name)
    info.compress_type = zipfile.ZIP_DEFLATED
    with path.open("rb") as source, archive.open(info, "w", force_zip64=True) as sink:
        while block := source.read(BLOCK):
            if stop():
                raise ExportCancelled("the export was cancelled")
            sink.write(block)
            done += len(block)
    if temp.stat().st_size > MAX_ARTIFACT_BYTES:
        raise AgentTooLarge(
            f"the export is over {MAX_ARTIFACT_BYTES / 2**30:.0f} GiB compressed; export fewer "
            "times"
        )
    written.append(name)
    return done


def _index(job_dir: Path, name: str, entry: dict[str, Any] | None) -> None:
    """Record (or, with None, forget) an artifact in ``artifacts/index.json``."""
    path = _contained(job_dir, "index.json")
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        index = {}
    if not isinstance(index, dict):
        index = {}
    if entry is None:
        index.pop(name, None)
    else:
        index[name] = entry
    path.write_text(json.dumps(index, indent=1, sort_keys=True), encoding="utf-8")


def drop(job_dir: Path, token: str) -> bool:
    """Remove a fetched export from the job, so an export costs the host no disk afterwards."""
    target = _contained(job_dir, artifact_name(token))
    existed = target.is_file()
    target.unlink(missing_ok=True)
    if existed:
        _index(job_dir, target.name, None)
    return existed


# ------------------------------------------------------------------------------------------- VTK


def _file_word(name: str, taken: set[str]) -> str:
    """A patch name as a file name on any system, unique ignoring case."""
    base = _UNSAFE.sub("_", name).strip("._")[:64] or "patch"
    word, index = base, 2
    while word.lower() in taken:
        word, index = f"{base}_{index}", index + 1
    taken.add(word.lower())
    return word


def _blocks(reader: Any) -> Iterator[tuple[str, Any]]:  # Any: VTK objects
    """``("", volume)`` and then ``(patch, surface)`` for every patch of the case as read."""
    from vtkmodules.vtkCommonDataModel import vtkCompositeDataSet, vtkMultiBlockDataSet

    key = vtkCompositeDataSet.NAME()
    root = case_root(reader)
    for index in range(root.GetNumberOfBlocks()):
        meta, block = root.GetMetaData(index), root.GetBlock(index)
        name = meta.Get(key) if meta is not None else None
        if block is None:
            continue
        if name == "internalMesh":
            yield "", block
        elif name == "boundary" and isinstance(block, vtkMultiBlockDataSet):
            for at in range(block.GetNumberOfBlocks()):
                patch: Any = block.GetBlock(at)  # Any: the stubs say vtkDataObject
                entry = block.GetMetaData(at)
                if patch is not None and patch.GetNumberOfCells() > 0:
                    yield str(entry.Get(key) if entry is not None else f"patch{at}"), patch


def write_vtk(
    job_dir: Path, folder: Path, times: str, progress: Callable[[float], None], stop: Stop
) -> Iterator[Path]:
    """Write the case as VTK XML files into ``folder``, yielding each one; the ``.pvd`` is last.

    One reader goes through the times, so the mesh is read once. The fields are the case's own, at
    the cells as solved and at the points (the reader's average), in the case's own units.
    """
    from vtkmodules.vtkIOXML import vtkXMLPolyDataWriter, vtkXMLUnstructuredGridWriter

    reader = open_case(job_dir, patches=True, internal=True)
    available = all_times(reader)
    if times == "none" or not available:
        wanted: list[float | None] = [None]
    else:
        wanted = [available[-1]] if times == "latest" else list(available)
    entries: list[str] = []
    for step, time in enumerate(wanted):
        if time is not None:
            reader.UpdateTimeStep(time)
        label = "mesh" if time is None else f"{time:.12g}"
        taken: set[str] = set()
        for patch, data in _blocks(reader):
            if stop():
                raise ExportCancelled("the export was cancelled")
            volume = patch == ""
            writer = vtkXMLUnstructuredGridWriter() if volume else vtkXMLPolyDataWriter()
            word = "volume" if volume else f"patch_{_file_word(patch, taken)}"
            path = folder / label / f"{word}.{'vtu' if volume else 'vtp'}"
            path.parent.mkdir(exist_ok=True)
            writer.SetFileName(str(path))
            writer.SetInputData(data)
            writer.SetDataModeToAppended()
            writer.EncodeAppendedDataOff()
            if writer.Write() != 1 or not path.is_file():
                raise OSError(f"VTK could not write {path.name}")
            entries.append(
                f'    <DataSet timestep="{0.0 if time is None else time:.12g}" '
                f"group={quoteattr('volume' if volume else 'boundary')} "
                f"name={quoteattr(patch or 'volume')} "
                f"file={quoteattr(path.relative_to(folder).as_posix())}/>"
            )
            yield path
        progress((step + 1) / len(wanted))
    collection = folder / "results.pvd"
    lines = [
        '<?xml version="1.0"?>',
        '<VTKFile type="Collection" version="0.1" byte_order="LittleEndian">',
        "  <Collection>",
        *entries,
        "  </Collection>",
        "</VTKFile>",
    ]
    collection.write_text(os.linesep.join(lines) + os.linesep, encoding="utf-8", newline="")
    yield collection
