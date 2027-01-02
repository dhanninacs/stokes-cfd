"""Meshing and solving in a private session: the steps every study shares.

A mesh independence study (`stokes.api.mesh_study`) and a study of design points
(`stokes.api.design_runs`) both work on a copy of the project, in a session of their own, with the
commands the buttons run: `mesh.generate` and `run.start`. This module is that middle part: copy
the geometry, make the mesh and wait, solve and wait. Each step takes ``noted``, called with what
to write down **before** the wait (the job's id, so a job just started is never lost), and
``check``, called after it, which raises when the user has stopped the study.

Headless: the API, the mesh service and the run store; no Qt, VTK or OCP here.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from stokes.api.session import Session
from stokes.errors import StokesError

COPIED_MARK = ".copied"
_SKIP_CACHE = ("mesh", "results", "slices")
"""Cache folders a copy does not need: the live project's own mesh surfaces and run fields."""


class PrivateRunFailed(StokesError):
    """The mesh or the solve of a private copy did not finish; the message says why."""

    code = "study.run_failed"


def copy_geometry(source: Path, place: Path, *, again: bool = False) -> None:
    """The geometry files of the live project, unless an earlier attempt has copied them.
    ``again`` copies them over an earlier copy (the live geometry may have changed since)."""
    from stokes.api.shape_cycle import COPIED

    for name in COPIED:
        mark = place / name / COPIED_MARK
        if not (source / name).is_dir() or (mark.is_file() and not again):
            continue
        ignore = shutil.ignore_patterns(*_SKIP_CACHE) if name == "cache" else None
        shutil.copytree(source / name, place / name, dirs_exist_ok=True, ignore=ignore)
        mark.write_text("", encoding="utf-8")


def make_mesh(
    session: Session, *, force: bool, noted: Callable[[str, str], None], check: Callable[[], None]
) -> dict[str, Any]:  # Any: `mesh.status`
    """Mesh the private project and wait: `mesh.status`, with ``reused`` when the mesh it has is
    still the one its settings give. ``noted(job, host)`` is called once the job exists."""
    from stokes.mesh.service import MeshService

    made = session.execute("mesh.generate", force=force)
    service = MeshService.of(session)
    node = session.require_project().find(str(made.get("result") or ""))
    host = str(node.params.get("host") or "local") if node is not None else "local"
    noted(str(made.get("job") or ""), host)
    reused = bool(made.get("reused"))
    if not reused:
        service.wait(None)
    check()
    status = dict(service.status())
    if status["state"] != "done":
        node = session.require_project().find(str(status["path"]))
        why = str(node.params.get("error") or "") if node is not None else ""
        ended = f"meshing ended {status['state'] or 'without a result'}"
        raise PrivateRunFailed(f"{ended}: {why}" if why else ended)
    return {**status, "reused": reused, "host": host}


def solve(
    session: Session,
    host: str,
    *,
    force: bool,
    noted: Callable[[str], None],
    check: Callable[[], None],
    start_from: str = "",
) -> dict[str, Any]:  # Any: `run.status`
    """Solve on the private project's mesh and wait: `run.status` of the finished run. ``host`` is
    the mesh's, because the run starts from the mesh job there; ``start_from`` is an earlier run
    whose fields it starts with."""
    from stokes.run.store import RUN_TIMEOUT_S, RunStore

    given = {"start_from": start_from} if start_from else {}
    run = session.execute("run.start", force=force, host=host, **given)
    noted(str(run.get("job") or ""))
    if not run.get("reused"):
        RunStore.of(session).settle(RUN_TIMEOUT_S)
    check()
    ended = dict(session.execute("run.status", run=run["run"]))
    if ended.get("state") not in ("done", "done_unconverged"):
        why = str(ended.get("error") or "") or f"it ended {ended.get('state')}"
        raise PrivateRunFailed(f"the solve did not finish: {why}")
    return ended


def stop(session: Session) -> None:
    """Cancel what a private session is meshing or solving, from another thread.

    **The services, not `session.execute`**: the worker may be inside a command of this session
    (the same reason as `AdjointCycle.abort`)."""
    from stokes.mesh.service import MeshService
    from stokes.run.store import RunStore

    MeshService.of(session).cancel()
    RunStore.of(session).cancel_run(None)
