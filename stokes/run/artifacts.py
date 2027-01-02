"""Fetch an agent artifact in chunks, verify it, and put it in place (T-210, shared with T-216).

The agent keeps what a job produced in the job folder and hands it out through ``artifact.get``:
at most 8 MiB per call, each reply carrying the **whole file's** size and sha256. This module is
the client half: it asks for the chunks one after another into ``<target>.part``, checks the
assembled file against what the caller expected and against what the agent reported, and only then
renames it onto ``target``. A reader of ``target`` therefore sees a complete, verified file or no
file, never a part.

**A dropped connection is resumed, not restarted** (ADR-0062 M7): ``artifact.get`` reads at any
offset, so after a lost path, a timeout or an unavailable runner the runner's connection is rebuilt
(``reconnect``, the same attach as the first time) and the fetch asks again from the byte it had
reached, a bounded number of times. A reply that is WRONG (a size or digest mismatch, a malformed
chunk) is never retried: that is an answer, not a dropped line.

**Any mismatch leaves nothing behind.** Every failure after the ``.part`` file exists removes it
before the error leaves this function, so a failed fetch costs no disk and a retry starts clean.
"""

from __future__ import annotations

import contextlib
import hashlib
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.errors import ProtocolError, StokesError
from stokes.log import fields, get_logger
from stokes.run.errors import RunError, RunnerUnavailable
from stokes.run.runner import Runner

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.run.records import RunRecord

#: The chunk size one ``artifact.get`` call asks for. The agent refuses more (``MAX_CHUNK``).
CHUNK_BYTES = 8 * 1024 * 1024

#: The most an artifact may be, matching the agent's own limit. A reply that claims more is refused
#: before any of it is written, so a hostile or broken host cannot fill the disk.
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024 * 1024

#: How many times a chunk request that failed in transit is tried again, and the pause before each
#: new try, growing with the count (seconds).
RETRIES = 4
PAUSE_S = 0.5

log = get_logger(__name__)


class ArtifactError(RunError):
    """An artifact did not arrive intact: a size or digest mismatch, or a malformed chunk."""

    code = "run.artifact"


def extract_fields(runner: Runner, record: RunRecord, **options: Any) -> Any:  # Any: JSON
    """Ask the run's host for its fields, on the patches of the mesh they were solved on.

    The mesh job's surfaces are used where that host has the job, since they are already made. A
    mesh made on another host is not there: the solve's own copy of it (`stokes.run.mesh_relay`)
    has the same patches in the same order, so the host reads them from the solve.
    """
    mesh_job = record.mesh_job or record.job
    try:
        return runner.call("extract.fields", job=record.job, surfaces_job=mesh_job, **options)
    except StokesError as exc:
        if exc.code != "agent.not_found" or mesh_job == record.job:
            raise
    return runner.call("extract.fields", job=record.job, surfaces_job=record.job, **options)


def fetch_artifact(
    runner: Runner,
    job: str,
    name: str,
    target: Path,
    expected_sha256: str | None,
    expected_size: int | None,
    chunk: int = CHUNK_BYTES,
    on_bytes: Callable[[int, int], None] | None = None,
    retries: int = RETRIES,
    pause: float = PAUSE_S,
) -> Path:
    """Fetch ``name`` of ``job`` into ``target`` and return ``target``.

    The bytes are written to ``<target>.part`` while they arrive. The file is renamed onto
    ``target`` (``Path.replace``) only when its size and sha256 equal ``expected_size`` and
    ``expected_sha256`` (each skipped when ``None``) **and** the whole-file digest and size the
    agent reported. Raises :class:`ArtifactError` (code ``run.artifact``) on any mismatch; the
    ``.part`` file is removed on every failure, an error from the runner included, and ``target``
    is never touched until the end.

    ``on_bytes(received, total)`` is told after each chunk, for a progress line; an exception it
    raises stops the fetch like any other failure, which is how a cancel ends one.

    A chunk request that fails in transit is tried again up to ``retries`` times from the same
    offset, after the runner's ``reconnect()`` when it has one.
    """
    if chunk < 1:
        raise ArtifactError(f"chunk must be positive, got {chunk}")
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    # A stale part from a crash is removed, and the new one is created exclusively: a path that is
    # already something else (a link planted at the name) is refused instead of followed.
    with contextlib.suppress(FileNotFoundError):
        part.unlink()
    try:
        with part.open("xb") as handle:
            _receive(
                runner,
                job,
                name,
                handle,
                expected_sha256,
                expected_size,
                chunk,
                on_bytes,
                retries,
                pause,
            )
        part.replace(target)
    except BaseException:
        with contextlib.suppress(OSError):
            part.unlink()
        raise
    return target


def _receive(
    runner: Runner,
    job: str,
    name: str,
    handle: Any,
    expected_sha256: str | None,
    expected_size: int | None,
    chunk: int,
    on_bytes: Callable[[int, int], None] | None = None,
    retries: int = RETRIES,
    pause: float = PAUSE_S,
) -> None:
    """Write every chunk to ``handle`` and verify the whole."""
    hasher = hashlib.sha256()
    offset = 0
    size: int | None = None
    reported: str | None = None
    while size is None or offset < size:
        reply = _ask(runner, job, name, offset, chunk, retries, pause)
        data = reply.get("data") if isinstance(reply, dict) else None
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise ArtifactError(f"artifact {name!r}: the reply carries no bytes")
        if int(reply.get("offset", -1)) != offset:
            raise ArtifactError(
                f"artifact {name!r}: asked for offset {offset}, got {reply.get('offset')}"
            )
        total = int(reply.get("size", -1))
        if total < 0 or total > MAX_ARTIFACT_BYTES:
            raise ArtifactError(f"artifact {name!r}: the reported size {total} is not usable")
        if size is None:
            size = total
            if expected_size is not None and size != expected_size:
                raise ArtifactError(
                    f"artifact {name!r}: the agent reports {size} bytes, expected {expected_size}"
                )
        elif total != size:
            raise ArtifactError(f"artifact {name!r}: the size changed during the fetch")
        digest = reply.get("sha256")
        reported = str(digest) if digest else reported
        if len(data) > chunk or offset + len(data) > size:
            raise ArtifactError(f"artifact {name!r}: a chunk is larger than asked for")
        if not data and offset < size:
            raise ArtifactError(f"artifact {name!r}: no progress at offset {offset} of {size}")
        handle.write(data)
        hasher.update(data)
        offset += len(data)
        if on_bytes is not None:
            on_bytes(offset, size)
    if size is None or offset != size:
        raise ArtifactError(f"artifact {name!r}: received {offset} bytes of {size}")
    actual = hasher.hexdigest()
    if expected_sha256 is not None and actual != expected_sha256:
        raise ArtifactError(f"artifact {name!r}: the sha256 does not match the one expected")
    if reported is not None and actual != reported:
        raise ArtifactError(f"artifact {name!r}: the sha256 does not match the agent's")


def _in_transit(exc: BaseException) -> bool:
    """Whether a failed request is worth asking again: the path failed, not the answer."""
    return isinstance(exc, ProtocolError | RunnerUnavailable | TimeoutError | ConnectionError)


def _ask(
    runner: Runner, job: str, name: str, offset: int, chunk: int, retries: int, pause: float
) -> Any:
    """One ``artifact.get``, tried again from the same offset when the connection drops."""
    tries = 0
    while True:
        try:
            return runner.call("artifact.get", job=job, name=name, offset=offset, length=chunk)
        except Exception as exc:
            if not _in_transit(exc) or tries >= retries:
                raise
            tries += 1
            log.info(
                "an artifact fetch was interrupted and is resumed",
                extra=fields(
                    job=job, name=name, offset=offset, attempt=tries, error=str(exc)[:160]
                ),
            )
            if pause > 0:
                time.sleep(pause * tries)
            reconnect = getattr(runner, "reconnect", None)
            if callable(reconnect):
                try:
                    reconnect()
                except Exception as again:
                    # A failure here is the next try's failure.
                    log.info(
                        "the host could not be reached again yet",
                        extra=fields(error=str(again)[:160]),
                    )
