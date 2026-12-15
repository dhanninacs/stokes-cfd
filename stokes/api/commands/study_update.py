"""``study.update`` and ``study.cancel``: evaluate a study's points, at once or on a thread.

One body for every engine (:func:`_evaluate`): the points go to the engine, and each start and
result to the table and the events. The ``run`` engine (``stokes.api.design_runs``) does it on a
thread of its own, so what changes the tree goes to where commands run.

Import rule: as ``study.py``.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

from stokes.api.commands.study import (
    POINTS_HELP,
    STUDY,
    indices,
    point_event,
    solves,
    store_of,
    study_folder,
    study_node,
    sync_status,
    table_meta,
)
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError, ValidationError

if TYPE_CHECKING:
    from stokes.explore.definition import StudyDefinition
    from stokes.explore.evaluate import CancelToken, Evaluator
    from stokes.explore.study_table import PointRow
    from stokes.model import Node


@command(
    "study.update",
    params=(
        STUDY,
        ParamDef("points", "any", required=False, default="all", description=POINTS_HELP),
        ParamDef(
            "force",
            "boolean",
            required=False,
            default=False,
            description="With the run engine: mesh and solve again even where nothing changed.",
        ),
        ParamDef(
            "wait",
            "boolean",
            required=False,
            description="With the run engine: return when every point has ended. Default: true "
            "outside the server; on the server it must be false (follow study.updated).",
        ),
    ),
)
def study_update(
    ctx: CommandContext,
    study: str,
    points: Any = "all",  # Any: JSON
    force: bool = False,
    wait: bool | None = None,
) -> dict[str, Any]:  # Any: JSON
    """Evaluate points with the study's engine: with "all", every point not yet done, lacking a
    response or (run) whose case has changed since; streams study.point events, then
    study.updated.

    The run engine meshes and solves the points one after another, in turn with the run queue, and
    on the server answers ``started: true`` at once. It meshes only when a shape or a cell size
    changed, and a point already solved with the same values is read, not solved again. A point
    that fails keeps its reason and the others go on; study.cancel stops it, and the same command
    picks up what is left, after a restart too."""
    from stokes.explore.definition import StudyDefinitionError, read_definition
    from stokes.explore.engine_function import FunctionEngine
    from stokes.explore.engine_geometry import GeometryEngine

    selection = indices(points)
    project, node = study_node(ctx, study)
    store = store_of(ctx.session)
    if store.running(node.id):
        store.begin(node.id)  # refuses, saying what to do
    definition = read_definition(project, node)
    if not definition.responses:
        raise StudyDefinitionError(
            f"study {node.name} has no responses; add one with study.add_response"
        )
    names = [r.name for r in definition.responses]
    rows = store.select(node.id, selection, names)
    if not solves(node):
        engine = GeometryEngine() if node.params.get("engine") == "geometry" else FunctionEngine()
        return _evaluate(ctx, node, definition, rows, engine, store.begin(node.id))

    from stokes.api.commands.study_run import run_details, run_engine
    from stokes.api.design_runs import DesignRuns
    from stokes.geometry.store import GeometryStore

    on_server = GeometryStore.of(ctx.session).blocks_session()
    if wait and on_server:
        raise ValidationError("wait=true would block the server; follow study.updated instead")
    solver = run_engine(ctx.session, node, force=force)
    folder = study_folder(ctx, study)
    if selection is None and folder is not None:
        stale = run_details(folder, definition, store.snapshot(node.id))["stale"]
        rows = store.select(node.id, sorted({r.index for r in rows} | set(stale)), names)
    token = store.begin(node.id)
    ctx.record(wait=True)  # a replay reads the results in the next record
    runs = DesignRuns.of(ctx.session)
    ended: list[dict[str, Any]] = []  # Any: JSON

    def work() -> None:
        ended.append(_evaluate(ctx, node, definition, rows, solver, token))

    if wait is False or on_server:
        sync_status(ctx, node)
        runs.start(node.id, solver, work)
        return {
            "study": node.id,
            "path": node.path,
            "started": True,
            "points": [r.index for r in rows],
            "status": "running",
        }
    runs.start(node.id, solver, work)
    while not runs.join(3600.0):
        pass
    if not ended:
        raise StudyDefinitionError("the study ended early; the log has the details")
    return ended[0]


def _evaluate(
    ctx: CommandContext,
    node: Node,
    definition: StudyDefinition,
    rows: list[PointRow],
    engine: Evaluator,
    token: CancelToken,
) -> dict[str, Any]:  # Any: JSON
    """Work through the points, keeping the table and the events in step; the update's summary.
    For the run engine this is a worker thread: the tree is changed where commands run."""
    from stokes.explore.evaluate import PointRequest, PointResult
    from stokes.geometry.store import GeometryStore

    session, store = ctx.session, store_of(ctx.session)
    solving = engine.name == "run"
    finished: list[dict[str, Any]] = []  # Any: JSON rows
    error = ""

    def started(index: int) -> None:
        if store.owns(node.id, token):
            store.start_point(node.id, index)
            session.emit(
                "study.point", study=node.id, index=index, status="running", outputs={}, error=None
            )

    def ended(result: PointResult) -> None:
        if not store.owns(node.id, token):
            return  # the project was closed: its table is written, and is not this session's now
        row = store.record(node.id, result)
        if solving:
            store.checkpoint(node.id)
        finished.append(row.to_json())
        point_event(ctx, node, row)

    def synced() -> str:
        if not solving:
            return sync_status(ctx, node)
        never = threading.Event()
        found = GeometryStore.of(session).on_session_thread(lambda: sync_status(ctx, node), never)
        return str(found or "")

    if not solving:
        sync_status(ctx, node)
    try:
        engine.evaluate(
            definition,
            [PointRequest(r.index, r.inputs) for r in rows],
            cancel=token,
            on_start=started,
            on_result=ended,
        )
    except StokesError as exc:
        if not solving:
            raise
        # Nobody waits for this thread: what stopped the whole batch is said in its last event.
        error = exc.message
    finally:
        summary: dict[str, Any] = {}  # Any: JSON
        if store.owns(node.id, token):
            table = store.end(node.id, table_meta(node), engine.name)
            status = synced()
            summary = {
                "study": node.id,
                "path": node.path,
                "evaluated": len(finished),
                "done": sum(1 for r in finished if r["status"] == "done"),
                "failed": sum(1 for r in finished if r["status"] == "failed"),
                "pending": table.counts()["pending"],
                "cancelled": token.cancelled,
                "status": status,
            }
            if error:
                summary["error"] = error
            session.emit("study.updated", **summary)
    return {**summary, "points": finished}


@command(
    "study.cancel",
    params=(
        ParamDef(
            "study", "string", required=False, description="Study to stop; default: every one."
        ),
    ),
    mutates=False,
)
def study_cancel(ctx: CommandContext, study: str | None = None) -> dict[str, Any]:
    """Stop running updates; the finished points are kept and the others stay pending. The run
    engine stops the mesh or the solve under way, the others stop after their current point."""
    store = store_of(ctx.session)
    target = None if study is None else study_node(ctx, study)[1].id
    cancelled = store.cancel(target)
    runs = ctx.session.extensions.get("design_runs")
    if runs is not None:
        runs.stop(target)
    return {"cancelled": cancelled}
