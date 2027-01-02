"""The reads of a finished job that need VTK, as they run in the reader process.

VTK's Python wrappers hold the interpreter's lock inside every call, and the calls on a solved case
are long: opening one of 100 k cells is 1.4 s in one call (measured 2026-12-30). A thread does not
help, because no other thread of the process runs meanwhile, and the local agent lives in the
server's process: the whole app stood still while a run's results were read. So the agent answers
these methods through `stokes_agent.reader_process`, which runs the functions below in a process of
its own (ADR-0075).

Each takes and answers plain values (msgpack: text, numbers, bytes, lists, maps). An artifact is
written here, in the job's folder, and only its name, size and digest go back; **the agent records
it**, because the record of what the agent wrote is the server side's (`JobStore.record_artifact`).
The checks on what a client asked for stay there too, before any process is started.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

SURFACES = "surfaces.stkmsh"
FIELDS = "fields.stkfld"

Answer = dict[str, Any]  # Any: msgpack-able values
Progress = Callable[[str, float], None]
Stop = Callable[[], bool]


def _written(job_dir: Path, name: str, data: bytes, what: str) -> Answer:
    """Write an artifact, refused when it is too large to send."""
    from stokes_agent import extract

    if len(data) > extract.MAX_ARTIFACT_BYTES:
        raise extract.AgentTooLarge(
            f"{what} would be {len(data) / 2**30:.1f} GiB",
            details={"job": job_dir.name, "bytes": len(data)},
        )
    written = extract.write_artifact(job_dir, name, data)
    return {"artifact": name, "size": written["size"], "sha256": written["sha256"]}


def surfaces(job_dir: str) -> Answer:
    """The mesh's boundary patches as an artifact (`extract.extract_surfaces`)."""
    from stokes_agent import extract

    folder = Path(job_dir)
    data, header = extract.extract_surfaces(folder)
    return _written(folder, SURFACES, data, "the surfaces artifact") | {
        "patches": header["patches"]
    }


def point_fields(
    job_dir: str,
    mesh_dir: str,
    surface_patches: list[Any],  # Any: the surfaces artifact's own header entries
    plane: dict[str, Any] | None,
    engine: str | None,
    time: float | None,
) -> Answer:
    """The point fields on every patch and one cut plane (`extract.extract_fields`)."""
    from stokes_agent import extract

    folder = Path(job_dir)

    def drawn() -> dict[str, Any]:
        found = extract.unpack_artifact(extract.artifact_bytes(Path(mesh_dir), SURFACES))[1]
        return {patch: arrays["points"] for patch, arrays in found.items()}

    data, header = extract.extract_fields(
        folder, {"patches": surface_patches}, plane, engine=engine, time=time, drawn=drawn
    )
    return _written(folder, FIELDS, data, "the artifact") | {
        "time": header["time"],
        "times": header.get("times") or [],
        "units": header.get("units") or {},
        "patches": [
            {
                "name": entry["name"],
                "index": entry["index"],
                "points": entry["points"],
                "fields": list(entry["fields"]),
            }
            for entry in header["patches"]
        ],
        "slice": _counts(header) if header["slice"] is not None else None,
    }


def _counts(header: dict[str, Any]) -> dict[str, int]:
    cut = header.get("slice") or {}
    return {key: cut.get(key, 0) for key in ("points", "triangles", "edges")}


def _packed_cut(
    folder: Path, name: str, cut: dict[str, Any], engine: str | None, what: str
) -> Answer:
    """A cut as an artifact of its own. **Packed here, not sent as arrays**: `pack_fields` makes
    exactly what the `.stkfld` reader understands, with no patches, and the server fetches it by
    name with its size and digest checked, as it does a run's fields."""
    from stokes_agent import extract

    time = cut.get("time", 0.0)
    if extract.discovers(engine):
        names = sorted(cut.get("fields") or {})
        units = dict(extract.case_units(folder, float(time), names))
    else:
        units = dict(extract.units_for(engine))
    data, header = extract.pack_fields([], cut, time, units)
    return _written(folder, name, data, what) | {"time": header["time"], "counts": _counts(header)}


def plane_cut(
    job_dir: str,
    name: str,
    origin: list[float],
    normal: list[float],
    engine: str | None,
    time: float | None,
) -> Answer:
    """One plane through a solved case, as the artifact `name` (`extract.cut_slice`)."""
    from stokes_agent import extract

    folder = Path(job_dir)
    cut = extract.cut_slice(folder, origin, normal, time, engine=engine)
    return _packed_cut(folder, name, cut, engine, "the cut")


def iso_cut(
    job_dir: str, name: str, field: str, value: float, engine: str | None, time: float | None
) -> Answer:
    """The surface where a field takes a value, as the artifact `name` (`extract.cut_iso`)."""
    from stokes_agent import extract

    folder = Path(job_dir)
    cut = extract.cut_iso(folder, field, value, time, engine=engine)
    return _packed_cut(folder, name, cut, engine, "the surface")


def trace(job_dir: str, seeds: list[list[float]] | None, options: dict[str, Any]) -> Answer:
    """Streamlines through the volume (`trace.trace_case`, whose keywords `options` are)."""
    import numpy as np

    from stokes_agent.trace import trace_case

    given = None if seeds is None else np.asarray(seeds, dtype=float)
    return trace_case(Path(job_dir), given, **options)


def sample(job_dir: str, count: int, time: float | None, engine: str | None) -> Answer:
    """The velocity on an even lattice (`sample.sample_case`)."""
    from stokes_agent.sample import sample_case

    return sample_case(Path(job_dir), count, time=time, engine=engine)


def mesh_cut(job_dir: str, origin: list[float], normal: list[float], by_type: bool) -> Answer:
    """The mesh's cells where a plane cuts them (`meshcut.cut_mesh`). The mesh stays open in this
    process for the next plane."""
    from stokes_agent.meshcut import cut_mesh

    return cut_mesh(Path(job_dir), origin, normal, by_type=by_type)


def les_check(job_dir: str, time: float | None, smallest: float) -> Answer:
    """Whether the mesh is fine enough for an LES, in sums over the volume (`eddies.check`)."""
    from stokes_agent.eddies import check

    return check(Path(job_dir), time, smallest)


def mesh_fidelity(
    job_dir: str,
    cad_files: list[str],
    characteristic_length: float,
    cad_volume: float | None,
    cell_size: float | None,
) -> Answer:
    """How far the mesh's boundary is from the staged surfaces it was made from, all of them
    together (`fidelity.measure`)."""
    import numpy as np

    from stokes_agent import extract, fidelity

    points: list[Any] = []
    triangles: list[Any] = []
    offset = 0
    for path in cad_files:
        cad_p, cad_t = extract.read_stl(Path(path))
        points.append(cad_p)
        # **Indices are per file**, so each surface's triangles are shifted by the points
        # already collected or every surface after the first refers to the wrong vertices.
        triangles.append(cad_t + offset)
        offset += len(cad_p)
    measured = fidelity.measure(
        mesh_points=extract.boundary_points(Path(job_dir)),
        mesh_triangles=[],
        cad_points=np.concatenate(points, axis=0),
        cad_triangles=np.concatenate(triangles, axis=0),
        characteristic_length=characteristic_length,
        cad_volume=cad_volume,
        cell_size=cell_size,
    )
    return measured.to_json()


def export(
    job_dir: str,
    token: str,
    include: list[str],
    times: str,
    fluent: dict[str, Any] | None,
    *,
    progress: Progress,
    stop: Stop,
) -> Answer:
    """Parts of a finished job in one zip (`export.pack`)."""
    from stokes_agent.export import pack

    return pack(Path(job_dir), token, include, times, progress, stop, fluent)


#: What the reader process answers, by name.
READS: dict[str, Callable[..., Answer]] = {
    "surfaces": surfaces,
    "point_fields": point_fields,
    "plane_cut": plane_cut,
    "iso_cut": iso_cut,
    "trace": trace,
    "sample": sample,
    "mesh_cut": mesh_cut,
    "mesh_fidelity": mesh_fidelity,
    "les_check": les_check,
    "export": export,
}
#: Those that report how far they are and can be stopped.
STOPPABLE = frozenset({"export"})


def answer(name: str, params: dict[str, Any], progress: Progress, stop: Stop) -> Answer:
    """Run one read in this process."""
    if name in STOPPABLE:
        return READS[name](**params, progress=progress, stop=stop)
    return READS[name](**params)
