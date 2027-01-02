"""Nothing the server offers answers without the session's token.

Every route is asked, so one added later without its ``check(request)`` fails here. The page itself
is the exception: it holds no data, and it is what reads the token from its address.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from stokes.api import Session
from stokes.server.app import create_app

OPEN = {("GET", "/")}


def _routes(held: Iterable[Any]) -> Iterator[Any]:  # Any: starlette's route kinds
    for route in held:
        inner = getattr(route, "original_router", route)
        if not getattr(route, "methods", None) and getattr(inner, "routes", None):
            yield from _routes(inner.routes)
        else:
            yield route


def test_every_route_refuses_without_the_token() -> None:
    app = create_app(Session(), token="the-right-token")
    client = TestClient(app, raise_server_exceptions=False)
    asked = 0
    answered = set()
    for route in _routes(app.routes):
        for method in (getattr(route, "methods", None) or set()) - {"HEAD", "OPTIONS"}:
            path = re.sub(r"\{[^}]+\}", "x", route.path)
            asked += 1
            replies = [
                client.request(method, path),
                client.request(method, path, params={"token": "wrong"}),
                client.request(method, path, headers={"x-stokes-token": "wrong"}),
            ]
            if any(reply.status_code != 401 for reply in replies):
                answered.add((method, route.path))
    assert asked > 10, "the routes were found"
    assert answered <= OPEN


@pytest.mark.parametrize("query", ["", "?token=wrong"])
def test_the_socket_refuses_without_the_token(query: str) -> None:
    client = TestClient(create_app(Session(), token="the-right-token"))
    with (
        pytest.raises(WebSocketDisconnect) as closed,
        client.websocket_connect(f"/ws{query}") as ws,
    ):
        ws.receive_text()
    assert closed.value.code == 4401
