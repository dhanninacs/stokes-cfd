"""Bring a run's whole case home from another computer once it has ended (ADR-0024 addendum
2027-01-02; the solver setting ``bring_back``).

What the Results step shows is fetched after every run. The case itself stays on its host, and a
cloud machine is destroyed with everything on it, possibly while nobody is looking. With
``bring_back`` the export `case.export` makes starts by itself, into ``<project>/brought-back``.

A machine with an export going counts as busy, so it is not ended as idle meanwhile; its
time limit still ends it.

Headless: the host registry, the export service and the run store.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.errors import StokesError
from stokes.log import fields, get_logger

if TYPE_CHECKING:
    from stokes.api.session import Session
    from stokes.run.export_case import HostJob
    from stokes.run.exporter import Export
    from stokes.run.records import RunRecord
    from stokes.run.store import RunStore

log = get_logger(__name__)

FOLDER = "brought-back"
RESULTS = "results"
"""The setting's default: what the Results step shows, and the case stays on its host."""
AGAIN_S = 2.0
"""How long before an export is tried again while another one is going: there is one at a time."""


def chosen(params: Any, host: str) -> str:  # Any: the settings node's params
    """The written times a run on ``host`` takes home with its case: "" for no case."""
    wanted = str(params.get("bring_back") or RESULTS)
    return "" if wanted == RESULTS or host in ("", "local") else wanted


def export_run_case(
    session: Session, source: HostJob, record: RunRecord, times: str, target: Path
) -> Export:
    """Start the export of a finished run's own case, as its host holds it."""
    from stokes.run.export_case import fetch, readme, windows_flags, write_readme
    from stokes.run.exporter import ExportService

    name = session.require_project().name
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
            export, readme(f"{name}: OpenFOAM case", facts, steps, export.folder, windows_flags)
        )

    return ExportService.of(session).start("case", "OpenFOAM case", target, work)


def target_for(home: Path, record: RunRecord) -> Path:
    """Where a run's case goes: its name made safe for any disk, and its id so none meet."""
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", record.name).strip("-")[:40] or "run"
    return home / FOLDER / f"{safe}-{record.id}"


def begun(session: Session, record: RunRecord) -> dict[str, Any]:  # Any: the record's note
    """What a run's record says from the moment it ends until its case is home: empty when none
    comes. Written together with the final state, so nobody sees a finished run whose case is
    still to be fetched and takes its machine for free. A study's private runs bring nothing:
    their cases are the study's own."""
    home = session.project_path
    if not record.bring_back or session.private or home is None:
        return {}
    path = f"{FOLDER}/{target_for(Path(home), record).name}"
    return {"times": record.bring_back, "path": path, "state": "running"}


def after_run(session: Session, store: RunStore, record: RunRecord) -> threading.Thread | None:
    """Start bringing ``record``'s case home, when `begun` says it comes."""
    home = session.project_path
    if home is None or not begun(session, record):
        return None
    thread = threading.Thread(
        target=_bring, args=(session, store, record, Path(home)), name="stokes-bring-back"
    )
    thread.daemon = True
    thread.start()
    return thread


def _bring(session: Session, store: RunStore, record: RunRecord, home: Path) -> None:
    from stokes.run.export_case import HostJob
    from stokes.run.exporter import ExportBusy
    from stokes.run.hosts import HostRegistry

    target = target_for(home, record)
    note: dict[str, Any] = {"times": record.bring_back, "path": f"{FOLDER}/{target.name}"}
    try:
        source = HostJob(HostRegistry.of(session).runner(record.host), record.job)
        while True:
            if store.record(record.id) is None:
                return  # the project was closed, or the run deleted
            try:
                export = export_run_case(session, source, record, record.bring_back, target)
                break
            except ExportBusy:
                time.sleep(AGAIN_S)
        export.done.wait()
        note["state"] = export.state
        if export.state != "done":
            note["error"] = export.message or "the export was cancelled"
    except StokesError as exc:
        note.update(state="failed", error=exc.message)
    except Exception:
        note.update(state="failed", error="the case was not fetched; the log has the details")
        log.exception("a case was not brought back", extra=fields(run=record.id))
    if note["state"] != "done":
        log.warning(
            "a case was not brought back", extra=fields(run=record.id, error=note.get("error"))
        )
    store.update(record.id, brought=note)
    session.emit("run.brought", run_id=record.id, **note)
