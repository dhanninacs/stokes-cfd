"""Send one file to a host in hashed chunks, and carry on after a dropped connection (ADR-0062, M5).

The client half of the agent's `job.upload_*` methods (`stokes_agent.uploads`). `send_file`
declares the file with its size and sha256, sends chunks that each carry their own hash, and asks
the agent to check the whole file at the end. What makes it resumable is that the HOST says how
much it holds: after a drop the file is declared again, the agent answers with the offset and the
hash of that much, and only when that hash matches this side's own prefix is the rest sent from
there. A prefix that does not match is thrown away on the host and the file starts again.

**The connection is the runner's, and so is its authentication**: every call here goes through
the same `call` as any other, over the same tunnel and handshake. Nothing is retried that the
agent REFUSED: a refusal (too large, a bad path, no space) is an answer, and only a lost
connection, a timeout or a hash mismatch is tried again, a bounded number of times.

**To another computer the chunks go packed** (``pack``; issue #82): a mesh is text and comes down to
less than a third, which a cloud machine is paid for while it waits. Only to an agent that says it
can unpack them, and only a chunk that gets smaller.

An agent older than ADR-0062 M5 has no such methods; `UploadUnsupported` tells the caller to
use `job.put`, which is what `staging.stage` does.
"""

from __future__ import annotations

import hashlib
import time
import zlib
from collections.abc import Callable
from typing import Any

from stokes.errors import ProtocolError, StokesError
from stokes.log import fields, get_logger
from stokes.run.errors import RunError, RunnerUnavailable

log = get_logger(__name__)

#: One chunk, at most. The agent says its own limit in `job.upload_begin`'s reply and the smaller
#: of the two is used.
CHUNK_BYTES = 8 * 1024 * 1024
#: How hard zlib tries. Measured on a text mesh of 11.8 MB, on a slow busy computer: level 1 left
#: 47 % of it at 121 MB/s, level 3 left 28 % at 53 MB/s (still faster than a line of 400 Mbit/s),
#: and level 6 left 27 % at 23 MB/s.
PACK_LEVEL = 3
#: How many times a lost connection or a hash mismatch is tried again before giving up.
RETRIES = 5
#: The pause before each new try, growing with the count (seconds).
PAUSE_S = 0.5
#: What one job may hold when the host does not say (an agent older than M5): the old fixed cap.
DEFAULT_JOB_BYTES = 1024 * 1024 * 1024
#: Codes of the agent's that mean "send it again", not "no".
_AGAIN = frozenset({"agent.bad_hash"})

Call = Callable[..., Any]


class UploadUnsupported(RunError):
    """The host's agent predates the resumable upload; use `job.put`."""

    code = "run.upload_unsupported"


class UploadFailed(RunError):
    """The file could not be sent whole after every retry."""

    code = "run.upload_failed"


def _transient(exc: BaseException) -> bool:
    """Whether a failure is worth another try: the path failed, not the request."""
    if isinstance(exc, StokesError):
        if isinstance(exc, ProtocolError | RunnerUnavailable):
            return True
        return exc.code in _AGAIN
    return isinstance(exc, TimeoutError | OSError)


class _PrefixMismatch(Exception):
    """What the host holds is not the start of this file: begin again from nothing."""


class _Sending:
    """One file being sent: what the host has been seen to hold, and whether it ever answered."""

    def __init__(self, on_bytes: Callable[[int], None] | None) -> None:
        self.on_bytes = on_bytes
        self.reported = 0
        self.answered = False

    def holds(self, count: int) -> None:
        """Tell the caller the change in what the host holds (negative after a restart)."""
        if self.on_bytes is not None and count != self.reported:
            self.on_bytes(count - self.reported)
        self.reported = count


def send_file(
    call: Call,
    job: str,
    path: str,
    payload: bytes,
    *,
    timeout: float = 60.0,
    on_bytes: Callable[[int], None] | None = None,
    cancelled: Callable[[], None] | None = None,
    reconnect: Callable[[], None] | None = None,
    retries: int = RETRIES,
    pause: float = PAUSE_S,
    pack: bool = False,
) -> dict[str, Any]:
    """Send ``payload`` as ``path`` of ``job``; the agent's `{size, sha256}` when it is whole.

    ``on_bytes(count)`` is told how many NEW bytes the host holds after each chunk (so a resumed
    prefix is reported once, when it is found). ``cancelled()`` is called between chunks and stops
    the upload by raising. ``reconnect()`` is called before a retry, for a runner whose
    connection has to be rebuilt. ``pack``: compress the chunks where the agent can take them; for a
    host on this computer that costs more than it saves.
    """
    sending = _Sending(on_bytes)
    restart = False
    tries = 0
    while True:
        try:
            return _send_once(call, job, path, payload, restart, timeout, sending, cancelled, pack)
        except _PrefixMismatch:
            log.info("a partial upload did not match and is restarted", extra=fields(path=path))
            restart = True
            sending.holds(0)
        except UploadUnsupported:
            raise
        except Exception as exc:
            unknown = isinstance(exc, StokesError) and "unknown method" in str(exc).lower()
            if unknown and not sending.answered:
                raise UploadUnsupported(
                    "the host's agent has no resumable upload", details={"path": path}
                ) from exc
            if not _transient(exc) or tries >= retries:
                raise
            tries += 1
            restart = False
            log.info(
                "an upload was interrupted and is resumed",
                extra=fields(path=path, attempt=tries, error=str(exc)[:160]),
            )
            if pause > 0:
                time.sleep(pause * tries)
            if not isinstance(exc, StokesError) or isinstance(
                exc, ProtocolError | RunnerUnavailable
            ):
                # The path failed (not a hash): the runner's connection is rebuilt first.
                _reconnect(reconnect)


def _send_once(
    call: Call,
    job: str,
    path: str,
    payload: bytes,
    restart: bool,
    timeout: float,
    sending: _Sending,
    cancelled: Callable[[], None] | None,
    pack: bool,
) -> dict[str, Any]:
    """Declare the file, send what the host does not hold, and have the whole checked."""
    size = len(payload)
    digest = hashlib.sha256(payload).hexdigest()
    begun = call(
        "job.upload_begin",
        job=job,
        path=path,
        size=size,
        sha256=digest,
        restart=restart,
        timeout=timeout,
    )
    offset = begun.get("offset") if isinstance(begun, dict) else None
    if isinstance(offset, bool) or not isinstance(offset, int):
        # Not this protocol's answer. From an agent that never gave one, that is an agent
        # without the method.
        if not sending.answered:
            raise UploadUnsupported(
                "the host's agent has no resumable upload", details={"path": path}
            )
        raise UploadFailed(f"the host's answer for {path} is not an upload's")
    sending.answered = True
    if offset < 0 or offset > size:
        raise UploadFailed(f"the host reports {offset} bytes of {path}, which has {size}")
    if offset and begun.get("sha256_so_far") != hashlib.sha256(payload[:offset]).hexdigest():
        raise _PrefixMismatch
    sending.holds(offset)
    step = max(1, min(CHUNK_BYTES, int(begun.get("chunk") or CHUNK_BYTES)))
    pack = pack and begun.get("packed") is True
    while offset < size:
        if cancelled is not None:
            cancelled()
        piece = payload[offset : offset + step]
        small = zlib.compress(piece, PACK_LEVEL) if pack else piece
        as_packed = len(small) < len(piece)
        if as_packed:
            piece = small
        reply = call(
            "job.upload_chunk",
            job=job,
            path=path,
            offset=offset,
            data=piece,
            sha256=hashlib.sha256(piece).hexdigest(),
            timeout=timeout,
            **({"packed": True} if as_packed else {}),
        )
        offset = int(reply["offset"])
        sending.holds(offset)
    done = call("job.upload_end", job=job, path=path, timeout=timeout)
    if done.get("sha256") != digest or int(done.get("size", -1)) != size:
        raise UploadFailed(f"the host's copy of {path} is not the file that was sent")
    return dict(done)


def _reconnect(reconnect: Callable[[], None] | None) -> None:
    """Rebuild the runner's connection, if it can be. A failure here is the next try's failure."""
    if reconnect is None:
        return
    try:
        reconnect()
    except Exception as exc:
        log.info("the host could not be reached again yet", extra=fields(error=str(exc)[:160]))


def host_job_limit(call: Call, *, timeout: float = 30.0) -> int:
    """The most one job may hold on the host, as its owner set it (`agent.info`'s `limits`).

    The old fixed cap when the agent does not say or cannot be asked: a limit is never guessed
    upward.
    """
    try:
        info = call("agent.info", timeout=timeout)
    except Exception:
        return DEFAULT_JOB_BYTES
    limits = info.get("limits") if isinstance(info, dict) else None
    value = limits.get("max_job_bytes") if isinstance(limits, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return DEFAULT_JOB_BYTES
    return value
