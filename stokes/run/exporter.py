"""Exports that take a while: a case, a mesh or results written to a folder or a zip the user chose.

One export at a time per session, each on its own daemon thread, because packing and fetching a mesh
is minutes of disk and network and must never hold the thread commands run on (CLAUDE.md rule 7).
The commands (`stokes.api.commands.export`) check everything they can first, so a refusal is an
answer; what goes wrong later is an event.

**What a half-written export leaves: nothing.** The files are built in a hidden folder beside the
target and renamed onto it at the end, so the target is either complete or absent. A target that
already holds something is refused and never replaced: an export does not delete a user's files.

Events: ``export.progress {export, kind, label, stage, fraction}`` at most ten a second, then one of
``export.done {..., path, files, bytes, notes}``, ``export.failed {..., code, message}`` or
``export.cancelled``.

Import rule: standard library, `stokes.errors` and `stokes.log`; headless.
"""

from __future__ import annotations

import os
import secrets
import shutil
import threading
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.errors import StokesError
from stokes.log import fields, get_logger
from stokes.run.errors import RunError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.session import Session

log = get_logger(__name__)

EXTENSION = "exports"
#: How often a progress event may go out.
PROGRESS_INTERVAL_S = 0.1
#: Free space an export must leave on the target's disk.
FREE_MARGIN_BYTES = 64 * 1024 * 1024
BLOCK = 1024 * 1024
#: Finished exports `export.status` still answers for.
KEEP = 20


class ExportError(RunError):
    """An export could not be made."""

    code = "export.failed"


class ExportBusy(ExportError):
    code = "export.busy"


class ExportTargetExists(ExportError):
    code = "export.target_exists"


class ExportNothing(ExportError):
    """There is nothing of the kind asked for to export."""

    code = "export.nothing"


class ExportTooLarge(ExportError):
    code = "export.too_large"


class ExportCancelled(ExportError):
    code = "export.cancelled"


class ExportNotFound(ExportError):
    code = "export.not_found"


@dataclass
class Export:
    """One export, from its start to its end. ``folder`` is where its work writes."""

    id: str
    kind: str
    label: str
    target: Path
    folder: Path
    emit: Callable[..., None]
    state: str = "running"
    stage: str = ""
    fraction: float = 0.0
    code: str = ""
    message: str = ""
    files: int = 0
    bytes: int = 0
    notes: list[str] = field(default_factory=list)
    stop: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)
    #: Called once on a cancel, off the session thread: how a host is told to stop packing.
    on_cancel: Callable[[], None] | None = None
    _last: float = 0.0

    def check(self) -> None:
        """Raise when the user cancelled; every loop of an export's work calls it."""
        if self.stop.is_set():
            raise ExportCancelled("the export was cancelled")

    def progress(self, stage: str, fraction: float) -> None:
        self.stage, self.fraction = stage, min(1.0, max(0.0, fraction))
        now = time.monotonic()
        if now - self._last < PROGRESS_INTERVAL_S:
            return
        self._last = now
        self.emit("export.progress", **self._head(), stage=stage, fraction=round(self.fraction, 4))

    def need_space(self, size: int) -> None:
        """Refuse before writing ``size`` bytes the target's disk has no room for."""
        free = shutil.disk_usage(self.folder).free
        if free < size + FREE_MARGIN_BYTES:
            raise ExportTooLarge(
                f"the export needs {size / 2**20:.0f} MiB and the disk of {self.target.parent} "
                f"has {free / 2**20:.0f} MiB free; choose another folder",
                details={"bytes": size, "free": free},
            )

    def _head(self) -> dict[str, Any]:
        return {"export": self.id, "kind": self.kind, "label": self.label}

    def to_json(self) -> dict[str, Any]:  # Any: JSON
        return {
            **self._head(),
            "state": self.state,
            "stage": self.stage,
            "fraction": round(self.fraction, 4),
            "path": str(self.target),
            "files": self.files,
            "bytes": self.bytes,
            "notes": list(self.notes),
            "code": self.code,
            "message": self.message,
        }


def check_target(target: Path) -> None:
    """Refuse a target that holds anything, or whose folder cannot be made."""
    if target.is_symlink() or target.is_file():
        raise ExportTargetExists(
            f"{target} already exists; choose another name", details={"path": str(target)}
        )
    if target.is_dir() and any(target.iterdir()):
        raise ExportTargetExists(
            f"the folder {target} is not empty; choose another name", details={"path": str(target)}
        )


class ExportService:
    """The session's exports. Work runs on a thread; state is read under the lock."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._lock = threading.Lock()
        self._exports: dict[str, Export] = {}

    @classmethod
    def of(cls, session: Session) -> ExportService:
        found = session.extensions.get(EXTENSION)
        if not isinstance(found, cls):
            found = cls(session)
            session.extensions[EXTENSION] = found
        return found

    def start(self, kind: str, label: str, target: Path, work: Callable[[Export], None]) -> Export:
        """Make ``target`` (a ``.zip``, or a folder) from what ``work`` writes into
        ``export.folder``."""
        check_target(target)
        ident = "x_" + secrets.token_hex(6)
        with self._lock:
            running = next((e for e in self._exports.values() if e.state == "running"), None)
            if running is not None:
                raise ExportBusy(
                    f"{running.label} is still being exported; wait for it or cancel it",
                    details={"export": running.id},
                )
            folder = target.parent / f".{ident}.part"
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                folder.mkdir()
            except OSError as exc:
                raise ExportError(
                    f"cannot write in {target.parent}: {exc.strerror or exc}; choose another "
                    "folder",
                    details={"path": str(target.parent)},
                ) from exc
            export = Export(ident, kind, label, target, folder, self._session.emit)
            self._exports[ident] = export
            for old in list(self._exports)[:-KEEP]:
                del self._exports[old]
        threading.Thread(
            target=self._run, args=(export, work), name="stokes-export", daemon=True
        ).start()
        return export

    def get(self, ident: str | None) -> Export:
        """The export named, or the newest."""
        with self._lock:
            found = (
                self._exports.get(ident)
                if ident is not None
                else next(reversed(self._exports.values()), None)
            )
        if found is None:
            raise ExportNotFound(f"no export {ident or 'has been started'}")
        return found

    def cancel(self, ident: str | None = None) -> bool:
        """Ask the export named (or the running one) to stop; whether one was running."""
        with self._lock:
            found = [
                e
                for e in self._exports.values()
                if e.state == "running" and (ident is None or e.id == ident)
            ]
        for export in found:
            export.stop.set()
            if export.on_cancel is not None:
                threading.Thread(target=export.on_cancel, daemon=True).start()
        return bool(found)

    def project_closed(self) -> None:
        """Session hook: what an export reads belongs to the project that is going."""
        self.cancel()

    def _run(self, export: Export, work: Callable[[Export], None]) -> None:
        try:
            work(export)
            export.check()
            paths = [p for p in export.folder.rglob("*") if p.is_file()]
            export.files = len(paths)
            if not paths:
                raise ExportNothing("the export came out empty")
            _commit(export, paths)
            export.fraction = 1.0
            state, name = "done", "export.done"
        except ExportCancelled:
            state, name = "cancelled", "export.cancelled"
        except StokesError as exc:
            # A cancelled host call may fail in its own words; the user asked, so it is a cancel.
            cancelled = export.stop.is_set()
            state = "cancelled" if cancelled else "failed"
            name = f"export.{state}"
            if not cancelled:
                export.code, export.message = exc.code, exc.message
        except Exception as exc:
            log.exception("an export failed", extra=fields(export=export.id, kind=export.kind))
            state, name = "failed", "export.failed"
            export.code, export.message = "export.failed", f"the export failed: {exc}"
        finally:
            shutil.rmtree(export.folder, ignore_errors=True)
        export.state = state
        data = export.to_json()
        data.pop("state")
        try:
            self._session.emit(name, **data)
        finally:
            export.done.set()


def _commit(export: Export, paths: list[Path]) -> None:
    """Put the finished folder, or its zip, at the target."""
    total = sum(p.stat().st_size for p in paths)
    check_target(export.target)
    if export.target.suffix.lower() != ".zip":
        export.bytes = total
        if export.target.is_dir():
            export.target.rmdir()  # empty: `check_target` said so
        _rename(export.folder, export.target)
        return
    export.need_space(total)
    temp = export.folder.with_suffix(".zip")
    written = 0
    try:
        with zipfile.ZipFile(temp, "x", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            for path in sorted(paths):
                info = zipfile.ZipInfo.from_file(path, path.relative_to(export.folder).as_posix())
                info.compress_type = zipfile.ZIP_DEFLATED
                with path.open("rb") as source, archive.open(info, "w", force_zip64=True) as sink:
                    while block := source.read(BLOCK):
                        export.check()
                        sink.write(block)
                        written += len(block)
                        export.progress("zip", 0.9 + 0.1 * written / max(total, 1))
        export.bytes = temp.stat().st_size
        _rename(temp, export.target)
    finally:
        temp.unlink(missing_ok=True)


def _rename(source: Path, target: Path) -> None:
    """Rename, waiting out a virus scanner that holds a fresh file for a moment (Windows)."""
    for attempt in range(20):
        try:
            os.rename(source, target)  # noqa: PTH104 - never replaces: the target must be absent
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.1)
