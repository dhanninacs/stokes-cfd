"""A stand-in for Stokes Cloud: one small HTTP server that answers as the contract says
(`docs/protocol/service-contract.md`), and keeps what it was asked so that a test can look."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import urllib.parse
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from stokes.cloud.config import Service

SIGNER = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakeSignerKeyForTheTestsOnly0000000000000000"


class StandInCloud:
    def __init__(self) -> None:
        self.url = ""
        self.requests: list[tuple[str, str, dict[str, Any], dict[str, str]]] = []
        self.codes: dict[str, dict[str, str]] = {}
        self.refresh = ""
        self.access: set[str] = set()
        self.signed_out = False
        self.balance = 20_000_000
        self.price = 890_000
        self.machines: dict[str, dict[str, Any]] = {}
        self.by_key: dict[str, str] = {}
        self.address = "127.0.0.1"
        self.port = 2222
        #: The next machine is asked for, made, and the reply is lost.
        self.lose_start = 0
        self.charge = 0
        self.minimum = 500_000
        self.keep_days = 0
        self.status: tuple[int, Any] = (200, {"open": True})

    def service(self, signers: tuple[str, ...] = (SIGNER,)) -> Service:
        return Service(
            api=self.url,
            account=self.url,
            hosts="127.0.0.1",
            authorities=signers,
            issuer=self.url,
        )

    # -- the account site, as a browser would use it

    def browser(self, page: str, **changes: str) -> int:
        """Sign in as a person would: the page's answer goes to the address the app listens on."""
        asked = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(page).query))
        code = secrets.token_urlsafe(8)
        self.codes[code] = asked
        answer = {"code": code, "state": asked["state"], "iss": self.url, **changes}
        query = urllib.parse.urlencode({k: v for k, v in answer.items() if v})
        try:
            with urllib.request.urlopen(f"{asked['redirect_uri']}?{query}", timeout=5) as reply:
                return int(reply.status)
        except urllib.error.HTTPError as exc:
            return exc.code

    def _tokens(self) -> tuple[int, Any]:
        access = secrets.token_urlsafe(12)
        self.refresh = secrets.token_urlsafe(12)
        self.access = {access}
        return 200, {"access_token": access, "refresh_token": self.refresh, "expires_in": 600}

    def token(self, form: dict[str, str]) -> tuple[int, Any]:
        refused = 400, {"error": "invalid_grant"}
        if form.get("client_id") != "stokes-app":
            return refused
        if form.get("grant_type") == "authorization_code":
            asked = self.codes.pop(form.get("code", ""), None)
            digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
            shown = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            if asked is None or asked["code_challenge"] != shown:
                return refused
            return self._tokens() if asked["redirect_uri"] == form["redirect_uri"] else refused
        if self.signed_out or form.get("refresh_token") != self.refresh:
            self.signed_out = True  # an old one came back
            return refused
        return self._tokens()

    # -- the account API

    def answer(
        self, method: str, path: str, body: dict[str, Any], headers: dict[str, str]
    ) -> tuple[int, Any]:
        if path == "/v1/status":
            return self.status
        if path == "/oauth/token":
            return self.token(body)
        if path == "/oauth/revoke":
            self.signed_out, self.access = True, set()
            return 200, {}
        if headers.get("authorization", "").removeprefix("Bearer ") not in self.access:
            return 401, {"error": "invalid_token"}
        if path == "/v1/account":
            return 200, {
                "label": "d•••@example.com",
                "balance": self.balance,
                "reserved": sum(
                    m["reserved"] for m in self.machines.values() if m["state"] != "ended"
                ),
                "spent_today": 0,
                "daily_limit": 100_000_000,
                "held": "",
                "held_code": "",
            }
        if path == "/v1/offers":
            rows = [("a6000-se", "RTX A6000", 48e9, "Sweden"), ("l4-no", "L4", 24e9, "Norway")]
            return 200, {
                "offers": [
                    {
                        "id": name,
                        "card": card,
                        "memory": memory,
                        "price": self.price + 100_000 * n,
                        "country": country,
                        "available": True,
                        "minimum": self.minimum,
                        "keep_days": self.keep_days,
                    }
                    for n, (name, card, memory, country) in enumerate(rows)
                ]
            }
        if path == "/v1/machines" and method == "POST":
            return self.start(body, headers.get("idempotency-key", ""))
        name = path.removeprefix("/v1/machines/")
        held = self.machines.get(name)
        if held is None:
            return 404, {"error": "no_machine", "message": "there is no such machine"}
        if method == "DELETE":
            held.update(
                state="ended", reason="you ended it", reason_code="user", left=0, cost=120_000
            )
        return 200, held

    def start(self, body: dict[str, Any], key: str) -> tuple[int, Any]:
        if key in self.by_key:
            return 200, self.machines[self.by_key[key]]
        if self.price * body["seconds"] / 3600 > self.balance:
            return 402, {"error": "not_enough", "message": "there is not enough credit for 2 hours"}
        name = f"M{len(self.machines) + 1}x"
        self.machines[name] = {
            "id": name,
            "state": "starting",
            "card": "RTX A6000",
            "country": "Sweden",
            "supplier": "",
            "price": self.charge or self.price,
            "cost": 0,
            "reserved": round(self.price * body["seconds"] / 3600),
            "left": body["seconds"],
            "reason": "",
        }
        self.by_key[key] = name
        if self.lose_start:
            self.lose_start -= 1
            return -1, {}
        return 200, self.machines[name]

    def up(self, name: str) -> None:
        self.machines[name].update(
            state="ready", supplier="Example GPUs", address=self.address, port=self.port
        )


@contextmanager
def serving() -> Iterator[StandInCloud]:
    cloud = StandInCloud()

    class Handler(BaseHTTPRequestHandler):
        def _reply(self) -> None:
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.headers.get("Content-Type", "").startswith("application/json"):
                body = json.loads(raw)
            else:
                body = dict(urllib.parse.parse_qsl(raw.decode()))
            headers = {name.lower(): value for name, value in self.headers.items()}
            cloud.requests.append((self.command, self.path, body, headers))
            status, answer = cloud.answer(self.command, self.path, body, headers)
            if status < 0:
                self.close_connection = True  # no reply at all
                return
            data = json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_DELETE = _reply  # noqa: N815 - the base class's names

        def log_message(self, *_args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    cloud.url = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    ).start()
    try:
        yield cloud
    finally:
        server.shutdown()
        server.server_close()
