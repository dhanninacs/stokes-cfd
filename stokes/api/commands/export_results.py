"""The CSV tables of `results.export`: what is read on the session thread and what on the worker.

The streams table, the density and the surfaces' names are read when the command runs (they walk the
tree and ask the material); the rest - the surface integrals over every patch, the monitors and the
residual history, which come from the host - runs on the export's thread from caches that do not
change under a finished run.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext
from stokes.errors import StokesError
from stokes.log import fields, get_logger

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.commands.results import _Loaded
    from stokes.run.export_case import HostJob
    from stokes.run.exporter import Export

log = get_logger(__name__)

#: The most points one surface's CSV holds; a spreadsheet reads about a million rows.
MAX_POINT_ROWS = 2_000_000
#: The columns of `surfaces.csv` taken from `surface_integrals`, with their units (None: the
#: field's own).
_AREA = (("area", "m2"), ("flow_rate", "m3/s"), ("mass_flow", "kg/s"))
_VALUE = (
    "area_avg",
    "mass_avg",
    "facet_min",
    "facet_max",
    "vertex_min",
    "vertex_max",
    "std_dev",
    "integral",
)


def tables_work(
    ctx: CommandContext, source: HostJob, record: Any, tables: bool, points: bool
) -> Callable[[Export, float], None]:  # Any: RunRecord
    """Read what needs the session now; the function returned writes the files on the worker."""
    from stokes.api.commands.results import _density, _patch_nodes, _run_fields
    from stokes.api.commands.results_streams import results_streams

    streams: dict[str, Any] | None = None
    notes: list[str] = []
    if tables:
        try:
            streams = results_streams(ctx, run=record.id)
        except StokesError as exc:
            notes.append(f"No streams table: {exc.message}.")
    refs: list[str] = []
    rho: float | None = None
    try:
        _run, _data, header = _run_fields(ctx, record.id)
    except StokesError as exc:
        notes.append(f"No surface tables: {exc.message}.")
    else:
        refs = [node.id for node in _patch_nodes(ctx)]
        slice_entry = header.get("slice")
        if isinstance(slice_entry, dict) and int(slice_entry.get("triangles") or 0) > 0:
            refs.append("slice")
        rho = _density(ctx, None)
        notes.append(f"The surface tables are at time {header.get('time')}.")

    def work(export: Export, end: float) -> None:
        export.notes.extend(notes)
        start = export.fraction
        surfaces = _surfaces(ctx, export, record.id, refs)
        if tables:
            _surface_table(export, surfaces, rho)
        export.progress("tables", start + (end - start) * 0.4)
        if points:
            _point_tables(export, surfaces)
        export.progress("tables", start + (end - start) * 0.6)
        if tables:
            _run_tables(export, source, streams)
        export.progress("tables", end)

    return work


def _surfaces(ctx: CommandContext, export: Export, run: str, refs: list[str]) -> list[_Loaded]:
    from stokes.api.commands.results import _load

    found = []
    for ref in refs:
        export.check()
        try:
            found.append(_load(ctx, run, ref, None))
        except StokesError as exc:
            log.info("a surface was left out of an export", extra=fields(surface=ref, why=str(exc)))
    return found


def _scalars(loaded: _Loaded) -> list[tuple[str, Any, str]]:  # Any: arrays
    """Every field of a surface as scalars: a vector by its components (its magnitude is a field
    of its own)."""
    out: list[tuple[str, Any, str]] = []
    for name, values in loaded.fields.items():
        units = loaded.units.get(name, "")
        if values.ndim == 1:
            out.append((name, values, units))
        else:
            axes = "xyz" if values.shape[1] == 3 else [str(i) for i in range(values.shape[1])]
            out.extend((f"{name}_{axis}", values[:, i], units) for i, axis in enumerate(axes))
    return out


def _surface_table(export: Export, surfaces: list[_Loaded], rho: float | None) -> None:
    """``surfaces.csv``: a row per surface and field, as `results.surface_integrals` reports it."""
    import numpy as np

    from stokes.api.commands.results import _velocity
    from stokes.post.integrals import surface_integrals
    from stokes.run.export_tables import header, write_csv

    rows: list[list[Any]] = []
    for loaded in surfaces:
        for name, values, units in _scalars(loaded):
            export.check()
            row = surface_integrals(
                loaded.surface, np.asarray(values, dtype=np.float64), _velocity(loaded), rho
            )
            rows.append(
                [
                    loaded.surface.name,
                    *(row.get(key) for key, _unit in _AREA),
                    name,
                    units,
                    *(row.get(key) for key in _VALUE),
                ]
            )
    if rows:
        columns = [
            "surface",
            *(header(key, unit) for key, unit in _AREA),
            "field",
            "field_units",
            *_VALUE[:-1],
            "integral [field_units m2]",
        ]
        write_csv(export.folder / "surfaces.csv", columns, rows)


def _point_tables(export: Export, surfaces: list[_Loaded]) -> None:
    """``points/<surface>.csv``: every point's position and every field's value there."""
    import numpy as np

    from stokes.run.export_tables import file_name, header, write_csv

    taken: set[str] = set()
    for loaded in surfaces:
        export.check()
        count = int(loaded.surface.positions.shape[0])
        if count == 0:
            continue
        if count > MAX_POINT_ROWS:
            export.notes.append(
                f"{loaded.surface.name} has {count:,} points, too many for a CSV; export the "
                "fields for ParaView instead."
            )
            continue
        scalars = _scalars(loaded)
        table = np.column_stack([loaded.surface.positions, *(v for _n, v, _u in scalars)])
        columns = [*(header(a, "m") for a in "xyz"), *(header(n, u) for n, _v, u in scalars)]
        export.need_space(count * len(columns) * 24)
        # `.tolist()` per block: Python floats of a whole surface at once are gigabytes.
        blocks = (table[i : i + 10_000].tolist() for i in range(0, count, 10_000))
        rows = (row for block in blocks for row in _checked(export, block))
        write_csv(export.folder / "points" / file_name(loaded.surface.name, taken), columns, rows)


def _checked(export: Export, block: list[Any]) -> list[Any]:
    export.check()
    return block


def _run_tables(export: Export, source: HostJob, streams: dict[str, Any] | None) -> None:
    """``streams.csv``, ``residuals.csv`` and ``monitors/*.csv``, the last two from the host."""
    from stokes.run.executors import _read_history, read_whole
    from stokes.run.export_tables import (
        file_name,
        monitor_table,
        residual_table,
        streams_table,
        write_csv,
    )
    from stokes.run.monitors import is_table, monitor_name

    if streams is not None:
        write_csv(export.folder / "streams.csv", *streams_table(streams))
    blocks = _read_history(source.runner, source.job)
    if blocks:
        write_csv(export.folder / "residuals.csv", *residual_table(blocks))
    reply = source.runner.call("job.outputs", job=source.job, timeout=60.0)
    taken: set[str] = set()
    for item in reply.get("files") or []:
        export.check()
        path = str(item.get("path") or "")
        text = read_whole(source.runner, source.job, path) if is_table(path) else None
        columns, rows = monitor_table(text or "")
        if rows:
            name = monitor_name(path).rsplit(".", 1)[0]
            write_csv(export.folder / "monitors" / file_name(name, taken), columns, rows)
