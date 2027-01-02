"""The signed-in account: a short token for each request, renewed when it runs out.

The renewing token changes at every use, and the service signs the device out when an old one comes
back. So only one process of this computer may renew at a time, and the new one is stored before it
is used.
"""

from __future__ import annotations

import contextlib
import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from . import http
from .config import CLIENT_ID, REVOKE, TOKEN, Service
from .keep import Keep
from .model import CloudError, SignedOut
from .signin import Tokens, expires

LOCK = "cloud.lock"
LOCK_WAIT_S = 45.0
LOCK_STALE_S = 90.0


class AccountClient:
    def __init__(self, service: Service, home: Path, keep: Keep | None = None) -> None:
        self._service = service
        self._home = home
        self._keep = keep if keep is not None else Keep()
        self._access = ""
        self._until = 0.0
        self._lock = threading.RLock()

    @property
    def signed_in(self) -> bool:
        """Whether this computer holds a sign-in. Asks nobody."""
        return bool(self._keep.read())

    def accept(self, tokens: Tokens) -> bool:
        """Take a new sign-in; whether it will still be there after a restart."""
        with self._lock:
            kept = self._keep.write(tokens.refresh)
            self._access, self._until = tokens.access, expires(tokens)
            return kept

    def sign_out(self) -> None:
        """Forget the sign-in here, and tell the service so that its tokens stop working."""
        with self._lock:
            held = self._keep.read()
            self._keep.remove()
            self._access = ""
        if held:
            # Out on this computer whatever the service answers.
            with contextlib.suppress(CloudError):
                http.call(
                    self._service.issuer,
                    "POST",
                    REVOKE,
                    form={"client_id": CLIENT_ID, "token": held},
                )

    def call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,  # Any: JSON
        key: str = "",
    ) -> Any:  # Any: JSON
        token = self._token()
        try:
            return http.call(self._service.api, method, path, body=body, token=token, key=key)
        except SignedOut:
            # It may only have run out a moment early: renew once, then believe it.
            with self._lock:
                if self._access == token:
                    self._access = ""
            fresh = self._token()
            return http.call(self._service.api, method, path, body=body, token=fresh, key=key)

    def _token(self) -> str:
        with self._lock:
            if self._access and time.monotonic() < self._until:
                return self._access
            with self._alone():
                held = self._keep.read()
                if not held:
                    raise SignedOut("sign in to Stokes Cloud first (Settings > Compute)")
                try:
                    reply = http.call(
                        self._service.issuer,
                        "POST",
                        TOKEN,
                        form={
                            "grant_type": "refresh_token",
                            "client_id": CLIENT_ID,
                            "refresh_token": held,
                        },
                    )
                except SignedOut:
                    self._keep.remove()
                    raise
                self.accept(Tokens.read(reply))
            return self._access

    @contextlib.contextmanager
    def _alone(self) -> Iterator[None]:
        """One process at a time, through a file that is made or not made."""
        self._home.mkdir(parents=True, exist_ok=True)
        lock = self._home / LOCK
        until = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
                break
            except (FileExistsError, PermissionError):
                with contextlib.suppress(OSError):
                    if time.time() - lock.stat().st_mtime > LOCK_STALE_S:
                        lock.unlink()
                        continue
                if time.monotonic() > until:
                    raise CloudError("another Stokes window is renewing the sign-in") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                lock.unlink()
