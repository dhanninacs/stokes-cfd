"""A finished mesh in other programs' file formats, for an export (ADR-0070).

A Fluent mesh is written here, by `stokes_agent.fluent_mesh`: every host can make one. CGNS and SU2
files are written by StokesMesh's `stokesmesh`, a separate GPL program that is run on the job's own
folder, and AVL FIRE's by cfMesh's `meshToFPMA`, which writes into the case it is run in and so gets
a copy of the mesh. Nothing of their code is here: an argument list goes in, files come out. Every
path is one this module makes, inside the job's folder.

SU2 knows only tetrahedra, pyramids, prisms and hexahedra, so a mesh with other cells is first cut
into those, in a copy. The job's own mesh is never changed.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

from stokes.errors import StokesError

#: Format -> the file it is written as.
FORMATS: dict[str, str] = {
    "cgns": "mesh.cgns",
    "su2": "mesh.su2",
    "fluent": "mesh.msh",
    "fire": "mesh.fpma",
}
TOOL = "stokesmesh"
FIRE_TOOL = "meshToFPMA"
#: Seconds one conversion may take. 630,000 cells took about 10.
TIMEOUT_S = 3600.0


class MeshFileError(StokesError):
    """The mesh could not be written in a format."""

    code = "agent.mesh_format"


def write_formats(
    job_dir: Path,
    scratch: Path,
    formats: list[str],
    stop: Callable[[], bool],
    fluent: Mapping[str, Any] | None = None,  # Any: the client's JSON
    said: dict[str, Any] | None = None,
) -> Iterator[Path]:
    """Each asked-for file, written into ``scratch``, one at a time so it can be packed and removed.

    ``fluent`` is what the client knows of the zones (`_write_fluent`); what the file then holds is
    put in ``said``. Raises `MeshFileError` when a format needs StokesMesh and the host has none, or
    it refuses the mesh.
    """
    if "fluent" in formats:
        target = scratch / FORMATS["fluent"]
        held = _write_fluent(job_dir, target, fluent or {}, stop)
        if said is not None:
            said["fluent"] = held
        yield target
    if "fire" in formats:
        yield _write_fire(job_dir, scratch, stop)
    others = [name for name in formats if name not in ("fluent", "fire")]
    if not others:
        return
    program, environment = _tool(TOOL)
    for name in others:
        source = job_dir
        if name == "su2":
            source = scratch / "standard"
            _run(program, ["convert", str(job_dir), "--standard-shapes", "-o", str(source)],
                 scratch, environment, stop)  # fmt: skip
        target = scratch / FORMATS[name]
        solids = _solids(job_dir, fluent or {}) if name == "cgns" else []
        _run(program, ["export", str(source), f"--{name}", str(target), *solids],
             scratch, environment, stop)  # fmt: skip
        if not target.is_file():
            raise MeshFileError(f"no {FORMATS[name]} was written")
        yield target


def _solids(job_dir: Path, zones: Mapping[str, Any]) -> list[str]:
    """What tells StokesMesh which cell zones are solid: it refuses a name the mesh has not."""
    from stokes_agent import fluent_mesh

    named = zones.get("solids", [])
    if not isinstance(named, list) or not named:
        return []
    found = sorted(fluent_mesh.zone_names(job_dir).intersection(map(str, named)))
    return ["--solids", ",".join(found)] if found else []


def _write_fluent(
    job_dir: Path, target: Path, zones: Mapping[str, Any], stop: Callable[[], bool]
) -> dict[str, Any]:
    """The Fluent mesh. ``zones`` may hold ``types`` (patch -> Fluent zone type), ``solids`` (the
    solid regions' names) and ``rest`` (the name for cells of no named set)."""
    from stokes_agent import fluent_mesh

    types, solids, rest = zones.get("types", {}), zones.get("solids", []), zones.get("rest", "")
    if (
        not isinstance(types, dict)
        or not all(isinstance(k, str) and v in fluent_mesh.FACE_TYPES for k, v in types.items())
        or not isinstance(solids, list)
        or not all(isinstance(name, str) for name in solids)
        or not isinstance(rest, str)
    ):
        raise ValueError("fluent must hold types by patch, the solid regions and a name")
    made = fluent_mesh.write(
        fluent_mesh.read(job_dir),
        target,
        types=types,
        solids=set(solids),
        rest=rest or "fluid",
        stop=stop,
    )
    return {"domains": made.domains, "zones": made.zones}


def _write_fire(job_dir: Path, scratch: Path, stop: Callable[[], bool]) -> Path:
    """The mesh in AVL FIRE's own text format, every boundary a named selection."""
    program, environment = _tool(FIRE_TOOL)
    mesh, control = job_dir / "constant" / "polyMesh", job_dir / "system" / "controlDict"
    if not (mesh / "points").exists() and not (mesh / "points.gz").exists():
        raise MeshFileError("the mesh is in several regions, and a FIRE file holds one")
    case = scratch / "fire"
    (case / "system").mkdir(parents=True)
    try:
        shutil.copyfile(control, case / "system" / "controlDict")
        shutil.copytree(mesh, case / "constant" / "polyMesh")
        _run(program, [], case, environment, stop)
        made = case / "FPMA" / "convertedMesh.fpma"
        if not made.is_file():
            raise MeshFileError(f"no {FORMATS['fire']} was written")
        return made.replace(scratch / FORMATS["fire"])
    finally:
        shutil.rmtree(case, ignore_errors=True)


def _tool(name: str) -> tuple[str, dict[str, str]]:
    from stokes_agent.engine_env import missing_utility_reason, resolve_engine, resolve_utility

    env = resolve_engine()
    program = resolve_utility(env, name)
    if program is None:
        raise MeshFileError(missing_utility_reason(env, name))
    return program, dict(env.env)


def _run(
    program: str,
    arguments: list[str],
    folder: Path,
    environment: dict[str, str],
    stop: Callable[[], bool],
) -> None:
    """Run the program to its end, or until the export is cancelled."""
    from stokes_agent.export import ExportCancelled

    log = folder / "convert.log"
    with log.open("wb") as out:
        process = subprocess.Popen(  # noqa: S603 - a resolved program, paths made here, no shell
            [program, *arguments],
            cwd=folder,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        deadline = time.monotonic() + TIMEOUT_S
        try:
            while process.poll() is None:
                if stop():
                    raise ExportCancelled("the export was cancelled")
                if time.monotonic() > deadline:
                    raise MeshFileError(f"writing the mesh took over {TIMEOUT_S / 60:.0f} minutes")
                time.sleep(0.05)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if process.returncode != 0:
        said = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        raise MeshFileError(
            said[-1][:300] if said else f"{Path(program).stem} stopped with {process.returncode}"
        )
