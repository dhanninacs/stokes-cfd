"""Staging a job's files on the agent: inline what fits, chunk what does not.

## Why this module exists

`job.create` takes every file as one JSON payload, capped at the agent's `MAX_CREATE_BYTES`
(32 MiB) and carried in one protocol frame (64 MiB). The agent has always had `job.put` for
anything larger - *"Bigger inputs go through `job.put`, chunk by chunk, which is the whole reason
that method exists"* - but **no client ever called it**: measured, `grep -rn "job.put" stokes/`
found only the agent's own registration. So a case over 32 MiB could not be staged at all, and an
ASCII STL over 8 MiB was refused by the linter on the way in.

A finned or holed part is where this bites: an ASCII STL is roughly 260 bytes per triangle, so a
50 k-triangle heat sink is ~15 MiB and the flange in the definition of done is ~59 MiB.

## The rule

* **Everything fits and the case is small** -> one `job.create`, unchanged. The common path pays
  nothing: no extra round trips, no new code on the wire.
* **The files total more than `INLINE_LIMIT_BYTES`** -> `job.create` with the small files only, then
  each large file in `CHUNK_BYTES` pieces: through the agent's hashed, resumable upload
  (`stokes.run.upload`, ADR-0062 M5) when it has one, and through `job.put`, the last piece marked
  `final`, on an older agent.

The threshold is deliberately below the agent's own 32 MiB cap rather than equal to it: a case that
merely *approaches* the cap is one JSON payload the agent must hold whole in memory, and chunking it
costs one round trip per 8 MiB. Choosing the smaller payload is the cheaper side of that trade at
every size worth considering.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.errors import StokesError
from stokes.log import fields, get_logger

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Callable

log = get_logger(__name__)


class StagingCancelled(StokesError):
    """The caller asked to stop while the case was being staged; the half-staged job is deleted."""

    code = "run.staging_cancelled"


#: Files totalling no more than this go in the `job.create` payload.
#:
#: **Below the agent's 32 MiB `MAX_CREATE_BYTES`, not equal to it.** The agent holds the whole
#: payload in memory while it parses the frame and writes the files; staying well under that leaves
#: room for the JSON encoding of 8 MiB of text (which grows) and keeps a single slow write from
#: being the thing that fails. 24 MiB is the largest case that still fits one frame comfortably.
INLINE_LIMIT_BYTES = 24 * 1024 * 1024

#: The size of one `job.put` chunk. **The agent's `MAX_PUT_BYTES` is 8 MiB**, so this is that value
#: rather than a second opinion about it: a chunk at the limit is one frame, and the next size up
#: would be refused on arrival.
CHUNK_BYTES = 8 * 1024 * 1024


def stage(
    call: Callable[..., Any],
    files: dict[str, Any],
    *,
    timeout: float = 60.0,
    on_bytes: Callable[[int, int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    reconnect: Callable[[], None] | None = None,
    **params: Any,
) -> Any:
    """Create a job, sending large files through `job.put`.

    ``call`` is the runner's own ``call(method, timeout=..., **params)``, passed in rather than the
    runner itself so this stays a plain function both runners can share: a second implementation in
    `SshRunner` is a second place the chunking rule can drift.

    Every parameter other than ``files``, ``on_bytes`` and ``cancelled`` goes to `job.create`
    unchanged, so a caller does not have to know whether its case was chunked.

    ``on_bytes(sent, total)`` is told after the create and after every chunk, for a progress line.
    ``cancelled()`` is asked before the create and between chunks; when it says yes the job is
    deleted and `StagingCancelled` raised, so a Cancel pressed during a long upload is honoured at
    the next 8 MiB rather than after the whole case (ADR-0024 addendum 2026-11-14).

    ``reconnect()`` rebuilds the runner's connection (`SshRunner.reconnect`); with it a large file
    whose upload is cut off is resumed from what the host already holds instead of failing the
    stage (ADR-0062 M5). Only a host on another computer has one, so it also means that the large
    files are worth packing for the way.
    """
    sized = _sizes(files)
    total = sum(sized.values())

    def stop_if_asked() -> None:
        if cancelled is not None and cancelled():
            raise StagingCancelled("staging was cancelled")

    def report(sent: int) -> None:
        if on_bytes is not None:
            on_bytes(sent, total)

    stop_if_asked()
    if total <= INLINE_LIMIT_BYTES:
        created = call("job.create", files=files, timeout=timeout, **params)
        report(total)
        return created

    # **The inline set is capped by its TOTAL, not by each file's size** (Opus F5). Picking every
    # file under `CHUNK_BYTES` let many small files sum past the agent's 32 MiB `MAX_CREATE_BYTES`:
    # measured, five 7 MiB files total 35 MiB and were all chosen for one payload, so `job.create`
    # was refused and the case could not be staged at all. Files go inline smallest-first while they
    # fit; the rest are chunked, which is what `job.put` is for.
    inline: dict[str, Any] = {}
    large: list[str] = []
    inline_total = 0
    # Smallest first, so as many whole files as possible travel inline: a file that does not fit is
    # chunked, and chunking a small file costs the same round trip as chunking a large one.
    for name in sorted(files, key=lambda n: sized[n]):
        if sized[name] >= CHUNK_BYTES or inline_total + sized[name] > INLINE_LIMIT_BYTES:
            large.append(name)
            continue
        inline[name] = files[name]
        inline_total += sized[name]
    large.sort()
    log.info(
        "staging a large case in chunks",
        extra=fields(total=total, inline=len(inline), large=len(large)),
    )
    created = call("job.create", files=inline, timeout=timeout, **params)
    job = str(created["job"])
    sent = inline_total
    report(sent)

    # **The chunks go up in order, and the last is marked `final`.** The agent appends at `offset`,
    # so an out-of-order or duplicated chunk is caught by the offset it is given rather than
    # silently corrupting the file.
    def moved(count: int) -> None:
        nonlocal sent
        sent += count
        report(sent)

    resumable = True
    try:
        for name in large:
            text = files[name]
            payload = text.encode("utf-8") if isinstance(text, str) else bytes(text)
            # **Hashed and resumable where the agent can** (ADR-0062 M5); an older agent says it
            # has no such method on the first file, and `job.put` carries that file and the rest.
            if resumable:
                resumable = _send_resumable(
                    call, job, name, payload, timeout, moved, stop_if_asked, reconnect
                )
                if resumable:
                    continue
            _send_with_put(call, job, name, payload, timeout, moved, stop_if_asked)
    except Exception:
        # **The job is deleted, not left half-staged.** A job folder holding a truncated surface is
        # one a later `job.list` shows and a user could start, and snappy would fail on the fragment
        # with a parse error that names no cause. Removing it makes the failure the copy it is.
        try:
            call("job.delete", job=job, timeout=timeout)
        except Exception as cleanup:
            # **Logged, not swallowed** (Opus F7). The original exception is what the caller needs,
            # so this must not replace it - but a job folder left behind is exactly the state that
            # grows until a disk fills, and silently dropping the failure is how nobody finds out
            # which job it was. The id is in the message so it can be removed by hand.
            log.warning(
                "a half-staged job could not be deleted and was left behind",
                extra=fields(job=job, error=str(cleanup)),
            )
        raise
    return created


def _send_resumable(
    call: Callable[..., Any],
    job: str,
    name: str,
    payload: bytes,
    timeout: float,
    moved: Callable[[int], None],
    stop_if_asked: Callable[[], None],
    reconnect: Callable[[], None] | None,
) -> bool:
    """Send one file through `stokes.run.upload`. False when the agent has no such upload."""
    from stokes.run import upload

    try:
        upload.send_file(
            call,
            job,
            name,
            payload,
            timeout=timeout,
            on_bytes=moved,
            cancelled=stop_if_asked,
            reconnect=reconnect,
            pack=reconnect is not None,
        )
    except upload.UploadUnsupported:
        return False
    return True


def _send_with_put(
    call: Callable[..., Any],
    job: str,
    name: str,
    payload: bytes,
    timeout: float,
    moved: Callable[[int], None],
    stop_if_asked: Callable[[], None],
) -> None:
    """Send one file through `job.put`: in order, the last chunk marked `final`.

    The agent appends at `offset`, so an out-of-order or duplicated chunk is caught by the offset
    it is given rather than silently corrupting the file.
    """
    for start in range(0, len(payload), CHUNK_BYTES):
        stop_if_asked()
        piece = payload[start : start + CHUNK_BYTES]
        call(
            "job.put",
            job=job,
            path=name,
            data=piece,
            offset=start,
            final=start + CHUNK_BYTES >= len(payload),
            timeout=timeout,
        )
        moved(len(piece))


def _sizes(files: dict[str, Any]) -> dict[str, int]:
    """Each file's size in bytes, as the agent will count it.

    A `str` is measured as UTF-8, exactly as `_job_create` does: a role where this library counts
    characters and the agent counts bytes is a role where a case just over the line is refused on
    arrival and accepted here.
    """
    out: dict[str, int] = {}
    for name, value in files.items():
        if isinstance(value, bytes):
            out[name] = len(value)
        elif isinstance(value, str):
            out[name] = len(value.encode("utf-8"))
        else:
            raise TypeError(f"file {name!r} must be bytes or str, got {type(value).__name__}")
    return out
