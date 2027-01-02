"""The mesh independence study: one case meshed and solved at three cell sizes (ADR-0034 addendum).

The live project is never touched. Each size is a **level** with a project folder of its own under
`<project>/mesh-studies/<study>/`: the model copied with every mesh size in it multiplied by the
level's factor, and the geometry it needs. A level is worked through by a private session that runs
`mesh.generate` and `run.start`, the same commands and queues as the buttons, one level after the
other, coarsest first, because a case that cannot be solved then fails in seconds.

**The study owns its three results.** Their meshes and runs are jobs only its own level projects
name, so a generate in the live project cannot replace them, and removing the study deletes the
level folders and the hosts' jobs with them.

**Resumable.** `study.json` is written after every step. A level that is `done` is never run again;
one that was cut short (a restart, a cancel, a failure) is run again from its mesh.

**What is scaled**: the base size, the surface size, each body's and boundary's own size and each
refinement region's cell size, all by the same factor, so the meshes are the same mesh at three
resolutions, which is what the error estimate assumes. Layer thickness given relative to the cells
follows by itself. A first layer height stays, so a wall function keeps its y+; `notes` says so.

Headless: the API, the mesh service and the run store; no Qt, VTK or OCP here.
"""

from __future__ import annotations

import json
import math
import shutil
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self

from stokes.api.private_runs import copy_geometry, make_mesh, solve, stop
from stokes.api.session import Session
from stokes.errors import StokesError
from stokes.log import fields, get_logger
from stokes.model.project import Project

log = get_logger(__name__)

FOLDER = "mesh-studies"
RECORD = "study.json"
MAX_RECORD_BYTES = 4_000_000
LEVELS = ("coarse", "medium", "fine")
"""The levels in the order they run. `medium` is the mesh the project's own sizes give."""
STEPS = ("mesh", "solve", "results")
ACTIVE = ("queued", "running")
UNFINISHED = ("cancelled", "failed", "interrupted")
"""The states of a study that `mesh.study_resume` picks up."""
_SIZED = {
    "mesh_settings": ("base_size", "surface_size"),
    "part": ("mesh_size",),
    "boundary": ("mesh_size",),
    "mesh_refinement": ("cell_size", "end_size"),
}
"""Node type -> its parameters that are cell sizes."""


class MeshStudyError(StokesError):
    """A mesh independence study that cannot start, or whose level could not finish."""

    code = "mesh.study_failed"


class StudyStopped(Exception):
    """Internal: the study was cancelled or its project closed."""


def scale_sizes(project: Project, factor: float) -> None:
    """Multiply every cell size in the model by ``factor``; an unset one (zero or none) stays so."""
    for node in list(project.nodes()):
        for name in _SIZED.get(node.type, ()):
            value = getattr(node.params.get(name), "value", node.params.get(name))
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0.0:
                project.set_param(node.id, name, float(value) * factor)


def level_project(project: Project, factor: float) -> Project:
    """A copy of the project for one level: its sizes scaled, and no mesh of the original's."""
    from stokes.mesh.model import RESULTS_PATH, result_nodes

    made = Project.from_json(project.to_json(), node_registry=project.registry)
    for node in result_nodes(made.find(RESULTS_PATH)):
        made.remove(node.id)
    scale_sizes(made, factor)
    return made


def estimated_cells(now_cells: float, factor: float, dimensions: int) -> int:
    """A level's expected cell count from the project's own: cells go as the size to the -D."""
    return round(now_cells * math.pow(factor, -dimensions))


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class MeshStudies:
    """The session's studies: the records on disk, and the one under way."""

    KEY = "mesh_studies"
    #: What a kind of study (`stokes.api.mesh_trials` is another) calls itself, and its steps.
    FOLDER = FOLDER
    EVENT = "mesh_study"
    STEPS: tuple[str, ...] = STEPS
    #: One level that cannot be meshed ends the study; else it is noted and the next one runs.
    ENDS_AT_FAILURE = True
    NONE_YET = "this project has no mesh study yet; start one with mesh.study_create"

    def __init__(self, session: Session) -> None:
        self._session = session
        self._lock = threading.RLock()
        self._active: dict[str, Any] | None = None  # Any: JSON, the record the worker writes
        self._private: Session | None = None
        self._stop = threading.Event()
        #: What a stop leaves behind: `cancelled` when the user asked, `interrupted` on close.
        self._stop_state = "cancelled"
        self._thread: threading.Thread | None = None

    @classmethod
    def of(cls, session: Session) -> Self:
        found = session.extensions.get(cls.KEY)
        if not isinstance(found, cls):
            found = cls(session)
            session.extensions[cls.KEY] = found
        return found

    # ------------------------------------------------------------------ records

    def root(self) -> Path:
        path = self._session.project_path
        if path is None:
            raise MeshStudyError(
                "save the project first: the study keeps its meshes and runs beside it",
                code="mesh.study_unsaved",
            )
        return Path(path) / self.FOLDER

    def folder(self, study: str) -> Path:
        from stokes.model.ids import is_id

        if not is_id(study):  # the id becomes a path, so it is checked before it is one
            raise MeshStudyError(f"{study!r} is not a study id", code="mesh.study_not_found")
        return self.root() / study

    def records(self) -> list[dict[str, Any]]:  # Any: JSON
        """Every study of the project, oldest first. An unreadable record is skipped and logged."""
        root = self.root()
        found = []
        for path in sorted(root.glob(f"*/{RECORD}")) if root.is_dir() else []:
            try:
                found.append(self._read(path.parent.name))
            except (MeshStudyError, ValueError, OSError):
                log.warning("a mesh study could not be read", extra=fields(path=str(path)))
        return sorted(found, key=lambda r: (str(r.get("created")), str(r.get("id"))))

    def record(self, study: str | None) -> dict[str, Any]:  # Any: JSON
        """A copy of one study's record; the newest when none is named."""
        if study is not None:
            return self._read(study)
        found = self.records()
        if not found:
            raise MeshStudyError(self.NONE_YET, code="mesh.study_not_found")
        return found[-1]

    def _read(self, study: str) -> dict[str, Any]:  # Any: JSON
        path = self.folder(study) / RECORD
        with self._lock:
            if self._active is not None and self._active["id"] == study:
                copied: dict[str, Any] = json.loads(json.dumps(self._active))
                return copied
            if not path.is_file() or path.stat().st_size > MAX_RECORD_BYTES:
                raise MeshStudyError(f"no mesh study {study!r}", code="mesh.study_not_found")
            record = json.loads(path.read_text(encoding="utf-8"))
        if (
            not isinstance(record, dict)
            or record.get("id") != study
            or not self._named_right([level.get("name") for level in record.get("levels") or []])
        ):
            raise MeshStudyError(f"the mesh study {study!r} is damaged", code="mesh.study_damaged")
        # Nothing in this session is working on it, so what it says is running was cut off.
        if record["state"] in ACTIVE:
            record["state"] = "interrupted"
            for level in record["levels"]:
                if level["state"] == "running":
                    level["state"] = "interrupted"
        return record

    def _named_right(self, names: list[Any]) -> bool:  # Any: JSON
        return names == list(LEVELS)

    def _write(self, record: dict[str, Any]) -> None:  # Any: JSON
        """The record on disk, replaced whole. Beside the project it was made in, which is not
        necessarily the one open now: the worker outlives a close by a step."""
        folder = Path(str(record["home"])) / self.FOLDER / str(record["id"])
        folder.mkdir(parents=True, exist_ok=True)
        from stokes.run.store import _replace_with_retries

        temp = folder / f"{RECORD}.part"
        with self._lock:
            temp.write_text(json.dumps(record, indent=1), encoding="utf-8")
            _replace_with_retries(temp, folder / RECORD)

    # ------------------------------------------------------------------ control

    def busy(self) -> str | None:
        """The id of the study under way, or None."""
        with self._lock:
            return str(self._active["id"]) if self._active is not None else None

    def prepare(self, record: dict[str, Any], project: Project) -> None:  # Any: JSON
        """Write the three level projects of a new study, without the geometry (the worker copies
        that). Everything after this reads the copies, so the user can go on editing."""
        from stokes.model.persist import save_project

        folder = self.folder(str(record["id"]))
        for level in record["levels"]:
            made = level_project(project, float(level["factor"]))
            save_project(made, folder / f"{level['name']}.stokes")

    def start(self, record: dict[str, Any], wait: bool) -> None:  # Any: JSON
        """Work through a new or an unfinished study's levels, here (``wait``) or on a thread."""
        with self._lock:
            if self._active is not None:
                raise MeshStudyError(
                    "a mesh study is already running; wait for it or cancel it",
                    code="mesh.study_busy",
                )
            self._active = record
            self._stop.clear()
            self._stop_state = "cancelled"
            record.update(state="running", error="")
            for level in record["levels"]:
                if level["state"] != "done":
                    level.update(state="queued", step="", error="")
        try:
            self._write(record)
        except OSError as exc:
            self._release()
            raise MeshStudyError(f"the study could not be written: {exc}") from exc
        if wait:
            self._work(record)
            return
        self._thread = threading.Thread(
            target=self._work, args=(record,), name="stokes-mesh-study", daemon=True
        )
        self._thread.start()

    def cancel(self, state: str = "cancelled") -> bool:
        """Stop the study under way: its mesh or run is cancelled and it ends as ``state``."""
        with self._lock:
            if self._active is None:
                return False
            self._stop_state = state
            self._stop.set()
            session = self._private
        if session is not None:
            stop(session)
        return True

    def join(self, timeout: float) -> bool:
        """Wait for the worker to end; True when no study is under way."""
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
        return self.busy() is None

    def remove(self, study: str) -> list[str]:
        """Delete a study: its level projects and the jobs it made. Returns the jobs that could
        not be deleted (a host that is away), which the caller reports."""
        record = self._read(study)
        if self.busy() == study:
            raise MeshStudyError(
                "this study is running; cancel it before removing it", code="mesh.study_busy"
            )
        left: list[str] = []
        # A copy of the project carries the study's record and not its jobs: they are the
        # original's, which still shows them.
        if record.get("home") == str(self._session.project_path):
            for level in record["levels"]:
                left += self._delete_jobs(level)
        shutil.rmtree(self.folder(study), ignore_errors=True)
        return left

    def _delete_jobs(self, level: dict[str, Any]) -> list[str]:  # Any: JSON
        """Remove a level's jobs from its host, stopping one that still runs. Returns failures."""
        from stokes.run.hosts import HostRegistry

        left = []
        for key in ("run_job", "mesh_job"):  # the run first: it was made from the mesh
            job = str(level.get(key) or "")
            if not job:
                continue
            try:
                runner = HostRegistry.of(self._session).runner(str(level.get("host") or "local"))
                try:
                    runner.call("job.delete", job=job, timeout=60.0)
                except StokesError:  # still running (an attempt a restart cut off)
                    runner.call("job.cancel", job=job, timeout=30.0)
                    runner.call("job.delete", job=job, timeout=60.0)
            except Exception as exc:
                log.warning(
                    "a mesh study's job was not deleted", extra=fields(job=job, error=str(exc))
                )
                left.append(job)
            level[key] = ""
        return left

    # ------------------------------------------------------------------ session hooks

    def project_closed(self) -> None:
        self.cancel("interrupted")

    def project_opened(self, project: Any, path: Path | None) -> None:
        del project, path
        self.cancel("interrupted")

    # ------------------------------------------------------------------ the worker

    def _release(self) -> None:
        with self._lock:
            self._active = self._private = None

    def _work(self, record: dict[str, Any]) -> None:  # Any: JSON
        began = time.monotonic()
        level: dict[str, Any] = record["levels"][0]
        state, error = "done", ""
        try:
            for level in record["levels"]:
                if level["state"] != "done":
                    self._check()
                    self._attempt(record, level)
        except StudyStopped:
            state = self._stop_state
        except StokesError as exc:
            # A cancelled mesh or run surfaces as its own error; the user's stop is the reason.
            state = self._stop_state if self._stop.is_set() else "failed"
            error = "" if self._stop.is_set() else f"The {level['name']} mesh: {exc.message}"
        except Exception:
            log.exception("a mesh study failed", extra=fields(study=record["id"]))
            state = "failed"
            error = f"The {level['name']} mesh stopped unexpectedly; the log has the details"
        with self._lock:
            if state != "done":
                level.update(state=state, error=error)
            spent = float(record.get("seconds") or 0.0) + time.monotonic() - began
            record.update(state=state, error=error, seconds=spent)
        try:
            self._write(record)
        except OSError:
            log.exception("a mesh study's record was not written", extra=fields(id=record["id"]))
        self._release()
        self._session.emit(f"{self.EVENT}.finished", study=record["id"], state=state, error=error)

    def _attempt(self, record: dict[str, Any], level: dict[str, Any]) -> None:  # Any: JSON
        try:
            self._run_level(record, level)
        except StokesError as exc:
            if self.ENDS_AT_FAILURE or self._stop.is_set():
                raise
            with self._lock:
                level.update(state="failed", step="", error=exc.message)
            self._write(record)

    def _check(self) -> None:
        if self._stop.is_set():
            raise StudyStopped

    def _step(
        self, record: dict[str, Any], level: dict[str, Any], step: str, **found: Any
    ) -> None:  # Any: JSON
        """Note where the study is, and what it has learnt: in the record, on disk, as an event.
        Written before the stop is looked at, so a job just started is always in the record."""
        with self._lock:
            level.update(state="running", step=step, **found)
        self._write(record)
        self._check()
        self._session.emit(
            f"{self.EVENT}.progress",
            study=record["id"],
            level=level["name"],
            level_number=record["levels"].index(level) + 1,
            levels=len(record["levels"]),
            step=step,
            step_number=self.STEPS.index(step) + 1,
            steps=len(self.STEPS),
        )

    def _run_level(self, record: dict[str, Any], level: dict[str, Any]) -> None:  # Any: JSON
        from stokes.geometry.store import GeometryStore

        began = time.monotonic()
        home = Path(str(record["home"]))
        place = home / self.FOLDER / str(record["id"]) / f"{level['name']}.stokes"
        self._delete_jobs(level)  # what an interrupted attempt left on the host
        self._step(record, level, "mesh", cells=0, values={}, run_state="")
        copy_geometry(home, place)
        session = Session()
        session.private = True
        with self._lock:
            self._private = session
        try:
            session.execute("project.open", path=str(place))
            self._mesh(record, level, session)
            self._solve(record, level, session)
            session.execute("project.save")
        finally:
            with self._lock:
                self._private = None
            try:
                GeometryStore.of(session).close()
            except StokesError:
                log.warning("a mesh study's session did not close cleanly", exc_info=True)
        with self._lock:
            level.update(state="done", step="", seconds=time.monotonic() - began)
        self._write(record)

    def _mesh(self, record: dict[str, Any], level: dict[str, Any], session: Session) -> None:
        self._check()

        def noted(job: str, host: str) -> None:
            self._step(record, level, "mesh", mesh_job=job, host=host)

        made = make_mesh(session, force=True, noted=noted, check=self._check)
        self._step(record, level, "solve", cells=int(made["cells"]), mesh_ok=bool(made["ok"]))

    def _solve(self, record: dict[str, Any], level: dict[str, Any], session: Session) -> None:
        from stokes.api.mesh_study_outputs import read_outputs

        def noted(job: str) -> None:
            self._step(record, level, "solve", run_job=job)

        host = str(level["host"])
        ended = solve(session, host, force=True, noted=noted, check=self._check)
        self._step(record, level, "results", run_state=str(ended["state"]))
        values = read_outputs(session, list(record.get("surfaces") or []))
        with self._lock:
            level.update(values=values, iterations=int(ended.get("iterations") or 0))
