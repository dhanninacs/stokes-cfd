"""The session's Fast run (ADR-0047 decisions 2 and 7): ``fast_of(session)``.

A session extension (``Session.extensions["fast"]``). It holds at most one ``FastRunner`` and keeps
it in step with the model: on a node event (a boundary, a material, a parameter changed) and when an
operation has re-run (``geometry.op_done``), it reads the case again and hands it to the runner,
which keeps the flow where the geometry allows. A case that no longer reads (a boundary kind Fast
mode does not model, a port that stopped being flat) leaves the run on the last good case and says
why in ``fast.warning``. It stops the run when the project closes or another one opens.

Reading the case runs two read-only commands (``material.evaluate``, ``tag.anchor``); the hook
guards against re-entering itself and ignores Fast mode's own events.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from stokes.api.session import Session
from stokes.errors import StokesError
from stokes.fast.errors import FastInvalid, FastNotRunning
from stokes.log import fields, get_logger

log = get_logger(__name__)

#: The events after which the case is read again.
MODEL_EVENTS = frozenset(
    {"node.added", "node.changed", "node.removed", "geometry.op_done", "geometry.part_removed"}
)

_CREATE = threading.Lock()


class FastService:
    """One session's Fast run."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._lock = threading.Lock()
        self._runner: Any = None  # Any: stokes.fast.runner.FastRunner, imported on start
        self._reading = threading.local()
        self._confirm: dict[str, Any] = {"state": "off"}  # Any: JSON
        self._confirm_cancel: threading.Event | None = None

    # ------------------------------------------------------------------ commands

    def start(
        self,
        fidelity: int,
        axis: int | None,
        offset: float | None,
        turbulence: str | None = None,
        warm_start: bool = True,
        storage: str = "f32",
        wall_model: str | None = None,
        device: str = "gpu",
    ) -> dict[str, Any]:  # Any: JSON
        from stokes.api.fast_inputs import case_from_session
        from stokes.fast.errors import FastInvalid
        from stokes.fast.lattice import WALL_MODELS
        from stokes.fast.runner import TURBULENCE, FastRunner
        from stokes.fast.wgsl import STORAGES

        # Every option is checked before the running preview is stopped: a bad value must not
        # cost the user the preview they have.
        if turbulence is not None and turbulence not in TURBULENCE:
            raise FastInvalid(
                f"the turbulence closure is one of {list(TURBULENCE)}; got {turbulence!r}",
                details={"turbulence": turbulence},
            )
        if wall_model is not None and wall_model not in WALL_MODELS:
            raise FastInvalid(
                f"the wall model is one of {list(WALL_MODELS)}; got {wall_model!r}",
                details={"wall_model": wall_model},
            )
        if storage not in STORAGES:
            raise FastInvalid(
                f"the storage is one of {list(STORAGES)}; got {storage!r}",
                details={"storage": storage},
            )
        if device not in ("gpu", "cpu"):
            from stokes.fast.device import list_adapters

            known = [a.id for a in list_adapters()]
            if device not in known:
                raise FastInvalid(
                    f"the device is 'gpu', 'cpu' or one of {known}; got {device!r}",
                    details={"device": device},
                )
        case, density = case_from_session(self._session)
        self.stop()
        with self._lock:
            self._confirm = {"state": "off"}  # a new preview: the last Confirm was of another
        runner = FastRunner(self._session.emit, density=density)
        runner.configure(
            fidelity=fidelity,
            axis=axis,
            offset=offset,
            turbulence=turbulence,
            wall_model=wall_model,
        )
        with self._lock:
            self._runner = runner
        runner.start(case, warm_start=warm_start, storage=storage, device=device)
        return {
            "started": True,
            "fluid": case.label,
            "ports": [p.name for p in case.ports],
            "zones": [{"name": z.name, "kind": z.kind} for z in case.all_zones],
            "thermal": case.thermal,
        }

    def confirm(self, backend: str = "auto") -> dict[str, Any]:  # Any: JSON
        """Start Confirm (ADR-0050) on the preview's cells: the steady laminar conjugate solve, in
        a worker process. Progress arrives as ``fast.confirm`` events; ``status`` has the result."""
        from stokes.fast.confirm import build, choose_backend

        cells = self.require().cells()
        if cells is None:
            raise FastNotRunning("the preview has no cells yet: wait for its first frame")
        case, grid, flags, frame = cells
        with self._lock:
            if self._confirm.get("state") == "running":
                raise FastInvalid("Confirm is already running")
        problem = build(case, grid, flags)
        configured = configured_gpu_python(self._session)
        chosen = choose_backend(backend, problem.unknowns, configured)
        cancel = threading.Event()
        with self._lock:
            self._confirm_cancel = cancel
            self._confirm = {
                "state": "running", "backend": chosen, "unknowns": problem.unknowns,
                "fidelity": grid.fidelity, "step": 0,
            }  # fmt: skip
        preview = list(frame.streams)
        worker = threading.Thread(
            target=self._run_confirm,
            args=(case, grid, problem, chosen, cancel, preview, configured),
            name="fast-confirm",
            daemon=True,
        )
        worker.start()
        return self.confirm_status()

    def cancel_confirm(self) -> bool:
        with self._lock:
            cancel = self._confirm_cancel
            running = self._confirm.get("state") == "running"
        if cancel is None or not running:
            return False
        cancel.set()
        return True

    def confirm_status(self) -> dict[str, Any]:  # Any: JSON
        with self._lock:
            return dict(self._confirm)

    def _run_confirm(
        self,
        case: Any,  # Any: FastCase
        grid: Any,  # Any: Grid
        problem: Any,  # Any: stokes.fast.confirm.Problem
        backend: str,
        cancel: threading.Event,
        preview: list[dict[str, Any]],  # Any: JSON
        configured: str = "",
    ) -> None:
        from stokes.fast.confirm import run, summarise

        def progress(entry: dict[str, Any]) -> None:  # Any: JSON
            with self._lock:
                self._confirm.update(step=entry.get("step", 0), change=entry.get("change"))
                state = dict(self._confirm)
            self._session.emit("fast.confirm", **state)

        try:
            arrays, meta = run(problem, backend, progress, cancel, configured)
            result = summarise(case, grid, problem, arrays, meta, preview)
            finished: dict[str, Any] = {"state": "done", **result}  # Any: JSON
        except StokesError as exc:
            stopped = bool(exc.details.get("stopped")) if exc.details else False
            finished = {"state": "stopped" if stopped else "failed", "error": exc.to_dict()}
        except Exception as exc:
            log.exception("Confirm failed")
            finished = {
                "state": "failed",
                "error": {"code": "fast.confirm_failed", "message": str(exc)},
            }
        with self._lock:
            self._confirm = finished
            self._confirm_cancel = None
        self._session.emit("fast.confirm", **finished)

    def stop(self) -> bool:
        self.cancel_confirm()
        with self._lock:
            runner, self._runner = self._runner, None
        if runner is None:
            return False
        runner.stop()
        return True

    def configure(
        self,
        fidelity: int | None,
        axis: int | None,
        offset: float | None,
        turbulence: str | None = None,
        wall_model: str | None = None,
    ) -> None:
        self.require().configure(
            fidelity=fidelity,
            axis=axis,
            offset=offset,
            turbulence=turbulence,
            wall_model=wall_model,
        )

    def require(self) -> Any:  # Any: FastRunner
        with self._lock:
            runner = self._runner
        if runner is None or not runner.alive:
            raise FastNotRunning("Fast mode is not running: start it with fast.start")
        return runner

    def runner(self) -> Any:  # Any: FastRunner or None
        with self._lock:
            return self._runner

    def status(self) -> dict[str, Any]:  # Any: JSON
        runner = self.runner()
        if runner is None:
            return {"state": "off"}
        status: dict[str, Any] = runner.status()  # Any: JSON
        status["confirm"] = self.confirm_status()
        return status

    # ------------------------------------------------------------------ session hooks

    def on_event(self, name: str, data: dict[str, Any]) -> None:  # Any: JSON payload
        if name not in MODEL_EVENTS or getattr(self._reading, "active", False):
            return
        runner = self.runner()
        if runner is None or not runner.alive:
            return
        from stokes.api.fast_inputs import case_from_session

        self._reading.active = True
        try:
            case, density = case_from_session(self._session)
        except StokesError as exc:
            self._session.emit("fast.warning", code=exc.code, message=exc.message)
            return
        except Exception:
            log.exception("reading the case for Fast mode failed", extra=fields(event=name))
            return
        finally:
            self._reading.active = False
        runner.density = density
        runner.update(case)

    def project_opened(self, project: Any, path: Path | None) -> None:  # Any: Project
        self.stop()

    def project_closed(self) -> None:
        self.stop()


def configured_gpu_python(session: Session) -> str:
    """The Python stored in Settings > Compute for Confirm's GPU solve (ADR-0050), or ""."""
    from stokes.api.commands.workspace import service_of

    document = service_of(session).get(None, None).get("document", {})
    preferences = document.get("preferences", {}) if isinstance(document, dict) else {}
    compute = preferences.get("compute", {}) if isinstance(preferences, dict) else {}
    found = compute.get("confirm_gpu_python", "") if isinstance(compute, dict) else ""
    return str(found or "")


def fast_of(session: Session) -> FastService:
    """The session's Fast service, made on first use."""
    with _CREATE:
        found = session.extensions.get("fast")
        if not isinstance(found, FastService):
            found = FastService(session)
            session.extensions["fast"] = found
        return found


def require_frame(session: Session) -> Any:  # Any: stokes.fast.runner.Frame
    """The running Fast run's last frame, or ``FastNotRunning``."""
    found = session.extensions.get("fast")
    if not isinstance(found, FastService):
        raise FastNotRunning("Fast mode is not running")
    return found.require().frame()
