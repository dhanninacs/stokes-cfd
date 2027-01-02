"""A steady run that starts from a quick run of its own on a coarse mesh (ADR-0022 addendum
2027-01-02; the setting ``initial_fields: coarse``).

Most iterations of a steady run carry the flow through the domain, which cells twice as large do for
a fraction of the price. So the case is meshed with every size doubled and solved loosely, in a
private copy of the project on the same host, and the run asked for starts from those fields
(`stokes.run.executors.start_steps`, mode ``map``).

**The run is never lost to its start**: when the coarse mesh or its solve fails, the run begins as
``automatic`` does, and its record says why (``coarse.error``).

The run's record is there from the beginning, queued, with the coarse run's figures under
``coarse``: both answers side by side are a first look at how much the mesh matters. A thread,
`stokes-coarse-start`, does the work; a second watches for the run being stopped or the project
closed, because the first is inside a command of the private session by then.

Headless: the API, the mesh service and the run store; no Qt, VTK or OCP here.
"""

from __future__ import annotations

import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.api.private_runs import copy_geometry, make_mesh, solve, stop
from stokes.api.session import Session
from stokes.errors import StokesError
from stokes.log import fields, get_logger
from stokes.run.errors import SolveInvalid

if TYPE_CHECKING:
    from stokes.compile.snapshot import SolveSnapshot
    from stokes.model.project import Project
    from stokes.run.store import RunStore

log = get_logger(__name__)

CHOICE = "coarse"
FOLDER = "coarse-start"
PLACE = "coarse.stokes"
FACTOR = 2.0
"""How much larger every cell size is: about an eighth of the cells."""
MOST_ITERATIONS = 500
LOOSEST = 1e-3
LOOK_S = 0.5


class CoarseStopped(Exception):
    """Internal: the run was stopped, or its project closed, before its start was ready."""


@dataclass
class CoarsePlan:
    """What the coarse run needs, taken when the run was asked for."""

    project: Project
    home: Path
    host: str
    iterations: int
    target: float


def plan_for(
    session: Session, params: Any, snap: SolveSnapshot, host: str
) -> CoarsePlan | None:  # Any: the settings node's params
    """The plan when the settings ask for a coarse start, else None. Refuses, by name, a case whose
    fields cannot go from one mesh to another."""
    from stokes.api.mesh_study import level_project

    if str(params.get("initial_fields") or "") != CHOICE:
        return None
    project, home = session.require_project(), session.project_path
    why = ""
    if home is None:
        why = "save the project first: the coarse run is made beside it"
    elif snap.transient:
        why = "a run in time starts where its question does"
    elif snap.regions:
        why = "several regions cannot be mapped from another mesh"
    elif snap.two_phase is not None:
        why = "a free surface starts from the fluids' own places"
    elif _mesher(project) == "file":
        why = "the mesh is a file's, which Stokes cannot make coarser"
    if why or home is None:
        raise SolveInvalid(
            f"this run cannot start from a coarse one: {why}",
            code="run.no_coarse_start",
            details={"setting": "initial_fields"},
        )
    return CoarsePlan(
        project=level_project(project, FACTOR),
        home=Path(home),
        host=host,
        iterations=min(snap.iterations, MOST_ITERATIONS),
        target=max(10.0 * snap.residual_target, LOOSEST),
    )


def _mesher(project: Project) -> str:
    node = next((n for n in project.nodes() if n.type == "mesh_settings"), None)
    return str(node.params.get("mesher") or "") if node is not None else ""


class CoarseStarts:
    """The session's runs whose start is being made: one at a time, as runs are."""

    KEY = "coarse_start"

    def __init__(self, session: Session) -> None:
        self._session = session
        self._thread: threading.Thread | None = None

    @classmethod
    def of(cls, session: Session) -> CoarseStarts:
        found = session.extensions.get(cls.KEY)
        if not isinstance(found, CoarseStarts):
            found = cls(session)
            session.extensions[cls.KEY] = found
        return found

    def begin(
        self, plan: CoarsePlan, run: str, store: RunStore, start: Callable[[str], None]
    ) -> None:
        """Make the coarse run on a thread, then call ``start`` with its job, or with "" when it
        failed. ``start`` is not called for a run that has been stopped."""
        self._thread = threading.Thread(
            target=self._work,
            args=(plan, run, store, start),
            name="stokes-coarse-start",
            daemon=True,
        )
        self._thread.start()

    def wait(self, timeout: float) -> bool:
        """Until the work is over, for a test or a script; whether it came to that."""
        if self._thread is not None:
            self._thread.join(timeout)
        return self._thread is None or not self._thread.is_alive()

    # ------------------------------------------------------------------ the thread

    def _work(
        self, plan: CoarsePlan, run: str, store: RunStore, start: Callable[[str], None]
    ) -> None:
        made: dict[str, Any] = {"host": plan.host}  # Any: JSON, the record's `coarse`
        folder = plan.home / FOLDER / run
        try:
            self._make(plan, run, store, made, folder / PLACE)
        except CoarseStopped:
            self._tidy(made, folder, ("run_job", "mesh_job"))
            return
        except StokesError as exc:
            made["error"] = exc.message
            log.warning("a coarse start failed", extra=fields(run=run, error=exc.message))
        except Exception:
            made["error"] = "the coarse run did not finish; the log has the details"
            log.exception("a coarse start failed", extra=fields(run=run))
        failed = bool(made.get("error"))
        self._tidy(made, folder, ("run_job", "mesh_job") if failed else ("mesh_job",))
        if self._gone(store, run):
            self._tidy(made, folder, ("run_job",))
            return
        self._note(store, run, made, "")
        try:
            start(str(made.get("run_job") or ""))
        except StokesError:
            log.warning("a run did not start from its coarse one", extra=fields(run=run))
        while not failed and not self._gone(store, run):
            time.sleep(LOOK_S)  # its job copies the fields from the coarse one's
        self._tidy(made, folder, ("run_job",))

    def _make(
        self, plan: CoarsePlan, run: str, store: RunStore, made: dict[str, Any], place: Path
    ) -> None:
        from stokes.geometry.store import GeometryStore
        from stokes.model.persist import save_project
        from stokes.run.store import RunStore

        began = time.monotonic()
        self._note(store, run, made, "meshing coarsely")
        save_project(plan.project, place)
        copy_geometry(plan.home, place)
        session = Session()
        session.private = True
        over = threading.Event()

        def check() -> None:
            if self._gone(store, run):
                raise CoarseStopped

        def watch() -> None:
            while not over.wait(LOOK_S):
                if self._gone(store, run):
                    stop(session)
                    return

        threading.Thread(target=watch, name="stokes-coarse-start-watch", daemon=True).start()
        try:
            session.execute("project.open", path=str(place))
            session.execute(
                "solve.configure",
                values={
                    "initial_fields": "automatic",
                    "iterations": plan.iterations,
                    "residual_target": plan.target,
                },
            )
            mesh = make_mesh(
                session,
                force=True,
                noted=lambda job, host: made.update(mesh_job=job, host=host),
                check=check,
            )
            made["cells"] = int(mesh["cells"])
            self._note(store, run, made, "solving coarsely")
            ended = solve(
                session,
                plan.host,
                force=True,
                noted=lambda job: made.update(run_job=job),
                check=check,
            )
            made.update(
                iterations=int(ended.get("iterations") or 0),
                monitors=dict(ended.get("monitors") or {}),
                user_monitors=list(ended.get("user_monitors") or []),
                seconds=round(time.monotonic() - began, 1),
            )
        except StokesError:
            check()  # a stop ends the private mesh or run as a failure of its own
            raise
        finally:
            over.set()
            RunStore.of(session).project_closed()  # its field file, or the copy cannot be deleted
            try:
                GeometryStore.of(session).close()
            except StokesError:
                log.warning("a coarse start's session did not close cleanly", exc_info=True)

    def _gone(self, store: RunStore, run: str) -> bool:
        """Whether the run has ended or been stopped, or its project closed."""
        record = store.record(run)
        return record is None or record.final or record.state == "cancelling"

    def _note(self, store: RunStore, run: str, made: dict[str, Any], step: str) -> None:
        shown = {k: v for k, v in made.items() if k not in ("run_job", "mesh_job", "host")}
        store.update(run, coarse=shown)
        store.note_step(run, step)

    def _tidy(self, made: dict[str, Any], folder: Path, jobs: tuple[str, ...]) -> None:
        """Remove the copy and the named jobs; a job that will not go is logged, not raised."""
        from stokes.run.hosts import HostRegistry

        shutil.rmtree(folder, ignore_errors=True)
        for key in jobs:
            job = str(made.pop(key, "") or "")
            if not job:
                continue
            try:
                runner = HostRegistry.of(self._session).runner(str(made.get("host") or "local"))
                runner.call("job.delete", job=job, timeout=60.0)
            except Exception as exc:
                log.warning(
                    "a coarse start's job was not deleted", extra=fields(job=job, error=str(exc))
                )
