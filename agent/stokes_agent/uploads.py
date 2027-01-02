"""Resumable, hashed upload of one staged file (ADR-0062, M5).

`job.put` appends chunks at an offset and trusts every byte. That is enough on a loopback pipe and
not over a tunnel to a cloud machine: a dropped connection leaves a client that does not know how
much arrived, and nothing ever says the file that was assembled is the file that was sent. These
three methods add what is missing, inside the same frames and the same authenticated connection:

* ``job.upload_begin(job, path, size, sha256)`` declares the file. The agent answers how much of
  it is already there (``offset``) and the hash of that much (``sha256_so_far``), so a client
  resuming after a drop can check its own prefix before sending the rest.
* ``job.upload_chunk(job, path, offset, data, sha256)`` appends one chunk **only if** its hash is
  the one sent with it and its offset is the end of what is held. A refused chunk writes nothing.
  With ``packed`` the data is one zlib stream, which the hash is of; offsets and sizes count what
  is in it. ``upload_begin`` answers ``packed: true`` where the agent can take it.
* ``job.upload_end(job, path)`` checks the size and the whole file's hash against what was
  declared, and only then gives the file its name and lints it, exactly as a final `job.put` does.

**The declared size is what the quota counts**, before a byte is written: the job's folder plus
everything still to arrive must fit the host's limit for one job (`jobs.max_job_bytes`, which the
host's owner may raise) and leave the disk its reserve. What is declared is kept in the job's
record, which no client can write.

Functions of the job store rather than methods of it, to keep that module from growing; they use
its lock, its record and its path checks, and nothing here trusts a path or a size it was given.
"""

from __future__ import annotations

import hashlib
import re
import zlib
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes_agent import jobs
from stokes_agent.jobs import EXTERNAL, JobBadParams, JobError, JobNoSpace, JobTooLarge
from stokes_agent.lint import lint_file
from stokes_agent.lint_external import lint_file_external

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes_agent.jobs import JobStore

#: The key in a job's record holding what its uploads declared: `{path: {"size", "sha256"}}`.
RECORD_KEY = "uploads"
#: The most uploads one job may have open: a record is rewritten whole on every change.
MAX_OPEN_UPLOADS = 4096
_SHA256 = re.compile(r"\A[0-9a-f]{64}\Z")
_BLOCK = 1024 * 1024


class UploadHashMismatch(JobError):
    """What arrived is not what was sent: a chunk's hash, or the whole file's."""

    code = "agent.bad_hash"


def _digest(value: object, what: str) -> str:
    if not isinstance(value, str) or not _SHA256.match(value):
        raise JobBadParams(f"{what} must be a sha256 as 64 lower-case hex characters")
    return value


def _file_hash(path: Path, limit: int | None = None) -> str:
    """The sha256 of a file, or of its first ``limit`` bytes, read in blocks."""
    hasher = hashlib.sha256()
    left = limit
    with path.open("rb") as handle:
        while left is None or left > 0:
            block = handle.read(_BLOCK if left is None else min(_BLOCK, left))
            if not block:
                break
            hasher.update(block)
            if left is not None:
                left -= len(block)
    return hasher.hexdigest()


def _tree_bytes(folder: Path) -> int:
    """The bytes a job's folder holds now, links not followed."""
    total = 0
    stack = [folder]
    while stack:
        current = stack.pop()
        try:
            entries = list(current.iterdir())
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir():
                    stack.append(entry)
                elif entry.is_file():
                    total += entry.stat().st_size
            except OSError:
                continue
    return total


def _queued(store: JobStore, job: str) -> dict[str, Any]:
    state = store._load(job)
    if state.get("state") != "queued":
        raise JobBadParams(
            f"job {job} is {state.get('state')}; files are accepted only while it is queued"
        )
    return state


def _part(store: JobStore, job: str, state: dict[str, Any], path: str) -> tuple[Path, Path]:
    """`(target, part)` for a client's path, checked as `job.put` checks it."""
    target = store._inside_staged(store.job_dir(job), path, store._profile_of(job, state))
    return target, target.with_name(target.name + ".part")


def begin(
    store: JobStore, job: str, path: str, size: object, sha256: object, restart: bool = False
) -> dict[str, Any]:
    """Declare a file and learn how much of it the host already holds."""
    store._check_id(job)
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise JobBadParams("size must be a non-negative integer")
    wanted = _digest(sha256, "sha256")
    limit = jobs.max_file_bytes()
    if size > limit:
        raise JobTooLarge(
            f"{path} is {size} bytes, over this host's {limit}-byte limit for one file",
            details={"path": path, "bytes": size, "limit": limit},
        )
    job_dir = store.job_dir(job)
    with store._job_lock(job):
        state = _queued(store, job)
        target, part = _part(store, job, state, path)
        uploads = dict(state.get(RECORD_KEY) or {})
        declared = uploads.get(path)
        same = (
            isinstance(declared, dict)
            and declared.get("size") == size
            and declared.get("sha256") == wanted
        )
        held = part.stat().st_size if part.is_file() and not part.is_symlink() else 0
        if restart or not same or held > size:
            # A different file under the same name, or a part that cannot be a prefix of this one:
            # what is held is of no use and is removed before anything is counted.
            part.unlink(missing_ok=True)
            held = 0
        if path not in uploads and len(uploads) >= MAX_OPEN_UPLOADS:
            raise JobBadParams(f"a job has at most {MAX_OPEN_UPLOADS} uploads open at once")
        uploads[path] = {"size": size, "sha256": wanted}
        _check_room(store, job_dir, uploads, path)
        trusted = jobs._trusted_of(state)
        if path in trusted:
            # A client write over a mesher's file ends the trust in it, as in `put`.
            del trusted[path]
            state["polymesh_trusted"] = trusted
        state[RECORD_KEY] = uploads
        store._save(job_dir, state)
        del target
        return {
            "offset": held,
            "size": size,
            "sha256_so_far": _file_hash(part) if held else hashlib.sha256().hexdigest(),
            "chunk": jobs.MAX_UPLOAD_CHUNK_BYTES,
            "packed": True,
        }


def _check_room(store: JobStore, job_dir: Path, uploads: dict[str, Any], path: str) -> None:
    """Refuse when the folder plus everything still to arrive passes the job's limit or the disk's
    reserve. Counted from what was DECLARED, so the refusal comes before the bytes."""
    pending = 0
    for name, entry in uploads.items():
        try:
            part = store._inside(job_dir, name)
            part = part.with_name(part.name + ".part")
            held = part.stat().st_size if part.is_file() else 0
        except (OSError, JobError):
            held = 0
        pending += max(0, int(entry.get("size", 0)) - held)
    used = _tree_bytes(job_dir)
    limit = jobs.max_job_bytes()
    if used + pending > limit:
        raise JobTooLarge(
            f"with {path} the job would hold {used + pending} bytes, over this host's "
            f"{limit}-byte limit for one job",
            details={"path": path, "bytes": used + pending, "limit": limit},
        )
    free = jobs._free_bytes(store.root)
    if free - pending < jobs.DISK_RESERVE_BYTES:
        raise JobNoSpace(
            f"receiving {pending} bytes would leave {free - pending} free, under the "
            f"{jobs.DISK_RESERVE_BYTES}-byte reserve; free some space and try again",
            details={"bytes": pending, "free": free, "reserve": jobs.DISK_RESERVE_BYTES},
        )


def _unpack(data: bytes, path: str) -> bytes:
    """What a packed chunk holds. It is untrusted: what comes out is held to the size one plain
    chunk may have, so a few bytes cannot fill the memory, and it must be one whole stream."""
    limit = jobs.MAX_UPLOAD_CHUNK_BYTES
    stream = zlib.decompressobj()
    try:
        plain = stream.decompress(data, limit + 1)
    except zlib.error as exc:
        raise JobBadParams(f"the chunk of {path} is not packed as it says") from exc
    if len(plain) > limit:
        raise JobTooLarge(
            f"the chunk of {path} unpacks to more than the {limit} bytes one chunk may have",
            details={"path": path, "limit": limit},
        )
    if not stream.eof or stream.unused_data:
        raise JobBadParams(f"the chunk of {path} is not one whole packed stream")
    return plain


def chunk(
    store: JobStore,
    job: str,
    path: str,
    offset: object,
    data: bytes,
    sha256: object,
    packed: bool = False,
) -> dict[str, Any]:
    """Append one chunk whose hash and offset are right. Anything else writes nothing."""
    store._check_id(job)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise JobBadParams("offset must be a non-negative integer")
    wanted = _digest(sha256, "sha256")
    if hashlib.sha256(data).hexdigest() != wanted:
        raise UploadHashMismatch(
            f"the chunk of {path} at {offset} does not have the hash sent with it; send it again",
            details={"path": path, "offset": offset},
        )
    if packed:
        data = _unpack(data, path)
    with store._job_lock(job):
        state = _queued(store, job)
        declared = (state.get(RECORD_KEY) or {}).get(path)
        if not isinstance(declared, dict):
            raise JobBadParams(f"{path} has no upload open; call job.upload_begin first")
        _target, part = _part(store, job, state, path)
        held = part.stat().st_size if part.is_file() and not part.is_symlink() else 0
        if offset != held:
            raise JobBadParams(
                f"offset {offset} does not match the {held} bytes already held",
                details={"offset": offset, "size": held},
            )
        if held + len(data) > int(declared["size"]):
            raise JobBadParams(
                f"{path} was declared as {declared['size']} bytes; this chunk would pass that",
                details={"path": path, "size": declared["size"]},
            )
        part.parent.mkdir(parents=True, exist_ok=True)
        with part.open("ab") as handle:
            handle.write(data)
        return {"offset": held + len(data), "size": int(declared["size"])}


def end(store: JobStore, job: str, path: str) -> dict[str, Any]:
    """Check the whole file against what was declared, then name it and lint it."""
    store._check_id(job)
    job_dir = store.job_dir(job)
    with store._job_lock(job):
        state = _queued(store, job)
        uploads = dict(state.get(RECORD_KEY) or {})
        declared = uploads.get(path)
        if not isinstance(declared, dict):
            raise JobBadParams(f"{path} has no upload open; call job.upload_begin first")
        target, part = _part(store, job, state, path)
        size = int(declared["size"])
        if size == 0 and not part.exists():
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(b"")
        held = part.stat().st_size if part.is_file() and not part.is_symlink() else -1
        if held != size:
            raise JobBadParams(
                f"{path} holds {max(held, 0)} of its {size} bytes; send the rest first",
                details={"offset": max(held, 0), "size": size},
            )
        actual = _file_hash(part)
        if actual != declared["sha256"]:
            # What is held is not the file: it is removed, so a retry starts from nothing rather
            # than appending to bytes nobody can vouch for.
            part.unlink(missing_ok=True)
            raise UploadHashMismatch(
                f"{path} arrived whole but its hash is not the one declared; it was discarded, "
                "send it again",
                details={"path": path},
            )
        part.replace(target)
        del uploads[path]
        state[RECORD_KEY] = uploads
        store._save(job_dir, state)
        profile = store._profile_of(job, state)
        if profile == EXTERNAL:
            engine = store._engine_for(state.get("engine"))
            store._lint_or_refuse(lint_file_external(path, target, store._installed(engine)))
        else:
            store._lint_or_refuse(lint_file(path, target))
        return {"size": size, "sha256": actual}
