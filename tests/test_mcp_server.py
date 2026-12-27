"""The MCP server: protocol framing, the five tools, no licence needed."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from stokes.api import Session
from stokes.mcp.server import build_server


def _call(server, name, arguments=None, ident=1):  # type: ignore[no-untyped-def]
    reply = server.handle(
        {
            "jsonrpc": "2.0",
            "id": ident,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
    )
    return reply["result"], json.loads(reply["result"]["content"][0]["text"])


def test_initialize_carries_instructions_and_lists_five_tools() -> None:
    server = build_server(Session())
    init = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18"},
        }
    )
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert "CFD" in init["result"]["instructions"]
    tools = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
    assert [t["name"] for t in tools] == [
        "stokes_search",
        "stokes_describe",
        "stokes_run",
        "stokes_events",
        "stokes_wait",
    ]
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_run_a_command_and_read_its_events(tmp_path: Path) -> None:
    server = build_server(Session())
    _, found = _call(server, "stokes_search", {"query": "project new"})
    assert any(m["command"] == "project.new" for m in found["matches"])
    _, schema = _call(server, "stokes_describe", {"command": "project.new"})
    assert schema["name"] == "project.new"
    result, _ = _call(
        server,
        "stokes_run",
        {"command": "project.new", "params": {"path": str(tmp_path / "p.stokes"), "name": "p"}},
    )
    assert result["isError"] is False
    _, events = _call(server, "stokes_events")
    assert events["events"]


def test_errors_are_results_not_crashes() -> None:
    server = build_server(Session())
    result, body = _call(server, "stokes_run", {"command": "parameter.set", "params": {}})
    assert result["isError"] is True and "code" in body["error"]
    assert server.handle({"jsonrpc": "2.0", "id": 3, "method": "nope"})["error"]["code"] == -32601


@pytest.mark.parametrize("licence", [None, "missing.json"])
def test_every_tool_answers_without_a_licence_file(
    licence: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR-0068: the server as `stokes-mcp` starts it, with no file named and with a bad one."""
    monkeypatch.delenv("STOKES_LICENSE_FILE", raising=False)
    if licence is not None:
        monkeypatch.setenv("STOKES_LICENSE_FILE", str(tmp_path / licence))
    server = build_server()
    for tool, arguments in (
        ("stokes_search", {"query": "mesh"}),
        ("stokes_describe", {"command": "project.new"}),
        (
            "stokes_run",
            {"command": "project.new", "params": {"path": str(tmp_path / "p"), "name": "p"}},
        ),
        ("stokes_events", {}),
        ("stokes_wait", {"timeout_s": 1}),
    ):
        result, body = _call(server, tool, arguments)
        assert not result.get("isError"), (tool, body)


def test_serve_survives_garbage_frames() -> None:
    server = build_server(Session())
    out = io.StringIO()
    server.serve(io.StringIO('not json\n[1]\n{"jsonrpc":"2.0","id":5,"method":"ping"}\n'), out)
    lines = [json.loads(x) for x in out.getvalue().splitlines()]
    assert lines[0]["error"]["code"] == -32700 and lines[1]["result"] == {}
