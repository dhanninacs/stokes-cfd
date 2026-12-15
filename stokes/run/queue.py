"""Runs that wait their turn (ADR-0023 addendum).

`run.start` solves at once and stops the run under way; with ``queue`` it waits behind it instead.
The case is written from the model **as it was when it was queued**, so the user goes on editing
and queues the next one. A study of design points takes its turn here too, one point at a time, so
its solves and the user's own do not share the machine.

What is kept: the list is the session's. A waiting run has no record yet (a record would read as a
run in flight), so closing the project or the app drops the runs that had not started; the ones
that had are records like any other.

One thread, `stokes-run-queue`, starts the next run when the one before it has ended. It lives only
while a run waits, and it looks every half second, because a run may end without an event: a start
that was refused, a cancel before the job existed.

Headless: the run store; no Qt, VTK or OCP here.
"""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from stokes.errors import StokesError
from stokes.log import fields, get_logger
from stokes.model.ids import new_id

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.session import Session

log = get_logger(__name__)

WAITING, RUNNING = "waiting", "running"
LOOK_S = 0.5
MAX_WAITING = 100
MAX_DONE = 20
"""Ended entries the list keeps, newest first."""


class QueueError(StokesError):
    """A queue entry that cannot be changed as asked."""

    code = "run.queue"


class TurnStopped(Exception):
    """Internal: what waited for its turn was stopped before it came."""


@dataclass
class Entry:
    """One thing that solves: a run of the model, or a study working through its points."""

    label: str
    kind: str = "run"
    state: str = WAITING
    id: str = field(default_factory=lambda: new_id("q"))
    run: str = ""
    error: str = ""
    launch: Callable[[], None] | None = field(default=None, repr=False)
    cancel: Callable[[], None] | None = field(default=None, repr=False)

    def to_json(self) -> dict[str, Any]:  # Any: JSON
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "state": self.state,
            "run": self.run or None,
            "error": self.error,
        }


class RunQueue:
    """The session's waiting runs, in the order they will start."""

    KEY = "run_queue"

    def __init__(self, session: Session) -> None:
        self._session = session
        self._changed = threading.Condition(threading.RLock())
        self._entries: list[Entry] = []
        self._done: list[Entry] = []
        self._pump: threading.Thread | None = None

    @classmethod
    def of(cls, session: Session) -> RunQueue:
        found = session.extensions.get(cls.KEY)
        if not isinstance(found, RunQueue):
            found = cls(session)
            session.extensions[cls.KEY] = found
        return found

    # ------------------------------------------------------------------ reading

    def _live(self) -> Any:  # Any: RunRecord or None
        from stokes.run.store import RunStore

        return RunStore.of(self._session).running()

    def busy(self) -> bool:
        """Whether something is solving now, started through the queue or not."""
        with self._changed:
            held = any(e.state == RUNNING for e in self._entries)
        return held or self._live() is not None

    def waiting(self) -> int:
        with self._changed:
            return sum(1 for e in self._entries if e.state == WAITING)

    def listing(self) -> dict[str, Any]:  # Any: JSON
        """`{running, waiting, done}`: what solves now (a run started without the queue too), what
        waits in order, and what has ended since the project was opened, newest first."""
        self._settle_ended()
        live = self._live()
        with self._changed:
            running = [e.to_json() for e in self._entries if e.state == RUNNING]
            if live is not None and all(e["run"] != live.id for e in running):
                running.insert(
                    0, Entry(live.name, "run", RUNNING, id=live.id, run=live.id).to_json()
                )
            return {
                "running": running,
                "waiting": [e.to_json() for e in self._entries if e.state == WAITING],
                "done": [e.to_json() for e in self._done],
            }

    # ------------------------------------------------------------------ changing

    def add(self, label: str, run: str, launch: Callable[[], None]) -> Entry:
        """Put a run at the end. ``launch`` starts it, on the queue's thread, when its turn comes;
        it records its own failure and may raise it."""
        entry = Entry(label, "run", run=run, launch=launch)
        with self._changed:
            if self.waiting() >= MAX_WAITING:
                raise QueueError(f"{MAX_WAITING} runs are waiting already; cancel some first")
            self._entries.append(entry)
            if self._pump is None or not self._pump.is_alive():
                self._pump = threading.Thread(
                    target=self._work, name="stokes-run-queue", daemon=True
                )
                self._pump.start()
        self._told()
        return entry

    def join(self, label: str, cancel: Callable[[], None]) -> Entry:
        """Put a study at the end; it then takes its turns with :meth:`turn`."""
        entry = Entry(label, "study", cancel=cancel)
        with self._changed:
            self._entries.append(entry)
        self._told()
        return entry

    def leave(self, entry: Entry, state: str, error: str = "") -> None:
        """A study has ended."""
        with self._changed:
            self._end(entry, state, error)
        self._told()

    @contextlib.contextmanager
    def turn(self, entry: Entry, stopped: Callable[[], bool]) -> Iterator[None]:
        """Wait until ``entry`` is first and nothing solves, and hold the machine for the block.
        Afterwards it goes behind whatever else waits. Raises `TurnStopped` when ``stopped``."""
        while True:
            # The store has a lock of its own: asked before this one is taken.
            free = self._live() is None
            with self._changed:
                if stopped() or entry not in self._entries:
                    raise TurnStopped
                held = any(e.state == RUNNING for e in self._entries)
                first = next((e for e in self._entries if e.state == WAITING), None)
                if free and not held and first is entry:
                    entry.state = RUNNING
                    break
                self._changed.wait(LOOK_S)
        self._told()
        try:
            yield
        finally:
            with self._changed:
                if entry in self._entries:
                    self._entries.remove(entry)
                    self._entries.append(entry)
                    entry.state = WAITING
                self._changed.notify_all()

    def move(self, ident: str, place: int) -> None:
        """Put a waiting entry at ``place`` among those waiting (0 is next)."""
        with self._changed:
            entry = self._find(ident)
            if entry.state != WAITING:
                raise QueueError(f"{entry.label} has started; only a waiting run can be moved")
            rest = [e for e in self._entries if e.state == WAITING and e is not entry]
            rest.insert(max(0, min(len(rest), place)), entry)
            self._entries = [e for e in self._entries if e.state != WAITING] + rest
            self._changed.notify_all()
        self._told()

    def cancel(self, ident: str) -> str:
        """Take a waiting run out, or stop a running one: the state it had."""
        live = self._live()
        with self._changed:
            if live is not None and ident == live.id:
                entry = next((e for e in self._entries if e.run == live.id), Entry("", run=live.id))
                state = RUNNING
            else:
                entry = self._find(ident)
                state = entry.state
            if entry.kind == "run" and state == WAITING:
                self._end(entry, "cancelled")
        if entry.kind == "study" and entry.cancel is not None:
            entry.cancel()
        elif state == RUNNING:
            from stokes.run.store import RunStore

            RunStore.of(self._session).cancel_run(entry.run)
        self._told()
        return state

    def _find(self, ident: str) -> Entry:
        found = next((e for e in self._entries if ident in (e.id, e.run) and ident), None)
        if found is None:
            raise QueueError(
                f"nothing in the queue is {ident!r}; it may have ended", details={"entry": ident}
            )
        return found

    def _end(self, entry: Entry, state: str, error: str = "") -> None:
        """Move an entry to the ended ones. The lock is held."""
        if entry in self._entries:
            self._entries.remove(entry)
            entry.state, entry.error = state, error
            entry.launch = entry.cancel = None  # what they hold (a case, a session) can go
            self._done.insert(0, entry)
            del self._done[MAX_DONE:]
        self._changed.notify_all()

    # ------------------------------------------------------------------ the thread

    def _settle_ended(self) -> bool:
        """Take out the queued runs whose record has ended; whether there were any."""
        from stokes.run.store import RunStore

        with self._changed:
            started = [e for e in self._entries if e.kind == "run" and e.state == RUNNING]
        store = RunStore.of(self._session)
        ended = False
        for entry in started:
            record = store.record(entry.run)
            if record is not None and not record.final:
                continue
            with self._changed:
                if entry.launch is not None:
                    continue  # its record is not made yet
                state = record.state if record is not None else "cancelled"
                self._end(entry, state, record.error if record is not None else "")
                ended = True
        return ended

    def _work(self) -> None:
        while True:
            if self._settle_ended():
                self._told()
            free = self._live() is None
            with self._changed:
                if not any(e.kind == "run" for e in self._entries):
                    self._pump = None
                    return
                held = any(e.state == RUNNING for e in self._entries)
                first = next((e for e in self._entries if e.state == WAITING), None)
                if not free or held or first is None or first.kind != "run":
                    self._changed.wait(LOOK_S)
                    continue
                first.state = RUNNING
                launch = first.launch
            self._start(first, launch)

    def _start(self, entry: Entry, launch: Callable[[], None] | None) -> None:
        self._told()
        try:
            if launch is not None:
                launch()
        except StokesError as exc:
            with self._changed:
                self._end(entry, "failed", exc.message)
            self._told()
        except Exception:
            log.exception("a queued run did not start", extra=fields(run=entry.run))
            with self._changed:
                self._end(entry, "failed", "it did not start; the log has the details")
            self._told()
        else:
            with self._changed:
                entry.launch = None

    def _told(self) -> None:
        with self._changed:
            waiting = self.waiting()
        self._session.emit("run.queue_changed", waiting=waiting)

    # ------------------------------------------------------------------ session hooks

    def _drop(self) -> None:
        with self._changed:
            dropped = len(self._entries)
            self._entries.clear()
            self._done.clear()
            self._changed.notify_all()
        if dropped:
            log.info("queued runs were dropped with their project", extra=fields(count=dropped))

    def project_opened(self, project: Any, path: Any) -> None:
        del project, path
        self._drop()

    def project_closed(self) -> None:
        self._drop()

    def wait(self, timeout: float) -> bool:
        """Until nothing waits or runs (a script, a test); whether it came to that."""
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            self._settle_ended()
            with self._changed:
                empty = not self._entries
            if empty and self._live() is None:
                return True
            time.sleep(0.05)
        return False
