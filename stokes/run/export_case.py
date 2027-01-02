"""What an exported case, mesh or set of fields is made of, and how it reaches the desktop.

The parts on a host come as one zip the agent packs (``job.export``), verified on arrival;
the rest (the dictionaries of a case that has not run, the README) is written here. They run
on an export's own thread (`stokes.run.exporter`) and touch no model state: the commands hand them
what they read from the tree.

**The host's zip is untrusted input**: a name that is absolute, climbs or names a drive stops the
export, and the bytes written are bounded by the sizes the zip declares, which are checked against
the disk first.

Import rule: headless; never imports the agent, only calls it.
"""

from __future__ import annotations

import re
import secrets
import shlex
import zipfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from stokes.errors import StokesError
from stokes.log import fields, get_logger
from stokes.run.artifacts import ArtifactError, fetch_artifact
from stokes.run.exporter import BLOCK, Export, ExportCancelled, ExportError, ExportTooLarge

log = get_logger(__name__)

#: How long a host may take to pack: gigabytes of a transient case on a slow disk.
PACK_TIMEOUT_S = 3600.0
#: The most an export may unpack to, matching the agent's own limit on what it reads.
MAX_UNPACKED_BYTES = 32 * 1024 * 1024 * 1024
MAX_FILES = 250_000
README = "README.txt"
#: Characters Windows refuses in a file name; a function object's folder could carry one.
_WINDOWS_BAD = re.compile(r'[<>:"|?*\x00-\x1f]')

_PLAIN_WORD = re.compile(r"^[A-Za-z0-9_./:=,\-]+$")

#: ``(utility, case folder) -> argv`` a launch adds for this machine's OpenFOAM build.
ExtraFlags = Callable[[str, Path], list[str]]


@dataclass(frozen=True)
class HostJob:
    """A job on a host, as an export reads it."""

    runner: Any  # Any: the Runner protocol
    job: str


def fetch(
    export: Export,
    source: HostJob,
    include: Sequence[str],
    times: str,
    end: float,
    fluent: Mapping[str, Any] | None = None,
) -> dict[str, Any]:  # Any: JSON
    """Have the host pack ``include`` of a job and unpack it into the export's folder; the host's
    answer comes back. ``fluent`` names a Fluent mesh's zones (`stokes.run.fluent_zones`).

    The progress runs from where it is to ``end``: half packing, the rest transfer and unpacking.
    """
    start = export.fraction
    token = secrets.token_hex(6)
    runner, job = source.runner, source.job

    def at(part: float) -> float:
        return start + (end - start) * part

    def heard(name: str, data: dict[str, Any]) -> None:
        if name == "export.progress" and data.get("token") == token:
            export.progress(str(data.get("stage") or "pack"), at(0.5 * float(data["fraction"])))

    def tell_host() -> None:
        try:
            runner.call("job.export_cancel", token=token, timeout=30.0)
        except Exception as exc:
            # The export is over for the user either way; the host finishes its zip and drops it.
            log.warning("an export could not be cancelled on its host", extra=fields(error=exc))

    export.check()
    export.on_cancel = tell_host
    unsubscribe = runner.subscribe(heard)
    zipped = export.folder.parent / f"{export.folder.name}.fetch"
    try:
        try:
            reply = runner.call(
                "job.export",
                job=job,
                token=token,
                include=list(include),
                times=times,
                timeout=PACK_TIMEOUT_S,
                **({"fluent": dict(fluent)} if fluent is not None else {}),
            )
        except StokesError as exc:
            if "unknown method" in exc.message.lower() or "'fluent'" in exc.message:
                raise ExportError(
                    "the host runs an older Stokes agent that cannot export; stop it and connect "
                    "again so Stokes can update it",
                    code="export.agent_old",
                ) from exc
            raise
        export.need_space(int(reply["size"]))

        def received(done: int, total: int) -> None:
            export.check()
            export.progress("fetch", at(0.5 + 0.3 * done / max(total, 1)))

        fetch_artifact(
            runner,
            job,
            str(reply["artifact"]),
            zipped,
            str(reply["sha256"]),
            int(reply["size"]),
            on_bytes=received,
        )
        unpack(export, zipped, lambda part: at(0.8 + 0.2 * part))
        return dict(reply)
    finally:
        export.on_cancel = None
        unsubscribe()
        zipped.unlink(missing_ok=True)
        try:
            runner.call("job.export_drop", job=job, token=token, timeout=30.0)
        except Exception:
            log.debug("no export to drop on the host", exc_info=True)


def unpack(export: Export, zipped: Path, at: Callable[[float], float]) -> None:
    """Unpack a host's zip into the export's folder, every name checked."""
    root = export.folder.resolve()
    with zipfile.ZipFile(zipped) as archive:
        entries = [info for info in archive.infolist() if not info.is_dir()]
        total = sum(info.file_size for info in entries)
        if total > MAX_UNPACKED_BYTES or len(entries) > MAX_FILES:
            raise ExportTooLarge(
                f"the export would unpack to {total / 2**30:.1f} GiB in {len(entries)} files",
                details={"bytes": total, "files": len(entries)},
            )
        export.need_space(total)
        done = 0
        for info in entries:
            path = PurePosixPath(info.filename)
            if path.is_absolute() or ".." in path.parts or "\\" in info.filename:
                raise ArtifactError(f"the host's zip names {info.filename!r}, outside the export")
            if any(_WINDOWS_BAD.search(part) for part in path.parts):
                export.notes.append(f"{info.filename} was left out: not a file name here")
                continue
            target = root.joinpath(*path.parts)
            if not target.resolve().is_relative_to(root):
                raise ArtifactError(f"the host's zip names {info.filename!r}, outside the export")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, target.open("xb") as sink:
                while block := source.read(BLOCK):
                    export.check()
                    sink.write(block)
                    done += len(block)
                    export.progress("unpack", at(done / max(total, 1)))


def write_files(export: Export, files: Mapping[str, str | bytes]) -> None:
    """Write the case's own dictionaries, as they would be staged (UTF-8, unchanged)."""
    root = export.folder.resolve()
    for name, content in files.items():
        export.check()
        target = (root / name).resolve()
        if not target.is_relative_to(root):
            raise ExportError(f"the case names a file outside itself: {name!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)


# -------------------------------------------------------------------------------------- the README


#: The start of natural convection (`stokes_agent.start_up`), for a person to do by hand.
_START_UP = {
    "begin": "# keep system/controlDict and constant/physicalProperties aside, and put their "
    ".startUp copies in their place",
    "end": "# put the two files back, copy the fields of the last time written over those of 0, "
    "and delete that time",
}


def command_line(step: Mapping[str, Any], extra: Sequence[str] = ()) -> str:  # Any: JSON
    """One job step as the line a person types; a file action in words."""
    argv = [str(word) for word in step.get("argv") or []]
    if not argv:
        action = step.get("action") or {}
        if action.get("op") == "start_up":
            return _START_UP.get(str(action.get("stage")), "#")
        words = [action.get("op"), action.get("source"), action.get("target")]
        return "# " + " ".join(str(word) for word in words if word)
    ranks = int(step.get("ranks") or 1)
    if ranks > 1:
        argv = ["mpiexec", "-n", str(ranks), *argv, "-parallel"]
    return " ".join(_quoted(word) for word in [*argv, *extra])


def _quoted(word: str) -> str:
    """A word as bash, PowerShell and cmd all read it: double quotes, when it needs any."""
    if _PLAIN_WORD.match(word):
        return word
    return shlex.quote(word) if any(c in word for c in '"$`%') else f'"{word}"'


def readme(
    title: str,
    facts: Sequence[str],
    steps: Sequence[Mapping[str, Any]] = (),  # Any: JSON
    folder: Path | None = None,
    extra: ExtraFlags | None = None,
) -> str:
    """The README of an export: what it is, then (for a case) the commands that run it."""
    lines = [title, "=" * len(title), "", *facts]
    if steps:
        lines += [
            "",
            "To run it",
            "---------",
            "Open a shell with OpenFOAM Foundation 14 set up (its etc/bashrc sourced; on Windows",
            "FoamWin's shell), go to this folder and run, in this order:",
            "",
        ]
        for step in steps:
            argv = step.get("argv") or []
            flags = extra(str(argv[0]), folder) if extra and folder and argv else []
            lines.append("    " + command_line(step, flags))
    return "\n".join(lines) + "\n"


def write_readme(export: Export, text: str) -> None:
    (export.folder / README).write_text(text, encoding="utf-8")


__all__ = [
    "ExportCancelled",
    "ExtraFlags",
    "HostJob",
    "command_line",
    "fetch",
    "readme",
    "unpack",
    "write_files",
    "write_readme",
]


def windows_flags(utility: str, folder: Path) -> list[str]:
    """The `-libs` the agent adds when it launches this utility here (FoamWin only), so the
    README's line is the one that ran; the unquoted form, which every shell passes on."""
    from stokes_agent.jobs import _launch_libs, _mpi_libs

    return _mpi_libs(_launch_libs(utility, folder))
