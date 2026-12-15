"""What is written down beside a run study's table, and forgotten with it (ADR-0016 addendum).

``runs.json`` in the study's folder has one :class:`PointNote` for each solved point: the key it was
solved for, the copy of the project it was solved in, its jobs on the host, its cells and its time.
Clearing points deletes their jobs, unless the project is a duplicate: then they are the original's.

Headless: the standard library, and the host registry to delete a job.
"""

from __future__ import annotations

import json
import re
import shutil
import threading
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from stokes.log import fields, get_logger

if TYPE_CHECKING:
    from stokes.api.session import Session

log = get_logger(__name__)

NOTES = "runs.json"
MAX_NOTES_BYTES = 16_000_000
PLACE = "mesh_{key}.stokes"
PLACE_RE = re.compile(r"mesh_[0-9a-f]{8}\.stokes")


@dataclass
class PointNote:
    """What is known of one point's run, beside its row in the table."""

    key: str
    place: str = ""
    run: str = ""
    job: str = ""
    mesh_job: str = ""
    host: str = ""
    cells: int = 0
    iterations: int = 0
    converged: bool = False
    seconds: float = 0.0


def notes_of(folder: Path) -> dict[int, PointNote]:
    """The points' notes of a study's folder; none when there are none or they cannot be read."""
    path = folder / NOTES
    try:
        if not path.is_file() or path.stat().st_size > MAX_NOTES_BYTES:
            return {}
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {int(index): PointNote(**note) for index, note in raw["points"].items()}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        log.warning("a study's run notes could not be read", extra=fields(path=str(path)))
        return {}


def write_notes(folder: Path, notes: Mapping[int, PointNote]) -> None:
    from stokes.explore.study_table import write_text

    points = {str(i): asdict(n) for i, n in notes.items()}
    text = json.dumps({"version": 1, "home": str(folder), "points": points})
    write_text(folder / NOTES, text)


def _made_here(folder: Path) -> bool:
    """Whether the points were solved for this copy of the project. A duplicate carries the notes
    and not the jobs: those are the original's, which still shows them."""
    try:
        home = json.loads((folder / NOTES).read_text(encoding="utf-8")).get("home")
    except (OSError, ValueError, AttributeError):
        return False
    return bool(home == str(folder))


def forget_points(session: Session, folder: Path, points: Sequence[int] | None) -> None:
    """Drop points' runs: their notes and their jobs on the host (every one when ``points`` is
    None, with the copies of the project). A host that is away keeps its jobs, which is logged."""
    notes = notes_of(folder)
    own = _made_here(folder)
    dropped = [i for i in notes if points is None or i in points]
    gone = [notes.pop(i) for i in dropped]
    kept = {n.mesh_job for n in notes.values()} | {n.job for n in notes.values()}
    jobs = {(n.host, job) for n in gone for job in (n.job, n.mesh_job) if job and job not in kept}
    if points is None:
        for place in folder.glob(PLACE.format(key="*")):
            shutil.rmtree(place, ignore_errors=True)
    if dropped:
        write_notes(folder, notes)
    if jobs and own:
        # A call to a host can take as long as the host likes, and this runs where commands run.
        threading.Thread(
            target=_delete_jobs, args=(session, jobs), name="stokes-study-clean", daemon=True
        ).start()


def _delete_jobs(session: Session, jobs: set[tuple[str, str]]) -> None:
    from stokes.run.hosts import HostRegistry

    for host, job in sorted(jobs):
        try:
            HostRegistry.of(session).runner(host or "local").call(
                "job.delete", job=job, timeout=60.0
            )
        except Exception as exc:
            log.warning("a design point's job was kept", extra=fields(job=job, error=str(exc)))
