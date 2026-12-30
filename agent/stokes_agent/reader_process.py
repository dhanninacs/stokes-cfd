"""The processes that read finished jobs with VTK, so that the agent's own never waits (ADR-0075).

`run` takes a read by name (`stokes_agent.reads`) and blocks the calling thread, not the
interpreter, until its answer is back. On the pattern of `stokes.geometry.worker`: started with
``multiprocessing``'s spawn, msgpack frames over a pipe, nothing pickled after the start, every
frame limited in size. A crash inside VTK ends the reader and is a typed error here; the agent and
its jobs go on.

At most `MAX_READERS` run at once, so that a plane can be cut while a run's fields are read; more
wait their turn. **A reader stays for the next read**, since loading VTK takes a second, and it
keeps the mesh the Mesh stage's section is moved through (`meshcut`). It ends after `IDLE_S` without
one, which gives its memory back, or after `MAX_READS`.

Frames, parent to reader: ``{"read", "params"}``, then ``{"stop": true}`` at any time. Reader to
parent: ``{"type": "started"}``, any number of ``{"type": "progress", "stage", "fraction"}``, then
``{"type": "answer", "answer"}`` or ``{"type": "error", "error", "code", "message", "details",
"trace"}``.
"""

from __future__ import annotations

import contextlib
import importlib
import multiprocessing
import os
import threading
import time
import traceback
from collections.abc import Callable
from multiprocessing.process import BaseProcess
from typing import Any

from stokes.errors import StokesError
from stokes.log import fields, get_logger

log = get_logger(__name__)

MAX_READERS = 2
MAX_READS = 200
IDLE_S = 300.0
#: The longest one read may take. Far past any read measured: it is there for one that hangs.
TIMEOUT_S = 3600.0
MAX_FRAME_BYTES = 1024**3
_POLL_S = 0.1

#: The errors a read may raise that the agent tells apart, and where each is defined. Anything else
#: comes back as `ReaderFailed`. An error is known by the first of its classes found here.
_ERRORS: dict[str, str] = {
    "AgentMismatch": "stokes_agent.extract",
    "AgentBadParams": "stokes_agent.extract",
    "AgentTooLarge": "stokes_agent.extract",
    "ExportCancelled": "stokes_agent.export",
    "FluentMeshError": "stokes_agent.fluent_mesh",
    "FoamReadError": "stokes_agent.foamascii",
    "FileNotFoundError": "builtins",
    "OSError": "builtins",
    "ValueError": "builtins",
}


class ReaderFailed(StokesError):
    """The reader process stopped, or failed in a way no caller expects."""

    code = "agent.reader"


class _Gone(Exception):
    """The reader ended before it took the read, which can be asked of another."""


class _Reader:
    """One process and the parent's end of its pipe."""

    def __init__(self) -> None:
        ctx = multiprocessing.get_context("spawn")
        ours, theirs = ctx.Pipe(duplex=True)
        self.process: BaseProcess = ctx.Process(
            target=child_main, args=(theirs,), name="stokes-reader", daemon=True
        )
        self.process.start()
        theirs.close()
        self.conn: Any = ours  # Any: typeshed keeps the POSIX and Windows connections apart
        self.reads = 0
        log.debug("reader started", extra=fields(pid=self.process.pid))

    def end(self) -> None:
        if self.process.is_alive():
            self.process.kill()
        self.process.join(5)
        self.conn.close()


class _Pool:
    """The readers of this process: those waiting for a read, and how many there are in all."""

    def __init__(self) -> None:
        self.changed = threading.Condition()
        self.idle: list[_Reader] = []
        self.count = 0

    def take(self) -> _Reader:
        with self.changed:
            while True:
                while self.idle:
                    reader = self.idle.pop()  # the last one used has what the next read may need
                    if reader.process.is_alive():
                        return reader
                    reader.end()
                    self.count -= 1
                if self.count < MAX_READERS:
                    self.count += 1
                    break
                self.changed.wait()
        try:
            return _Reader()
        except BaseException:
            self._one_less()
            raise

    def give(self, reader: _Reader, keep: bool) -> None:
        if keep and reader.reads < MAX_READS:
            with self.changed:
                self.idle.append(reader)
                self.changed.notify()
            return
        reader.end()
        self._one_less()

    def _one_less(self) -> None:
        with self.changed:
            self.count -= 1
            self.changed.notify()


_pool = _Pool()


def run(
    name: str,
    params: dict[str, Any],
    *,
    progress: Callable[[str, float], None] | None = None,
    stop: threading.Event | None = None,
    timeout: float = TIMEOUT_S,
) -> dict[str, Any]:
    """The answer of the read `name`, made in a reader process. Blocks; call it on a thread.

    `progress` is called on this thread; setting `stop` asks the read to end, which only those of
    `reads.STOPPABLE` do. A reader that fails or runs past `timeout` is ended.
    """
    while True:
        reader = _pool.take()
        keep = False
        try:
            answer = _ask(reader, {"read": name, "params": params}, progress, stop, timeout)
            keep = True
            return answer
        except _Gone:
            # Its idle time ran out as it was taken. A new reader cannot have done that.
            if reader.reads == 0:
                raise ReaderFailed(
                    f"the results reader did not start (exit code {reader.process.exitcode})"
                ) from None
        except _Refused as refused:
            keep = True
            raise refused.error from None
        finally:
            reader.reads += 1
            _pool.give(reader, keep)


class _Refused(Exception):
    """The read itself failed; its reader is fine."""

    def __init__(self, error: Exception) -> None:
        super().__init__(str(error))
        self.error = error


def _ask(
    reader: _Reader,
    message: dict[str, Any],
    progress: Callable[[str, float], None] | None,
    stop: threading.Event | None,
    timeout: float,
) -> dict[str, Any]:
    import msgpack

    conn = reader.conn
    started = stopped = False
    deadline = time.monotonic() + timeout
    try:
        conn.send_bytes(msgpack.packb(message, use_bin_type=True))
        while True:
            if stop is not None and stop.is_set() and not stopped:
                stopped = True
                conn.send_bytes(msgpack.packb({"stop": True}))
            if not conn.poll(_POLL_S):
                if time.monotonic() > deadline:
                    raise ReaderFailed(f"reading the results took over {timeout:.0f} s")
                continue
            frame = msgpack.unpackb(conn.recv_bytes(MAX_FRAME_BYTES), raw=False)
            kind = frame["type"]
            if kind == "started":
                started = True
            elif kind == "progress":
                if progress is not None:
                    progress(str(frame["stage"]), float(frame["fraction"]))
            elif kind == "answer":
                found: dict[str, Any] = frame["answer"]
                return found
            else:
                raise _Refused(_error(frame))
    except (EOFError, OSError) as exc:
        if not started:
            raise _Gone from exc
        reader.process.join(5)
        raise ReaderFailed(
            f"the results reader stopped while reading (exit code {reader.process.exitcode})"
        ) from exc


def _error(frame: dict[str, Any]) -> Exception:
    """The error a read raised, as the class it was; `ReaderFailed`, with its trace in the log, for
    one nobody expects."""
    message, home = str(frame["message"]), _ERRORS.get(str(frame["error"]))
    if home is None and frame["code"]:
        return StokesError(message, code=str(frame["code"]), details=frame["details"])
    if home is None:
        log.error("a results read failed", extra=fields(trace=str(frame["trace"])))
        return ReaderFailed(f"the results could not be read: {message}")
    kind = getattr(importlib.import_module(home), str(frame["error"]))
    found: Exception = (
        kind(message, details=frame["details"]) if issubclass(kind, StokesError) else kind(message)
    )
    return found


def shutdown() -> None:
    """End the readers that wait for a read (tests, and an agent that stops)."""
    with _pool.changed:
        idle, _pool.idle = _pool.idle, []
        _pool.count -= len(idle)
        _pool.changed.notify_all()
    for reader in idle:
        reader.end()


# ------------------------------------------------------------------ inside the reader


def child_main(conn: Any) -> None:  # Any: see `_Reader.conn`
    """The reader's entry point: read after read until the parent goes or none comes."""
    _silence_stdout()
    import msgpack

    with contextlib.suppress(EOFError, OSError):
        while conn.poll(IDLE_S):
            message = msgpack.unpackb(conn.recv_bytes(MAX_FRAME_BYTES), raw=False)
            if "read" in message:  # a stop that came after its read had ended is not one
                _answer(conn, message)
    conn.close()


def _silence_stdout() -> None:
    """An agent's standard output is its launcher's (`python -m stokes_agent --serve`)."""
    with contextlib.suppress(OSError):
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, 1)
        os.close(devnull)


def _answer(conn: Any, message: dict[str, Any]) -> None:
    import msgpack

    from stokes_agent import reads

    def send(frame: dict[str, Any]) -> None:
        conn.send_bytes(msgpack.packb(frame, use_bin_type=True))

    def progress(stage: str, fraction: float) -> None:
        send({"type": "progress", "stage": stage, "fraction": float(fraction)})

    stopped = False

    def stop() -> bool:
        nonlocal stopped
        try:
            while not stopped and conn.poll(0):
                stopped = "stop" in msgpack.unpackb(conn.recv_bytes(MAX_FRAME_BYTES), raw=False)
        except EOFError:
            stopped = True  # the parent went away
        return stopped

    send({"type": "started"})
    try:
        send(
            {
                "type": "answer",
                "answer": reads.answer(message["read"], message["params"], progress, stop),
            }
        )
    except Exception as exc:
        names = [kind.__name__ for kind in type(exc).__mro__]
        send(
            {
                "type": "error",
                "error": next((name for name in names if name in _ERRORS), names[0]),
                "code": exc.code if isinstance(exc, StokesError) else "",
                "message": exc.message if isinstance(exc, StokesError) else str(exc),
                "details": dict(exc.details) if isinstance(exc, StokesError) else {},
                "trace": traceback.format_exc(),
            }
        )
