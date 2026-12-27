"""`compare.*`: meshes and runs looked at side by side, at one plane.

`compare.sources` lists what there is, `compare.cut` answers one of them at a plane (the app's
Side by side window draws two), and `compare.page` writes several into one HTML file that opens in
any browser, to look inside and to send to somebody. The numbers beside each other are
`run.compare`; this is the picture.

A cut is made off the session thread, so a command answers `cutting` until it is in: ask again.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext, ParamDef, command

if TYPE_CHECKING:
    from stokes.post.side_by_side import Side

#: Sources in one page: enough for a study's meshes, few enough for a page that opens quickly.
MAX_SOURCES = 8

#: What a page calls the common fields, for a reader who does not know a solver's names.
WORDS = {"U": "speed", "U_mag": "speed", "p": "pressure", "p_rgh": "pressure", "T": "temperature"}

SOURCE = ParamDef(
    "source", "string", description="A mesh or a run by its id; compare.sources has them."
)
AXIS = ParamDef("axis", "string", description="The plane's normal: 'x', 'y' or 'z'.")
OFFSET = ParamDef(
    "offset",
    "any",
    required=False,
    description="Where along the axis, as a length: '2 [mm]', or a bare number in metres. "
    "Default: the middle of the model.",
)
FIELD = ParamDef(
    "field",
    "string",
    required=False,
    description="For runs: the field to colour by, for example 'p', 'U' (its size) or 'T'.",
)


def _mesh_entry(node: Any, in_use: Any) -> dict[str, Any]:  # Any: Node, Node or None
    from stokes.mesh.catalogue import MESHERS

    mesher = str(node.params.get("mesher") or "")
    label = next((s.label for s in MESHERS if s.id == mesher), mesher or node.name)
    cells = int(node.params.get("cells") or 0)
    return {
        "id": str(node.id),
        "label": f"{label}, {cells:,} cells",
        "cells": cells,
        "active": in_use is not None and node.id == in_use.id,
    }


def _finished_meshes(ctx: CommandContext) -> list[tuple[Any, dict[str, Any]]]:
    """The finished meshes kept with their entries, the one in use first."""
    from stokes.mesh.model import RESULTS_PATH, active_result

    folder = ctx.session.require_project().find(RESULTS_PATH)
    if folder is None:
        return []
    in_use = active_result(folder)
    kept = [
        (node, _mesh_entry(node, in_use))
        for node in folder.children
        if node.type == "mesh_result" and node.params.get("state") == "done"
    ]
    return sorted(kept, key=lambda pair: not pair[1]["active"])


def _run_label(record: Any) -> str:  # Any: RunRecord
    end = "" if record.converged or record.transient else ", not converged"
    return f"{record.name or record.id}{end}"


def _store(ctx: CommandContext) -> Any:  # Any: RunStore (run.py owns its construction)
    from stokes.api.commands.run import _store as run_store

    return run_store(ctx)


def _finished_run(record: Any) -> bool:  # Any: RunRecord
    return record.kind == "simulation" and record.state in ("done", "done_unconverged")


def _plane(ctx: CommandContext, axis: str, offset: Any) -> float:  # Any: JSON
    """The offset in metres, checked; the model's middle for None."""
    import math

    from stokes.run.side_cuts import ACROSS_UP, CompareInvalid, middle
    from stokes.units import dimension, parse_quantity, to_si

    if axis not in ACROSS_UP:
        raise CompareInvalid("axis must be 'x', 'y' or 'z'")
    if offset is None:
        found = middle(ctx.session.require_project(), axis)
        if found is None:
            raise CompareInvalid("give an offset: the project has no part to take the middle of")
        return found
    if isinstance(offset, str):
        length = dimension("length")
        offset = to_si(parse_quantity(offset, length), length)
    if isinstance(offset, bool) or not isinstance(offset, int | float) or not math.isfinite(offset):
        raise CompareInvalid("offset must be a length, for example '2 [mm]'")
    return float(offset)


def _side(
    ctx: CommandContext, source: str, axis: str, offset: float, field: str
) -> tuple[Side, str] | None:
    """The source's cut and its field's unit; None while the cut is made."""
    from stokes.run.side_cuts import CompareInvalid, RunCuts, field_units, run_side

    store = _store(ctx)
    record = store.record(source) if source else None
    if record is not None and _finished_run(record):
        loaded = RunCuts.of(ctx.session).get(store, record.id, axis, offset)
        if loaded is None:
            return None
        note = "The model has changed since this run." if record.stale else ""
        side = run_side(record, loaded, axis, field, (_run_label(record), note))
        return side, field_units(record, loaded, field) if field else ""
    for node, entry in _finished_meshes(ctx):
        if entry["id"] == source:
            made = _mesh_side(ctx, node, entry["label"], axis, offset)
            return None if made is None else (made, "")
    raise CompareInvalid(
        f"{source!r} is not a finished mesh or run; compare.sources has them",
        code="compare.unknown",
        details={"source": source},
    )


def _mesh_side(
    ctx: CommandContext, node: Any, label: str, axis: str, offset: float
) -> Side | None:  # Any: Node
    from stokes.api.commands.mesh_section import _kinds
    from stokes.mesh.section import MeshSections
    from stokes.run.hosts import HostRegistry
    from stokes.run.side_cuts import CompareInvalid, mesh_side

    job = str(node.params.get("job") or "")
    if not job:
        raise CompareInvalid("this mesh is not on its host any more; generate it again")
    runner = HostRegistry.of(ctx.session).runner(str(node.params.get("host") or "local"))
    sections = MeshSections.of(ctx.session)
    answer = sections.section(runner, job, axis, offset, by_type=True)
    if answer.get("state") == "failed":  # an older agent, or a mesh it cannot tell the types of
        answer = sections.section(runner, job, axis, offset)
    if answer.get("state") == "cutting":
        return None
    if answer.get("state") != "ready":
        raise CompareInvalid(
            str(answer.get("message") or "the mesh could not be cut"),
            code="compare.no_cut",
            details={"source": str(node.id)},
        )
    cut = int(answer.get("cells") or 0)
    note = (
        f"{cut:,} {'cell' if cut == 1 else 'cells'} on this plane"
        if cut
        else "The plane misses this mesh."
    )
    kinds = _kinds(ctx, [str(n) for n in answer.get("names") or []])
    return mesh_side(node, answer, axis, kinds, (label, note))


@command("compare.sources", params=(), mutates=False)
def compare_sources(ctx: CommandContext) -> dict[str, Any]:
    """What can be put side by side: `{meshes: [{id, label, cells, active}], runs: [{id, label,
    fields: [{name, units}], stale}], box}`, the mesh in use and the newest run first. `box` is the
    model's, `[x0, y0, z0, x1, y1, z1]` in metres, for choosing a plane."""
    from stokes.run.side_cuts import model_box

    store = _store(ctx)
    runs = []
    for head in store.all_records():
        record = store.record(str(head["id"]))
        if record is not None and _finished_run(record):
            # The run's own cut says which fields a plane has: a wall's shear stress is on none.
            loaded = store.slice_artifact_for(record.id, None)
            cut = (loaded[1].get("slice") or {}).get("fields") or {} if loaded else {}
            found = store.fields_status(record.id).get("fields") or []
            runs.append(
                {
                    "id": record.id,
                    "label": _run_label(record),
                    "fields": [
                        {"name": f["name"], "units": f["units"]} for f in found if f["name"] in cut
                    ],
                    "stale": record.stale,
                }
            )
    return {
        "meshes": [entry for _node, entry in _finished_meshes(ctx)],
        "runs": runs,
        "box": model_box(ctx.session.require_project()),
    }


@command("compare.cut", params=(SOURCE, AXIS, OFFSET, FIELD), mutates=False)
def compare_cut(
    ctx: CommandContext,
    source: str,
    axis: str,
    offset: Any = None,  # Any: JSON, checked by _plane
    field: str = "",
) -> dict[str, Any]:
    """One mesh or run where a plane cuts it, flat, for drawing beside another.

    `{state: "cutting"}` while its host cuts (ask again), or `{state: "ready", axis, offset, id,
    label, note, cells, units, range, names, kinds, fills, points, triangles, edges, values,
    regions}`: base64 of little-endian float32 (two per point, metres: y z for x, x z for y, x y
    for z), uint32
    (three points a triangle, two an edge), float32 (the field's value at each point) and uint8
    (each triangle's region, for a mesh of several; for a mesh of one, what its cell is: 0
    polyhedron, 1 tetrahedron, 2 pyramid, 3 prism, 4 hexahedron, more a boundary layer, with a
    colour for each number in `fills`). Codes: `compare.unknown`, `compare.no_cut`,
    `compare.invalid`.
    """
    from stokes.post.side_by_side import payload, value_range

    at = _plane(ctx, axis, offset)
    found = _side(ctx, source, axis, at, field)
    if found is None:
        return {"state": "cutting", "axis": axis, "offset": at}
    side, units = found
    limits = value_range([side])
    return {
        "state": "ready",
        "axis": axis,
        "offset": at,
        "units": units,
        "range": list(limits) if limits else None,
        **payload(side),
    }


@command(
    "compare.page",
    params=(
        ParamDef(
            "sources",
            "array",
            description=f"1 to {MAX_SOURCES} meshes or runs by id; the first two show first.",
        ),
        AXIS,
        OFFSET,
        FIELD,
        ParamDef("title", "string", required=False, description="Default: the project's name."),
        ParamDef(
            "low",
            "number",
            required=False,
            description="The colours' low end, in the field's unit.",
        ),
        ParamDef("high", "number", required=False, description="The colours' high end."),
        ParamDef(
            "colours",
            "array",
            required=False,
            description="The colour map as 2 to 64 '#rrggbb', low to high. Default: viridis.",
        ),
    ),
    mutates=False,
)
def compare_page(
    ctx: CommandContext,
    sources: list[Any],  # Any: JSON, checked below
    axis: str,
    offset: Any = None,  # Any: JSON, checked by _plane
    field: str = "",
    title: str = "",
    low: float | None = None,
    high: float | None = None,
    colours: list[Any] | None = None,  # Any: JSON, checked by check_stops
) -> dict[str, Any]:
    """Write the sources' cuts as one HTML file to look inside: two at a time, moved together.

    It opens in any browser without Stokes and without a connection, so it can be sent to somebody.
    Dragging and zooming move both sides, and pointing at a place reads both values. Answers
    `{state: "cutting", waiting}` until every cut is in (ask again), then `{state: "ready", path,
    bytes, axis, offset, units, range}`. `GET /api/compare/page` downloads the last one written.
    Two runs whose field has different units are refused (`compare.units`).
    """
    from stokes.post.side_by_side import check_stops, page, value_range
    from stokes.run.side_cuts import CompareInvalid

    ids = list(dict.fromkeys(str(s) for s in sources)) if isinstance(sources, list) else []
    if not 1 <= len(ids) <= MAX_SOURCES:
        raise CompareInvalid(f"choose 1 to {MAX_SOURCES} meshes or runs; compare.sources has them")
    stops = check_stops(colours)
    if (low is None) != (high is None) or (low is not None and high is not None and low >= high):
        raise CompareInvalid("give low and high together, low below high")
    at = _plane(ctx, axis, offset)
    # Every cut is asked for before any is waited for, so they are made in one go.
    found = [_side(ctx, source, axis, at, field) for source in ids]
    ready = [f for f in found if f is not None]
    if len(ready) < len(found):
        return {"state": "cutting", "axis": axis, "offset": at, "waiting": len(found) - len(ready)}
    units = {unit for side, unit in ready if side.values is not None}
    if len(units) > 1:
        raise CompareInvalid(
            f"{field} is in {' in one run and '.join(sorted(units))} in another",
            code="compare.units",
        )
    unit = next(iter(units), "")
    sides = [side for side, _unit in ready]
    limits = (float(low), float(high)) if low is not None and high is not None else None
    limits = limits or value_range(sides)
    html = page(
        sides,
        title=title or ctx.session.require_project().name,
        plane=f"Cut at {axis} = {_length(at)}",
        field_label=WORDS.get(field, field),
        units=unit,
        limits=limits,
        stops=stops,
    ).encode("utf-8")
    path = page_path(ctx.session)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(html)
    return {
        "state": "ready",
        "path": str(path),
        "bytes": len(html),
        "axis": axis,
        "offset": at,
        "units": unit,
        "range": list(limits) if limits else None,
    }


def _length(metres: float) -> str:
    """A length as a reader says it: millimetres below a metre."""
    metres = round(metres, 9)  # a nanometre: the middle of a box is 0, not 3e-18
    return f"{metres:.4g} m" if abs(metres) >= 1.0 else f"{metres * 1000.0:.4g} mm"


def page_path(session: Any) -> Any:  # Any: Session in, Path out
    """Where the project's page is written: beside its runs, replaced each time."""
    from stokes.run.store import runs_dir

    return runs_dir(session) / "side-by-side.html"
