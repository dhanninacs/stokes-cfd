"""What a session lends to `stokes.cloud`, and the one sign-in under way (ADR-0078)."""

from __future__ import annotations

import contextlib
import dataclasses
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.api.borrowed_host import BorrowedHost
from stokes.cloud.account import AccountClient
from stokes.cloud.config import ABOUT, Service, current
from stokes.cloud.machines import PYTHON, USER, Hooks, Machines
from stokes.cloud.model import Account, CloudError, CloudRefused
from stokes.cloud.signin import SignIn, begin, check_open
from stokes.log import fields, get_logger
from stokes.run import ssh, ssh_keys

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.session import Session

log = get_logger(__name__)


def show_page(address: str) -> bool:
    """Open a page in the user's own browser; whether there was one to open."""
    import webbrowser

    return webbrowser.open(address)


class CloudHost(BorrowedHost):
    """The hooks of one session. They are called from the watching thread."""

    def hooks(self) -> Hooks:
        return Hooks(
            emit=lambda event, data: self._session.emit(event, **data),
            add_host=self.add,
            remove_host=self.remove,
            check=self.check,
            busy=self.busy,
            new_login=ssh_keys.new_pair,
        )

    def add(
        self, name: str, address: str, port: int, login: Path, signers: tuple[str, ...]
    ) -> None:
        self._list(
            name,
            address,
            port,
            login,
            user=USER,
            python=PYTHON,
            trust=lambda record: ssh.trust_signers(record, signers),
        )


class Cloud:
    """Stokes Cloud for one session: the account, its machine, and signing in."""

    def __init__(
        self,
        session: Session,
        home: Path,
        service: Service | None = None,
        show: Callable[[str], bool] = show_page,
    ) -> None:
        self._session = session
        self._show = show
        self.service = service if service is not None else current()
        self.client = AccountClient(self.service, home)
        hooks = dataclasses.replace(CloudHost(session).hooks(), emit=self._changed)
        self.machines = Machines(self.service, home, self.client, hooks)
        self._attempt: SignIn | None = None
        self._lock = threading.Lock()
        self.account: Account | None = None
        self.problem = ""

    def _changed(self, event: str, data: dict[str, Any]) -> None:  # Any: JSON
        """A machine started or ended, so the credit held for it did too."""
        with contextlib.suppress(CloudError):
            self.account = self.machines.account()
        self._session.emit(event, **data)

    def _offered(self) -> None:
        if not self.service.offered:
            raise CloudRefused("Stokes Cloud is switched off in this installation")

    @property
    def signing_in(self) -> bool:
        return self._attempt is not None

    def sign_in(self) -> dict[str, Any]:  # Any: JSON
        """Open the account site. Event ``service.changed`` says when the rest is done."""
        self._offered()
        check_open(self.service)
        with self._lock:
            if self._attempt is not None:
                self._attempt.cancel()
            self.problem = ""
            opened: list[bool] = []
            attempt = begin(self.service, lambda page: opened.append(self._show(page)))
            self._attempt = attempt
        threading.Thread(
            target=self._finish, args=(attempt,), name="stokes-sign-in", daemon=True
        ).start()
        return {"opened": bool(opened and opened[0]), "page": attempt.page}

    def _finish(self, attempt: SignIn) -> None:
        problem = ""
        try:
            tokens = attempt.wait()
            with self._lock:
                if self._attempt is not attempt:
                    return
            kept = self.client.accept(tokens)
            log.info("signed in to Stokes Cloud", extra=fields(kept=kept))
            self.account = self.machines.account()
        except CloudError as exc:
            problem = str(exc)
        except Exception as exc:
            log.warning("the sign-in failed", extra=fields(error=type(exc).__name__))
            problem = "the sign-in did not work; try again"
        with self._lock:
            if self._attempt is not attempt:
                return
            self._attempt = None
            self.problem = problem
        self._session.emit("service.changed", signed_in=self.client.signed_in, problem=problem)

    def sign_out(self) -> None:
        with self._lock:
            if self._attempt is not None:
                self._attempt.cancel()
                self._attempt = None
        self.client.sign_out()
        self.account = None
        self._session.emit("service.changed", signed_in=False, problem="")

    def refresh(self) -> None:
        self._offered()
        self.account = self.machines.account()

    def page(self, name: str) -> str:
        """A page of ours. The addresses are this program's; none comes from a reply."""
        self._offered()
        return {
            "account": f"{self.service.account}/",
            "credit": f"{self.service.account}/credit",
            "results": f"{self.service.account}/results",
        }.get(name, ABOUT)

    def open(self, name: str) -> dict[str, Any]:  # Any: JSON
        address = self.page(name)
        return {"opened": self._show(address), "page": address}
