"""``case.export``, ``mesh.export``, ``results.export`` and ``export.*``: files for other programs.

Each writes one new folder (or one ``.zip``) the user chose and returns at once with the export's
id; the work runs on its own thread and reports with ``export.*`` events (`stokes.run.exporter`).
None of them changes the model, so none is journaled. Everything that can be refused is refused
here, before anything is written: no mesh, a set-up that is not complete, a run that is still going,
a target that already holds files.

- ``case.export`` writes a case OpenFOAM runs as it stands: the set-up as it is now with its mesh,
  an imported case, or a run's own case with the times it wrote. A README gives the commands.
- ``mesh.export`` writes the mesh alone: ``polyMesh``, the boundary as STL, the mesh as VTK.
- ``results.export`` writes a run's tables as CSV and, when asked, its fields as VTK files.

``folder`` follows `geometry.export_stl`: ``path`` must lie inside it, and it is the project's
folder when none is given. Contract: docs/engineering/run-schema.md (Exports).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.run.export_case import HostJob
    from stokes.run.exporter import Export

PATH = ParamDef(
    "path",
    "string",
    description="The new folder to write, or a name ending in .zip; relative to the export "
    "folder. It must not exist yet, or be an empty folder.",
)
FOLDER = ParamDef(
    "folder",
    "string",
    required=False,
    description="The existing folder the user chose; path must lie inside it. Default: the project "
    "folder.",
)
WAIT = ParamDef(
    "wait",
    "boolean",
    required=False,
    default=False,
    description="Return when it has finished (scripts); refused on the server, which follows the "
    "export.* events.",
)
RUN = ParamDef("run", "string", required=False, description="A finished run.")
EXPORT = ParamDef(
    "export", "string", required=False, description="The export's id; default: the newest."
)
TIMES = ("none", "latest", "all")
MESH_FORMATS = ("polymesh", "stl", "vtk", "cgns", "su2", "fluent", "fire")
#: How long `wait` waits: the host's own packing limit, twice over for the transfer.
WAIT_LIMIT_S = 7200.0


def _target(ctx: CommandContext, path: str, folder: str | None) -> Path:
    from stokes.geometry.export import contained, export_root
    from stokes.run.exporter import check_target

    root = export_root(ctx.session.project_path, folder)
    target = contained(path, root)
    if target == root:
        raise ValidationError("give the new folder a name", details={"path": path})
    check_target(target)
    return target


def _times(times: str) -> str:
    if times not in TIMES:
        raise ValidationError(
            f"times must be one of {', '.join(TIMES)}", details={"parameter": "times"}
        )
    return times


def _reply(ctx: CommandContext, export: Export, wait: bool) -> dict[str, Any]:  # Any: JSON
    """The export as started, or (``wait``) as it ended; a failure is then raised."""
    from stokes.run.exporter import ExportCancelled, ExportError

    if not wait:
        return export.to_json()
    if not export.done.wait(WAIT_LIMIT_S):
        raise ExportError("the export did not finish in time", details={"export": export.id})
    if export.state == "failed":
        raise ExportError(export.message, code=export.code)
    if export.state == "cancelled":
        raise ExportCancelled("the export was cancelled")
    return export.to_json()


def _wait_allowed(ctx: CommandContext, wait: bool) -> None:
    if wait:
        from stokes.api.commands.run import _refuse_wait_on_the_session_thread

        _refuse_wait_on_the_session_thread(ctx)


def _mesh_job(ctx: CommandContext) -> tuple[HostJob, dict[str, Any]]:  # Any: JSON
    """The current mesh's job on its host, and the mesh's status; refused when there is none."""
    from stokes.mesh.service import MeshService
    from stokes.run.export_case import HostJob
    from stokes.run.exporter import ExportNothing
    from stokes.run.hosts import HostRegistry

    service = MeshService.of(ctx.session)
    status = service.status()
    if status["state"] != "done" or not status["job"]:
        raise ExportNothing("there is no finished mesh to export; generate one first")
    runner = HostRegistry.of(ctx.session).runner(service._host_of(status["result"]))
    return HostJob(runner, str(status["job"])), status


def _finished_run(ctx: CommandContext, run: str | None) -> tuple[HostJob, Any]:  # Any: RunRecord
    from stokes.api.commands.run import _run_host
    from stokes.run.errors import SolveInvalid
    from stokes.run.export_case import HostJob

    record, runner = _run_host(ctx, run)
    if not record.final:
        raise SolveInvalid(
            f"{record.name or record.id} is {record.state}; stop it or wait for it, then export",
            code="run.not_finished",
        )
    return HostJob(runner, record.job), record


def _windows_flags(utility: str, folder: Path) -> list[str]:
    """The `-libs` the agent adds when it launches this utility here (FoamWin only), so the
    README's line is the one that ran; the unquoted form, which every shell passes on."""
    from stokes_agent.jobs import _launch_libs, _mpi_libs

    return _mpi_libs(_launch_libs(utility, folder))


# ------------------------------------------------------------------------------------------- case


@command(
    "case.export",
    params=(
        PATH,
        FOLDER,
        ParamDef(
            "run",
            "string",
            required=False,
            description="A finished run: its own case. Omit it for the set-up as it is now.",
        ),
        ParamDef(
            "case",
            "string",
            required=False,
            description="An imported OpenFOAM case (a foam_case node), as it would be staged.",
        ),
        ParamDef(
            "times",
            "string",
            required=False,
            default="none",
            description="With run: the written times to take along: none, latest or all.",
        ),
        WAIT,
    ),
    mutates=False,
)
def case_export(
    ctx: CommandContext,
    path: str,
    folder: str | None = None,
    run: str | None = None,
    case: str | None = None,
    times: str = "none",
    wait: bool = False,
) -> dict[str, Any]:  # Any: JSON
    """Write a complete OpenFOAM case: ``0``, ``constant`` with the mesh, ``system`` and a README
    with the commands that run it.

    Answers `{export, kind, label, state, path, ...}` at once; `export.done` follows with `files`,
    `bytes` and `notes`. The set-up must be one `run.start` accepts: the same refusals come back
    (`solve.no_mesh`, `solve.mesh_stale`, ...). Also `export.target_exists`, `export.busy`,
    `run.not_finished`.
    """
    _wait_allowed(ctx, wait)
    if run is not None and case is not None:
        raise ValidationError("give run or case, not both")
    if _times(times) != "none" and run is None:
        raise ValidationError("only a run has written times to take along")
    target = _target(ctx, path, folder)
    if run is not None:
        export = _export_run_case(ctx, run, times, target)
    elif case is not None:
        export = _export_imported_case(ctx, case, target)
    else:
        export = _export_setup(ctx, target)
    return _reply(ctx, export, wait)


def _export_setup(ctx: CommandContext, target: Path) -> Export:
    """The set-up as it is now: the case `run.start` would stage, beside the current mesh."""
    from stokes.api.commands.run import _mesh_status, _settings
    from stokes.run.executors import case_for
    from stokes.run.export_case import fetch, readme, write_files, write_readme
    from stokes.run.exporter import ExportService
    from stokes.run.snapshot import build_solve_snapshot

    snap = build_solve_snapshot(ctx.session, _settings(ctx), _mesh_status(ctx))
    source, status = _mesh_job(ctx)
    files, steps = case_for(snap)
    name = ctx.session.require_project().name
    facts = [
        "Written by Stokes from the set-up as it was; it has not been run.",
        f"Engine: {snap.engine}. Mesh: {status['cells']:,} cells. Units: SI, as OpenFOAM reads.",
    ]

    def work(export: Export) -> None:
        fetch(export, source, ["mesh"], "none", 0.85)
        write_files(export, files)
        write_readme(
            export, readme(f"{name}: OpenFOAM case", facts, steps, export.folder, _windows_flags)
        )

    return ExportService.of(ctx.session).start("case", "OpenFOAM case", target, work)


def _export_run_case(ctx: CommandContext, run: str, times: str, target: Path) -> Export:
    """A finished run's own case, as its host holds it."""
    from stokes.run.export_case import fetch, readme, write_readme
    from stokes.run.exporter import ExportService

    source, record = _finished_run(ctx, run)
    name = ctx.session.require_project().name
    facts = [
        f"Written by Stokes from {record.name or record.id} ({record.state}, "
        f"{record.iterations} {'time steps' if record.transient else 'iterations'}).",
        f"Engine: {record.engine}. Written times taken along: {times}. Units: SI, as OpenFOAM "
        "reads.",
        "The mesh is in constant/polyMesh: a step below that makes a mesh has already been done.",
    ]

    def work(export: Export) -> None:
        steps = source.runner.call("job.status", job=source.job, timeout=60.0).get("steps") or []
        fetch(export, source, ["case"], times, 0.9)
        write_readme(
            export, readme(f"{name}: OpenFOAM case", facts, steps, export.folder, _windows_flags)
        )

    return ExportService.of(ctx.session).start("case", "OpenFOAM case", target, work)


def _export_imported_case(ctx: CommandContext, case: str, target: Path) -> Export:
    """An imported case with its edits, as a run would stage it: nothing comes from a host."""
    from stokes.api.commands.case import _case_node, _project_folder
    from stokes.api.commands.run import _case_cores
    from stokes.run.export_case import readme, write_files, write_readme
    from stokes.run.exporter import ExportService
    from stokes.run.external import plan_case

    node, home, cores = _case_node(ctx, case), _project_folder(ctx), _case_cores(ctx)

    def work(export: Export) -> None:
        plan = plan_case(home, node, cores=cores)
        export.progress("pack", 0.3)
        write_files(export, plan.files)
        facts = ["Written by Stokes from an imported case, with the edits made in Stokes."]
        write_readme(
            export,
            readme(f"{node.name}: OpenFOAM case", facts, plan.steps, export.folder, _windows_flags),
        )

    return ExportService.of(ctx.session).start("case", "OpenFOAM case", target, work)


# ------------------------------------------------------------------------------------------- mesh


@command(
    "mesh.export",
    params=(
        PATH,
        FOLDER,
        ParamDef(
            "formats",
            "array",
            required=False,
            description="Any of polymesh (constant/polyMesh), stl (one file per boundary patch, "
            "metres), vtk (the mesh for ParaView), fluent (an Ansys Fluent .msh, each domain and "
            "boundary under its own name), fire (AVL FIRE, one region), cgns and su2 (these three "
            "need StokesMesh on the mesh's host). Default: polymesh.",
        ),
        WAIT,
    ),
    mutates=False,
)
def mesh_export(
    ctx: CommandContext,
    path: str,
    folder: str | None = None,
    formats: list[Any] | None = None,
    wait: bool = False,
) -> dict[str, Any]:  # Any: JSON
    """Write the current mesh alone, in the formats asked for, in metres.

    Answers as `case.export` does. Refused with `export.nothing` when there is no finished mesh, or
    when STL is asked for and the mesh's surfaces are not in the project's cache.
    """
    from stokes.run.export_case import fetch, readme, write_readme
    from stokes.run.exporter import ExportService
    from stokes.run.fluent_zones import facts as fluent_facts
    from stokes.run.fluent_zones import fluent_zones

    _wait_allowed(ctx, wait)
    wanted = list(dict.fromkeys(formats or ["polymesh"]))
    if any(item not in MESH_FORMATS for item in wanted):
        raise ValidationError(
            f"formats are {', '.join(MESH_FORMATS)}", details={"parameter": "formats"}
        )
    target = _target(ctx, path, folder)
    source, status = _mesh_job(ctx)
    surfaces = _mesh_surfaces(ctx, str(status["result"])) if "stl" in wanted else None
    facts = [f"Written by Stokes: {status['cells']:,} cells, lengths in metres."]
    if status["stale"]:
        facts.append("The model has changed since this mesh was made.")
    if "polymesh" in wanted:
        facts.append("constant/polyMesh goes into an OpenFOAM case's constant folder.")
    if "stl" in wanted:
        facts.append("boundary holds one STL per boundary patch.")
    if "vtk" in wanted:
        facts.append("Open VTK/results.pvd in ParaView.")
    if "cgns" in wanted:
        facts.append("mesh.cgns holds polyhedral cells (NGON_n, NFACE_n), CGNS 4.0 on HDF5.")
    if "su2" in wanted:
        facts.append("mesh.su2: any polyhedra were cut into tetrahedra and pyramids for SU2.")
    if "fire" in wanted:
        facts.append("mesh.fpma is for AVL FIRE: every boundary is a named selection.")
    name = ctx.session.require_project().name
    zones = fluent_zones(ctx.session, status) if "fluent" in wanted else None
    include = [{"polymesh": "mesh"}.get(item, item) for item in wanted if item != "stl"]

    def work(export: Export) -> None:
        if include:
            reply = fetch(export, source, include, "none", 0.85, zones)
            facts.extend(fluent_facts(reply.get("formats") or {}))
        if surfaces is not None:
            _write_boundary(export, *surfaces)
        write_readme(export, readme(f"{name}: mesh", facts))

    return _reply(ctx, ExportService.of(ctx.session).start("mesh", "Mesh", target, work), wait)


def _mesh_surfaces(
    ctx: CommandContext, result: str
) -> tuple[memoryview, dict[str, Any]]:  # Any: the file's JSON header
    """The mesh's boundary from the project's cache, which the view already draws."""
    from stokes.mesh.service import MeshService
    from stokes.run.exporter import ExportNothing

    project = ctx.session.require_project()
    service = MeshService.of(ctx.session)
    for node in project.get(result).children:
        found = service._patch_source(node.id)
        if found is not None:
            return found[1], found[2]
    raise ExportNothing("the mesh's surfaces are not in the project's cache; generate it again")


def _write_boundary(
    export: Export, data: memoryview, header: dict[str, Any]
) -> None:  # Any: JSON header
    import numpy as np

    from stokes.geometry.export import Solid, solid_name, write_stl
    from stokes.mesh.surfaces import patch_arrays

    folder, taken = export.folder / "boundary", set[str]()
    folder.mkdir()
    for index, patch in enumerate(header["patches"]):
        export.check()
        positions, triangles, _edges = patch_arrays(data, header, index)
        if triangles.shape[0] == 0:
            continue
        corners = np.ascontiguousarray(positions[triangles], dtype=np.float32)
        solid = Solid(solid_name(str(patch.get("name") or f"patch{index}"), taken), corners)
        write_stl(folder / f"{solid.name}.stl", folder, [solid], binary=True)


# ---------------------------------------------------------------------------------------- results


@command(
    "results.export",
    params=(
        PATH,
        FOLDER,
        RUN,
        ParamDef(
            "tables",
            "boolean",
            required=False,
            default=True,
            description="CSV tables: surface averages, streams, monitors and residuals.",
        ),
        ParamDef(
            "points",
            "boolean",
            required=False,
            default=False,
            description="Also one CSV per surface with every point's position and field values.",
        ),
        ParamDef(
            "fields",
            "string",
            required=False,
            default="none",
            description="The fields as VTK files for ParaView: none, latest or all times.",
        ),
        WAIT,
    ),
    mutates=False,
)
def results_export(
    ctx: CommandContext,
    path: str,
    folder: str | None = None,
    run: str | None = None,
    tables: bool = True,
    points: bool = False,
    fields: str = "none",
    wait: bool = False,
) -> dict[str, Any]:  # Any: JSON
    """Write a finished run's numbers as CSV (SI, units in the header) and its fields as VTK.

    The surface tables are at the time the results show. Answers as `case.export` does. A table the
    run has no data for is left out and named in `notes`.
    """
    from stokes.api.commands.export_results import tables_work
    from stokes.run.export_case import fetch, readme, write_readme
    from stokes.run.exporter import ExportNothing, ExportService

    _wait_allowed(ctx, wait)
    if fields not in TIMES:
        raise ValidationError(
            f"fields must be one of {', '.join(TIMES)}", details={"parameter": "fields"}
        )
    if not tables and not points and fields == "none":
        raise ExportNothing("choose tables, points or fields to export")
    target = _target(ctx, path, folder)
    source, record = _finished_run(ctx, run)
    write_tables = tables_work(ctx, source, record, tables, points) if tables or points else None
    name = ctx.session.require_project().name
    facts = [
        f"Written by Stokes from {record.name or record.id} ({record.state}).",
        "CSV values are in SI units, named in each header; an empty cell has no value.",
    ]
    if fields != "none":
        facts.append("Open VTK/results.pvd in ParaView. The fields are in the solver's own units.")

    def work(export: Export) -> None:
        if write_tables is not None:
            write_tables(export, 0.3 if fields != "none" else 0.9)
        if fields != "none":
            fetch(export, source, ["vtk"], fields, 0.9)
        if not any(export.folder.iterdir()):
            raise ExportNothing("this run has none of the tables asked for")
        write_readme(export, readme(f"{name}: results", [*facts, *export.notes]))

    return _reply(
        ctx, ExportService.of(ctx.session).start("results", "Results", target, work), wait
    )


# --------------------------------------------------------------------------------------- export.*


@command("export.status", params=(EXPORT,), mutates=False)
def export_status(ctx: CommandContext, export: str | None = None) -> dict[str, Any]:  # Any: JSON
    """How an export is doing: `{export, kind, label, state, stage, fraction, path, files, bytes,
    notes, code, message}`, with `state` running, done, failed or cancelled."""
    from stokes.run.exporter import ExportService

    return ExportService.of(ctx.session).get(export).to_json()


@command("export.cancel", params=(EXPORT,), mutates=False)
def export_cancel(ctx: CommandContext, export: str | None = None) -> dict[str, Any]:  # Any: JSON
    """Stop a running export: `{cancelled}`. Nothing it wrote is left; `export.cancelled` follows"""
    from stokes.run.exporter import ExportService

    return {"cancelled": ExportService.of(ctx.session).cancel(export)}
