"""Who is calling a command: the window, the CLI, a script, or an agent.

**Why**: an assistant never connects to, trusts or sets up a host. Until now only the tool
descriptions said so; the session could not tell an agent's call from the user's. Every command now
runs under a caller class, recorded in the journal and checked by
:meth:`stokes.api.session.Session.execute` for commands marked ``human_only``.

**Per call, not per session.** The app's one session serves the window and the on-device assistant
at once, so the caller is a context variable that a front end sets around its calls
(:func:`acting_as`), falling back to the session's default. Nested commands inherit it, so an agent
cannot reach a human-only command through another command.

Import rule: headless; stdlib only.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from stokes.errors import ValidationError

#: Python calling the API directly (a script, a test, a notebook).
API = "api"
#: The desktop window or a browser on the app's server.
GUI = "gui"
#: The `stokes` command line.
CLI = "cli"
#: An MCP client (Claude Code, Claude Desktop, any agent) through `stokes-mcp`.
MCP = "mcp"
#: The assistant inside the app, on a local model (ADR-0056).
ON_DEVICE_ASSISTANT = "on_device_assistant"
#: A call relayed from outside this computer (nothing sets it yet).
REMOTE = "remote"

CALLERS = (API, GUI, CLI, MCP, ON_DEVICE_ASSISTANT, REMOTE)
#: The callers that are agents: a model chooses their calls.
AGENTS = frozenset({MCP, ON_DEVICE_ASSISTANT, REMOTE})
#: Agents that do not see the user's words. The on-device assistant does, and
#: its own guard (:mod:`stokes.llm.guard`) lets it replace a project when the user asked for that.
UNSUPERVISED = frozenset({MCP, REMOTE})

#: Commands that replace or close the open project: an unsupervised agent may not run them over
#: the user's project or unsaved work (R4), and the on-device assistant only when asked.
REPLACES_PROJECT = frozenset(
    {
        "project.new",
        "project.open",
        "project.close",
        "project.sample_open",
        "project.recover",
        "project.discard_recovery",
        "tutorial.open",
    }
)

_current: ContextVar[str | None] = ContextVar("stokes_caller", default=None)


def check(caller: str) -> str:
    if caller not in CALLERS:
        raise ValidationError(
            f"unknown caller {caller!r}; one of {', '.join(CALLERS)}",
            details={"caller": caller, "callers": list(CALLERS)},
        )
    return caller


@contextmanager
def acting_as(caller: str) -> Iterator[None]:
    """Run the enclosed commands as ``caller``; the previous caller is restored after."""
    token = _current.set(check(caller))
    try:
        yield
    finally:
        _current.reset(token)


def current(default: str) -> str:
    """The caller set by the innermost :func:`acting_as`, else ``default``."""
    return _current.get() or default


def is_agent(caller: str) -> bool:
    return caller in AGENTS
