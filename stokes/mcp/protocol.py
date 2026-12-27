"""A minimal Model Context Protocol server over standard input and output (ADR-0010).

Only what a tool server needs: ``initialize``, ``ping``, ``tools/list``, ``tools/call`` and
``notifications/cancelled``, as newline-delimited JSON-RPC 2.0. Written here rather than taken from
a package so the connector adds no dependency and installs anywhere Stokes does. Every frame is
length-limited; a bad frame gets an error reply, never a crash.

**Threads** : the reader answers ``ping`` and ``tools/list`` itself; every
other request runs on ONE command thread, in the order it came, because the session behind the
tools is not safe to use from two threads (the app's server serialises on its event loop for the
same reason, ``stokes/server/rpc.py``). Only a tool marked ``concurrent`` (waiting for an event,
reading events), which never touches the session, runs on a thread of its own beside it, so a
wait no longer holds back ``run.cancel``. A slow command still delays the next one: long work is
a job. ``notifications/cancelled`` drops a request that has not started and the reply of one
that has (the protocol asks for no reply then).

Import rule: headless, standard library only.
"""

from __future__ import annotations

import json
import queue
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TextIO

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_FRAME = 4 * 1024 * 1024

JsonObject = dict[str, Any]  # Any: JSON


@dataclass(frozen=True)
class Tool:
    """One tool: its schema for the client and the function that runs it."""

    name: str
    description: str
    input_schema: JsonObject
    run: Callable[[JsonObject], JsonObject]
    read_only: bool = False
    #: Runs beside the command thread: only for a tool that never touches the session.
    concurrent: bool = False


class McpServer:
    def __init__(
        self,
        name: str,
        version: str,
        instructions: str | Callable[[], str],
        tools: list[Tool],
    ) -> None:
        self.name = name
        self.version = version
        #: Text, or what makes it when a client initialises (stokes-mcp adds what this
        #: computer can run, which takes a probe).
        self.instructions = instructions
        self.tools = {t.name: t for t in tools}

    def handle(self, message: JsonObject) -> JsonObject | None:
        """The reply to one message, or ``None`` for a notification."""
        method = message.get("method")
        ident = message.get("id")
        if not isinstance(method, str) or ident is None:
            return None  # a reply to something we never sent, or a notification
        try:
            result = self._dispatch(method, message.get("params") or {})
        except KeyError as exc:
            return _error(ident, -32601, f"unknown method or tool: {exc.args[0]}")
        except ValueError as exc:
            return _error(ident, -32602, str(exc))
        return {"jsonrpc": "2.0", "id": ident, "result": result}

    def _dispatch(self, method: str, params: JsonObject) -> JsonObject:
        if method == "initialize":
            asked = params.get("protocolVersion")
            version = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            return {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": self.name, "version": self.version},
                "instructions": self.instructions
                if isinstance(self.instructions, str)
                else self.instructions(),
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [_describe(t) for t in self.tools.values()]}
        if method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str) or name not in self.tools:
                raise KeyError(name)
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                raise ValueError("arguments must be an object")
            return self.tools[name].run(arguments)
        raise KeyError(method)

    def serve(self, source: TextIO | None = None, sink: TextIO | None = None) -> None:
        """Read frames until end of input; return once every request has been answered."""
        _Serving(self, source or sys.stdin, sink or sys.stdout).run()

    def beside(self, message: JsonObject) -> bool:
        """Whether a request runs on a thread of its own rather than the command thread."""
        if message.get("method") != "tools/call":
            return False
        tool = self.tools.get(str((message.get("params") or {}).get("name")))
        return tool is not None and tool.concurrent


class _Serving:
    """One run of :meth:`McpServer.serve`: the reader, the command thread and the side threads."""

    def __init__(self, server: McpServer, source: TextIO, sink: TextIO) -> None:
        self.server, self.source, self.sink = server, source, sink
        self._lock = threading.Lock()
        self._cancelled: set[Any] = set()  # Any: JSON-RPC ids
        self._work: queue.Queue[JsonObject | None] = queue.Queue()
        self._side: list[threading.Thread] = []

    def run(self) -> None:
        worker = threading.Thread(target=self._commands, name="mcp-commands", daemon=True)
        worker.start()
        try:
            for line in self.source:
                if line.strip():
                    self._route(line)
        finally:
            self._work.put(None)
            worker.join()
            for side in self._side:
                side.join()

    def _route(self, line: str) -> None:
        if len(line) > MAX_FRAME:
            self._send(_error(None, -32600, "frame too large"))
            return
        try:
            message = json.loads(line)
        except ValueError:
            self._send(_error(None, -32700, "parse error"))
            return
        if not isinstance(message, dict):
            return
        method = message.get("method")
        if method == "notifications/cancelled":
            with self._lock:
                self._cancelled.add((message.get("params") or {}).get("requestId"))
        elif method in ("ping", "tools/list"):
            self._send(self.server.handle(message))
        elif self.server.beside(message):
            side = threading.Thread(
                target=lambda: self._send(self.server.handle(message)),
                name="mcp-beside",
                daemon=True,
            )
            self._side.append(side)
            side.start()
        else:
            self._work.put(message)

    def _commands(self) -> None:
        while (message := self._work.get()) is not None:
            with self._lock:
                skip = message.get("id") in self._cancelled
            if not skip:
                self._send(self.server.handle(message))

    def _send(self, reply: JsonObject | None) -> None:
        if reply is None:
            return
        with self._lock:
            if reply.get("id") is not None and reply.get("id") in self._cancelled:
                return
            self.sink.write(json.dumps(reply, separators=(",", ":")) + "\n")
            self.sink.flush()


def _describe(tool: Tool) -> JsonObject:
    return {
        "name": tool.name,
        "description": tool.description,
        "inputSchema": tool.input_schema,
        "annotations": {"readOnlyHint": tool.read_only},
    }


def _error(ident: Any, code: int, message: str) -> JsonObject:  # Any: JSON-RPC id
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}


def text_result(payload: object, *, is_error: bool = False) -> JsonObject:
    """A tool result carrying ``payload`` as JSON text."""
    text = payload if isinstance(payload, str) else json.dumps(payload, indent=1, default=str)
    return {"content": [{"type": "text", "text": text}], "isError": is_error}
