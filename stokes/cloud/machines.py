"""One machine of the service at a time: ask for it, make it a host, watch it, give it back.

**The service decides and this only asks.** It holds the prices, the credit, the limits and the
machine's end, and it ends an idle machine with this computer switched off. What is kept here is the
machine's id and the key that logs in to it, so that a restart finds it again.
"""

from __future__ import annotations

import contextlib
import json
import secrets
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from stokes.log import fields, get_logger

from .account import AccountClient
from .config import Service
from .model import (
    Account,
    CloudError,
    CloudRefused,
    Machine,
    Offer,
    SignedOut,
    Unreachable,
    ident,
    record,
    records,
)

log = get_logger(__name__)

FILE = "cloud.json"
MAX_BYTES = 64 * 1024
MIN_HOURS, MAX_HOURS, DEFAULT_HOURS = 0.25, 6.0, 2.0
DEFAULT_IDLE_MINUTES = 10.0
#: What the contract says every machine of the service has.
USER = "stokes"
PYTHON = "/opt/stokes-agent/bin/python"
#: When the user is told that the end of the held time is near: seconds left, or the part used.
WARN_LEFT_S, WARN_USED = 900.0, 0.8
#: How often a lost reply to a start is asked for again, with the same key: it starts one machine.
START_TRIES = 4


@dataclass(frozen=True)
class Hooks:
    """What the rest of Stokes lends, called from a worker thread."""

    emit: Callable[[str, dict[str, Any]], None]  # Any: JSON
    #: ``(name, address, port, login key path, the signers' public keys)``
    add_host: Callable[[str, str, int, Path, tuple[str, ...]], None]
    remove_host: Callable[[str], None]
    #: "" when the host answers and can solve, else what is missing.
    check: Callable[[str], str]
    busy: Callable[[str], bool | None]
    #: Make the key pair that logs in to this machine; its public line comes back.
    new_login: Callable[[Path], str]


class Machines:
    def __init__(
        self,
        service: Service,
        home: Path,
        account: AccountClient,
        hooks: Hooks,
        *,
        tick: float = 10.0,
    ) -> None:
        self._service = service
        self._home = home
        self._account = account
        self._hooks = hooks
        self._tick = tick
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._watcher: threading.Thread | None = None
        self._seen: Machine | None = None
        self._usable = False
        self._closed = False

    # ------------------------------------------------------------------------------ asking

    def account(self) -> Account:
        return Account.read(self._account.call("GET", "/v1/account"))

    def offers(self) -> list[Offer]:
        reply = record(self._account.call("GET", "/v1/offers"))
        found = [Offer.read(row) for row in records(reply.get("offers"))]
        return sorted(found, key=lambda offer: offer.price)

    def describe(self) -> dict[str, Any] | None:  # Any: JSON
        """The machine as last seen, without asking the service."""
        seen = self._seen
        if seen is None:
            return None
        state = "starting" if seen.state == "ready" and not self._usable else seen.state
        return {
            "machine": seen.id,
            "host": self.host_name(seen.id) if seen.state != "ended" else "",
            "state": state,
            "card": seen.card,
            "country": seen.country,
            "supplier": seen.supplier,
            "price": seen.price,
            "cost": seen.cost,
            "reserved": seen.reserved,
            "left": seen.left,
            "reason": seen.reason,
            "reason_code": seen.reason_code,
            "kept_until": seen.kept_until,
        }

    def _warning(self) -> str:
        """Said once, while there is time to fetch what is wanted: the machine ends by itself."""
        seen = self._seen
        if seen is None or seen.state != "ready":
            return ""
        held = seen.cost + seen.reserved
        if seen.left > WARN_LEFT_S and not (held > 0 and seen.cost >= WARN_USED * held):
            return ""
        return f"the cloud machine ends in about {max(1, round(seen.left / 60))} min"

    @staticmethod
    def host_name(machine: str) -> str:
        """A host's name is lower case; the id need not be."""
        return f"cloud-{machine.lower()}"[:64]

    # ------------------------------------------------------------------------------ starting

    def start(
        self, *, offer: str, max_price: float, hours: float, idle_minutes: float
    ) -> dict[str, Any] | None:  # Any: JSON
        """Ask for a machine at no more than ``max_price`` an hour. It becomes a host by itself."""
        if not MIN_HOURS <= hours <= MAX_HOURS:
            raise CloudRefused(f"a machine is kept for {MIN_HOURS:g} to {MAX_HOURS:g} hours")
        if not 1 <= idle_minutes <= 60:
            raise CloudRefused("the idle time is 1 to 60 minutes")
        # **Before anything is paid for**: a machine that cannot be checked would not be used.
        if not self._service.authorities:
            raise CloudRefused(
                "this version of Stokes cannot check Stokes Cloud's machines; update Stokes first",
                details={"needs": "update"},
            )
        with self._lock:
            if self._open_id():
                raise CloudRefused("a machine is already there; end it first (service.end)")
            draft = self._folder("new.part")  # no id has a dot
            shutil.rmtree(draft, ignore_errors=True)
            login = self._hooks.new_login(draft / "login")
            seen = self._ask(
                {
                    "offer": ident(offer),
                    "max_price": round(max_price * 1e6),
                    "seconds": round(hours * 3600),
                    "idle_seconds": round(idle_minutes * 60),
                    "public_key": login,
                }
            )
            folder = self._folder(seen.id)
            shutil.rmtree(folder, ignore_errors=True)
            draft.rename(folder)
            self._write(seen.id)
            self._seen, self._usable = seen, False
        if seen.price > max_price + 1e-6:
            # The service was told the limit. One that goes over it is not trusted with the run.
            self._end(seen.id)
            raise CloudRefused("the machine costs more than was agreed, and was given back")
        log.info("a cloud machine was asked for", extra=fields(machine=seen.id, card=seen.card))
        self._watch()
        return self.describe()

    def _ask(self, body: dict[str, Any]) -> Machine:  # Any: JSON
        key = secrets.token_hex(16)
        for attempt in range(START_TRIES):
            try:
                return Machine.read(self._account.call("POST", "/v1/machines", body, key=key))
            except Unreachable as exc:
                if attempt == START_TRIES - 1:
                    raise Unreachable(
                        f"{exc} If a machine was started all the same, the service ends it by "
                        "itself when it has been idle."
                    ) from None
                self._wake.wait(min(self._tick, 2.0**attempt))
        raise AssertionError  # pragma: no cover - the loop returns or raises

    # ----------------------------------------------------------------------------- watching

    def resume(self) -> None:
        """Watch the machine an earlier window left open. Asks only if there is one."""
        if self._open_id() and self._service.offered:
            self._watch()

    def _watch(self) -> None:
        with self._lock:
            if self._watcher is not None and self._watcher.is_alive():
                self._wake.set()
                return
            self._watcher = threading.Thread(target=self._follow, name="stokes-cloud", daemon=True)
            self._watcher.start()

    def _follow(self) -> None:
        """Until the machine has ended: make it a host when it is up, drop the host when not."""
        said = ""
        warned = False
        while not self._closed and (machine := self._open_id()):
            try:
                self._look(machine)
            except SignedOut as exc:
                self._hooks.emit("service.changed", {"problem": str(exc)})
                return
            except CloudError as exc:
                # No answer just now is no news of the machine.
                log.warning("a cloud machine was not seen", extra=fields(error=exc.code))
            except Exception as exc:
                log.warning("a cloud machine is not usable yet", extra=fields(error=str(exc)[:200]))
            now = self.describe()
            word = str(now["state"]) if now else ""
            if now and word != said:
                said = word
                self._hooks.emit("service.changed", {"machine": now})
            if not warned and (warning := self._warning()):
                warned = True
                self._hooks.emit("service.changed", {"machine": now, "warning": warning})
            self._wake.wait(self._tick)
            self._wake.clear()

    def close(self) -> None:
        """Stop watching. The machine stays, and the service ends it when it is idle."""
        self._closed = True
        self._wake.set()
        watcher = self._watcher
        if watcher is not None and watcher is not threading.current_thread():
            watcher.join(timeout=5)

    def _look(self, machine: str) -> None:
        try:
            seen = Machine.read(self._account.call("GET", f"/v1/machines/{machine}"))
        except CloudRefused as exc:
            if exc.status != 404:
                raise
            self._seen = None  # another account's, or long gone
            self._forget(machine)
            return
        if seen.id != machine:
            raise CloudError("the service answered about another machine")
        self._seen = seen
        name = self.host_name(machine)
        if seen.state == "ended":
            self._forget(machine)
        elif seen.state == "ready" and not self._usable:
            if not self._service.owns(seen.address):
                raise CloudError("the machine's address is not one of the service's")
            self._hooks.add_host(
                name,
                seen.address,
                seen.port,
                self._folder(machine) / "login",
                self._service.authorities,
            )
            self._usable = not self._hooks.check(name)

    # ------------------------------------------------------------------------------- ending

    def end(self, *, force: bool = False) -> dict[str, Any] | None:  # Any: JSON
        """Give the machine back now."""
        machine = self._open_id()
        if not machine:
            raise CloudRefused("no machine of Stokes Cloud is open")
        name = self.host_name(machine)
        if not force and self._usable and self._hooks.busy(name) is not False:
            raise CloudRefused(
                "something is running there or still being fetched; end it anyway with force",
                details={"host": name},
            )
        self._end(machine)
        self._watch()
        return self.describe()

    def _end(self, machine: str) -> None:
        try:
            self._seen = Machine.read(self._account.call("DELETE", f"/v1/machines/{machine}"))
        except CloudRefused as exc:
            if exc.status != 404:
                raise
            self._forget(machine)

    def _forget(self, machine: str) -> None:
        """Nothing of an ended machine stays: not the host, not its key."""
        self._usable = False
        with contextlib.suppress(Exception):
            self._hooks.remove_host(self.host_name(machine))
        shutil.rmtree(self._folder(machine), ignore_errors=True)
        self._write("")

    # ------------------------------------------------------------------------------ on disk

    def _folder(self, machine: str) -> Path:
        return self._home / "cloud" / machine

    def _open_id(self) -> str:
        path = self._home / FILE
        try:
            if path.stat().st_size > MAX_BYTES:
                return ""
            held = json.loads(path.read_text(encoding="utf-8"))
            found = held.get("machine") if isinstance(held, dict) else ""
            return ident(found) if found else ""
        except (OSError, ValueError, CloudError):
            return ""

    def _write(self, machine: str) -> None:
        self._home.mkdir(parents=True, exist_ok=True)
        path = self._home / FILE
        temp = path.with_suffix(".tmp")
        temp.write_text(
            json.dumps({"version": 1, "machine": machine, "since": time.time()}) + "\n",
            encoding="utf-8",
        )
        from stokes.model.persist import replace_with_retry  # lazy: only a write pays for it

        replace_with_retry(temp, path)
