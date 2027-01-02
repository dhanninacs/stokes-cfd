"""Signing in, in the user's own browser (the contract, "Sign-in"; RFC 8252 with PKCE).

The app opens the account site and waits on this computer for the answer. It never sees a password.
What comes back is worth nothing alone: only the process that began it has the verifier.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .config import AUTHORIZE, CLIENT_ID, TOKEN, Service
from .http import call
from .model import CloudError, CloudRefused, Unreachable, number, plain, record

WAIT_S = 300.0
SCOPE = "runs"
PAGE = "/signed-in"
_DONE = (
    b"<!doctype html><meta charset=utf-8><title>Stokes</title>"
    b"<p style='font:16px system-ui;margin:3em'>You can close this page and go back to Stokes."
)


@dataclass(frozen=True)
class Tokens:
    """``access`` starts, watches and stops runs for some minutes; ``refresh`` renews it once."""

    access: str
    refresh: str
    seconds: float

    def __repr__(self) -> str:
        return "Tokens(...)"

    @classmethod
    def read(cls, reply: Any) -> Tokens:  # Any: JSON
        row = record(reply)
        access, refresh = row.get("access_token"), row.get("refresh_token")
        if not (_word(access) and _word(refresh)):
            raise CloudError("the service's reply to the sign-in is not complete")
        return cls(str(access), str(refresh), number(row.get("expires_in"), least=1, most=86400))


def _word(value: Any) -> bool:  # Any: JSON
    """Whether it can go into a header: one printable word."""
    return (
        isinstance(value, str)
        and 0 < len(value) <= 8192
        and value.isascii()
        and all(ch.isprintable() and ch != " " for ch in value)
    )


class SignIn:
    """One attempt. `wait` gives the tokens, or says why there are none."""

    def __init__(self, service: Service, *, wait_s: float = WAIT_S) -> None:
        self._service = service
        self._wait_s = wait_s
        self._state = secrets.token_urlsafe(32)
        self._verifier = secrets.token_urlsafe(48)
        self._answer: dict[str, str] = {}
        self._came = threading.Event()
        self._server = self._listen()
        self.redirect = f"http://127.0.0.1:{self._server.server_address[1]}{PAGE}"

    @property
    def page(self) -> str:
        """The address to open in the browser."""
        digest = hashlib.sha256(self._verifier.encode("ascii")).digest()
        query = {
            "response_type": "code",
            "client_id": CLIENT_ID,
            "redirect_uri": self.redirect,
            "scope": SCOPE,
            "state": self._state,
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii"),
            "code_challenge_method": "S256",
        }
        return f"{self._service.issuer}{AUTHORIZE}?{urllib.parse.urlencode(query)}"

    def cancel(self) -> None:
        self._answer = {"error": "cancelled"}
        self._came.set()

    def wait(self) -> Tokens:
        thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True
        )
        thread.start()
        try:
            came = self._came.wait(self._wait_s)
        finally:
            self._server.shutdown()
            self._server.server_close()
        if not came:
            raise CloudRefused("nobody signed in within 5 minutes; try again")
        if "code" not in self._answer:
            raise CloudRefused("the sign-in was cancelled")
        return Tokens.read(
            call(
                self._service.issuer,
                "POST",
                TOKEN,
                form={
                    "grant_type": "authorization_code",
                    "client_id": CLIENT_ID,
                    "code": self._answer["code"],
                    "redirect_uri": self.redirect,
                    "code_verifier": self._verifier,
                },
            )
        )

    def _take(self, query: str) -> bool:
        """Keep the answer if it is the one that was asked for."""
        found = urllib.parse.parse_qs(query, max_num_fields=10)
        one = {name: values[0] for name, values in found.items() if len(values) == 1}
        state = one.get("state", "").encode("utf-8")
        # Another page or program on this computer can call this address too. Its answer is let go,
        # and the real one can still come.
        if self._came.is_set() or not hmac.compare_digest(state, self._state.encode("ascii")):
            return False
        if one.get("iss") != self._service.issuer:
            return False
        if "error" in one or not one.get("code"):
            self._answer = {"error": "refused"}
        else:
            self._answer = {"code": one["code"]}
        self._came.set()
        return True

    def _listen(self) -> ThreadingHTTPServer:
        take = self._take

        class Page(BaseHTTPRequestHandler):
            timeout = 10

            def do_GET(self) -> None:
                path, _, query = self.path.partition("?")
                good = path == PAGE and take(query)
                self.send_response(200 if good else 404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header(
                    "Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'"
                )
                self.end_headers()
                self.wfile.write(_DONE if good else b"")

            def log_message(self, *_args: Any) -> None:  # Any: the base class's signature
                """Nothing: the address holds the code."""

        return ThreadingHTTPServer(("127.0.0.1", 0), Page)


def check_open(service: Service) -> None:
    """Raise when nobody can sign in now, so that no browser is sent to a page that is not there."""
    try:
        reply = record(call(service.api, "GET", "/v1/status", timeout_s=10.0))
    except CloudRefused:
        raise Unreachable("Stokes Cloud is not open yet.") from None
    if reply.get("open") is not True:
        raise Unreachable(plain(reply.get("message")) or "Stokes Cloud is not open yet.")


def begin(service: Service, show: Callable[[str], object]) -> SignIn:
    """Start an attempt and open its page."""
    attempt = SignIn(service)
    show(attempt.page)
    return attempt


def expires(tokens: Tokens) -> float:
    """When to stop using the access token, on the monotonic clock: a little early."""
    return time.monotonic() + max(1.0, tokens.seconds - 30.0)
