"""The stdio server runs every command on one thread in order, and answers
waits, events, pings and cancellations beside it."""

from __future__ import annotations

import io
import itertools
import json
import threading
import time
from typing import Any

from stokes.api import Session
from stokes.mcp.protocol import JsonObject, McpServer, Tool, text_result
from stokes.mcp.server import build_server

OBJ = {"type": "object"}


def _call(ident: int, tool: str, arguments: JsonObject | None = None) -> str:
    message = {
        "jsonrpc": "2.0",
        "id": ident,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments or {}},
    }
    return json.dumps(message)


def _serve(server: McpServer, *lines: str) -> list[dict[str, Any]]:  # Any: JSON replies
    sink = io.StringIO()
    server.serve(io.StringIO("\n".join(lines) + "\n"), sink)
    return [json.loads(line) for line in sink.getvalue().splitlines()]


def _text(reply: dict[str, Any]) -> Any:  # Any: the tool's JSON
    return json.loads(reply["result"]["content"][0]["text"])


def test_a_cancel_is_answered_while_a_wait_is_pending() -> None:
    """The plan's case: before B5 the wait held the only thread, so the cancel waited behind it
    and the wait ran to its timeout."""
    released = threading.Event()

    def wait(_: JsonObject) -> JsonObject:
        return text_result({"released": released.wait(timeout=20)})

    def cancel(_: JsonObject) -> JsonObject:
        released.set()
        return text_result({"cancelled": True})

    server = McpServer(
        "t",
        "0",
        "",
        [Tool("wait", "", OBJ, wait, concurrent=True), Tool("cancel", "", OBJ, cancel)],
    )
    started = time.monotonic()
    replies = _serve(server, _call(1, "wait"), _call(2, "cancel"))
    assert time.monotonic() - started < 10
    assert {r["id"]: _text(r) for r in replies} == {1: {"released": True}, 2: {"cancelled": True}}


def test_two_commands_sent_at_once_never_overlap_and_keep_their_order() -> None:
    spans: list[tuple[int, float, float]] = []

    def slow(arguments: JsonObject) -> JsonObject:
        began = time.monotonic()
        time.sleep(0.2)
        spans.append((int(arguments["n"]), began, time.monotonic()))
        return text_result({"n": arguments["n"]})

    server = McpServer("t", "0", "", [Tool("slow", "", OBJ, slow)])
    replies = _serve(server, *(_call(n, "slow", {"n": n}) for n in range(1, 5)))
    assert [r["id"] for r in replies] == [1, 2, 3, 4]
    assert [n for n, _, _ in spans] == [1, 2, 3, 4]
    for (_, _, end), (_, begin, _) in itertools.pairwise(spans):
        assert begin >= end


def test_a_ping_is_answered_while_a_command_runs() -> None:
    def slow(_: JsonObject) -> JsonObject:
        time.sleep(0.5)
        return text_result({})

    server = McpServer("t", "0", "", [Tool("slow", "", OBJ, slow)])
    ping = json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping"})
    replies = _serve(server, _call(1, "slow"), ping)
    assert [r["id"] for r in replies] == [9, 1]


def test_a_cancelled_request_that_has_not_started_never_runs_and_gets_no_reply() -> None:
    ran: list[int] = []

    def slow(arguments: JsonObject) -> JsonObject:
        time.sleep(0.3)
        ran.append(int(arguments["n"]))
        return text_result({})

    server = McpServer("t", "0", "", [Tool("slow", "", OBJ, slow)])
    cancel = json.dumps(
        {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 2}}
    )
    replies = _serve(server, _call(1, "slow", {"n": 1}), _call(2, "slow", {"n": 2}), cancel)
    assert ran == [1] and [r["id"] for r in replies] == [1]


def test_the_stokes_tools_wait_beside_the_commands() -> None:
    """On the real tools: a command sent after a pending stokes_wait is answered first."""
    server = build_server(Session())
    replies = _serve(
        server,
        _call(1, "stokes_wait", {"until": ["never.happens"], "timeout_s": 2}),
        _call(2, "stokes_run", {"command": "project.defaults", "params": {"name": "x"}}),
    )
    assert [r["id"] for r in replies] == [2, 1]
    waited = _text(replies[1])
    assert waited["timed_out"] is True and "hint" in waited


def test_only_the_tools_that_never_touch_the_session_run_beside_it() -> None:
    server = build_server(Session())
    beside = {name for name, tool in server.tools.items() if tool.concurrent}
    assert beside == {"stokes_wait", "stokes_events"}
