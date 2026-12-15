"""Design points that run CFD: the ``run`` study engine (ADR-0016 addendum).

`study.update` hands the points to :class:`RunEngine` on a thread. It works in private sessions on
copies of the project, for every point in turn: set the inputs, run the operations again when a
shape depends on them, mesh, solve, read the responses. The live project is never touched and can be
edited meanwhile.

**One copy for each mesh**, ``<project>/studies/<study>/mesh_<key>.stokes``, shared by the points
that have the same shape and cell sizes. `mesh.generate` without ``force`` keeps a mesh while its
inputs are unchanged, so an inlet-speed sweep meshes once and its runs are records of one project;
and a point whose mesh is not the live project's can be opened as a project of its own
(`study.point_project`), with the mesh its fields belong to. The points are taken in an order that
keeps those of one mesh together.

**What is written down.** The design table holds each point's outputs and its run; beside it
``runs.json`` holds each point's key (`engine_run.point_key`), job, cells and time, after every
point. A finished point whose key still holds is read again, not solved again, so a study picked up
after a cancel or a restart does only what is left.

**A point that fails** is marked with its reason and the next one starts. A stop (Cancel, a closed
project) ends the mesh or the solve under way, and that point goes back to pending.

Each mesh and solve takes its turn in the run queue (`stokes.run.queue`), so a study and the user's
own queued runs do not share the machine.

Headless: the API, the mesh service and the run store; no Qt, VTK or OCP here.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.api.design_notes import PLACE, PointNote, notes_of, write_notes
from stokes.api.session import Session
from stokes.errors import StokesError
from stokes.explore.definition import StudyDefinitionError
from stokes.explore.engine_run import (
    ENGINE,
    Measure,
    RunResolver,
    base_key,
    fixed_operation,
    in_mesh_order,
    moves_geometry,
    moves_mesh,
    point_key,
)
from stokes.explore.evaluate import (
    CancelToken,
    PointRequest,
    PointResult,
    ResultCallback,
    StartCallback,
)
from stokes.log import fields, get_logger
from stokes.model.project import Project
from stokes.units.dimensions import dimension

if TYPE_CHECKING:
    from stokes.explore.definition import StudyDefinition
    from stokes.run.queue import Entry, RunQueue

log = get_logger(__name__)

STEPS = ("wait", "shape", "mesh", "solve", "results")
"""What a point does, in order, as the ``study.step`` event names it."""


class StudyStopped(Exception):
    """Internal: the study was cancelled or its project closed."""


# ------------------------------------------------------------------------------------ the registry


class DesignRuns:
    """The session's studies that are solving: what Cancel and a closing project stop."""

    KEY = "design_runs"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._engines: dict[str, RunEngine] = {}
        self._threads: dict[str, threading.Thread] = {}

    @classmethod
    def of(cls, session: Session) -> DesignRuns:
        found = session.extensions.get(cls.KEY)
        if not isinstance(found, DesignRuns):
            found = cls()
            session.extensions[cls.KEY] = found
        return found

    def start(self, study: str, engine: RunEngine, work: Callable[[], None]) -> None:
        """Run ``work`` on a thread of its own, with ``engine`` there to be stopped."""

        def run() -> None:
            try:
                work()
            except Exception:
                log.exception("a study's runs ended unexpectedly", extra=fields(study=study))
            finally:
                with self._lock:
                    self._engines.pop(study, None)
                    self._threads.pop(study, None)

        thread = threading.Thread(target=run, name=f"stokes-study-{study}", daemon=True)
        with self._lock:
            self._engines[study] = engine
            self._threads[study] = thread
        thread.start()

    def stop(self, study: str | None = None) -> None:
        with self._lock:
            engines = [e for s, e in self._engines.items() if study in (None, s)]
        for engine in engines:
            engine.stop()

    def join(self, timeout: float) -> bool:
        """Wait for every study to end (a test, a script); whether they did."""
        until = time.monotonic() + timeout
        with self._lock:
            threads = list(self._threads.values())
        for thread in threads:
            thread.join(max(0.0, until - time.monotonic()))
        return not any(t.is_alive() for t in threads)

    def project_opened(self, project: Any, path: Any) -> None:
        del project, path
        self.stop()

    def project_closed(self) -> None:
        self.stop()


# ------------------------------------------------------------------------------------ the engine


class RunEngine:
    """The ``Evaluator`` whose points are meshed and solved."""

    def __init__(
        self,
        live: Session,
        folder: Path,
        measures: Sequence[Measure],
        *,
        force: bool = False,
        emit: Callable[..., None] | None = None,
    ) -> None:
        """``folder`` is the study's own (its table's); ``measures`` what the case gives."""
        self._live = live
        self._home = Path(str(live.project_path))
        self._folder = folder
        self._measures = tuple(measures)
        self._force = force
        self._emit = emit or live.emit
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._private: Session | None = None
        self._notes = notes_of(folder)
        self._place = ""
        self._rebuilt = True
        self._rules: dict[str, Any] = {}  # Any: retag.Rule lists by part id
        self._study = ""
        self._index = -1
        self._token: CancelToken | None = None

    @property
    def name(self) -> str:
        return ENGINE

    def stop(self) -> None:
        """Stop now: what is meshing or solving is cancelled. Callable from any thread."""
        from stokes.api.private_runs import stop

        self._stop.set()
        with self._lock:
            session = self._private
        if session is not None:
            stop(session)

    def _stopped(self) -> bool:
        return self._stop.is_set() or (self._token is not None and self._token.cancelled)

    def _check(self) -> None:
        if self._stopped():
            raise StudyStopped

    def _step(self, step: str) -> None:
        self._check()
        self._emit("study.step", study=self._study, index=self._index, step=step)

    # ------------------------------------------------------------------ the batch

    def evaluate(
        self,
        study: StudyDefinition,
        points: Sequence[PointRequest],
        *,
        cancel: CancelToken | None = None,
        on_start: StartCallback | None = None,
        on_result: ResultCallback | None = None,
    ) -> list[PointResult]:
        from stokes.run.queue import RunQueue

        if not points:
            return []
        self._study, self._token = study.study_id, cancel
        base = Project.from_json(dict(study.project))
        key = base_key(study.project, study.variables)
        ordered = in_mesh_order(base, study, points)
        queue = RunQueue.of(self._live)
        entry = queue.join(f"Study {study.name}", self._cancelled_from_queue)
        results: list[PointResult] = []
        state, error = "done", ""
        try:
            for point in ordered:
                self._check()
                session = self._session_for(study, base, point)
                self._index = point.index
                if on_start is not None:
                    on_start(point.index)
                result = self._point(session, study, point, key, queue, entry)
                results.append(result)
                if on_result is not None:
                    on_result(result)
        except StudyStopped:
            state = "cancelled"
        except StokesError as exc:
            state, error = "failed", exc.message
            raise
        finally:
            self._close()
            queue.leave(entry, state, error)
        return results

    def _cancelled_from_queue(self) -> None:
        if self._token is not None:
            self._token.cancel()
        self.stop()

    # ------------------------------------------------------------------ the working copy

    def _session_for(self, study: StudyDefinition, base: Project, point: PointRequest) -> Session:
        """The private session on the copy of the project this point's mesh is in."""
        place = place_of(base, study, point.inputs)
        with self._lock:
            session = self._private
        if session is not None and place == self._place:
            return session
        self._close()
        self._place = place
        return self._open(study, self._folder / place)

    def _open(self, study: StudyDefinition, place: Path) -> Session:
        """A session on ``place``: the base case as it is now, with the mesh and the runs the copy
        already has."""
        from stokes.api.private_runs import copy_geometry
        from stokes.model.persist import save_project

        data = json.loads(json.dumps(dict(study.project)))
        _keep_meshes(data, place)
        save_project(Project.from_json(data), place)
        copy_geometry(self._home, place, again=True)
        session = Session()
        session.private = True
        with self._lock:
            self._private = session
        session.execute("project.open", path=str(place))
        project = session.require_project()
        for variable in study.variables:
            fixed = fixed_operation(project, variable)
            if fixed is not None:
                raise StudyDefinitionError(
                    f"{variable.name} changes {fixed}, which a study cannot run again: vary a "
                    "dimension of a body made with Create",
                    details={"variable": variable.name},
                )
        # The copy has the live project's shape, which this mesh's points may not.
        self._rebuilt = not any(moves_geometry(project, v) for v in study.variables)
        self._rules = {} if self._rebuilt else _tag_rules(session)
        return session

    def _close(self) -> None:
        from stokes.geometry.store import GeometryStore

        with self._lock:
            session, self._private = self._private, None
        if session is None:
            return
        try:
            session.execute("project.save")
            GeometryStore.of(session).close()
        except StokesError:
            log.warning("a study's session did not close cleanly", exc_info=True)

    # ------------------------------------------------------------------ one point

    def _point(
        self,
        session: Session,
        study: StudyDefinition,
        point: PointRequest,
        base: str,
        queue: RunQueue,
        entry: Entry,
    ) -> PointResult:
        from stokes.run.queue import TurnStopped

        began = time.monotonic()
        key = point_key(base, point.inputs, study.variables)
        note = self._notes.get(point.index)
        run = ""
        try:
            self._set_inputs(session, study, point)
            if self._force or note is None or note.key != key or not _has_run(session, note.run):
                self._step("wait")
                with queue.turn(entry, self._stopped):
                    note = self._solve(session, key)
                note.seconds = time.monotonic() - began
                self._notes[point.index] = note
                write_notes(self._folder, self._notes)
                # The run is a record of the copy now; the copy has to know its mesh too.
                session.execute("project.save")
            run = note.run
            self._step("results")
            return PointResult(point.index, "done", self._outputs(session, study, run), run=run)
        except TurnStopped as exc:
            raise StudyStopped from exc
        except StokesError as exc:
            # A cancelled mesh or solve surfaces as its own error; the stop is the reason.
            self._check()
            log.info(
                "a design point failed",
                extra=fields(study=study.study_id, index=point.index, code=exc.code),
            )
            return PointResult(point.index, "failed", error=exc.message, run=run or None)
        except (ArithmeticError, TypeError, ValueError, OSError) as exc:
            self._check()
            log.exception("a design point failed", extra=fields(index=point.index))
            return PointResult(point.index, "failed", error=f"the point failed: {exc}")

    def _set_inputs(self, session: Session, study: StudyDefinition, point: PointRequest) -> None:
        """Set every varied quantity on the copy. Straight on the model, with no event: the
        operations run when this engine says so, not on a change."""
        project = session.require_project()
        for variable in study.variables:
            if variable.name not in point.inputs:
                raise StokesError(
                    f"the point has no value for {variable.name}", code="explore.point_failed"
                )
            value = float(point.inputs[variable.name])
            project.set_param(variable.target_id, variable.target_param, value)

    def _solve(self, session: Session, key: str) -> PointNote:
        from stokes.api.private_runs import PrivateRunFailed, make_mesh, solve

        if not self._rebuilt:
            self._step("shape")
            _rebuild(session, self._rules, self._check)
            self._rebuilt = True
        _refuse_unready(session)
        note = PointNote(key, self._place)

        def meshing(job: str, host: str) -> None:
            note.mesh_job, note.host = job, host

        def solving(job: str) -> None:
            note.job = job

        self._step("mesh")
        mesh = make_mesh(session, force=self._force, noted=meshing, check=self._check)
        self._step("solve")
        try:
            ended = solve(session, note.host, force=self._force, noted=solving, check=self._check)
        except PrivateRunFailed:
            raise
        except StokesError:
            if not mesh["reused"]:
                raise
            # The mesh kept from an earlier point may be gone from its host: made again, once.
            self._step("mesh")
            mesh = make_mesh(session, force=True, noted=meshing, check=self._check)
            self._step("solve")
            ended = solve(session, note.host, force=self._force, noted=solving, check=self._check)
        note.cells = int(mesh.get("cells") or 0)
        note.run = str(ended["id"])
        note.iterations = int(ended.get("iterations") or 0)
        note.converged = bool(ended.get("converged")) or ended["state"] == "done"
        return note

    def _outputs(self, session: Session, study: StudyDefinition, run: str) -> dict[str, float]:
        from stokes.api.design_outputs import read_measures
        from stokes.explore.engine_function import _value
        from stokes.explore.engine_run import PREFIX
        from stokes.units.expressions import references

        asked = {
            ref[len(PREFIX) :]
            for response in study.responses
            for ref in references(response.expression)
            if ref.startswith(PREFIX)
        }
        values = read_measures(session, run, [m for m in self._measures if m.key in asked])
        resolver = RunResolver(session.require_project(), self._measures, values)
        return {
            r.name: _value(r.expression, resolver, dimension(r.dimension), f"response {r.name}")
            for r in study.responses
        }


# ------------------------------------------------------------------------------------ helpers


def place_of(base: Project, study: StudyDefinition, inputs: Mapping[str, float]) -> str:
    """The folder of the copy a point is solved in: one for each value of what changes the mesh."""
    values = [(v.name, repr(inputs.get(v.name))) for v in study.variables if moves_mesh(base, v)]
    return PLACE.format(key=hashlib.sha256(json.dumps(values).encode("utf-8")).hexdigest()[:8])


def _keep_meshes(data: dict[str, Any], place: Path) -> None:  # Any: a project's JSON
    """Give the base case's JSON the mesh results the study's copy has, in place of the live
    project's (whose jobs are not the study's to rely on)."""
    from stokes.model.persist import PROJECT_FILE

    old: list[Any] = []
    try:
        had = json.loads((place / PROJECT_FILE).read_text(encoding="utf-8"))
        old = [n for n in _mesh_children(had) if n.get("name") == "results"]
    except (OSError, ValueError):
        old = []
    group = next((n for n in data["root"].get("children") or [] if n.get("name") == "mesh"), None)
    if group is not None:
        kept = [n for n in group.get("children") or [] if n.get("name") != "results"]
        group["children"] = kept + old


def _mesh_children(data: dict[str, Any]) -> list[Any]:  # Any: JSON
    for node in data["root"].get("children") or []:
        if node.get("name") == "mesh":
            return list(node.get("children") or [])
    return []


def _has_run(session: Session, run: str) -> bool:
    from stokes.run.store import RunStore

    record = RunStore.of(session).record(run) if run else None
    return record is not None and bool(record.successful)


def _refuse_unready(session: Session) -> None:
    """A point whose values make the set-up impossible fails here, in words, before meshing."""
    found = session.execute("setup.check")["findings"]
    wrong = next((f for f in found if f["severity"] == "error"), None)
    if wrong is not None:
        raise StokesError(f"the case cannot be solved: {wrong['message']}", code="study.not_ready")


def _tag_rules(session: Session) -> dict[str, Any]:  # Any: retag.Rule lists
    """How each part made with Create finds its boundary tags again, from the case as tagged."""
    from stokes.api.commands.shape_apply import _rules

    rules = {}
    for node in session.require_project().nodes():
        if node.type == "part" and node.params.get("family") == "implicit":
            found = _rules(session, node.id)
            if found:
                rules[node.id] = found
    return rules


def _rebuild(session: Session, rules: Mapping[str, Any], check: Callable[[], None]) -> None:
    """Run every operation that makes a part again, in tree order, then find each tag's faces on
    the new surface."""
    from stokes.api.commands.shape_apply import _rebuild as run_operations
    from stokes.geometry.model import OPERATIONS_PATH, is_implicit_operation
    from stokes.geometry.retag import apply_rules
    from stokes.geometry.store import GeometryStore

    group = session.require_project().find(OPERATIONS_PATH)
    ops = [n.id for n in group.walk() if is_implicit_operation(n.type)] if group else []
    for op in ops:
        check()
        run_operations(session, [op])
    for part, found in rules.items():
        check()
        mesh = GeometryStore.of(session).mesh(part)
        if mesh is None:
            raise StokesError("the rebuilt part has no mesh", code="study.not_ready")
        for tag, faces in apply_rules(mesh, found, moved=True).items():
            session.execute("tag.rematch", tag=tag, result=[{"part": part, "faces": faces}])
